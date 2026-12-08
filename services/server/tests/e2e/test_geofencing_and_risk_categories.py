import copy
from datetime import timedelta

from app.db.models import Device, utc_now
from tests.device_auth import pair_test_device


def _auth_header(client, email="parent@example.com", password="secure-password", name="Parent"):
    client.post("/api/v1/auth/register", json={"email": email, "password": password, "name": name})
    response = client.post("/api/v1/auth/login", data={"username": email, "password": password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_family(client, headers, name="The Smiths"):
    response = client.post("/api/v1/families", json={"name": name}, headers=headers)
    assert response.status_code == 201
    return response.json()["id"]


def test_per_category_risk_settings_roundtrip_and_elder_defaults(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)

    elder = client.post(
        f"/api/v1/families/{family_id}/children",
        json={"name": "Gran", "role": "elder"},
        headers=headers,
    ).json()
    pair, key = pair_test_device(
        client, headers, family_id, name="Gran PC", platform="windows", child_user_id=elder["user_id"]
    )
    device_id = pair["device_id"]

    policy = client.get(
        f"/api/v1/devices/{device_id}/policy",
        headers=key.auth_headers("GET", f"/api/v1/devices/{device_id}/policy", pair["access_token"]),
    ).json()
    assert policy["ml_settings"]["category_settings"]["scams"]["threshold"] == 0.65
    assert policy["ml_settings"]["category_settings"]["privacy-threats"]["threshold"] == 0.7

    # Update with underscore key -> normalized to hyphenated key
    policy["ml_settings"]["category_settings"]["hate_speech"] = {"enabled": False, "threshold": None}
    put_res = client.put(f"/api/v1/devices/{device_id}/policy", json=policy, headers=headers)
    assert put_res.status_code == 200

    updated = client.get(f"/api/v1/devices/{device_id}/policy/parent", headers=headers).json()
    assert updated["ml_settings"]["category_settings"]["hate-speech"]["enabled"] is False
    assert updated["ml_settings"]["category_settings"]["scams"]["threshold"] == 0.65


def test_geofence_crud_hysteresis_and_geoip_ignore(client, db_session):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = pair_test_device(client, headers, family_id, name="Sam Phone")
    device_id = pair["device_id"]

    places_payload = {
        "places": [
            {
                "id": "home",
                "name": "Home",
                "latitude": 51.5000,
                "longitude": -0.1000,
                "radius_meters": 200.0,
                "notify_on_enter": True,
                "notify_on_exit": True,
            }
        ]
    }
    put_geo = client.put(f"/api/v1/devices/{device_id}/geofences", json=places_payload, headers=headers)
    assert put_geo.status_code == 200
    assert len(put_geo.json()) == 1

    # Partial policy PUT omitting location_rules must preserve Saved Places
    partial_put = client.put(
        f"/api/v1/devices/{device_id}/policy",
        json={"version": 1, "rules": []},
        headers=headers,
    )
    assert partial_put.status_code == 200
    assert len(client.get(f"/api/v1/devices/{device_id}/geofences", headers=headers).json()) == 1

    loc_path = f"/api/v1/devices/{device_id}/location"

    # 1. First fix inside Home seeds state without emitting a false arrival alert
    r1 = client.post(
        loc_path,
        json={"latitude": 51.5000, "longitude": -0.1000},
        headers=key.auth_headers("POST", loc_path, pair["access_token"]),
    )
    assert r1.status_code == 200
    alerts = client.get(f"/api/v1/families/{family_id}/alerts", headers=headers).json()["items"]
    assert len(alerts) == 0

    # 2. Small GPS jitter (~220m north, inside 1.25 * 200 = 250m hysteresis) -> no exit alert
    r2 = client.post(
        loc_path,
        json={"latitude": 51.50198, "longitude": -0.1000},
        headers=key.auth_headers("POST", loc_path, pair["access_token"]),
    )
    assert r2.status_code == 200
    assert len(client.get(f"/api/v1/families/{family_id}/alerts", headers=headers).json()["items"]) == 0

    # 3. Genuine departure (~500m north) -> emits "Sam Phone left Home"
    r3 = client.post(
        loc_path,
        json={"latitude": 51.5045, "longitude": -0.1000},
        headers=key.auth_headers("POST", loc_path, pair["access_token"]),
    )
    assert r3.status_code == 200
    alerts = client.get(f"/api/v1/families/{family_id}/alerts", headers=headers).json()["items"]
    assert len(alerts) == 1
    assert alerts[0]["category"] == "geofence"
    assert alerts[0]["summary"] == "Sam Phone left Home"

    # 4. Backdate cooldown in DB and return inside Home -> emits "Sam Phone arrived at Home"
    dev = db_session.query(Device).filter(Device.id == device_id).first()
    state = copy.deepcopy(dev.geofence_state)
    state["home"]["last_transition_at"] = (utc_now() - timedelta(minutes=10)).isoformat()
    dev.geofence_state = state
    db_session.commit()

    r4 = client.post(
        loc_path,
        json={"latitude": 51.5001, "longitude": -0.1000},
        headers=key.auth_headers("POST", loc_path, pair["access_token"]),
    )
    assert r4.status_code == 200
    alerts = client.get(f"/api/v1/families/{family_id}/alerts", headers=headers).json()["items"]
    assert len(alerts) == 2
    summaries = {a["summary"] for a in alerts}
    assert "Sam Phone arrived at Home" in summaries

    # 5. Coarse (0.0, 0.0) GeoIP fallback never triggers geofence transitions
    r5 = client.post(
        loc_path,
        json={"latitude": 0.0, "longitude": 0.0},
        headers=key.auth_headers("POST", loc_path, pair["access_token"]),
    )
    assert r5.status_code == 200
    assert len(client.get(f"/api/v1/families/{family_id}/alerts", headers=headers).json()["items"]) == 2


def test_child_location_check_in_matches_place_and_supports_note_only(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = pair_test_device(client, headers, family_id, name="Sam Phone")
    device_id = pair["device_id"]

    client.put(
        f"/api/v1/devices/{device_id}/geofences",
        json={
            "places": [
                {
                    "id": "school",
                    "name": "School",
                    "latitude": 51.5100,
                    "longitude": -0.1200,
                    "radius_meters": 250.0,
                    "notify_on_enter": True,
                    "notify_on_exit": True,
                }
            ]
        },
        headers=headers,
    )

    checkin_path = f"/api/v1/devices/{device_id}/location/check-in"
    res1 = client.post(
        checkin_path,
        json={"latitude": 51.5101, "longitude": -0.1201, "note": "Arrived safely"},
        headers=key.auth_headers("POST", checkin_path, pair["access_token"]),
    )
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["matched_place"] == "School"
    assert body1["summary"] == "Sam Phone checked in at School: Arrived safely"

    res2 = client.post(
        checkin_path,
        json={"note": "Heading home"},
        headers=key.auth_headers("POST", checkin_path, pair["access_token"]),
    )
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2["matched_place"] is None
    assert body2["summary"] == "Sam Phone checked in: Heading home"

    alerts = client.get(f"/api/v1/families/{family_id}/alerts", headers=headers).json()["items"]
    assert len(alerts) == 2
    assert all(a["category"] == "check_in" for a in alerts)


def test_family_places_crud_assignment_and_person_named_alerts(client, db_session):
    headers = _auth_header(client, email="places-parent@example.com")
    family_id = _create_family(client, headers, name="Places Family")

    child = client.post(
        f"/api/v1/families/{family_id}/children",
        json={"name": "Sam", "role": "child"},
        headers=headers,
    ).json()

    phone_pair, phone_key = pair_test_device(
        client, headers, family_id, name="SM-S938B", platform="android", child_user_id=child["user_id"]
    )
    pc_pair, pc_key = pair_test_device(
        client, headers, family_id, name="SAM-PC", platform="windows", child_user_id=child["user_id"]
    )
    phone_id = phone_pair["device_id"]
    pc_id = pc_pair["device_id"]

    # Create a Family Place targeting all mobile devices
    create_res = client.post(
        f"/api/v1/families/{family_id}/places",
        json={
            "name": "Home",
            "latitude": 51.5000,
            "longitude": -0.1000,
            "radius_meters": 200.0,
            "notify_on_enter": True,
            "notify_on_exit": True,
            "apply_to_all_mobile": True,
            "device_ids": [],
        },
        headers=headers,
    )
    assert create_res.status_code == 201
    place = create_res.json()
    assert phone_id in place["assigned_device_ids"]
    assert pc_id not in place["assigned_device_ids"]

    # Phone policy includes Home; Windows PC policy does NOT
    phone_policy = client.get(
        f"/api/v1/devices/{phone_id}/policy",
        headers=phone_key.auth_headers("GET", f"/api/v1/devices/{phone_id}/policy", phone_pair["access_token"]),
    ).json()
    assert len(phone_policy["location_rules"]) == 1
    assert phone_policy["location_rules"][0]["name"] == "Home"

    pc_policy = client.get(
        f"/api/v1/devices/{pc_id}/policy",
        headers=pc_key.auth_headers("GET", f"/api/v1/devices/{pc_id}/policy", pc_pair["access_token"]),
    ).json()
    assert pc_policy["location_rules"] == []

    # Update Home -> reflected in phone policy
    put_res = client.put(
        f"/api/v1/families/{family_id}/places/{place['id']}",
        json={"name": "Family Home", "radius_meters": 300.0},
        headers=headers,
    )
    assert put_res.status_code == 200
    assert put_res.json()["name"] == "Family Home"

    # Trigger departure and arrival -> summary uses person name ("Sam"), not raw model ("SM-S938B")
    loc_path = f"/api/v1/devices/{phone_id}/location"
    client.post(
        loc_path,
        json={"latitude": 51.5000, "longitude": -0.1000},
        headers=phone_key.auth_headers("POST", loc_path, phone_pair["access_token"]),
    )
    client.post(
        loc_path,
        json={"latitude": 51.5050, "longitude": -0.1000},
        headers=phone_key.auth_headers("POST", loc_path, phone_pair["access_token"]),
    )
    alerts = client.get(f"/api/v1/families/{family_id}/alerts", headers=headers).json()["items"]
    assert len(alerts) == 1
    assert alerts[0]["summary"] == "Sam left Family Home"

    dev = db_session.query(Device).filter(Device.id == phone_id).first()
    state = copy.deepcopy(dev.geofence_state)
    state[place["id"]]["last_transition_at"] = (utc_now() - timedelta(minutes=10)).isoformat()
    dev.geofence_state = state
    db_session.commit()

    client.post(
        loc_path,
        json={"latitude": 51.5000, "longitude": -0.1000},
        headers=phone_key.auth_headers("POST", loc_path, phone_pair["access_token"]),
    )
    alerts = client.get(f"/api/v1/families/{family_id}/alerts", headers=headers).json()["items"]
    assert any(a["summary"] == "Sam arrived at Family Home" for a in alerts)

    # Delete Family Place -> removed from phone policy
    del_res = client.delete(f"/api/v1/families/{family_id}/places/{place['id']}", headers=headers)
    assert del_res.status_code == 204
    phone_policy_after = client.get(
        f"/api/v1/devices/{phone_id}/policy",
        headers=phone_key.auth_headers("GET", f"/api/v1/devices/{phone_id}/policy", phone_pair["access_token"]),
    ).json()
    assert phone_policy_after["location_rules"] == []
