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
