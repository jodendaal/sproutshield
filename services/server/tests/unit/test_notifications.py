import base64
import json
import os

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.notifications import AlertNotification, NotificationService, severity_meets_threshold
from app.core.webpush import (
    b64url_decode,
    b64url_encode,
    build_vapid_headers,
    decrypt_rfc8291_aes128gcm,
    encrypt_rfc8291_aes128gcm,
    get_or_create_vapid_keys,
    public_key_b64url,
)
from app.db.models import Family, FamilyMember, PushSubscription, User


def _sample_alert(
    severity: str = "high",
    category: str = "bullying",
    device_id: str = "dev-1",
    family_id: str = "",
) -> AlertNotification:
    return AlertNotification(
        alert_id="alert-1",
        device_id=device_id,
        device_name="ZAC-LAPTOP",
        category=category,
        severity=severity,
        summary="Bullying detected in discord",
        confidence=0.91,
        family_id=family_id,
    )


def test_severity_threshold_ordering():
    assert severity_meets_threshold("high", "high") is True
    assert severity_meets_threshold("review", "high") is False
    assert severity_meets_threshold("review", "review") is True
    assert severity_meets_threshold("high", "review") is True
    assert severity_meets_threshold("low", "medium") is False


def test_rfc8291_encrypt_decrypt_roundtrip_and_vapid_es256():
    ua_priv = ec.generate_private_key(ec.SECP256R1())
    ua_pub_b64 = public_key_b64url(ua_priv)
    auth_b64 = b64url_encode(os.urandom(16))

    payload = {"title": "SproutShield HIGH: Bullying", "body": "Review alert"}
    plaintext = json.dumps(payload).encode("utf-8")

    encrypted = encrypt_rfc8291_aes128gcm(plaintext, ua_pub_b64, auth_b64)
    decrypted = decrypt_rfc8291_aes128gcm(encrypted, ua_priv, auth_b64)
    assert json.loads(decrypted.decode("utf-8")) == payload

    vapid_priv = ec.generate_private_key(ec.SECP256R1())
    vapid_pub = public_key_b64url(vapid_priv)
    headers = build_vapid_headers(
        endpoint="https://fcm.googleapis.com/fcm/send/abc123",
        subject="mailto:alerts@sproutshield.local",
        private_key=vapid_priv,
        public_key_b64=vapid_pub,
        now_ts=1700000000,
    )
    assert headers["Content-Encoding"] == "aes128gcm"
    assert headers["Urgency"] == "high"
    auth_header = headers["Authorization"]
    assert auth_header.startswith("vapid t=")
    jwt_part, key_part = auth_header[len("vapid t="):].split(", k=")
    assert key_part == vapid_pub
    hdr_b64, claims_b64, sig_b64 = jwt_part.split(".")
    claims = json.loads(b64url_decode(claims_b64).decode("utf-8"))
    assert claims["aud"] == "https://fcm.googleapis.com"
    assert claims["sub"] == "mailto:alerts@sproutshield.local"

    raw_sig = b64url_decode(sig_b64)
    assert len(raw_sig) == 64
    r = int.from_bytes(raw_sig[:32], "big")
    s = int.from_bytes(raw_sig[32:], "big")
    der_sig = encode_dss_signature(r, s)
    vapid_priv.public_key().verify(der_sig, f"{hdr_b64}.{claims_b64}".encode("ascii"), ec.ECDSA(hashes.SHA256()))


