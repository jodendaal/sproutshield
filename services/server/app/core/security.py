import base64
import hashlib
import math
import re
import secrets
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

ALGORITHM = settings.jwt_algorithm
_NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def create_access_token(
    subject: str,
    extra_claims: dict[str, Any] | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    now = datetime.now(UTC)
    expire = now + (expires_delta if expires_delta is not None else timedelta(hours=settings.jwt_expiration_hours))
    to_encode = {"sub": subject, "exp": expire, "iat": now}
    if extra_claims:
        to_encode.update(extra_claims)
    return jwt.encode(to_encode, settings.jwt_secret, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
        return payload
    except JWTError:
        return None


def _decode_base64_padded(value: str, urlsafe: bool = False) -> bytes:
    cleaned = value.strip()
    padding = (-len(cleaned)) % 4
    padded = cleaned + ("=" * padding)
    if urlsafe:
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    return base64.b64decode(padded.encode("ascii"), validate=True)


def validate_device_public_key(public_key_b64: str) -> str:
    """Validate an X.509 SPKI DER Base64 P-256 ECDSA public key and return canonical Base64."""
    try:
        der_bytes = _decode_base64_padded(public_key_b64, urlsafe=False)
        key = serialization.load_der_public_key(der_bytes)
    except Exception as exc:
        raise ValueError("Invalid device public key format") from exc

    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("Device public key must be an ECDSA P-256 (secp256r1) key")

    canonical_der = key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return base64.b64encode(canonical_der).decode("ascii")


class _NonceReplayCache:
    """In-memory TTL cache preventing replay of (device_id, nonce) pairs."""

    def __init__(self, max_entries: int = 50_000) -> None:
        self._lock = threading.Lock()
        self._entries: dict[tuple[str, str], float] = {}
        self._max_entries = max_entries

    def check_and_record(self, device_id: str, nonce: str, ttl_seconds: int) -> bool:
        now = time.monotonic()
        key = (device_id, nonce)
        with self._lock:
            expired = [k for k, exp in self._entries.items() if exp <= now]
            for k in expired:
                del self._entries[k]

            if key in self._entries:
                return False

            if len(self._entries) >= self._max_entries:
                # Evict oldest entry if cache is full under burst traffic
                oldest_key = min(self._entries, key=self._entries.__getitem__)
                del self._entries[oldest_key]

            self._entries[key] = now + max(1, ttl_seconds)
            return True

    def reset(self) -> None:
        with self._lock:
            self._entries.clear()


class _PairRateLimiter:
    """Sliding-window rate limiter for /devices/pair attempts per client IP."""

    def __init__(self, max_attempts: int = 10, window_seconds: int = 900) -> None:
        self._lock = threading.Lock()
        self._attempts: dict[str, list[float]] = {}
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds

    def check_and_record(self, client_ip: str) -> bool:
        now = time.monotonic()
        cutoff = now - self._window_seconds
        with self._lock:
            history = [ts for ts in self._attempts.get(client_ip, []) if ts > cutoff]
            if len(history) >= self._max_attempts:
                self._attempts[client_ip] = history
                return False
            history.append(now)
            self._attempts[client_ip] = history
            return True

    def reset(self) -> None:
        with self._lock:
            self._attempts.clear()


class AuthRateLimiter:
    """Thread-safe sliding-window rate limiter and temporary lockout for auth endpoints."""

    def __init__(self, clock: Callable[[], float] | None = None, max_keys: int = 10_000) -> None:
        self._clock = clock or time.monotonic
        self._max_keys = max_keys
        self._lock = threading.Lock()
        self._login_ip_attempts: dict[str, list[float]] = {}
        self._login_email_failures: dict[str, list[float]] = {}
        self._login_email_lockouts: dict[str, float] = {}
        self._register_ip_attempts: dict[str, list[float]] = {}
        self._register_email_attempts: dict[str, list[float]] = {}

    @staticmethod
    def _normalize_email(email: str) -> str:
        return email.strip().lower()

    @staticmethod
    def _prune_window(
        store: dict[str, list[float]],
        key: str,
        now: float,
        window_seconds: int,
    ) -> list[float]:
        cutoff = now - window_seconds
        history = [ts for ts in store.get(key, []) if ts > cutoff]
        if history:
            store[key] = history
        else:
            store.pop(key, None)
        return history

    def _evict_oldest_history(self, store: dict[str, list[float]], key: str) -> None:
        if key not in store and len(store) >= self._max_keys:
            oldest_key = min(store, key=lambda k: store[k][-1] if store[k] else 0.0)
            del store[oldest_key]

    def _evict_oldest_lockout(self, key: str, now: float) -> None:
        if key in self._login_email_lockouts or len(self._login_email_lockouts) < self._max_keys:
            return
        expired = [k for k, until in self._login_email_lockouts.items() if until <= now]
        for k in expired:
            del self._login_email_lockouts[k]
        if len(self._login_email_lockouts) >= self._max_keys:
            oldest_key = min(self._login_email_lockouts, key=self._login_email_lockouts.__getitem__)
            del self._login_email_lockouts[oldest_key]

    def check_login_allowed(self, client_ip: str, email: str) -> int | None:
        now = self._clock()
        norm_email = self._normalize_email(email)
        with self._lock:
            locked_until = self._login_email_lockouts.get(norm_email)
            if locked_until is not None:
                if locked_until > now:
                    return max(1, math.ceil(locked_until - now))
                del self._login_email_lockouts[norm_email]

            ip_window = settings.auth_login_ip_window_seconds
            history = self._prune_window(self._login_ip_attempts, client_ip, now, ip_window)
            if len(history) >= settings.auth_login_ip_max_attempts:
                return max(1, math.ceil(history[0] + ip_window - now))

            self._evict_oldest_history(self._login_ip_attempts, client_ip)
            history.append(now)
            self._login_ip_attempts[client_ip] = history
            return None

    def record_login_failure(self, email: str) -> int | None:
        now = self._clock()
        norm_email = self._normalize_email(email)
        with self._lock:
            failures = self._prune_window(
                self._login_email_failures,
                norm_email,
                now,
                settings.auth_login_email_window_seconds,
            )
            self._evict_oldest_history(self._login_email_failures, norm_email)
            failures.append(now)
            if len(failures) >= settings.auth_login_email_max_failures:
                lockout_seconds = settings.auth_login_lockout_seconds
                self._evict_oldest_lockout(norm_email, now)
                self._login_email_lockouts[norm_email] = now + lockout_seconds
                self._login_email_failures.pop(norm_email, None)
                return lockout_seconds
            self._login_email_failures[norm_email] = failures
            return None

    def record_login_success(self, email: str) -> None:
        norm_email = self._normalize_email(email)
        with self._lock:
            self._login_email_failures.pop(norm_email, None)
            self._login_email_lockouts.pop(norm_email, None)

    def check_register_allowed(self, client_ip: str, email: str) -> int | None:
        now = self._clock()
        norm_email = self._normalize_email(email)
        with self._lock:
            ip_window = settings.auth_register_ip_window_seconds
            email_window = settings.auth_register_email_window_seconds
            ip_history = self._prune_window(self._register_ip_attempts, client_ip, now, ip_window)
            email_history = self._prune_window(self._register_email_attempts, norm_email, now, email_window)

            retry_afters: list[int] = []
            if len(ip_history) >= settings.auth_register_ip_max_attempts:
                retry_afters.append(max(1, math.ceil(ip_history[0] + ip_window - now)))
            if len(email_history) >= settings.auth_register_email_max_attempts:
                retry_afters.append(max(1, math.ceil(email_history[0] + email_window - now)))
            if retry_afters:
                return max(retry_afters)

            self._evict_oldest_history(self._register_ip_attempts, client_ip)
            self._evict_oldest_history(self._register_email_attempts, norm_email)
            ip_history.append(now)
            email_history.append(now)
            self._register_ip_attempts[client_ip] = ip_history
            self._register_email_attempts[norm_email] = email_history
            return None

    def reset(self) -> None:
        with self._lock:
            self._login_ip_attempts.clear()
            self._login_email_failures.clear()
            self._login_email_lockouts.clear()
            self._register_ip_attempts.clear()
            self._register_email_attempts.clear()


nonce_replay_cache = _NonceReplayCache()
pair_rate_limiter = _PairRateLimiter()
auth_rate_limiter = AuthRateLimiter()


def verify_device_proof(
    device_id: str,
    public_key_b64: str,
    proof_header: str,
    method: str,
    path: str,
    token: str,
    max_skew_seconds: int = 300,
) -> None:
    """
    Verify X-Device-Proof: <unix_ts>.<nonce>.<base64url_der_ecdsa_sig>.
    Signed message: "{METHOD}\\n{PATH}\\n{TIMESTAMP}\\n{NONCE}\\n{TOKEN_SHA256_HEX}".
    """
    parts = proof_header.strip().split(".")
    if len(parts) != 3:
        raise ValueError("Malformed X-Device-Proof header")

    ts_str, nonce, sig_b64url = parts
    try:
        ts = int(ts_str)
    except ValueError as exc:
        raise ValueError("Invalid proof timestamp") from exc

    now = int(time.time())
    if abs(now - ts) > max_skew_seconds:
        raise ValueError("Device proof timestamp expired")

    if not _NONCE_PATTERN.match(nonce):
        raise ValueError("Invalid proof nonce")

    if not nonce_replay_cache.check_and_record(device_id, nonce, ttl_seconds=max_skew_seconds * 2):
        raise ValueError("Device proof nonce replayed")

    try:
        sig_bytes = _decode_base64_padded(sig_b64url, urlsafe=True)
        pub_der = _decode_base64_padded(public_key_b64, urlsafe=False)
        public_key = serialization.load_der_public_key(pub_der)
    except Exception as exc:
        raise ValueError("Invalid proof signature or key encoding") from exc

    if not isinstance(public_key, ec.EllipticCurvePublicKey):
        raise ValueError("Invalid device public key type")

    message = f"{method.upper()}\n{path}\n{ts}\n{nonce}\n{sha256_hex(token)}".encode()
    try:
        public_key.verify(sig_bytes, message, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature as exc:
        raise ValueError("Invalid device proof signature") from exc
