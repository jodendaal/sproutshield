import base64
import hashlib
import re
import secrets
import threading
import time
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


nonce_replay_cache = _NonceReplayCache()
pair_rate_limiter = _PairRateLimiter()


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

    message = f"{method.upper()}\n{path}\n{ts}\n{nonce}\n{sha256_hex(token)}".encode("utf-8")
    try:
        public_key.verify(sig_bytes, message, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature as exc:
        raise ValueError("Invalid device proof signature") from exc
