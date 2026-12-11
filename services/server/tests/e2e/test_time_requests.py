from datetime import UTC, datetime, timedelta

from app.api.v1.devices import normalize_screen_time
from app.schemas import ScreenTimeSettings, TimeGrant
from tests.device_auth import pair_test_device


def _auth_header(client, email="parent@example.com", password="secure-password", name="Parent"):
    client.post("/api/v1/auth/register", json={"email": email, "password": password, "name": name})
    response = client.post("/api/v1/auth/login", data={"username": email, "password": password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_family(client, headers, name="The Smiths"):
    response = client.post("/api/v1/families", json={"name": name}, headers=headers)
    assert response.status_code == 201
    return response.json()["id"]


def test_time_request_lifecycle_approve_and_deny(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = pair_test_device(client, headers, family_id, name="Kid Phone")
    device_id = pair["device_id"]
    token = pair["access_token"]

    # Defaults: allow_time_requests=True, time_grants=[]
    policy = client.get(
        f"/api/v1/devices/{device_id}/policy",
        headers=key.auth_headers("GET", f"/api/v1/devices/{device_id}/policy", token),
    ).json()
    assert policy["screen_time"]["allow_time_requests"] is True
    assert policy["screen_time"]["time_grants"] == []
    initial_version = policy["version"]

    # Child submits a time request
    req_path = f"/api/v1/devices/{device_id}/time-requests"
    res = client.post(
        req_path,
        json={"scope": "app", "target": "roblox", "requested_minutes": 15, "reason": "Finishing round"},
        headers=key.auth_headers("POST", req_path, token),
    )
    assert res.status_code == 201
    created = res.json()
    assert created["status"] == "pending"
    assert created["scope"] == "app"
    assert created["target"] == "roblox"
    assert created["requested_minutes"] == 15

    # Duplicate pending request for same scope/target updates in place
    res_dup = client.post(
        req_path,
        json={"scope": "app", "target": "roblox", "requested_minutes": 30, "reason": "Still finishing"},
        headers=key.auth_headers("POST", req_path, token),
    )
    assert res_dup.status_code == 201
    assert res_dup.json()["id"] == created["id"]
    assert res_dup.json()["requested_minutes"] == 30

    # Parent lists family pending time requests
    pending = client.get(f"/api/v1/families/{family_id}/time-requests", headers=headers).json()
    assert len(pending) == 1
    assert pending[0]["id"] == created["id"]
    assert pending[0]["device_name"] == "Kid Phone"

    # Parent approves with custom 20 minutes
    resolve_res = client.post(
        f"/api/v1/devices/{device_id}/time-requests/{created['id']}/resolve",
        json={"action": "approve", "granted_minutes": 20, "note": "Okay, 20 mins"},
        headers=headers,
    )
    assert resolve_res.status_code == 200
    resolved = resolve_res.json()
    assert resolved["status"] == "approved"
    assert resolved["granted_minutes"] == 20
    assert resolved["parent_note"] == "Okay, 20 mins"

    # Policy version bumped and grant is present
    policy2 = client.get(
        f"/api/v1/devices/{device_id}/policy",
        headers=key.auth_headers("GET", f"/api/v1/devices/{device_id}/policy", token),
    ).json()
    assert policy2["version"] == initial_version + 1
    assert len(policy2["screen_time"]["time_grants"]) == 1
    grant = policy2["screen_time"]["time_grants"][0]
    assert grant["scope"] == "app"
    assert grant["target"] == "roblox"
    assert grant["bonus_minutes"] == 20

    # Child submits another request and parent denies it
    res2 = client.post(
        req_path,
        json={"scope": "device", "requested_minutes": 30, "reason": "One more video"},
        headers=key.auth_headers("POST", req_path, token),
    )
    assert res2.status_code == 201
    req2_id = res2.json()["id"]

    deny_res = client.post(
        f"/api/v1/devices/{device_id}/time-requests/{req2_id}/resolve",
        json={"action": "deny", "note": "Bedtime soon"},
        headers=headers,
    )
    assert deny_res.status_code == 200
    assert deny_res.json()["status"] == "denied"
    assert deny_res.json()["granted_minutes"] == 0

    # Recent list on child returns both resolved requests
    recent_path = f"/api/v1/devices/{device_id}/time-requests/recent"
    recent = client.get(
        recent_path,
        headers=key.auth_headers("GET", recent_path, token),
    ).json()
    assert len(recent) == 2


def test_time_requests_opt_out_toggle_blocks_requests(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = pair_test_device(client, headers, family_id, name="Strict Tablet")
    device_id = pair["device_id"]
    token = pair["access_token"]

    # Parent disables allow_time_requests in policy
    put_res = client.put(
        f"/api/v1/devices/{device_id}/policy",
        json={"screen_time": {"allow_time_requests": False}},
        headers=headers,
    )
    assert put_res.status_code == 200

    req_path = f"/api/v1/devices/{device_id}/time-requests"
    res = client.post(
        req_path,
        json={"scope": "device", "requested_minutes": 15},
        headers=key.auth_headers("POST", req_path, token),
    )
    assert res.status_code == 403


def test_proactive_bonus_time_grant_and_revoke(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = pair_test_device(client, headers, family_id, name="Kid PC")
    device_id = pair["device_id"]
    token = pair["access_token"]

    grant_res = client.post(
        f"/api/v1/devices/{device_id}/bonus-time",
        json={"scope": "device", "bonus_minutes": 30, "note": "Finished chores"},
        headers=headers,
    )
    assert grant_res.status_code == 200
    grant_id = grant_res.json()["grant"]["id"]

    policy = client.get(
        f"/api/v1/devices/{device_id}/policy",
        headers=key.auth_headers("GET", f"/api/v1/devices/{device_id}/policy", token),
    ).json()
    assert len(policy["screen_time"]["time_grants"]) == 1
    assert policy["screen_time"]["time_grants"][0]["id"] == grant_id

    # Family overview also exposes active_time_grants for dashboard visibility
    fam = client.get(f"/api/v1/families/{family_id}", headers=headers).json()
    dev = next(d for d in fam["devices"] if d["id"] == device_id)
    assert len(dev["active_time_grants"]) == 1
    assert dev["active_time_grants"][0]["id"] == grant_id

    revoke_res = client.delete(f"/api/v1/devices/{device_id}/bonus-time/{grant_id}", headers=headers)
    assert revoke_res.status_code == 200
    assert revoke_res.json()["revoked"] is True

    fam_after = client.get(f"/api/v1/families/{family_id}", headers=headers).json()
    dev_after = next(d for d in fam_after["devices"] if d["id"] == device_id)
    assert dev_after["active_time_grants"] == []

    policy2 = client.get(
        f"/api/v1/devices/{device_id}/policy",
        headers=key.auth_headers("GET", f"/api/v1/devices/{device_id}/policy", token),
    ).json()
    assert policy2["screen_time"]["time_grants"] == []


def test_normalize_screen_time_prunes_expired_grants():
    now = datetime.now(UTC)
    expired = TimeGrant(
        id="old",
        scope="device",
        bonus_minutes=15,
        granted_at=now - timedelta(hours=25),
        expires_at=now - timedelta(hours=1),
    )
    active = TimeGrant(
        id="live",
        scope="schedule",
        target="Bedtime",
        bonus_minutes=15,
        granted_at=now,
        expires_at=now + timedelta(minutes=15),
    )
    normalized = normalize_screen_time(ScreenTimeSettings(time_grants=[expired, active]))
    assert [g.id for g in normalized.time_grants] == ["live"]
