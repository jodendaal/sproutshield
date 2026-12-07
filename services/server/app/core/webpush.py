"""
RFC 8030 / RFC 8291 (aes128gcm) / RFC 8292 (VAPID ES256) Web Push helpers.

Implemented directly with ``cryptography`` and ``httpx`` so zero external push
libraries are required. Server VAPID keys are loaded from environment config
when provided, or auto-generated once and persisted in SQLite ``system_settings``.
"""

from __future__ import annotations

import base64
import json
import os
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy.orm import Session

from app.core.config import Settings, settings
from app.db.models import SystemSetting

VAPID_PRIVATE_PEM_SETTING = "vapid_private_pem"
RECORD_SIZE = 4096


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(value: str) -> bytes:
    cleaned = (value or "").strip()
    padding = (-len(cleaned)) % 4
    return base64.urlsafe_b64decode(cleaned + ("=" * padding))


def public_key_b64url(private_key: ec.EllipticCurvePrivateKey) -> str:
    raw_pub = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    return b64url_encode(raw_pub)


def _load_private_key_from_config(raw_value: str) -> ec.EllipticCurvePrivateKey:
    stripped = raw_value.strip()
    if stripped.startswith("-----BEGIN"):
        loaded = serialization.load_pem_private_key(stripped.encode("utf-8"), password=None)
        if not isinstance(loaded, ec.EllipticCurvePrivateKey):
            raise ValueError("VAPID private key must be an EC P-256 key")
        return loaded

    raw_bytes = b64url_decode(stripped)
    if len(raw_bytes) != 32:
        raise ValueError("VAPID raw private key must be 32 bytes")
    return ec.derive_private_key(int.from_bytes(raw_bytes, "big"), ec.SECP256R1())


def get_or_create_vapid_keys(
    db: Session,
    config: Settings | None = None,
) -> tuple[ec.EllipticCurvePrivateKey, str]:
    """Return the server's P-256 VAPID private key and uncompressed base64url public key."""
    cfg = config or settings
    if (cfg.vapid_private_key or "").strip():
        priv = _load_private_key_from_config(cfg.vapid_private_key)
        pub = (cfg.vapid_public_key or "").strip() or public_key_b64url(priv)
        return priv, pub

    row = db.query(SystemSetting).filter(SystemSetting.key == VAPID_PRIVATE_PEM_SETTING).first()
    if row is not None and row.value:
        loaded = serialization.load_pem_private_key(row.value.encode("utf-8"), password=None)
        if not isinstance(loaded, ec.EllipticCurvePrivateKey):
            raise ValueError("Stored VAPID private key is not an EC key")
        return loaded, public_key_b64url(loaded)

    priv = ec.generate_private_key(ec.SECP256R1())
    pem_bytes = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    db.add(SystemSetting(key=VAPID_PRIVATE_PEM_SETTING, value=pem_bytes.decode("utf-8")))
    db.commit()
    return priv, public_key_b64url(priv)


def validate_p256dh_key(p256dh_b64: str) -> ec.EllipticCurvePublicKey:
    raw = b64url_decode(p256dh_b64)
    if len(raw) != 65 or raw[0] != 0x04:
        raise ValueError("p256dh must be a 65-byte uncompressed P-256 point")
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)


def build_vapid_headers(
    endpoint: str,
    subject: str,
    private_key: ec.EllipticCurvePrivateKey,
    public_key_b64: str,
    *,
    urgency: str = "high",
    ttl: int = 86400,
    now_ts: int | None = None,
) -> dict[str, str]:
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        raise ValueError("Invalid push endpoint URL")

    aud = f"{parsed.scheme}://{parsed.netloc}"
    exp = (int(time.time()) if now_ts is None else now_ts) + 12 * 3600

    header_b64 = b64url_encode(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode("utf-8"))
    claims_b64 = b64url_encode(
        json.dumps({"aud": aud, "exp": exp, "sub": subject}, separators=(",", ":")).encode("utf-8")
    )
    signing_input = f"{header_b64}.{claims_b64}".encode("ascii")

    der_sig = private_key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    jwt_token = f"{header_b64}.{claims_b64}.{b64url_encode(raw_sig)}"

    return {
        "Authorization": f"vapid t={jwt_token}, k={public_key_b64}",
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(ttl),
        "Urgency": urgency,
    }


