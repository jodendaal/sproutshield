import time
from datetime import timedelta

from app.db.models import Device, utc_now
from tests.device_auth import TestDeviceKey, pair_test_device


def _parent_auth(client, email="sec-parent@example.com"):
    client.post("/api/v1/auth/register", json={"email": email, "password": "secure-password", "name": "Parent"})
    res = client.post("/api/v1/auth/login", data={"username": email, "password": "secure-password"})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    fam_id = client.post("/api/v1/families", json={"name": "Sec Family"}, headers=headers).json()["id"]
    return headers, fam_id


def test_device_proof_blocks_stolen_token_replay_and_bad_method(client):
    parent_headers, fam_id = _parent_auth(client)
    paired, key = pair_test_device(client, parent_headers, fam_id, "Kid Phone")
    device_id = paired["device_id"]
    token = paired["access_token"]
    policy_path = f"/api/v1/devices/{device_id}/policy"

    # 1. Missing X-Device-Proof -> 401
    res = client.get(policy_path, headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401

    # 2. Signed by a different device's private key (stolen bearer token) -> 401
    attacker_key = TestDeviceKey()
    res = client.get(policy_path, headers=attacker_key.auth_headers("GET", policy_path, token))
    assert res.status_code == 401

    # 3. Signed for wrong method/path -> 401
    wrong_proof = key.sign_proof("POST", policy_path, token)
    res = client.get(policy_path, headers={"Authorization": f"Bearer {token}", "X-Device-Proof": wrong_proof})
    assert res.status_code == 401

    # 4. Expired timestamp (>300s skew) -> 401
    old_proof = key.sign_proof("GET", policy_path, token, timestamp=int(time.time()) - 600)
    res = client.get(policy_path, headers={"Authorization": f"Bearer {token}", "X-Device-Proof": old_proof})
    assert res.status_code == 401

    # 5. Valid proof succeeds, replaying exact same proof (same nonce) is rejected -> 401
    valid_proof = key.sign_proof("GET", policy_path, token)
    ok_res = client.get(policy_path, headers={"Authorization": f"Bearer {token}", "X-Device-Proof": valid_proof})
    assert ok_res.status_code == 200

    replay_res = client.get(policy_path, headers={"Authorization": f"Bearer {token}", "X-Device-Proof": valid_proof})
    assert replay_res.status_code == 401


def test_token_rotation_grace_window_and_reuse_revocation(client, db_session):
    parent_headers, fam_id = _parent_auth(client, email="rot@example.com")
    paired, key = pair_test_device(client, parent_headers, fam_id, "Kid PC", platform="windows")
    device_id = paired["device_id"]
    old_access = paired["access_token"]
    old_refresh = paired["refresh_token"]
    refresh_path = f"/api/v1/devices/{device_id}/token/refresh"
    policy_path = f"/api/v1/devices/{device_id}/policy"

    # Rotate tokens
    res1 = client.post(
        refresh_path,
        json={"refresh_token": old_refresh},
        headers={"X-Device-Proof": key.sign_proof("POST", refresh_path, old_refresh)},
    )
    assert res1.status_code == 200, res1.text
    rot1 = res1.json()
    assert rot1["access_token"] != old_access
    assert rot1["refresh_token"] != old_refresh

    # New access token works
    new_res = client.get(policy_path, headers=key.auth_headers("GET", policy_path, rot1["access_token"]))
    assert new_res.status_code == 200

    # Old access token still works during 60s grace window
    assert client.get(policy_path, headers=key.auth_headers("GET", policy_path, old_access)).status_code == 200

    # Expire the grace window in DB and verify old refresh token replay revokes the device
    device = db_session.query(Device).filter(Device.id == device_id).first()
    device.grace_expires_at = utc_now() - timedelta(seconds=5)
    db_session.commit()

    reuse_res = client.post(
        refresh_path,
        json={"refresh_token": old_refresh},
        headers={"X-Device-Proof": key.sign_proof("POST", refresh_path, old_refresh)},
    )
    assert reuse_res.status_code == 401

    # Active access token is now revoked
    after_revoke = client.get(policy_path, headers=key.auth_headers("GET", policy_path, rot1["access_token"]))
    assert after_revoke.status_code == 401


def test_parent_revoke_and_repair_issues_new_code_and_blocks_old_key(client):
    parent_headers, fam_id = _parent_auth(client, email="rev@example.com")
    paired, old_key = pair_test_device(client, parent_headers, fam_id, "Tablet")
    device_id = paired["device_id"]
    policy_path = f"/api/v1/devices/{device_id}/policy"

    revoke_res = client.post(f"/api/v1/devices/{device_id}/revoke", headers=parent_headers)
    assert revoke_res.status_code == 200
    rev_data = revoke_res.json()
    assert rev_data["revoked"] is True
    assert len(rev_data["pairing_code"]) == 8

    # Old token + old key rejected immediately
    old_res = client.get(policy_path, headers=old_key.auth_headers("GET", policy_path, paired["access_token"]))
    assert old_res.status_code == 401

    # Re-pair with a fresh keypair using the returned pairing code
    new_key = TestDeviceKey()
    re_pair = client.post(
        "/api/v1/devices/pair",
        json={"pairing_code": rev_data["pairing_code"], "device_name": "Tablet", "public_key": new_key.public_key_b64},
    )
    assert re_pair.status_code == 200
    new_token = re_pair.json()["access_token"]
    assert client.get(policy_path, headers=new_key.auth_headers("GET", policy_path, new_token)).status_code == 200


def test_pair_endpoint_rate_limited(client):
    key = TestDeviceKey()
    for _ in range(10):
        res = client.post(
            "/api/v1/devices/pair",
            json={"pairing_code": "ZZZZZZZZ", "device_name": "Probe", "public_key": key.public_key_b64},
        )
        assert res.status_code == 404

    blocked = client.post(
        "/api/v1/devices/pair",
        json={"pairing_code": "ZZZZZZZZ", "device_name": "Probe", "public_key": key.public_key_b64},
    )
    assert blocked.status_code == 429


def test_pairing_code_and_revoke_use_short_ttl(client):
    from datetime import UTC, datetime, timedelta

    from app.core.config import settings

    headers, family_id = _parent_auth(client, email="ttl@example.com")

    before = datetime.now(UTC).replace(tzinfo=None)
    code_res = client.post(
        "/api/v1/devices/pairing-code",
        json={"family_id": family_id, "name": "Phone", "platform": "android"},
        headers=headers,
    )
    assert code_res.status_code == 201
    expires_at = datetime.fromisoformat(code_res.json()["expires_at"])
    expected_delta = timedelta(minutes=settings.pairing_code_ttl_minutes)
    assert (
        before + expected_delta - timedelta(seconds=10)
        <= expires_at
        <= before + expected_delta + timedelta(seconds=10)
    )

    key = TestDeviceKey()
    pair_res = client.post(
        "/api/v1/devices/pair",
        json={
            "pairing_code": code_res.json()["pairing_code"],
            "device_name": "Phone",
            "public_key": key.public_key_b64,
        },
    )
    assert pair_res.status_code == 200
    device_id = pair_res.json()["device_id"]

    rev_before = datetime.now(UTC).replace(tzinfo=None)
    rev_res = client.post(f"/api/v1/devices/{device_id}/revoke", headers=headers)
    assert rev_res.status_code == 200
    rev_expires = datetime.fromisoformat(rev_res.json()["expires_at"])
    assert (
        rev_before + expected_delta - timedelta(seconds=10)
        <= rev_expires
        <= rev_before + expected_delta + timedelta(seconds=10)
    )
