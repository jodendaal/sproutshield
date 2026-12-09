

from tests.device_auth import TestDeviceKey, pair_test_device


def _auth_header(client, email="parent@example.com", password="secure-password", name="Parent"):
    client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "name": name},
    )
    response = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
    )
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _create_family(client, headers, name="The Smiths"):
    response = client.post("/api/v1/families", json={"name": name}, headers=headers)
    return response.json()["id"]


def _pair_device(client, headers, family_id, name="Kid phone", platform="android", child_user_id=None):
    return pair_test_device(
        client,
        headers,
        family_id,
        name=name,
        platform=platform,
        child_user_id=child_user_id,
    )


def test_generate_pairing_code_requires_authentication(client):
    response = client.post("/api/v1/devices/pairing-code", json={"family_id": "fake", "name": "Kid phone"})
    assert response.status_code == 401


def test_generate_pairing_code_returns_short_code(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    response = client.post(
        "/api/v1/devices/pairing-code",
        json={"family_id": family_id, "name": "Kid phone", "platform": "android"},
        headers=headers,
    )
    assert response.status_code == 201
    data = response.json()
    assert "pairing_code" in data
    assert len(data["pairing_code"]) == 8
    assert data["name"] == "Kid phone"


def test_pair_device_with_valid_code_returns_device_token(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)

    code_response = client.post(
        "/api/v1/devices/pairing-code",
        json={"family_id": family_id, "name": "Kid phone", "platform": "android"},
        headers=headers,
    )
    pairing_code = code_response.json()["pairing_code"]

    key = TestDeviceKey()
    pair_response = client.post(
        "/api/v1/devices/pair",
        json={"pairing_code": pairing_code, "device_name": "Kid phone", "public_key": key.public_key_b64},
    )
    assert pair_response.status_code == 200
    data = pair_response.json()
    assert "device_id" in data
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["expires_in"] == 3600
    assert data["family_id"] == family_id


def test_pair_device_with_invalid_code_fails(client):
    key = TestDeviceKey()
    response = client.post(
        "/api/v1/devices/pair",
        json={"pairing_code": "00000000", "device_name": "Kid phone", "public_key": key.public_key_b64},
    )
    assert response.status_code == 404


def test_get_device_location_requires_device_token(client):
    response = client.get("/api/v1/devices/some-id/location")
    assert response.status_code == 401


def test_get_device_usage_daily_requires_device_token(client):
    response = client.get("/api/v1/devices/some-id/usage/daily")
    assert response.status_code == 401


def test_get_device_usage_daily_aggregates_by_day_and_app(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = _pair_device(client, headers, family_id, "Kid PC", platform="windows")
    device_id = pair["device_id"]
    usage_path = f"/api/v1/devices/{device_id}/usage"
    daily_path = f"/api/v1/devices/{device_id}/usage/daily"

    # Two apps on the same day, plus a different app on the previous day.
    res = client.post(
        usage_path,
        json={
            "entries": [
                {"process_name": "msedge", "started_at": "2026-12-06T09:00:00Z", "duration_seconds": 1200},
                {"process_name": "discord", "started_at": "2026-12-06T10:00:00Z", "duration_seconds": 600},
                {"process_name": "code", "started_at": "2026-12-05T10:00:00Z", "duration_seconds": 300},
            ]
        },
        headers=key.auth_headers("POST", usage_path, pair["access_token"]),
    )
    assert res.status_code == 201

    response = client.get(
        f"{daily_path}?from_date=2026-12-05T00:00:00Z&to_date=2026-12-06T23:59:59Z",
        headers=key.auth_headers("GET", daily_path, pair["access_token"]),
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2

    by_date = {item["date"]: item for item in data}
    assert "2026-12-05" in by_date
    assert "2026-12-06" in by_date

    assert by_date["2026-12-05"]["total_seconds"] == 300
    assert len(by_date["2026-12-05"]["apps"]) == 1
    assert by_date["2026-12-05"]["apps"][0]["process_name"] == "code"

    assert by_date["2026-12-06"]["total_seconds"] == 1800
    assert len(by_date["2026-12-06"]["apps"]) == 2
    names = {app["process_name"] for app in by_date["2026-12-06"]["apps"]}
    assert names == {"msedge", "discord"}


def test_get_device_usage_daily_parent_requires_parent_auth(client):
    parent_headers = _auth_header(client, email="parent@example.com")
    family_id = _create_family(client, parent_headers)
    pair, _ = _pair_device(client, parent_headers, family_id, "Kid PC", platform="windows")
    device_id = pair["device_id"]

    other_headers = _auth_header(client, email="other@example.com", name="Other")
    other_family = _create_family(client, other_headers, "Other Family")
    _pair_device(client, other_headers, other_family, "Other PC", platform="windows")

    # No auth
    assert client.get(f"/api/v1/devices/{device_id}/usage/daily/parent").status_code == 401

    # Wrong family parent
    wrong_parent = client.get(
        f"/api/v1/devices/{device_id}/usage/daily/parent",
        headers=other_headers,
    )
    assert wrong_parent.status_code == 403

    # Right family parent
    res = client.get(
        f"/api/v1/devices/{device_id}/usage/daily/parent",
        headers=parent_headers,
    )
    assert res.status_code == 200


def test_get_device_usage_daily_parent_returns_same_data(client):
    parent_headers = _auth_header(client)
    family_id = _create_family(client, parent_headers)
    pair, key = _pair_device(client, parent_headers, family_id, "Kid PC", platform="windows")
    device_id = pair["device_id"]
    usage_path = f"/api/v1/devices/{device_id}/usage"
    daily_path = f"/api/v1/devices/{device_id}/usage/daily"

    client.post(
        usage_path,
        json={
            "entries": [
                {"process_name": "msedge", "started_at": "2026-12-06T09:00:00Z", "duration_seconds": 1200},
            ]
        },
        headers=key.auth_headers("POST", usage_path, pair["access_token"]),
    )

    device_daily = client.get(
        f"{daily_path}?from_date=2026-12-06T00:00:00Z&to_date=2026-12-06T23:59:59Z",
        headers=key.auth_headers("GET", daily_path, pair["access_token"]),
    ).json()

    parent_daily = client.get(
        f"/api/v1/devices/{device_id}/usage/daily/parent?from_date=2026-12-06T00:00:00Z&to_date=2026-12-06T23:59:59Z",
        headers=parent_headers,
    ).json()

    assert device_daily == parent_daily
    assert len(device_daily) == 1
    assert device_daily[0]["total_seconds"] == 1200


def test_app_inventory_ingest_and_list(client):
    parent_headers = _auth_header(client)
    family_id = _create_family(client, parent_headers)
    pair, key = _pair_device(client, parent_headers, family_id, "Kid phone", platform="android")
    device_id = pair["device_id"]
    inventory_path = f"/api/v1/devices/{device_id}/app-inventory"
    parent_inventory_path = f"/api/v1/devices/{device_id}/app-inventory/parent"

    # Device uploads inventory
    res = client.post(
        inventory_path,
        json={
            "items": [
                {
                    "identifier": "com.example.game",
                    "display_name": "Example Game",
                    "platform": "android",
                    "source": "installed",
                    "category": "Games",
                },
                {
                    "identifier": "com.example.chat",
                    "display_name": "Example Chat",
                    "platform": "android",
                    "source": "usage",
                },
            ]
        },
        headers=key.auth_headers("POST", inventory_path, pair["access_token"]),
    )
    assert res.status_code == 200
    assert res.json()["count"] == 2

    # Parent lists inventory
    res = client.get(parent_inventory_path, headers=parent_headers)
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 2
    identifiers = {i["identifier"] for i in items}
    assert identifiers == {"com.example.game", "com.example.chat"}

    # Re-reporting bumps report_count and updates metadata
    res = client.post(
        inventory_path,
        json={
            "items": [
                {
                    "identifier": "com.example.game",
                    "display_name": "Example Game Pro",
                    "platform": "android",
                    "source": "installed",
                    "category": "Games",
                }
            ]
        },
        headers=key.auth_headers("POST", inventory_path, pair["access_token"]),
    )
    assert res.status_code == 200

    res = client.get(parent_inventory_path, headers=parent_headers)
    game = next(i for i in res.json() if i["identifier"] == "com.example.game")
    assert game["display_name"] == "Example Game Pro"
    assert game["report_count"] == 2

    # Search filter
    res = client.get(f"{parent_inventory_path}?q=Chat", headers=parent_headers)
    assert res.status_code == 200
    assert len(res.json()) == 1
    assert res.json()[0]["identifier"] == "com.example.chat"

