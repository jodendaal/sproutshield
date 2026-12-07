from datetime import UTC, datetime, timedelta

from tests.device_auth import pair_test_device


def _auth_header(client, email="parent@example.com", password="secure-password", name="Parent"):
    client.post("/api/v1/auth/register", json={"email": email, "password": password, "name": name})
    response = client.post("/api/v1/auth/login", data={"username": email, "password": password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_family(client, headers, name="The Smiths"):
    response = client.post("/api/v1/families", json={"name": name}, headers=headers)
    assert response.status_code == 201
    return response.json()["id"]


def test_default_screen_time_on_paired_device(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = pair_test_device(client, headers, family_id, name="Kid Phone")
    device_id = pair["device_id"]

    policy = client.get(
        f"/api/v1/devices/{device_id}/policy",
        headers=key.auth_headers("GET", f"/api/v1/devices/{device_id}/policy", pair["access_token"]),
    ).json()

    assert policy["screen_time"]["internet_paused"] is False
    assert policy["screen_time"]["pause_until"] is None
    assert policy["screen_time"]["daily_limit_minutes"] is None
    assert policy["screen_time"]["app_limits"] == []
    assert policy["screen_time"]["schedules"] == []


def test_pause_and_resume_internet_endpoint(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = pair_test_device(client, headers, family_id, name="Kid Tablet")
    device_id = pair["device_id"]

    # Timed 30-minute pause
    res = client.post(
        f"/api/v1/devices/{device_id}/pause",
        json={"paused": True, "duration_minutes": 30},
        headers=headers,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["device_id"] == device_id
    assert body["internet_paused"] is True
    assert body["pause_until"] is not None
    assert body["policy_version"] == 2

    # Reflected in family details and device policy
    fam = client.get(f"/api/v1/families/{family_id}", headers=headers).json()
    dev = next(d for d in fam["devices"] if d["id"] == device_id)
    assert dev["internet_paused"] is True
    assert dev["pause_until"] is not None

    policy = client.get(
        f"/api/v1/devices/{device_id}/policy",
        headers=key.auth_headers("GET", f"/api/v1/devices/{device_id}/policy", pair["access_token"]),
    ).json()
    assert policy["screen_time"]["internet_paused"] is True
    assert policy["screen_time"]["pause_until"] is not None

    # Resume internet
    res2 = client.post(
        f"/api/v1/devices/{device_id}/pause",
        json={"paused": False},
        headers=headers,
    )
    assert res2.status_code == 200
    assert res2.json()["internet_paused"] is False
    assert res2.json()["pause_until"] is None
    assert res2.json()["policy_version"] == 3

    # Unauthorized parent cannot pause another family's device
    other_headers = _auth_header(client, email="other@example.com", name="Other")
    forbidden = client.post(
        f"/api/v1/devices/{device_id}/pause",
        json={"paused": True},
        headers=other_headers,
    )
    assert forbidden.status_code == 403


def test_expired_pause_until_auto_clears_on_read(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = pair_test_device(client, headers, family_id, name="Kid PC", platform="windows")
    device_id = pair["device_id"]

    past_iso = (datetime.now(UTC) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    put_res = client.put(
        f"/api/v1/devices/{device_id}/policy",
        json={
            "version": 1,
            "rules": [],
            "screen_time": {
                "internet_paused": True,
                "pause_until": past_iso,
                "daily_limit_minutes": 120,
                "app_limits": [],
                "schedules": [],
            },
        },
        headers=headers,
    )
    assert put_res.status_code == 200

    policy = client.get(
        f"/api/v1/devices/{device_id}/policy",
        headers=key.auth_headers("GET", f"/api/v1/devices/{device_id}/policy", pair["access_token"]),
    ).json()
    assert policy["screen_time"]["internet_paused"] is False
    assert policy["screen_time"]["pause_until"] is None
    assert policy["screen_time"]["daily_limit_minutes"] == 120


def test_schedules_limits_preserved_across_partial_put_and_profile_assign(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, _ = pair_test_device(client, headers, family_id, name="Sam Phone")
    device_id = pair["device_id"]

    schedule_payload = {
        "version": 1,
        "rules": [],
        "screen_time": {
            "internet_paused": True,
            "pause_until": None,
            "daily_limit_minutes": 90,
            "app_limits": [{"target": "youtube", "daily_minutes": 30}],
            "schedules": [
                {
                    "id": "bedtime",
                    "name": "School Night Bedtime",
                    "enabled": True,
                    "days_of_week": [7, 1, 2, 3, 4],
                    "start_time": "21:00",
                    "end_time": "07:00",
                    "mode": "pause_internet",
                    "blocked_apps": [],
                    "allowed_apps": ["com.android.dialer"],
                    "blocked_categories": [],
                    "blocked_domains": [],
                }
            ],
        },
    }
    assert client.put(f"/api/v1/devices/{device_id}/policy", json=schedule_payload, headers=headers).status_code == 200

    # Partial PUT omitting screen_time preserves existing screen_time
    partial_put = client.put(
        f"/api/v1/devices/{device_id}/policy",
        json={"version": 2, "rules": [{"type": "app", "action": "block", "target": "discord", "details": {}}]},
        headers=headers,
    )
    assert partial_put.status_code == 200

    # Create & assign a shared profile; screen_time remains intact
    prof = client.post(
        f"/api/v1/families/{family_id}/profiles",
        json={"name": "Kids", "web_filtering": {"enabled": True, "dns_profile": "family"}},
        headers=headers,
    )
    assert prof.status_code == 201
    assign = client.put(
        f"/api/v1/devices/{device_id}/profile",
        json={"policy_profile_id": prof.json()["id"]},
        headers=headers,
    )
    assert assign.status_code == 200

    parent_policy = client.get(f"/api/v1/devices/{device_id}/policy/parent", headers=headers).json()
    st = parent_policy["screen_time"]
    assert st["internet_paused"] is True
    assert st["daily_limit_minutes"] == 90
    assert st["app_limits"] == [{"target": "youtube", "daily_minutes": 30}]
    assert len(st["schedules"]) == 1
    assert st["schedules"][0]["start_time"] == "21:00"
    assert st["schedules"][0]["end_time"] == "07:00"


def test_schedule_validation_rejects_invalid_days_or_time(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, _ = pair_test_device(client, headers, family_id, name="Test Device")
    device_id = pair["device_id"]

    bad_time = client.put(
        f"/api/v1/devices/{device_id}/policy",
        json={
            "version": 1,
            "screen_time": {
                "schedules": [
                    {
                        "id": "s1",
                        "name": "Bad Time",
                        "days_of_week": [1, 2],
                        "start_time": "25:00",
                        "end_time": "07:00",
                        "mode": "pause_internet",
                    }
                ]
            },
        },
        headers=headers,
    )
    assert bad_time.status_code == 422

    bad_day = client.put(
        f"/api/v1/devices/{device_id}/policy",
        json={
            "version": 1,
            "screen_time": {
                "schedules": [
                    {
                        "id": "s2",
                        "name": "Bad Day",
                        "days_of_week": [8],
                        "start_time": "21:00",
                        "end_time": "07:00",
                        "mode": "pause_internet",
                    }
                ]
            },
        },
        headers=headers,
    )
    assert bad_day.status_code == 422

    empty_days = client.put(
        f"/api/v1/devices/{device_id}/policy",
        json={
            "version": 1,
            "screen_time": {
                "schedules": [
                    {
                        "id": "s3",
                        "name": "Empty Days",
                        "days_of_week": [],
                        "start_time": "21:00",
                        "end_time": "07:00",
                        "mode": "pause_internet",
                    }
                ]
            },
        },
        headers=headers,
    )
    assert empty_days.status_code == 422
