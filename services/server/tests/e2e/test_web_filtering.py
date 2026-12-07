from tests.device_auth import pair_test_device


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
    return pair_test_device(
        client,
        headers,
        family_id,
        name=name,
        platform=platform,
        child_user_id=child_user_id,
    )


def test_role_based_default_web_filtering_on_pair(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)

    child = _add_member(client, headers, family_id, "Sam", "child")
    elder = _add_member(client, headers, family_id, "Gran", "elder")

    child_pair, child_key = _pair_device(client, headers, family_id, "Sam Phone", child_user_id=child["user_id"])
    elder_pair, elder_key = _pair_device(
        client, headers, family_id, "Gran PC", platform="windows", child_user_id=elder["user_id"]
    )

    child_path = f"/api/v1/devices/{child_pair['device_id']}/policy"
    child_policy = client.get(
        child_path,
        headers=child_key.auth_headers("GET", child_path, child_pair["access_token"]),
    ).json()
    assert child_policy["web_filtering"]["enabled"] is True
    assert child_policy["web_filtering"]["dns_profile"] == "family"
    assert child_policy["web_filtering"]["safesearch_enabled"] is True
    assert child_policy["web_filtering"]["youtube_restricted_mode"] == "off"
    assert child_policy["web_filtering"]["block_doh_bypass"] is True

    elder_path = f"/api/v1/devices/{elder_pair['device_id']}/policy"
    elder_policy = client.get(
        elder_path,
        headers=elder_key.auth_headers("GET", elder_path, elder_pair["access_token"]),
    ).json()
    assert elder_policy["web_filtering"]["dns_profile"] == "malware"
    assert elder_policy["web_filtering"]["safesearch_enabled"] is False
    assert elder_policy["ml_settings"]["show_scam_warning_banner"] is True


def test_assigning_elder_updates_pristine_policy_without_clobbering_custom(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    elder = _add_member(client, headers, family_id, "Granddad", "elder")

    pair, _ = _pair_device(client, headers, family_id, "Desktop")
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
    pair_round, key_round = _pair_device(client, headers, family_id)
    device_id = pair_round["device_id"]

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
        headers=key_round.auth_headers("GET", f"/api/v1/devices/{device_id}/policy", pair_round["access_token"]),
    ).json()
    assert len(second_get["web_rules"]) == 2
    assert len(second_get["app_rules"]) == 1
    assert second_get["web_filtering"]["blocked_categories"] == ["adult", "malware_phishing", "social_media"]
    assert second_get["web_filtering"]["youtube_restricted_mode"] == "moderate"


def test_checkin_records_protection_status_and_preserves_empty_body_compat(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)
    pair, key = _pair_device(client, headers, family_id)
    device_id = pair["device_id"]
    checkin_path = f"/api/v1/devices/{device_id}/check-in"

    # Older client sends no JSON body
    empty_res = client.post(checkin_path, headers=key.auth_headers("POST", checkin_path, pair["access_token"]))
    assert empty_res.status_code == 200
    assert empty_res.json()["received"] is True

    # Phase 1 client sends protection_status
    rich_res = client.post(
        checkin_path,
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
        headers=key.auth_headers("POST", checkin_path, pair["access_token"]),
    )
    assert rich_res.status_code == 200

    family = client.get(f"/api/v1/families/{family_id}", headers=headers).json()
    dev = next(d for d in family["devices"] if d["id"] == device_id)
    assert dev["protection_status"]["web_shield"] == "active"
    assert dev["protection_status"]["browser_doh_locked"] is True
    assert dev["protection_status"]["parent_pin_set"] is True
    assert dev["protection_status"]["updated_at"] is not None


