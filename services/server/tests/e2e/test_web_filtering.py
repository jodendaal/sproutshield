def _auth_header(client, email="parent@example.com", password="secure-password", name="Parent"):
    client.post("/api/v1/auth/register", json={"email": email, "password": password, "name": name})
    response = client.post("/api/v1/auth/login", data={"username": email, "password": password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_family(client, headers, name="The Smiths"):
    response = client.post("/api/v1/families", json={"name": name}, headers=headers)
    return response.json()["id"]


def _add_member(client, headers, family_id, name, role):
    res = client.post(
        f"/api/v1/families/{family_id}/children",
        json={"name": name, "role": role},
        headers=headers,
    )
    assert res.status_code == 201
    return res.json()


def _pair_device(client, headers, family_id, name="Kid phone", platform="android", child_user_id=None):
    code_res = client.post(
        "/api/v1/devices/pairing-code",
        json={
            "family_id": family_id,
            "name": name,
            "platform": platform,
            "child_user_id": child_user_id,
        },
        headers=headers,
    )
    assert code_res.status_code == 201
    pair_res = client.post(
        "/api/v1/devices/pair",
        json={"pairing_code": code_res.json()["pairing_code"], "device_name": name},
    )
    assert pair_res.status_code == 200
    return pair_res.json()


def test_role_based_default_web_filtering_on_pair(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)

    child = _add_member(client, headers, family_id, "Sam", "child")
    elder = _add_member(client, headers, family_id, "Gran", "elder")

    child_pair = _pair_device(client, headers, family_id, "Sam Phone", child_user_id=child["user_id"])
    elder_pair = _pair_device(client, headers, family_id, "Gran PC", platform="windows", child_user_id=elder["user_id"])

    child_policy = client.get(
        f"/api/v1/devices/{child_pair['device_id']}/policy",
        headers={"Authorization": f"Bearer {child_pair['access_token']}"},
    ).json()
    assert child_policy["web_filtering"]["enabled"] is True
    assert child_policy["web_filtering"]["dns_profile"] == "family"
    assert child_policy["web_filtering"]["safesearch_enabled"] is True
    assert child_policy["web_filtering"]["youtube_restricted_mode"] == "off"
    assert child_policy["web_filtering"]["block_doh_bypass"] is True

    elder_policy = client.get(
        f"/api/v1/devices/{elder_pair['device_id']}/policy",
        headers={"Authorization": f"Bearer {elder_pair['access_token']}"},
    ).json()
    assert elder_policy["web_filtering"]["dns_profile"] == "malware"
    assert elder_policy["web_filtering"]["safesearch_enabled"] is False
    assert elder_policy["ml_settings"]["show_scam_warning_banner"] is True


def test_assigning_elder_updates_pristine_policy_without_clobbering_custom(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    elder = _add_member(client, headers, family_id, "Granddad", "elder")

    pair = _pair_device(client, headers, family_id, "Desktop")
    device_id = pair["device_id"]

    res = client.put(
        f"/api/v1/devices/{device_id}/child",
        json={"child_user_id": elder["user_id"]},
        headers=headers,
    )
    assert res.status_code == 200

    policy = client.get(
        f"/api/v1/devices/{device_id}/policy/parent",
        headers=headers,
    ).json()
    assert policy["web_filtering"]["dns_profile"] == "malware"
    assert policy["ml_settings"]["show_scam_warning_banner"] is True

    # Customize policy -> version increments to 2
    policy["web_filtering"]["dns_profile"] = "family"
    client.put(f"/api/v1/devices/{device_id}/policy", json=policy, headers=headers)

    child = _add_member(client, headers, family_id, "Tim", "child")
    client.put(
        f"/api/v1/devices/{device_id}/child",
        json={"child_user_id": child["user_id"]},
        headers=headers,
    )
    preserved = client.get(f"/api/v1/devices/{device_id}/policy/parent", headers=headers).json()
    assert preserved["version"] == 2
    assert preserved["web_filtering"]["dns_profile"] == "family"


def test_update_and_get_policy_does_not_duplicate_web_rules(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair = _pair_device(client, headers, family_id)
    device_id = pair["device_id"]

    payload = {
        "version": 1,
        "rules": [
            {"type": "web", "action": "block", "target": "example.com", "details": {}},
            {"type": "web", "action": "allow", "target": "khanacademy.org", "details": {}},
            {"type": "app", "action": "block", "target": "discord", "details": {}},
        ],
        "app_rules": [],
        "web_rules": [],
        "time_rules": [],
        "location_rules": [],
        "web_filtering": {
            "enabled": True,
            "dns_profile": "family",
            "blocked_categories": ["adult", "malware_phishing", "social_media"],
            "safesearch_enabled": True,
            "youtube_restricted_mode": "moderate",
            "block_doh_bypass": True,
            "friendly_block_alerts": True,
        },
    }

    put_res = client.put(f"/api/v1/devices/{device_id}/policy", json=payload, headers=headers)
    assert put_res.status_code == 200

    first_get = client.get(f"/api/v1/devices/{device_id}/policy/parent", headers=headers).json()
    assert len(first_get["web_rules"]) == 2
    assert len(first_get["app_rules"]) == 1

    # Round-trip PUT with populated web_rules/app_rules still keeps single entries
    put_res2 = client.put(f"/api/v1/devices/{device_id}/policy", json=first_get, headers=headers)
    assert put_res2.status_code == 200
    second_get = client.get(
        f"/api/v1/devices/{device_id}/policy",
        headers={"Authorization": f"Bearer {pair['access_token']}"},
    ).json()
    assert len(second_get["web_rules"]) == 2
    assert len(second_get["app_rules"]) == 1
    assert second_get["web_filtering"]["blocked_categories"] == ["adult", "malware_phishing", "social_media"]
    assert second_get["web_filtering"]["youtube_restricted_mode"] == "moderate"


def test_checkin_records_protection_status_and_preserves_empty_body_compat(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair = _pair_device(client, headers, family_id)
    device_id = pair["device_id"]
    device_headers = {"Authorization": f"Bearer {pair['access_token']}"}

    # Older client sends no JSON body
    empty_res = client.post(f"/api/v1/devices/{device_id}/check-in", headers=device_headers)
    assert empty_res.status_code == 200
    assert empty_res.json()["received"] is True

    # Phase 1 client sends protection_status
    rich_res = client.post(
        f"/api/v1/devices/{device_id}/check-in",
        json={
            "protection_status": {
                "web_shield": "active",
                "accessibility": "active",
                "private_dns_conflict": False,
                "private_dns_mode": "automatic",
                "always_on_vpn": False,
                "browser_doh_locked": True,
                "nrpt_active": True,
                "parent_pin_set": True,
            }
        },
        headers=device_headers,
    )
    assert rich_res.status_code == 200

    family = client.get(f"/api/v1/families/{family_id}", headers=headers).json()
    dev = next(d for d in family["devices"] if d["id"] == device_id)
    assert dev["protection_status"]["web_shield"] == "active"
    assert dev["protection_status"]["browser_doh_locked"] is True
    assert dev["protection_status"]["parent_pin_set"] is True
    assert dev["protection_status"]["updated_at"] is not None