def encrypt_rfc8291_aes128gcm(
    plaintext: bytes,
    p256dh_b64: str,
    auth_b64: str,
    *,
    salt: bytes | None = None,
    ephemeral_private_key: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    ua_pub_bytes = b64url_decode(p256dh_b64)
    ua_pub_key = validate_p256dh_key(p256dh_b64)
    auth_secret = b64url_decode(auth_b64)
    if len(auth_secret) < 16:
        raise ValueError("auth secret must be at least 16 bytes")

    salt_bytes = salt if salt is not None else os.urandom(16)
    if len(salt_bytes) != 16:
        raise ValueError("salt must be 16 bytes")

    eph_priv = ephemeral_private_key or ec.generate_private_key(ec.SECP256R1())
    eph_pub_bytes = eph_priv.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )

    shared_secret = eph_priv.exchange(ec.ECDH(), ua_pub_key)
    key_info = b"WebPush: info\x00" + ua_pub_bytes + eph_pub_bytes
    ikm = HKDF(algorithm=hashes.SHA256(), length=32, salt=auth_secret, info=key_info).derive(shared_secret)
    cek = HKDF(algorithm=hashes.SHA256(), length=16, salt=salt_bytes, info=b"Content-Encoding: aes128gcm\x00").derive(
        ikm
    )
    nonce = HKDF(algorithm=hashes.SHA256(), length=12, salt=salt_bytes, info=b"Content-Encoding: nonce\x00").derive(ikm)

    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = salt_bytes + struct.pack(">I", RECORD_SIZE) + bytes([len(eph_pub_bytes)]) + eph_pub_bytes
    return header + ciphertext


def decrypt_rfc8291_aes128gcm(
    body: bytes,
    ua_private_key: ec.EllipticCurvePrivateKey,
    auth_b64: str,
) -> bytes:
    """Decrypt an RFC 8291 aes128gcm payload (used by tests to verify browser compatibility)."""
    if len(body) < 21:
        raise ValueError("Encrypted body too short")
    salt_bytes = body[:16]
    key_id_len = body[20]
    key_id_end = 21 + key_id_len
    if len(body) <= key_id_end:
        raise ValueError("Invalid key ID length")

    eph_pub_bytes = body[21:key_id_end]
    ciphertext = body[key_id_end:]

    eph_pub_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), eph_pub_bytes)
    ua_pub_bytes = ua_private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    auth_secret = b64url_decode(auth_b64)

    shared_secret = ua_private_key.exchange(ec.ECDH(), eph_pub_key)
    key_info = b"WebPush: info\x00" + ua_pub_bytes + eph_pub_bytes
    ikm = HKDF(algorithm=hashes.SHA256(), length=32, salt=auth_secret, info=key_info).derive(shared_secret)
    cek = HKDF(algorithm=hashes.SHA256(), length=16, salt=salt_bytes, info=b"Content-Encoding: aes128gcm\x00").derive(
        ikm
    )
    nonce = HKDF(algorithm=hashes.SHA256(), length=12, salt=salt_bytes, info=b"Content-Encoding: nonce\x00").derive(ikm)

    padded = AESGCM(cek).decrypt(nonce, ciphertext, None)
    idx = len(padded) - 1
    while idx >= 0 and padded[idx] == 0:
        idx -= 1
    if idx < 0 or padded[idx] != 0x02:
        raise InvalidTag("Invalid RFC 8291 padding delimiter")
    return padded[:idx]


@dataclass(frozen=True)
class WebPushResult:
    ok: bool
    status_code: int
    gone: bool = False


def send_web_push_message(
    *,
    endpoint: str,
    p256dh: str,
    auth: str,
    payload: dict[str, Any],
    vapid_private_key: ec.EllipticCurvePrivateKey,
    vapid_public_key_b64: str,
    vapid_subject: str,
    urgency: str = "high",
    http_post: Callable[..., httpx.Response] | None = None,
) -> WebPushResult:
    post_fn = http_post or httpx.post
    try:
        plaintext = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        body = encrypt_rfc8291_aes128gcm(plaintext, p256dh, auth)
        headers = build_vapid_headers(
            endpoint=endpoint,
            subject=vapid_subject,
            private_key=vapid_private_key,
            public_key_b64=vapid_public_key_b64,
            urgency=urgency,
        )
        res = post_fn(endpoint, content=body, headers=headers, timeout=5.0)
        return WebPushResult(
            ok=200 <= res.status_code < 300,
            status_code=res.status_code,
            gone=res.status_code in {404, 410},
        )
    except (ValueError, httpx.HTTPError, OSError):
        return WebPushResult(ok=False, status_code=0, gone=False)