def test_vapid_keys_persist_in_sqlite_and_dispatch_cleans_stale_subscriptions(db_session):
    _, pub1 = get_or_create_vapid_keys(db_session)
    _, pub2 = get_or_create_vapid_keys(db_session)
    assert pub1 == pub2
    assert len(base64.urlsafe_b64decode(pub1 + "=" * ((-len(pub1)) % 4))) == 65

    parent = User(email="parent@example.com", hashed_password="x", name="Parent")
    family = Family(name="Test Family")
    db_session.add_all([parent, family])
    db_session.flush()
    db_session.add(FamilyMember(family_id=family.id, user_id=parent.id, role="parent"))

    ua_priv = ec.generate_private_key(ec.SECP256R1())
    ua_pub_b64 = public_key_b64url(ua_priv)
    auth_b64 = b64url_encode(os.urandom(16))
    sub_ok = PushSubscription(
        user_id=parent.id,
        endpoint="https://push.example.com/sub-ok",
        p256dh=ua_pub_b64,
        auth=auth_b64,
        min_severity="high",
    )
    sub_gone = PushSubscription(
        user_id=parent.id,
        endpoint="https://push.example.com/sub-gone",
        p256dh=ua_pub_b64,
        auth=auth_b64,
        min_severity="low",
    )
    db_session.add_all([sub_ok, sub_gone])
    db_session.commit()

    calls: list[tuple[str, bytes, dict]] = []
    now = [1000.0]

    def fake_post(url: str, **kwargs) -> httpx.Response:
        calls.append((url, kwargs["content"], kwargs["headers"]))
        if url.endswith("sub-gone"):
            return httpx.Response(410)
        return httpx.Response(201)

    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_session.get_bind())
    svc = NotificationService(
        config=Settings(notify_cooldown_seconds=120),
        clock=lambda: now[0],
        http_post=fake_post,
        session_factory=session_factory,
    )

    assert svc.notify_alert(_sample_alert(severity="high", family_id=family.id)) is True
    assert len(calls) == 2

    ok_call = next(c for c in calls if c[0].endswith("sub-ok"))
    decrypted = json.loads(decrypt_rfc8291_aes128gcm(ok_call[1], ua_priv, auth_b64).decode("utf-8"))
    assert decrypted["category"] == "bullying"
    assert decrypted["url"] == "/dashboard/alerts"

    # 410 Gone subscription should have been deleted automatically
    remaining = db_session.query(PushSubscription).all()
    assert len(remaining) == 1
    assert remaining[0].endpoint == "https://push.example.com/sub-ok"

    # Cooldown throttles repeat for same (device, category)
    now[0] += 30.0
    assert svc.notify_alert(_sample_alert(severity="high", family_id=family.id)) is False
    assert len(calls) == 2

    # Different category allowed immediately
    assert svc.notify_alert(_sample_alert(severity="high", category="grooming", family_id=family.id)) is True
    assert len(calls) == 3

    # After cooldown, original category allowed again
    now[0] += 130.0
    assert svc.notify_alert(_sample_alert(severity="high", category="bullying", family_id=family.id)) is True
    assert len(calls) == 4


def test_webhook_sends_json_and_handles_errors_gracefully():
    calls: list[tuple[str, dict]] = []

    def fake_post(url: str, **kwargs) -> httpx.Response:
        calls.append((url, kwargs))
        return httpx.Response(204)

    cfg = Settings(
        notify_enabled=True,
        notify_webhook_url="https://hooks.example.com/alerts",
        notify_min_severity="review",
    )
    svc = NotificationService(config=cfg, http_post=fake_post)
    assert svc.notify_alert(_sample_alert(severity="review")) is True
    assert len(calls) == 1
    assert calls[0][1]["json"]["event"] == "sproutshield.alert"
    assert calls[0][1]["json"]["device_name"] == "ZAC-LAPTOP"

    def failing_post(url: str, **kwargs) -> httpx.Response:
        raise httpx.ConnectError("unreachable")

    svc_fail = NotificationService(config=cfg, http_post=failing_post)
    assert svc_fail.notify_alert(_sample_alert(severity="high")) is False


def test_vapid_private_key_from_pem_env_config(db_session):
    priv = ec.generate_private_key(ec.SECP256R1())
    pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    cfg = Settings(vapid_private_key=pem)
    loaded_priv, loaded_pub = get_or_create_vapid_keys(db_session, cfg)
    assert loaded_pub == public_key_b64url(priv)
    assert loaded_priv.private_numbers().private_value == priv.private_numbers().private_value
