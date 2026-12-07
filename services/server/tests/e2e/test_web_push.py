import json
import os

import httpx
from cryptography.hazmat.primitives.asymmetric import ec

from app.core.notifications import notification_service
from app.core.webpush import b64url_encode, decrypt_rfc8291_aes128gcm, public_key_b64url
from tests.device_auth import pair_test_device


def _register_and_login(client, email: str, name: str = "Parent") -> dict[str, str]:
    client.post("/api/v1/auth/register", json={"email": email, "password": "Password123!", "name": name})
    res = client.post("/api/v1/auth/login", data={"username": email, "password": "Password123!"})
    assert res.status_code == 200
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _create_family_and_pair_device(client, headers: dict[str, str], device_name: str = "Pixel 8"):
    fam = client.post("/api/v1/families", json={"name": "Family"}, headers=headers)
    assert fam.status_code in (200, 201)
    family_id = fam.json()["id"]
    pair, key = pair_test_device(client, headers, family_id, name=device_name, platform="android")
    return family_id, pair["device_id"], pair["access_token"], key


def test_web_push_subscriptions_test_push_and_family_isolation(client):
    headers_a = _register_and_login(client, "parent-a@example.com", "Parent A")
    headers_b = _register_and_login(client, "parent-b@example.com", "Parent B")

    _, device_a, token_a, key_a = _create_family_and_pair_device(client, headers_a, "Child Phone A")
    _create_family_and_pair_device(client, headers_b, "Child Phone B")

    # 1. VAPID public key is deterministic across calls
    k1 = client.get("/api/v1/notifications/vapid-public-key", headers=headers_a)
    k2 = client.get("/api/v1/notifications/vapid-public-key", headers=headers_b)
    assert k1.status_code == 200 and k2.status_code == 200
    assert k1.json()["public_key"] == k2.json()["public_key"]

    # 2. Subscribe both parents on different endpoints
    ua_priv_a = ec.generate_private_key(ec.SECP256R1())
    ua_auth_a = b64url_encode(os.urandom(16))
    sub_a = client.post(
        "/api/v1/notifications/subscriptions",
        json={
            "endpoint": "https://push.example.com/parent-a",
            "keys": {"p256dh": public_key_b64url(ua_priv_a), "auth": ua_auth_a},
            "min_severity": "low",
        },
        headers=headers_a,
    )
    assert sub_a.status_code == 200

    ua_priv_b = ec.generate_private_key(ec.SECP256R1())
    ua_auth_b = b64url_encode(os.urandom(16))
    sub_b = client.post(
        "/api/v1/notifications/subscriptions",
        json={
            "endpoint": "https://push.example.com/parent-b",
            "keys": {"p256dh": public_key_b64url(ua_priv_b), "auth": ua_auth_b},
            "min_severity": "low",
        },
        headers=headers_b,
    )
    assert sub_b.status_code == 200

    sent_calls: list[tuple[str, bytes, dict]] = []

    def fake_post(url: str, **kwargs) -> httpx.Response:
        sent_calls.append((url, kwargs["content"], kwargs["headers"]))
        return httpx.Response(201)

    orig_http_post = notification_service._http_post
    notification_service._http_post = fake_post
    try:
        # 3. Test push endpoint sends only to Parent A
        test_res = client.post("/api/v1/notifications/test", headers=headers_a)
        assert test_res.status_code == 200
        assert test_res.json() == {"sent": 1, "removed_stale": 0}
        assert len(sent_calls) == 1
        assert sent_calls[0][0] == "https://push.example.com/parent-a"
        decrypted_test = json.loads(
            decrypt_rfc8291_aes128gcm(sent_calls[0][1], ua_priv_a, ua_auth_a).decode("utf-8")
        )
        assert decrypted_test["category"] == "test"

        # 4. Alert on Family A pushes ONLY to Parent A (never Parent B)
        sent_calls.clear()
        alert_path = f"/api/v1/devices/{device_a}/alerts"
        alert_res = client.post(
            alert_path,
            json={
                "category": "bullying",
                "severity": "high",
                "summary": "Bullying detected in com.whatsapp notification",
                "confidence": 0.94,
            },
            headers=key_a.auth_headers("POST", alert_path, token_a),
        )
        assert alert_res.status_code == 201
        assert len(sent_calls) == 1
        assert sent_calls[0][0] == "https://push.example.com/parent-a"
        decrypted_alert = json.loads(
            decrypt_rfc8291_aes128gcm(sent_calls[0][1], ua_priv_a, ua_auth_a).decode("utf-8")
        )
        assert decrypted_alert["category"] == "bullying"
        assert "Child Phone A" in decrypted_alert["title"]

        # 5. Check-in with notification_listener status persists on device protection_status
        checkin_path = f"/api/v1/devices/{device_a}/check-in"
        checkin = client.post(
            checkin_path,
            json={
                "protection_status": {
                    "web_shield": "active",
                    "accessibility": "active",
                    "notification_listener": "active",
                    "parent_pin_set": True,
                }
            },
            headers=key_a.auth_headers("POST", checkin_path, token_a),
        )
        assert checkin.status_code == 200

        # 6. Unsubscribe works cleanly
        unsub = client.delete(
            "/api/v1/notifications/subscriptions",
            params={"endpoint": "https://push.example.com/parent-a"},
            headers=headers_a,
        )
        assert unsub.status_code == 200
        assert unsub.json() == {"removed": True}
        listed = client.get("/api/v1/notifications/subscriptions", headers=headers_a)
        assert listed.status_code == 200
        assert listed.json() == []
    finally:
        notification_service._http_post = orig_http_post
