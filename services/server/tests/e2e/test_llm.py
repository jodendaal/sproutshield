from unittest.mock import AsyncMock, MagicMock, patch


def _auth_header(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "llm@example.com", "password": "TestPass123!", "name": "LLM User"},
    )
    response = client.post(
        "/api/v1/auth/login",
        data={"username": "llm@example.com", "password": "TestPass123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_analyze_endpoint_returns_risk_level(client, monkeypatch):
    headers = _auth_header(client)

    monkeypatch.setattr("app.services.llm.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm.settings.llm_base_url", "http://localhost:4000")
    monkeypatch.setattr("app.services.llm.settings.llm_model", "test-model")
    monkeypatch.setattr("app.services.llm.settings.llm_api_key", "test-key")

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "choices": [{"message": {"content": '{"risk_level": "HIGH", "reasoning": "grooming"}'}}]
    }
    mock_response.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post = AsyncMock(return_value=mock_response)
    mock_client.__aexit__.return_value = False

    with patch("httpx.AsyncClient", return_value=mock_client):
        response = client.post(
            "/api/v1/llm/analyze",
            json={"text": "stranger asks child for photos"},
            headers=headers,
        )

    assert response.status_code == 200
    data = response.json()
    assert data["risk_level"] == "HIGH"
    assert "reasoning" in data


def test_analyze_endpoint_returns_503_when_llm_disabled(client):
    headers = _auth_header(client)
    response = client.post(
        "/api/v1/llm/analyze",
        json={"text": "stranger asks child for photos"},
        headers=headers,
    )
    assert response.status_code == 503


def test_llm_status_and_test_endpoints(client, monkeypatch):
    headers = _auth_header(client)

    # Disabled by default
    res = client.get("/api/v1/llm/status", headers=headers)
    assert res.status_code == 200
    assert res.json() == {"enabled": False, "model": None, "supports_vision": False}

    res = client.post("/api/v1/llm/test", headers=headers)
    assert res.status_code == 503

    # Enabled + reachable
    monkeypatch.setattr("app.api.v1.llm.settings.llm_enabled", True)
    monkeypatch.setattr("app.api.v1.llm.settings.llm_model", "test-model")
    monkeypatch.setattr("app.services.llm.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm.settings.llm_base_url", "http://localhost:4000")
    monkeypatch.setattr("app.services.llm.settings.llm_model", "test-model")
    monkeypatch.setattr("app.services.llm.settings.llm_api_key", "test-key")

    res = client.get("/api/v1/llm/status", headers=headers)
    assert res.status_code == 200
    assert res.json() == {"enabled": True, "model": "test-model", "supports_vision": False}

    mock_response = MagicMock()
    mock_response.json.return_value = {"choices": [{"message": {"content": '{"ok": true}'}}]}
    mock_response.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post = AsyncMock(return_value=mock_response)
    mock_client.__aexit__.return_value = False

    with patch("httpx.AsyncClient", return_value=mock_client):
        res = client.post("/api/v1/llm/test", headers=headers)

    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["model"] == "test-model"
    assert isinstance(body["latency_ms"], int)


def _setup_family_and_device(client, headers):
    fam = client.post("/api/v1/families", json={"name": "Triage Family"}, headers=headers).json()
    pair_req = client.post(
        "/api/v1/devices/pairing-code",
        json={"family_id": fam["id"], "name": "Kid PC", "platform": "windows"},
        headers=headers,
    ).json()
    paired = client.post(
        "/api/v1/devices/pair",
        json={"pairing_code": pair_req["pairing_code"], "device_name": "Kid PC"},
    ).json()
    return fam["id"], paired["device_id"], {"Authorization": f"Bearer {paired['access_token']}"}


def test_device_triage_creates_redacted_alert_and_suppresses_false_positives(client, monkeypatch):
    headers = _auth_header(client)
    family_id, device_id, device_headers = _setup_family_and_device(client, headers)

    # Server LLM disabled -> 503
    res = client.post(
        f"/api/v1/devices/{device_id}/triage",
        json={"text": "secret raw message 12345", "source": "discord"},
        headers=device_headers,
    )
    assert res.status_code == 503

    # Enable server LLM, but policy still has llm_analysis_enabled=False -> 403
    monkeypatch.setattr("app.api.v1.devices.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm.settings.llm_base_url", "http://localhost:4000")
    monkeypatch.setattr("app.services.llm.settings.llm_model", "test-model")
    monkeypatch.setattr("app.services.llm.settings.llm_api_key", "test-key")

    res = client.post(
        f"/api/v1/devices/{device_id}/triage",
        json={"text": "secret raw message 12345", "source": "discord"},
        headers=device_headers,
    )
    assert res.status_code == 403

    # Enable llm_analysis_enabled on device policy
    pol = client.put(
        f"/api/v1/devices/{device_id}/policy",
        json={"version": 1, "ml_settings": {"llm_analysis_enabled": True, "llm_suppress_false_positives": True}},
        headers=headers,
    )
    assert pol.status_code == 200

    # 1. LLM confirms genuine risk -> alert created with redacted summary (no raw text persisted)
    mock_confirm = MagicMock()
    mock_confirm.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": (
                        '{"should_alert": true, "category": "scams", "severity": "high", '
                        '"confidence": 0.94, "parent_summary": "Possible gift-card scam detected in discord."}'
                    )
                }
            }
        ]
    }
    mock_confirm.raise_for_status = MagicMock()
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post = AsyncMock(return_value=mock_confirm)
    mock_client.__aexit__.return_value = False

    with patch("httpx.AsyncClient", return_value=mock_client):
        res = client.post(
            f"/api/v1/devices/{device_id}/triage",
            json={
                "text": "SUPER_SECRET_RAW_MESSAGE_DO_NOT_STORE send gift card codes now",
                "source": "discord",
                "local_category": "scams",
                "local_severity": "review",
                "local_confidence": 0.62,
                "fingerprint": "abcdef0123456789",
            },
            headers=device_headers,
        )

    assert res.status_code == 200
    data = res.json()
    assert data["triaged"] is True
    assert data["alert_created"] is True
    assert data["suppressed"] is False
    assert data["severity"] == "high"
    assert data["category"] == "scams"
    assert data["alert_id"] is not None

    alerts = client.get(f"/api/v1/families/{family_id}/alerts", headers=headers).json()["items"]
    assert len(alerts) == 1
    assert alerts[0]["summary"] == "Possible gift-card scam detected in discord."
    assert alerts[0]["app_name"] == "discord"
    assert alerts[0]["llm_triaged"] is True
    assert "SUPER_SECRET_RAW_MESSAGE_DO_NOT_STORE" not in alerts[0]["summary"]

    # 2. LLM determines false positive -> suppressed, no new alert created
    mock_suppress = MagicMock()
    mock_suppress.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": (
                        '{"should_alert": false, "category": "other", "severity": "low", '
                        '"confidence": 0.12, "parent_summary": "Benign gaming chat."}'
                    )
                }
            }
        ]
    }
    mock_suppress.raise_for_status = MagicMock()
    mock_client.__aenter__.return_value.post = AsyncMock(return_value=mock_suppress)

    with patch("httpx.AsyncClient", return_value=mock_client):
        res = client.post(
            f"/api/v1/devices/{device_id}/triage",
            json={
                "text": "haha I killed the boss in minecraft lol",
                "source": "discord",
                "local_category": "violence",
                "local_severity": "review",
                "local_confidence": 0.65,
            },
            headers=device_headers,
        )

    assert res.status_code == 200
    data = res.json()
    assert data["triaged"] is True
    assert data["alert_created"] is False
    assert data["suppressed"] is True

    alerts = client.get(f"/api/v1/families/{family_id}/alerts", headers=headers).json()["items"]
    assert len(alerts) == 1
