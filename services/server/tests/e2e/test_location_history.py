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
