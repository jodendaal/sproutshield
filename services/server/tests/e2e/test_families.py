


from tests.device_auth import pair_test_device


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


def test_create_family_requires_authentication(client):
    response = client.post("/api/v1/families", json={"name": "The Smiths"})
    assert response.status_code == 401


def test_create_family_returns_family(client):
    headers = _auth_header(client)
    response = client.post("/api/v1/families", json={"name": "The Smiths"}, headers=headers)
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "The Smiths"
    assert "id" in data


def test_get_family_requires_authentication(client):
    response = client.get("/api/v1/families/fake-id")
    assert response.status_code == 401


def test_get_family_returns_details(client):
    headers = _auth_header(client)
    create_response = client.post("/api/v1/families", json={"name": "The Smiths"}, headers=headers)
    family_id = create_response.json()["id"]

    response = client.get(f"/api/v1/families/{family_id}", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == family_id
    assert data["name"] == "The Smiths"
    assert "members" in data
    assert "devices" in data
    assert len(data["members"]) == 1


def test_usage_summary_and_apps_filter_by_child_and_multiple_devices(client):
    headers = _auth_header(client)
    family_id = client.post("/api/v1/families", json={"name": "Multi Family"}, headers=headers).json()["id"]

    # Add a child profile
    child = client.post(f"/api/v1/families/{family_id}/children", json={"name": "Zac"}, headers=headers).json()
    child_user_id = child["user_id"]

    # Pair 3 devices: 2 assigned to Zac, 1 unassigned
    paired = []
    for name in ("Zac Laptop", "Zac Phone", "Parent PC"):
        res, key = pair_test_device(client, headers, family_id, name=name, platform="windows")
        paired.append((res, key))

    for dev, _ in paired[:2]:
        assign = client.put(
            f"/api/v1/devices/{dev['device_id']}/child",
            json={"child_user_id": child_user_id},
            headers=headers,
        )
        assert assign.status_code == 200

    # Post distinct usage to each device
    samples = [
        (paired[0], "roblox", 300),
        (paired[1], "youtube", 200),
        (paired[2], "code", 500),
    ]
    for (dev, key), proc, secs in samples:
        usage_path = f"/api/v1/devices/{dev['device_id']}/usage"
        res = client.post(
            usage_path,
            json={"entries": [{"process_name": proc, "started_at": "2026-12-04T09:00:00Z", "duration_seconds": secs}]},
            headers=key.auth_headers("POST", usage_path, dev["access_token"]),
        )
        assert res.status_code == 201

    # Filter by child -> combines Zac Laptop (300s) + Zac Phone (200s) = 500s
    child_sum = client.get(
        f"/api/v1/families/{family_id}/usage/summary?child_user_id={child_user_id}",
        headers=headers,
    ).json()
    assert child_sum["total_seconds"] == 500
    assert len(child_sum["device_totals"]) == 2

    # Multi-select Zac Laptop + Parent PC -> 300s + 500s = 800s
    combo_ids = f"{paired[0][0]['device_id']},{paired[2][0]['device_id']}"
    multi_sum = client.get(
        f"/api/v1/families/{family_id}/usage/summary?device_ids={combo_ids}",
        headers=headers,
    ).json()
    assert multi_sum["total_seconds"] == 800

    multi_apps = client.get(
        f"/api/v1/families/{family_id}/usage/apps?device_ids={combo_ids}",
        headers=headers,
    ).json()
    names = {item["process_name"] for item in multi_apps["items"]}
    assert names == {"roblox", "code"}