def test_shared_policy_profile_inheritance_and_device_overrides(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)

    # Default starter profiles are seeded lazily.
    profiles_res = client.get(f"/api/v1/families/{family_id}/profiles", headers=headers)
    assert profiles_res.status_code == 200
    profiles = profiles_res.json()
    kids_profile = next(p for p in profiles if p["name"] == "Kids")

    # Pair two devices across platforms and attach both to the Kids profile.
    win_pair, win_key = _pair_device(client, headers, family_id, "Kid PC", platform="windows")
    and_pair, and_key = _pair_device(client, headers, family_id, "Kid Tablet", platform="android")

    for pair in (win_pair, and_pair):
        assign_res = client.put(
            f"/api/v1/devices/{pair['device_id']}/profile",
            json={"policy_profile_id": kids_profile["id"]},
            headers=headers,
        )
        assert assign_res.status_code == 200

    # Update Kids profile -> both devices immediately inherit shared web rules & DNS level, with bumped version.
    update_res = client.put(
        f"/api/v1/families/{family_id}/profiles/{kids_profile['id']}",
        json={
            "web_filtering": {
                "enabled": True,
                "dns_profile": "family",
                "blocked_categories": ["adult", "malware_phishing", "gaming"],
                "safesearch_enabled": True,
                "youtube_restricted_mode": "strict",
                "block_doh_bypass": True,
                "friendly_block_alerts": True,
            },
            "web_rules": [
                {"host": "roblox.com", "action": "block"},
                {"host": "bbc.co.uk", "action": "block"},
            ],
        },
        headers=headers,
    )
    assert update_res.status_code == 200
    assert update_res.json()["device_count"] == 2

    # Add a device-specific app block and web override (allow bbc.co.uk) on the Windows PC only.
    win_parent_before = client.get(f"/api/v1/devices/{win_pair['device_id']}/policy/parent", headers=headers).json()
    assert win_parent_before["rules"] == []  # Shared profile rules are NOT leaked into device overrides
    win_parent_before["rules"] = [
        {"type": "app", "action": "block", "target": "discord.exe", "details": {}},
        {"type": "web", "action": "allow", "target": "bbc.co.uk", "details": {}},
    ]
    put_override = client.put(
        f"/api/v1/devices/{win_pair['device_id']}/policy",
        json=win_parent_before,
        headers=headers,
    )
    assert put_override.status_code == 200

    # Windows agent receives merged rules: app block + roblox.com block + bbc.co.uk override allow.
    win_policy_path = f"/api/v1/devices/{win_pair['device_id']}/policy"
    win_agent_policy = client.get(
        win_policy_path,
        headers=win_key.auth_headers("GET", win_policy_path, win_pair["access_token"]),
    ).json()
    assert win_agent_policy["web_filtering"]["youtube_restricted_mode"] == "strict"
    assert len(win_agent_policy["app_rules"]) == 1
    win_web = {r["host"]: r["action"] for r in win_agent_policy["web_rules"]}
    assert win_web == {"roblox.com": "block", "bbc.co.uk": "allow"}

    # Android agent still gets profile's block for both roblox.com and bbc.co.uk and NO Windows app rule.
    and_policy_path = f"/api/v1/devices/{and_pair['device_id']}/policy"
    and_agent_policy = client.get(
        and_policy_path,
        headers=and_key.auth_headers("GET", and_policy_path, and_pair["access_token"]),
    ).json()
    assert and_agent_policy["app_rules"] == []
    and_web = {r["host"]: r["action"] for r in and_agent_policy["web_rules"]}
    assert and_web == {"roblox.com": "block", "bbc.co.uk": "block"}

    # Deleting the profile preserves active protection on the unlinked devices.
    del_res = client.delete(f"/api/v1/families/{family_id}/profiles/{kids_profile['id']}", headers=headers)
    assert del_res.status_code == 204
    and_after = client.get(
        and_policy_path,
        headers=and_key.auth_headers("GET", and_policy_path, and_pair["access_token"]),
    ).json()
    assert {r["host"]: r["action"] for r in and_after["web_rules"]} == {"roblox.com": "block", "bbc.co.uk": "block"}
    assert and_after["web_filtering"]["youtube_restricted_mode"] == "strict"


def test_local_dns_server_profile_device_override_and_validation(client):
    headers = _auth_header(client)
    family_id = _create_family(client, headers)

    child = _add_member(client, headers, family_id, "Sam", "child")
    profiles = client.get(f"/api/v1/families/{family_id}/profiles", headers=headers).json()
    kids_profile = next(p for p in profiles if "kids" in p["name"].lower())

    pair, key = _pair_device(
        client,
        headers,
        family_id,
        "Living Room PC",
        platform="windows",
        child_user_id=child["user_id"],
    )
    assign_res = client.put(
        f"/api/v1/devices/{pair['device_id']}/profile",
        json={"policy_profile_id": kids_profile["id"]},
        headers=headers,
    )
    assert assign_res.status_code == 200

    # Set Pi-hole IP on the shared Kids profile
    prof_res = client.put(
        f"/api/v1/families/{family_id}/profiles/{kids_profile['id']}",
        json={
            "web_filtering": {
                "enabled": True,
                "dns_profile": "family",
                "blocked_categories": ["adult", "malware_phishing"],
                "safesearch_enabled": True,
                "youtube_restricted_mode": "off",
                "block_doh_bypass": True,
                "friendly_block_alerts": True,
                "local_dns_server": "192.168.1.10",
            },
            "web_rules": [],
        },
        headers=headers,
    )
    assert prof_res.status_code == 200
    assert prof_res.json()["web_filtering"]["local_dns_server"] == "192.168.1.10"

    agent_policy_path = f"/api/v1/devices/{pair['device_id']}/policy"
    agent_policy = client.get(
        agent_policy_path,
        headers=key.auth_headers("GET", agent_policy_path, pair["access_token"]),
    ).json()
    assert agent_policy["web_filtering"]["local_dns_server"] == "192.168.1.10"

    # Per-device override can replace or clear local_dns_server
    parent_policy = client.get(f"/api/v1/devices/{pair['device_id']}/policy/parent", headers=headers).json()
    parent_policy["override_shared_web_filtering"] = True
    parent_policy["web_filtering"]["local_dns_server"] = "192.168.1.50"
    override_res = client.put(f"/api/v1/devices/{pair['device_id']}/policy", json=parent_policy, headers=headers)
    assert override_res.status_code == 200
    assert "version" in override_res.json()

    updated_parent_policy = client.get(f"/api/v1/devices/{pair['device_id']}/policy/parent", headers=headers).json()
    assert updated_parent_policy["web_filtering"]["local_dns_server"] == "192.168.1.50"

    updated_agent_policy = client.get(
        agent_policy_path,
        headers=key.auth_headers("GET", agent_policy_path, pair["access_token"]),
    ).json()
    assert updated_agent_policy["web_filtering"]["local_dns_server"] == "192.168.1.50"

    # Loopback address must be rejected with 422
    parent_policy["web_filtering"]["local_dns_server"] = "127.0.0.1"
    bad_res = client.put(f"/api/v1/devices/{pair['device_id']}/policy", json=parent_policy, headers=headers)
    assert bad_res.status_code == 422
