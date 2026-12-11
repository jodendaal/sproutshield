from datetime import datetime, timedelta

from app.db.models import Device, utc_now
from tests.device_auth import pair_test_device


def _auth_header(client, email="parent@example.com", password="secure-password", name="Parent"):
    client.post("/api/v1/auth/register", json={"email": email, "password": password, "name": name})
    response = client.post("/api/v1/auth/login", data={"username": email, "password": password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_family(client, headers, name="The Smiths"):
    response = client.post("/api/v1/families", json={"name": name}, headers=headers)
    return response.json()["id"]


def _pair_device(client, headers, family_id, name="Kid phone"):
    return pair_test_device(client, headers, family_id, name=name)


def test_get_device_policy_requires_device_token(client):
    response = client.get("/api/v1/devices/some-id/policy")
    assert response.status_code == 401


def test_get_device_policy_returns_default_policy(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = _pair_device(client, headers, family_id)
    policy_path = f"/api/v1/devices/{pair['device_id']}/policy"

    response = client.get(
        policy_path,
        headers=key.auth_headers("GET", policy_path, pair["access_token"]),
    )
    assert response.status_code == 200
    data = response.json()
    assert "version" in data
    assert "rules" in data


def test_update_device_policy_requires_parent_auth(client):
    response = client.put("/api/v1/devices/some-id/policy", json={"version": 2})
    assert response.status_code == 401


def test_device_check_in_requires_device_token(client):
    response = client.post("/api/v1/devices/some-id/check-in")
    assert response.status_code == 401


def test_device_check_in_accepts_device_token(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = _pair_device(client, headers, family_id)
    checkin_path = f"/api/v1/devices/{pair['device_id']}/check-in"

    response = client.post(
        checkin_path,
        headers=key.auth_headers("POST", checkin_path, pair["access_token"]),
    )
    assert response.status_code == 200
    assert response.json()["received"] is True


def test_ingest_alert_requires_device_token(client):
    response = client.post("/api/v1/devices/some-id/alerts", json={"category": "bullying"})
    assert response.status_code == 401


def test_ingest_alert_accepts_device_token(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = _pair_device(client, headers, family_id)
    alerts_path = f"/api/v1/devices/{pair['device_id']}/alerts"

    response = client.post(
        alerts_path,
        json={
            "category": "bullying",
            "severity": "high",
            "summary": "Detected concerning message",
            "details": "Detailed context here",
        },
        headers=key.auth_headers("POST", alerts_path, pair["access_token"]),
    )
    assert response.status_code == 201
    data = response.json()
    assert data["received"] is True
    assert "id" in data


def test_list_alerts_requires_parent_auth(client):
    response = client.get("/api/v1/families/some-id/alerts")
    assert response.status_code == 401


def test_list_alerts_unacknowledged_only_filter(client):
    parent_headers = _auth_header(client)
    family_id = _create_family(client, parent_headers)
    pair, key = _pair_device(client, parent_headers, family_id)
    device_id = pair["device_id"]
    alerts_path = f"/api/v1/devices/{device_id}/alerts"

    alert_res = client.post(
        alerts_path,
        json={"category": "bullying", "severity": "high", "summary": "Test alert"},
        headers=key.auth_headers("POST", alerts_path, pair["access_token"]),
    )
    assert alert_res.status_code == 201
    alert_id = alert_res.json()["id"]

    before = client.get(
        f"/api/v1/families/{family_id}/alerts?unacknowledged_only=true",
        headers=parent_headers,
    ).json()
    assert before["total"] == 1
    assert before["items"][0]["acknowledged_at"] is None

    ack = client.put(
        f"/api/v1/families/{family_id}/alerts/{alert_id}/acknowledge",
        headers=parent_headers,
    )
    assert ack.status_code == 200

    after_unack = client.get(
        f"/api/v1/families/{family_id}/alerts?unacknowledged_only=true",
        headers=parent_headers,
    ).json()
    assert after_unack["total"] == 0

    after_all = client.get(
        f"/api/v1/families/{family_id}/alerts",
        headers=parent_headers,
    ).json()
    assert after_all["total"] == 1
    assert after_all["items"][0]["acknowledged_at"] is not None


def test_bulk_acknowledge_and_delete_alerts(client):
    parent_headers = _auth_header(client)
    family_id = _create_family(client, parent_headers)
    pair, key = _pair_device(client, parent_headers, family_id)
    device_id = pair["device_id"]
    alerts_path = f"/api/v1/devices/{device_id}/alerts"

    ids = []
    for i in range(3):
        res = client.post(
            alerts_path,
            json={"category": "bullying", "severity": "high", "summary": f"Alert {i}"},
            headers=key.auth_headers("POST", alerts_path, pair["access_token"]),
        )
        assert res.status_code == 201
        ids.append(res.json()["id"])

    # Bulk acknowledge first two
    ack_res = client.put(
        f"/api/v1/families/{family_id}/alerts/acknowledge",
        json={"alert_ids": ids[:2]},
        headers=parent_headers,
    )
    assert ack_res.status_code == 200
    assert ack_res.json()["updated"] == 2

    unack = client.get(
        f"/api/v1/families/{family_id}/alerts?unacknowledged_only=true",
        headers=parent_headers,
    ).json()
    assert unack["total"] == 1

    # Bulk acknowledge remaining (all)
    ack_all = client.put(
        f"/api/v1/families/{family_id}/alerts/acknowledge",
        json={},
        headers=parent_headers,
    )
    assert ack_all.status_code == 200
    assert ack_all.json()["updated"] == 1

    # Bulk delete first one
    del_one = client.request(
        "DELETE",
        f"/api/v1/families/{family_id}/alerts",
        json={"alert_ids": [ids[0]]},
        headers=parent_headers,
    )
    assert del_one.status_code == 200
    assert del_one.json()["deleted"] == 1

    # Bulk delete all remaining
    del_all = client.delete(
        f"/api/v1/families/{family_id}/alerts?delete_all=true",
        headers=parent_headers,
    )
    assert del_all.status_code == 200
    assert del_all.json()["deleted"] == 2

    final = client.get(f"/api/v1/families/{family_id}/alerts", headers=parent_headers).json()
    assert final["total"] == 0


def test_policy_etag_304_and_check_in_policy_etag(client):
    parent_headers = _auth_header(client, email="etag-parent@example.com")
    family_id = client.post("/api/v1/families", json={"name": "ETag Family"}, headers=parent_headers).json()["id"]
    paired, key = pair_test_device(client, parent_headers, family_id, name="Phone")
    device_id = paired["device_id"]

    policy_path = f"/api/v1/devices/{device_id}/policy"
    r1 = client.get(policy_path, headers=key.auth_headers("GET", policy_path, paired["access_token"]))
    assert r1.status_code == 200
    etag1 = r1.headers.get("ETag")
    assert etag1

    # Conditional GET with matching ETag returns 304 Not Modified with empty body
    r2_headers = key.auth_headers("GET", policy_path, paired["access_token"])
    r2_headers["If-None-Match"] = etag1
    r2 = client.get(policy_path, headers=r2_headers)
    assert r2.status_code == 304
    assert r2.content == b""
    assert r2.headers.get("ETag") == etag1

    # Check-in includes current policy_version and matching policy_etag
    checkin_path = f"/api/v1/devices/{device_id}/check-in"
    c1 = client.post(checkin_path, headers=key.auth_headers("POST", checkin_path, paired["access_token"]))
    assert c1.status_code == 200
    c1_json = c1.json()
    assert c1_json["received"] is True
    assert c1_json["policy_version"] == r1.json()["version"]
    assert c1_json["policy_etag"] == etag1

    # Parent updates policy -> check-in returns new etag, and old If-None-Match gets 200
    put_res = client.put(
        policy_path,
        json={"version": 1, "rules": [{"type": "app", "action": "block", "target": "com.example.game"}]},
        headers=parent_headers,
    )
    assert put_res.status_code == 200

    c2 = client.post(checkin_path, headers=key.auth_headers("POST", checkin_path, paired["access_token"]))
    assert c2.status_code == 200
    c2_json = c2.json()
    assert c2_json["policy_version"] > c1_json["policy_version"]
    assert c2_json["policy_etag"] != etag1

    r3_headers = key.auth_headers("GET", policy_path, paired["access_token"])
    r3_headers["If-None-Match"] = etag1
    r3 = client.get(policy_path, headers=r3_headers)
    assert r3.status_code == 200
    assert r3.headers.get("ETag") == c2_json["policy_etag"]


def test_policy_blocks_auto_acknowledged_and_bucket_filtering(client):
    parent_headers = _auth_header(client, email="bucket-parent@example.com")
    family_id = client.post("/api/v1/families", json={"name": "Bucket Family"}, headers=parent_headers).json()["id"]
    paired, key = pair_test_device(client, parent_headers, family_id, name="ChildPhone")
    device_id = paired["device_id"]

    alerts_path = f"/api/v1/devices/{device_id}/alerts"

    # Ingest a routine app_blocked alert (even with medium severity from older client)
    r_app = client.post(
        alerts_path,
        json={"category": "app_blocked", "severity": "medium", "summary": "YouTube is blocked by your family policy."},
        headers=key.auth_headers("POST", alerts_path, paired["access_token"]),
    )
    assert r_app.status_code == 201

    # Ingest a routine web_blocked alert
    r_web = client.post(
        alerts_path,
        json={"category": "web_blocked", "severity": "low", "summary": "Blocked access to youtube.com"},
        headers=key.auth_headers("POST", alerts_path, paired["access_token"]),
    )
    assert r_web.status_code == 201

    # Ingest an actionable safety alert
    r_safety = client.post(
        alerts_path,
        json={"category": "scam", "severity": "high", "summary": "Potential scam detected in Messages"},
        headers=key.auth_headers("POST", alerts_path, paired["access_token"]),
    )
    assert r_safety.status_code == 201

    # Safety bucket + unacknowledged_only shows ONLY the actionable safety alert
    safety_res = client.get(
        f"/api/v1/families/{family_id}/alerts?unacknowledged_only=true&bucket=safety",
        headers=parent_headers,
    )
    assert safety_res.status_code == 200
    safety_items = safety_res.json()["items"]
    assert len(safety_items) == 1
    assert safety_items[0]["category"] == "scam"
    assert safety_items[0]["acknowledged_at"] is None

    # Blocked bucket shows the two routine policy blocks, auto-acknowledged and low severity
    blocked_res = client.get(
        f"/api/v1/families/{family_id}/alerts?bucket=blocked",
        headers=parent_headers,
    )
    assert blocked_res.status_code == 200
    blocked_items = blocked_res.json()["items"]
    assert len(blocked_items) == 2
    assert {item["category"] for item in blocked_items} == {"app_blocked", "web_blocked"}
    assert all(item["severity"] == "low" for item in blocked_items)
    assert all(item["acknowledged_at"] is not None for item in blocked_items)

    # All bucket returns all 3
    all_res = client.get(
        f"/api/v1/families/{family_id}/alerts?bucket=all",
        headers=parent_headers,
    )
    assert all_res.status_code == 200
    assert all_res.json()["total"] == 3


def test_informational_location_alerts_auto_acknowledged_and_bucketed(client):
    parent_headers = _auth_header(client, email="location-bucket-parent@example.com")
    family_id = client.post(
        "/api/v1/families",
        json={"name": "Location Bucket Family"},
        headers=parent_headers,
    ).json()["id"]
    paired, key = pair_test_device(client, parent_headers, family_id, name="ChildPhone")
    device_id = paired["device_id"]

    alerts_path = f"/api/v1/devices/{device_id}/alerts"

    # Ingest a geofence alert, a check_in alert, and an actionable safety alert
    for payload in [
        {"category": "geofence", "severity": "medium", "summary": "Child left Home"},
        {"category": "check_in", "severity": "low", "summary": "Child checked in at School"},
        {"category": "scam", "severity": "high", "summary": "Potential scam detected in Messages"},
    ]:
        res = client.post(
            alerts_path,
            json=payload,
            headers=key.auth_headers("POST", alerts_path, paired["access_token"]),
        )
        assert res.status_code == 201

    # Safety bucket + unacknowledged_only shows ONLY the actionable safety alert
    safety_res = client.get(
        f"/api/v1/families/{family_id}/alerts?unacknowledged_only=true&bucket=safety",
        headers=parent_headers,
    )
    assert safety_res.status_code == 200
    safety_items = safety_res.json()["items"]
    assert len(safety_items) == 1
    assert safety_items[0]["category"] == "scam"
    assert safety_items[0]["acknowledged_at"] is None

    # Location bucket returns only geofence and check_in, both auto-acknowledged
    location_res = client.get(
        f"/api/v1/families/{family_id}/alerts?bucket=location",
        headers=parent_headers,
    )
    assert location_res.status_code == 200
    location_items = location_res.json()["items"]
    assert len(location_items) == 2
    assert {item["category"] for item in location_items} == {"geofence", "check_in"}
    assert all(item["acknowledged_at"] is not None for item in location_items)

    # All bucket returns all 3
    all_res = client.get(
        f"/api/v1/families/{family_id}/alerts?bucket=all",
        headers=parent_headers,
    )
    assert all_res.status_code == 200
    assert all_res.json()["total"] == 3


def test_any_authenticated_device_contact_updates_last_check_in(client, db_session):
    parent_headers = _auth_header(client, email="contact-parent@example.com")
    family_id = _create_family(client, parent_headers, name="Contact Family")
    paired_a, key_a = _pair_device(client, parent_headers, family_id, name="Phone A")
    paired_b, key_b = _pair_device(client, parent_headers, family_id, name="Phone B")
    device_a_id = paired_a["device_id"]
    device_b_id = paired_b["device_id"]

    def _get_family_device(dev_id: str) -> dict:
        res = client.get(f"/api/v1/families/{family_id}", headers=parent_headers)
        assert res.status_code == 200
        return next(d for d in res.json()["devices"] if d["id"] == dev_id)

    # 1. Pairing sets an initial last_check_in
    initial_dev = _get_family_device(device_a_id)
    assert initial_dev["last_check_in"] is not None

    stale = utc_now() - timedelta(minutes=20)

    def _reset_stale(dev_id: str) -> None:
        db_session.expire_all()
        dev = db_session.query(Device).filter(Device.id == dev_id).first()
        assert dev is not None
        dev.last_check_in = stale
        db_session.commit()

    def _assert_updated(dev_id: str) -> dict:
        dev_out = _get_family_device(dev_id)
        assert dev_out["last_check_in"] is not None
        assert datetime.fromisoformat(dev_out["last_check_in"]) > stale
        return dev_out

    # 2. POST /alerts (e.g. app_blocked) + X-SproutShield-Version
    _reset_stale(device_a_id)
    alerts_path = f"/api/v1/devices/{device_a_id}/alerts"
    res = client.post(
        alerts_path,
        json={"category": "app_blocked", "severity": "low", "summary": "Blocked TikTok"},
        headers={
            **key_a.auth_headers("POST", alerts_path, paired_a["access_token"]),
            "X-SproutShield-Version": "v0.2.8",
        },
    )
    assert res.status_code == 201
    dev_out = _assert_updated(device_a_id)
    assert dev_out["app_version"] == "0.2.8"

    # 3. GET /policy (200 OK)
    _reset_stale(device_a_id)
    policy_path = f"/api/v1/devices/{device_a_id}/policy"
    pol_res = client.get(
        policy_path,
        headers=key_a.auth_headers("GET", policy_path, paired_a["access_token"]),
    )
    assert pol_res.status_code == 200
    etag = pol_res.headers["etag"]
    _assert_updated(device_a_id)

    # 4. GET /policy with If-None-Match (304 Not Modified)
    _reset_stale(device_a_id)
    not_mod_res = client.get(
        policy_path,
        headers={
            **key_a.auth_headers("GET", policy_path, paired_a["access_token"]),
            "If-None-Match": etag,
        },
    )
    assert not_mod_res.status_code == 304
    _assert_updated(device_a_id)

    # 5. POST /usage
    _reset_stale(device_a_id)
    usage_path = f"/api/v1/devices/{device_a_id}/usage"
    usage_res = client.post(
        usage_path,
        json={
            "entries": [
                {
                    "process_name": "com.example.app",
                    "started_at": "2026-12-09T10:00:00Z",
                    "duration_seconds": 60,
                }
            ]
        },
        headers=key_a.auth_headers("POST", usage_path, paired_a["access_token"]),
    )
    assert usage_res.status_code == 201
    _assert_updated(device_a_id)

    # 6. POST /location with 0.0, 0.0 (early-return path)
    _reset_stale(device_a_id)
    loc_path = f"/api/v1/devices/{device_a_id}/location"
    loc_res = client.post(
        loc_path,
        json={"latitude": 0.0, "longitude": 0.0},
        headers=key_a.auth_headers("POST", loc_path, paired_a["access_token"]),
    )
    assert loc_res.status_code == 200
    _assert_updated(device_a_id)

    # 7. Negative cases: unauthenticated 401 and cross-device 403 must NOT update last_check_in
    _reset_stale(device_a_id)
    _reset_stale(device_b_id)
    unauth_res = client.post(alerts_path, json={"category": "app_blocked", "summary": "Unauth"})
    assert unauth_res.status_code == 401
    cross_res = client.get(
        policy_path,
        headers=key_b.auth_headers("GET", policy_path, paired_b["access_token"]),
    )
    assert cross_res.status_code == 403
    assert datetime.fromisoformat(_get_family_device(device_a_id)["last_check_in"]) == stale
    assert datetime.fromisoformat(_get_family_device(device_b_id)["last_check_in"]) == stale

    # 8. POST /token/refresh
    _reset_stale(device_a_id)
    refresh_path = f"/api/v1/devices/{device_a_id}/token/refresh"
    ref_res = client.post(
        refresh_path,
        json={"refresh_token": paired_a["refresh_token"]},
        headers={"X-Device-Proof": key_a.sign_proof("POST", refresh_path, paired_a["refresh_token"])},
    )
    assert ref_res.status_code == 200
    _assert_updated(device_a_id)


