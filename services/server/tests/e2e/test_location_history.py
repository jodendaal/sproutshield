from datetime import timedelta

from app.db.models import Location, utc_now
from tests.device_auth import pair_test_device


def _auth_header(client, email="parent@example.com", password="secure-password", name="Parent"):
    client.post("/api/v1/auth/register", json={"email": email, "password": password, "name": name})
    response = client.post("/api/v1/auth/login", data={"username": email, "password": password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_family(client, headers, name="The Smiths"):
    response = client.post("/api/v1/families", json={"name": name}, headers=headers)
    assert response.status_code == 201
    return response.json()["id"]


def test_location_history_cross_device_person_scope_and_precision_filter(client, db_session):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)

    sam = client.post(
        f"/api/v1/families/{family_id}/children",
        json={"name": "Sam", "role": "child"},
        headers=headers,
    ).json()
    emma = client.post(
        f"/api/v1/families/{family_id}/children",
        json={"name": "Emma", "role": "child"},
        headers=headers,
    ).json()

    sam_phone, sam_phone_key = pair_test_device(
        client, headers, family_id, name="Sam Phone", platform="android", child_user_id=sam["user_id"]
    )
    sam_pc, sam_pc_key = pair_test_device(
        client, headers, family_id, name="Sam PC", platform="windows", child_user_id=sam["user_id"]
    )
    emma_phone, emma_phone_key = pair_test_device(
        client, headers, family_id, name="Emma Phone", platform="android", child_user_id=emma["user_id"]
    )

    # Post precise + approximate points from Sam's phone
    p_path = f"/api/v1/devices/{sam_phone['device_id']}/location"
    r1 = client.post(
        p_path,
        json={"latitude": 51.5000, "longitude": -0.1000, "accuracy_meters": 10.0, "source": "gps"},
        headers=sam_phone_key.auth_headers("POST", p_path, sam_phone["access_token"]),
    )
    assert r1.status_code == 200
    assert r1.json()["precision"] == "precise"

    r2 = client.post(
        p_path,
        json={"latitude": 51.5050, "longitude": -0.1050, "accuracy_meters": 350.0, "source": "fused"},
        headers=sam_phone_key.auth_headers("POST", p_path, sam_phone["access_token"]),
    )
    assert r2.status_code == 200
    assert r2.json()["precision"] == "approximate"

    # Post a point from Emma's phone (must NEVER be visible to Sam's devices)
    e_path = f"/api/v1/devices/{emma_phone['device_id']}/location"
    client.post(
        e_path,
        json={"latitude": 51.5200, "longitude": -0.1200, "accuracy_meters": 8.0, "source": "gps"},
        headers=emma_phone_key.auth_headers("POST", e_path, emma_phone["access_token"]),
    )

    # Sam's Windows PC can query Sam's own person history (sees Sam Phone + Sam PC, never Emma)
    hist_path = f"/api/v1/devices/{sam_pc['device_id']}/location/history"
    res = client.get(
        hist_path,
        headers=sam_pc_key.auth_headers("GET", hist_path, sam_pc["access_token"]),
    )
    assert res.status_code == 200
    body = res.json()
    returned_ids = {d["device_id"] for d in body["devices"]}
    assert sam_phone["device_id"] in returned_ids
    assert sam_pc["device_id"] in returned_ids
    assert emma_phone["device_id"] not in returned_ids

    sam_phone_hist = next(d for d in body["devices"] if d["device_id"] == sam_phone["device_id"])
    assert len(sam_phone_hist["points"]) == 2

    # Filtering by precision=precise returns only the GPS point
    res_precise = client.get(
        f"{hist_path}?precision=precise",
        headers=sam_pc_key.auth_headers("GET", hist_path, sam_pc["access_token"]),
    )
    assert res_precise.status_code == 200
    sam_precise = next(d for d in res_precise.json()["devices"] if d["device_id"] == sam_phone["device_id"])
    assert len(sam_precise["points"]) == 1
    assert sam_precise["points"][0]["precision"] == "precise"

    # Requesting Emma's device explicitly as target_device_id must be 403 Forbidden
    forbidden = client.get(
        f"{hist_path}?target_device_id={emma_phone['device_id']}",
        headers=sam_pc_key.auth_headers("GET", hist_path, sam_pc["access_token"]),
    )
    assert forbidden.status_code == 403


def test_location_history_retention_off_and_clear_preserves_latest(client, db_session):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = pair_test_device(client, headers, family_id, name="Sam Phone", platform="android")
    dev_id = pair["device_id"]

    now = utc_now()
    db_session.add_all(
        [
            Location(
                device_id=dev_id,
                latitude=51.500,
                longitude=-0.100,
                source="gps",
                precision="precise",
                timestamp=now - timedelta(days=40),
            ),
            Location(
                device_id=dev_id,
                latitude=51.501,
                longitude=-0.101,
                source="gps",
                precision="precise",
                timestamp=now - timedelta(days=5),
            ),
            Location(
                device_id=dev_id,
                latitude=51.502,
                longitude=-0.102,
                source="gps",
                precision="precise",
                timestamp=now - timedelta(minutes=10),
            ),
        ]
    )
    db_session.commit()

    # 1. Set retention to 30 days -> prunes the 40-day-old point, keeps 2
    put_30 = client.put(
        f"/api/v1/families/{family_id}/location-settings",
        json={"retention_days": 30},
        headers=headers,
    )
    assert put_30.status_code == 200
    assert db_session.query(Location).filter(Location.device_id == dev_id).count() == 2

    # 2. Set retention to 0 (Off) -> keeps only the single latest location
    put_off = client.put(
        f"/api/v1/families/{family_id}/location-settings",
        json={"retention_days": 0},
        headers=headers,
    )
    assert put_off.status_code == 200
    assert db_session.query(Location).filter(Location.device_id == dev_id).count() == 1

    # 3. Posting a new location while retention=0 updates in-place (still 1 row, updated coords)
    loc_path = f"/api/v1/devices/{dev_id}/location"
    r_new = client.post(
        loc_path,
        json={"latitude": 51.510, "longitude": -0.110, "accuracy_meters": 9.0, "source": "gps"},
        headers=key.auth_headers("POST", loc_path, pair["access_token"]),
    )
    assert r_new.status_code == 200
    rows = db_session.query(Location).filter(Location.device_id == dev_id).all()
    assert len(rows) == 1
    assert abs(rows[0].latitude - 51.510) < 1e-6

    # 4. Re-enable indefinite retention, add history, and test DELETE /locations/history
    client.put(f"/api/v1/families/{family_id}/location-settings", json={"retention_days": None}, headers=headers)
    client.post(
        loc_path,
        json={"latitude": 51.520, "longitude": -0.120, "accuracy_meters": 9.0, "source": "gps"},
        headers=key.auth_headers("POST", loc_path, pair["access_token"]),
    )
    assert db_session.query(Location).filter(Location.device_id == dev_id).count() == 2

    del_res = client.delete(f"/api/v1/families/{family_id}/locations/history", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] == 1
    assert db_session.query(Location).filter(Location.device_id == dev_id).count() == 1


def test_location_recorded_at_and_batch_backfill_dedup_and_geofence_staleness(client, db_session):
    from app.db.models import Alert

    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = pair_test_device(client, headers, family_id, name="Connor Phone", platform="android")
    dev_id = pair["device_id"]

    # Configure a school geofence (notify on enter)
    geo_res = client.put(
        f"/api/v1/devices/{dev_id}/geofences",
        json={
            "places": [
                {
                    "id": "school",
                    "name": "Connor School",
                    "latitude": 51.2700,
                    "longitude": -1.0900,
                    "radius_meters": 350.0,
                    "notify_on_enter": True,
                    "notify_on_exit": True,
                }
            ]
        },
        headers=headers,
    )
    assert geo_res.status_code == 200

    # 1. Single POST with explicit recorded_at stores that exact UTC timestamp
    now = utc_now()
    t_initial = (now - timedelta(hours=2)).replace(microsecond=0)
    loc_path = f"/api/v1/devices/{dev_id}/location"
    r_single = client.post(
        loc_path,
        json={
            "latitude": 51.2600,
            "longitude": -1.0800,
            "accuracy_meters": 12.0,
            "source": "gps",
            "recorded_at": f"{t_initial.isoformat()}Z",
        },
        headers=key.auth_headers("POST", loc_path, pair["access_token"]),
    )
    assert r_single.status_code == 200
    first_row = db_session.query(Location).filter(Location.device_id == dev_id).one()
    assert first_row.timestamp == t_initial

    # 2. Batch upload with out-of-order points:
    #    - One stale arrival at school (40 min ago) -> updates geofence_state, suppresses Alert
    #    - One recent exit from school (2 min ago) -> updates geofence_state, creates Alert
    #    - One invalid (0, 0) point -> skipped
    t_stale_enter = (now - timedelta(minutes=40)).replace(microsecond=0)
    t_recent_exit = (now - timedelta(minutes=2)).replace(microsecond=0)
    batch_path = f"/api/v1/devices/{dev_id}/locations/batch"
    payload = {
        "points": [
            {
                "latitude": 51.2600,
                "longitude": -1.0800,
                "accuracy_meters": 15.0,
                "source": "gps",
                "recorded_at": f"{t_recent_exit.isoformat()}Z",
            },
            {
                "latitude": 0.0,
                "longitude": 0.0,
                "source": "gps",
                "recorded_at": f"{(now - timedelta(minutes=30)).replace(microsecond=0).isoformat()}Z",
            },
            {
                "latitude": 51.2700,
                "longitude": -1.0900,
                "accuracy_meters": 10.0,
                "source": "gps",
                "recorded_at": f"{t_stale_enter.isoformat()}Z",
            },
        ]
    }
    b_res = client.post(
        batch_path,
        json=payload,
        headers=key.auth_headers("POST", batch_path, pair["access_token"]),
    )
    assert b_res.status_code == 200
    assert b_res.json() == {"received": True, "accepted": 2, "skipped": 1}

    # Retry same batch -> all 3 skipped idempotently
    b_retry = client.post(
        batch_path,
        json=payload,
        headers=key.auth_headers("POST", batch_path, pair["access_token"]),
    )
    assert b_retry.status_code == 200
    assert b_retry.json() == {"received": True, "accepted": 0, "skipped": 3}

    # Verify chronological order and geofence alert suppression for stale point
    rows = (
        db_session.query(Location)
        .filter(Location.device_id == dev_id)
        .order_by(Location.timestamp.asc())
        .all()
    )
    assert [r.timestamp for r in rows] == [t_initial, t_stale_enter, t_recent_exit]

    alerts = db_session.query(Alert).filter(Alert.device_id == dev_id, Alert.category == "geofence").all()
    assert len(alerts) == 1
    assert "left Connor School" in alerts[0].summary


def test_family_location_sharing_three_way_opt_in(client):
    headers = _auth_header(client, email="dad@example.com", name="Dad")
    family_id = _create_family(client, headers, name="Sharing Family")

    mom = client.post(
        f"/api/v1/families/{family_id}/parents",
        json={"name": "Mom", "email": "mom@example.com", "password": "secure-password"},
        headers=headers,
    ).json()
    sam = client.post(
        f"/api/v1/families/{family_id}/children",
        json={"name": "Sam", "role": "child"},
        headers=headers,
    ).json()

    # Default location_sharing_mode is 'off'
    fam_res = client.get(f"/api/v1/families/{family_id}", headers=headers)
    assert fam_res.status_code == 200
    modes_by_id = {m["id"]: m["location_sharing_mode"] for m in fam_res.json()["members"]}
    assert modes_by_id[mom["id"]] == "off"
    assert modes_by_id[sam["id"]] == "off"

    # Saved place for Home
    place_res = client.post(
        f"/api/v1/families/{family_id}/places",
        json={
            "name": "Home",
            "latitude": 51.5000,
            "longitude": -0.1000,
            "radius_meters": 200,
            "apply_to_all_mobile": True,
        },
        headers=headers,
    )
    assert place_res.status_code == 201

    mom_phone, mom_key = pair_test_device(
        client, headers, family_id, name="Mom Phone", platform="android", child_user_id=mom["user_id"]
    )
    sam_phone, sam_key = pair_test_device(
        client, headers, family_id, name="Sam Phone", platform="android", child_user_id=sam["user_id"]
    )

    mom_loc_path = f"/api/v1/devices/{mom_phone['device_id']}/location"
    assert client.post(
        mom_loc_path,
        json={"latitude": 51.5001, "longitude": -0.1001, "accuracy_meters": 10.0, "source": "gps"},
        headers=mom_key.auth_headers("POST", mom_loc_path, mom_phone["access_token"]),
    ).status_code == 200

    sam_loc_path = f"/api/v1/devices/{sam_phone['device_id']}/location"
    assert client.post(
        sam_loc_path,
        json={"latitude": 51.5100, "longitude": -0.1100, "accuracy_meters": 10.0, "source": "gps"},
        headers=sam_key.auth_headers("POST", sam_loc_path, sam_phone["access_token"]),
    ).status_code == 200

    sam_family_path = f"/api/v1/devices/{sam_phone['device_id']}/location/family"
    sam_hist_path = f"/api/v1/devices/{sam_phone['device_id']}/location/history"

    # 1. With sharing 'off', Sam only sees self in /location/family and /location/history?include_family=true
    live_off = client.get(
        sam_family_path,
        headers=sam_key.auth_headers("GET", sam_family_path, sam_phone["access_token"]),
    )
    assert live_off.status_code == 200
    assert [m["name"] for m in live_off.json()["members"]] == ["Sam"]
    assert live_off.json()["members"][0]["is_self"] is True

    hist_off = client.get(
        f"{sam_hist_path}?include_family=true",
        headers=sam_key.auth_headers("GET", sam_hist_path, sam_phone["access_token"]),
    )
    assert hist_off.status_code == 200
    assert [d["device_id"] for d in hist_off.json()["devices"]] == [sam_phone["device_id"]]

    denied = client.get(
        f"{sam_hist_path}?include_family=true&target_device_id={mom_phone['device_id']}",
        headers=sam_key.auth_headers("GET", sam_hist_path, sam_phone["access_token"]),
    )
    assert denied.status_code == 403

    # 2. Invalid sharing mode -> 422
    bad_mode = client.put(
        f"/api/v1/families/{family_id}/members/{mom['id']}/location-sharing",
        json={"location_sharing_mode": "invalid"},
        headers=headers,
    )
    assert bad_mode.status_code == 422

    # 3. Set Mom to 'live_only' -> appears in /location/family with matched place, but NOT in history
    live_only_res = client.put(
        f"/api/v1/families/{family_id}/members/{mom['id']}/location-sharing",
        json={"location_sharing_mode": "live_only"},
        headers=headers,
    )
    assert live_only_res.status_code == 200
    assert live_only_res.json()["location_sharing_mode"] == "live_only"

    live_mom = client.get(
        sam_family_path,
        headers=sam_key.auth_headers("GET", sam_family_path, sam_phone["access_token"]),
    )
    assert live_mom.status_code == 200
    members = live_mom.json()["members"]
    assert [m["name"] for m in members] == ["Sam", "Mom"]
    mom_entry = next(m for m in members if m["name"] == "Mom")
    assert mom_entry["is_self"] is False
    assert mom_entry["location_sharing_mode"] == "live_only"
    assert len(mom_entry["devices"]) == 1
    assert mom_entry["devices"][0]["place_name"] == "Home"

    hist_live_only = client.get(
        f"{sam_hist_path}?include_family=true",
        headers=sam_key.auth_headers("GET", sam_hist_path, sam_phone["access_token"]),
    )
    assert hist_live_only.status_code == 200
    assert [d["device_id"] for d in hist_live_only.json()["devices"]] == [sam_phone["device_id"]]

    denied_live_only = client.get(
        f"{sam_hist_path}?include_family=true&target_device_id={mom_phone['device_id']}",
        headers=sam_key.auth_headers("GET", sam_hist_path, sam_phone["access_token"]),
    )
    assert denied_live_only.status_code == 403

    # 4. Set Mom to 'live_and_history' -> appears in both /location/family and /location/history?include_family=true
    full_res = client.put(
        f"/api/v1/families/{family_id}/members/{mom['id']}/location-sharing",
        json={"location_sharing_mode": "live_and_history"},
        headers=headers,
    )
    assert full_res.status_code == 200
    assert full_res.json()["location_sharing_mode"] == "live_and_history"

    hist_full = client.get(
        f"{sam_hist_path}?include_family=true",
        headers=sam_key.auth_headers("GET", sam_hist_path, sam_phone["access_token"]),
    )
    assert hist_full.status_code == 200
    by_dev = {d["device_id"]: d for d in hist_full.json()["devices"]}
    assert set(by_dev.keys()) == {sam_phone["device_id"], mom_phone["device_id"]}
    assert by_dev[sam_phone["device_id"]]["person_name"] == "Sam"
    assert by_dev[sam_phone["device_id"]]["person_id"] == sam["user_id"]
    assert by_dev[sam_phone["device_id"]]["is_self"] is True
    assert by_dev[mom_phone["device_id"]]["person_name"] == "Mom"
    assert by_dev[mom_phone["device_id"]]["person_id"] == mom["user_id"]
    assert by_dev[mom_phone["device_id"]]["is_self"] is False

    target_mom = client.get(
        f"{sam_hist_path}?include_family=true&target_device_id={mom_phone['device_id']}",
        headers=sam_key.auth_headers("GET", sam_hist_path, sam_phone["access_token"]),
    )
    assert target_mom.status_code == 200
    assert [d["device_id"] for d in target_mom.json()["devices"]] == [mom_phone["device_id"]]
