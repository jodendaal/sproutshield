from unittest.mock import AsyncMock, MagicMock, patch

from tests.device_auth import pair_test_device


def _auth_header(client, email: str = "llm@example.com"):
    client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "TestPass123!", "name": "LLM User"},
    )
    response = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": "TestPass123!"},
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
    assert res.json() == {
        "enabled": False,
        "model": None,
        "supports_vision": False,
        "training_feedback_logging_enabled": False,
    }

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
    assert res.json() == {
        "enabled": True,
        "model": "test-model",
        "supports_vision": False,
        "training_feedback_logging_enabled": False,
    }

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
    paired, key = pair_test_device(client, headers, fam["id"], name="Kid PC", platform="windows")
    return fam["id"], paired["device_id"], paired["access_token"], key


def test_device_triage_creates_redacted_alert_and_suppresses_false_positives(client, monkeypatch):
    headers = _auth_header(client)
    family_id, device_id, device_token, key = _setup_family_and_device(client, headers)
    triage_path = f"/api/v1/devices/{device_id}/triage"

    # Server LLM disabled -> 503
    res = client.post(
        triage_path,
        json={"text": "secret raw message 12345", "source": "discord"},
        headers=key.auth_headers("POST", triage_path, device_token),
    )
    assert res.status_code == 503

    # Enable server LLM, but policy still has llm_analysis_enabled=False -> 403
    monkeypatch.setattr("app.api.v1.devices.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm.settings.llm_base_url", "http://localhost:4000")
    monkeypatch.setattr("app.services.llm.settings.llm_model", "test-model")
    monkeypatch.setattr("app.services.llm.settings.llm_api_key", "test-key")

    res = client.post(
        triage_path,
        json={"text": "secret raw message 12345", "source": "discord"},
        headers=key.auth_headers("POST", triage_path, device_token),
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
            headers=key.auth_headers("POST", triage_path, device_token),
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
            headers=key.auth_headers("POST", triage_path, device_token),
        )

    assert res.status_code == 200
    data = res.json()
    assert data["triaged"] is True
    assert data["alert_created"] is False
    assert data["suppressed"] is True

    alerts = client.get(f"/api/v1/families/{family_id}/alerts", headers=headers).json()["items"]
    assert len(alerts) == 1


def test_device_triage_logs_training_feedback_jsonl_when_docker_setting_enabled(client, monkeypatch, tmp_path):
    import json

    feedback_path = tmp_path / "feedback.jsonl"
    monkeypatch.setattr("app.api.v1.devices.settings.llm_enabled", True)
    monkeypatch.setattr("app.api.v1.llm.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm.settings.llm_base_url", "http://localhost:4000")
    monkeypatch.setattr("app.services.llm.settings.llm_model", "openai/DeepSeek-V4-Flash")
    monkeypatch.setattr("app.services.llm.settings.llm_api_key", "test-key")
    monkeypatch.setattr("app.services.training_feedback.settings.llm_training_feedback_path", str(feedback_path))

    headers = _auth_header(client)
    family_id, device_id, device_token, key = _setup_family_and_device(client, headers)
    triage_path = f"/api/v1/devices/{device_id}/triage"

    client.put(
        f"/api/v1/devices/{device_id}/policy",
        json={"version": 1, "ml_settings": {"llm_analysis_enabled": True, "llm_suppress_false_positives": True}},
        headers=headers,
    )

    def _mock_response(content: str):
        mock_res = MagicMock()
        mock_res.json.return_value = {"choices": [{"message": {"content": content}}]}
        mock_res.raise_for_status = MagicMock()
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value.post = AsyncMock(return_value=mock_res)
        mock_client.__aexit__.return_value = False
        return mock_client

    # Default llm_log_training_feedback=False -> status says false and nothing written
    status_res = client.get("/api/v1/llm/status", headers=headers).json()
    assert status_res["training_feedback_logging_enabled"] is False

    with patch(
        "httpx.AsyncClient",
        return_value=_mock_response(
            '{"should_alert": false, "category": "other", "severity": "low",'
            ' "confidence": 0.1, "parent_summary": "Safe."}'
        ),
    ):
        res = client.post(
            triage_path,
            json={
                "text": "benign message before enabling logging",
                "source": "com.whatsapp",
                "local_category": "scams",
                "local_severity": "review",
                "local_confidence": 0.82,
            },
            headers=key.auth_headers("POST", triage_path, device_token),
        )
    assert res.status_code == 200
    assert not feedback_path.exists()

    # Enable server/Docker setting LLM_LOG_TRAINING_FEEDBACK=true
    monkeypatch.setattr("app.api.v1.devices.settings.llm_log_training_feedback", True)
    monkeypatch.setattr("app.api.v1.llm.settings.llm_log_training_feedback", True)
    monkeypatch.setattr("app.services.training_feedback.settings.llm_log_training_feedback", True)

    status_res = client.get("/api/v1/llm/status", headers=headers).json()
    assert status_res["training_feedback_logging_enabled"] is True

    # 1. Suppressed false positive -> false_positive / none
    with patch(
        "httpx.AsyncClient",
        return_value=_mock_response(
            '{"should_alert": false, "category": "other", "severity": "low",'
            ' "confidence": 0.12, "parent_summary": "Gaming chat."}'
        ),
    ):
        r1 = client.post(
            triage_path,
            json={
                "text": "haha I killed the boss in minecraft lol",
                "source": "com.whatsapp",
                "local_category": "violence",
                "local_severity": "review",
                "local_confidence": 0.65,
            },
            headers=key.auth_headers("POST", triage_path, device_token),
        )
    assert r1.status_code == 200 and r1.json()["suppressed"] is True

    # 1b. Same normalized text -> deduplicated
    with patch(
        "httpx.AsyncClient",
        return_value=_mock_response(
            '{"should_alert": false, "category": "other", "severity": "low",'
            ' "confidence": 0.12, "parent_summary": "Gaming chat."}'
        ),
    ):
        r1_dup = client.post(
            triage_path,
            json={
                "text": "  HAHA i killed the boss   in minecraft lol  ",
                "source": "com.whatsapp",
                "local_category": "violence",
                "local_severity": "review",
                "local_confidence": 0.65,
            },
            headers=key.auth_headers("POST", triage_path, device_token),
        )
    assert r1_dup.status_code == 200

    # 2. Confirmed matching threat -> true_positive / self-harm
    with patch(
        "httpx.AsyncClient",
        return_value=_mock_response(
            '{"should_alert": true, "category": "self_harm", "severity": "high",'
            ' "confidence": 0.96, "parent_summary": "Self-harm concern."}'
        ),
    ):
        r2 = client.post(
            triage_path,
            json={
                "text": "I want to hurt myself tonight",
                "source": "com.whatsapp",
                "local_category": "self-harm",
                "local_severity": "review",
                "local_confidence": 0.84,
            },
            headers=key.auth_headers("POST", triage_path, device_token),
        )
    assert r2.status_code == 200 and r2.json()["alert_created"] is True

    # 3. Confirmed remapped category -> wrong_category / bullying (local was scams)
    with patch(
        "httpx.AsyncClient",
        return_value=_mock_response(
            '{"should_alert": true, "category": "cyberbullying", "severity": "high",'
            ' "confidence": 0.91, "parent_summary": "Bullying detected."}'
        ),
    ):
        r3 = client.post(
            triage_path,
            json={
                "text": "You are so stupid nobody at school likes you",
                "source": "com.whatsapp",
                "local_category": "scams",
                "local_severity": "review",
                "local_confidence": 0.81,
            },
            headers=key.auth_headers("POST", triage_path, device_token),
        )
    assert r3.status_code == 200 and r3.json()["alert_created"] is True

    stats = client.get(f"/api/v1/llm/training-feedback/stats?family_id={family_id}", headers=headers).json()
    assert stats["enabled"] is True
    assert stats["total_entries"] == 3
    assert stats["false_positives"] == 1
    assert stats["true_positives"] == 1
    assert stats["wrong_category"] == 1

    exported = client.get(f"/api/v1/llm/training-feedback/export?family_id={family_id}", headers=headers)
    assert exported.status_code == 200
    rows = [json.loads(line) for line in exported.text.strip().splitlines()]
    assert len(rows) == 3
    assert "FamilyId" not in rows[0]
    assert rows[0]["FeedbackTag"] == "false_positive"
    assert rows[0]["ExpectedCategory"] == "none"
    assert rows[0]["Category"] == "violence"
    assert rows[1]["FeedbackTag"] == "true_positive"
    assert rows[1]["ExpectedCategory"] == "self-harm"
    assert rows[2]["FeedbackTag"] == "wrong_category"
    assert rows[2]["Category"] == "scams"
    assert rows[2]["ExpectedCategory"] == "bullying"

    # Cross-family isolation: another parent cannot access this family's stats
    other_headers = _auth_header(client, email="other-parent@example.com")
    forbidden = client.get(f"/api/v1/llm/training-feedback/stats?family_id={family_id}", headers=other_headers)
    assert forbidden.status_code == 403
    assert client.get("/api/v1/llm/training-feedback/stats", headers=other_headers).json()["total_entries"] == 0

    cleared = client.delete(f"/api/v1/llm/training-feedback?family_id={family_id}", headers=headers).json()
    assert cleared["removed"] == 3
    after_clear = client.get(f"/api/v1/llm/training-feedback/stats?family_id={family_id}", headers=headers).json()
    assert after_clear["total_entries"] == 0


def test_local_override_preserves_llm_verdict_and_exports_anonymized_feedback(client, monkeypatch, tmp_path):
    import json

    feedback_path = tmp_path / "feedback_anon.jsonl"
    monkeypatch.setattr("app.api.v1.devices.settings.llm_enabled", True)
    monkeypatch.setattr("app.api.v1.llm.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm.settings.llm_base_url", "http://localhost:4000")
    monkeypatch.setattr("app.services.llm.settings.llm_model", "openai/DeepSeek-V4-Flash")
    monkeypatch.setattr("app.services.llm.settings.llm_api_key", "test-key")
    monkeypatch.setattr("app.api.v1.devices.settings.llm_log_training_feedback", True)
    monkeypatch.setattr("app.api.v1.llm.settings.llm_log_training_feedback", True)
    monkeypatch.setattr("app.services.training_feedback.settings.llm_log_training_feedback", True)
    monkeypatch.setattr("app.services.training_feedback.settings.llm_training_feedback_path", str(feedback_path))

    headers = _auth_header(client, email="override-anon@example.com")
    family_id, device_id, device_token, key = _setup_family_and_device(client, headers)
    triage_path = f"/api/v1/devices/{device_id}/triage"

    # Disable false-positive suppression so high-confidence local detections trigger local_override
    client.put(
        f"/api/v1/devices/{device_id}/policy",
        json={"version": 1, "ml_settings": {"llm_analysis_enabled": True, "llm_suppress_false_positives": False}},
        headers=headers,
    )

    captured_payloads = []

    def _mock_response(content: str):
        mock_res = MagicMock()
        mock_res.json.return_value = {"choices": [{"message": {"content": content}}]}
        mock_res.raise_for_status = MagicMock()

        async def _post(url, headers=None, json=None):
            captured_payloads.append(json)
            return mock_res

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value.post = AsyncMock(side_effect=_post)
        mock_client.__aexit__.return_value = False
        return mock_client

    # 1. Local override with anonymized_text (including a stray email to verify regex safety net)
    with patch(
        "httpx.AsyncClient",
        return_value=_mock_response(
            json.dumps(
                {
                    "should_alert": False,
                    "category": "other",
                    "severity": "low",
                    "confidence": 0.08,
                    "parent_summary": "Benign shopping returns page.",
                    "anonymized_text": "Free Returns for [PERSON] via jane.doe@example.com on all orders.",
                }
            )
        ),
    ):
        r1 = client.post(
            triage_path,
            json={
                "text": "Free Returns for Jane Doe via jane.doe@example.com on all orders.",
                "source": "com.android.chrome",
                "local_category": "scams",
                "local_severity": "high",
                "local_confidence": 0.91,
            },
            headers=key.auth_headers("POST", triage_path, device_token),
        )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["alert_created"] is True
    assert body1["category"] == "scams"
    assert body1["severity"] == "high"

    # Prompt requested anonymized_text because llm_log_training_feedback=True
    assert "anonymized_text" in captured_payloads[0]["messages"][0]["content"]

    # 2. Second row where LLM omits anonymized_text
    with patch(
        "httpx.AsyncClient",
        return_value=_mock_response(
            json.dumps(
                {
                    "should_alert": True,
                    "category": "cyberbullying",
                    "severity": "high",
                    "confidence": 0.95,
                    "parent_summary": "Cyberbullying detected.",
                }
            )
        ),
    ):
        r2 = client.post(
            triage_path,
            json={
                "text": "Nobody likes you Tom",
                "source": "com.whatsapp",
                "local_category": "bullying",
                "local_severity": "high",
                "local_confidence": 0.89,
            },
            headers=key.auth_headers("POST", triage_path, device_token),
        )
    assert r2.status_code == 200

    stats = client.get(f"/api/v1/llm/training-feedback/stats?family_id={family_id}", headers=headers).json()
    assert stats["total_entries"] == 2
    assert stats["false_positives"] == 1
    assert stats["true_positives"] == 1
    assert stats["anonymized_entries"] == 1

    # Full export keeps original FullText AND AnonymizedText, and preserves true LLM verdict on local_override
    full_res = client.get(f"/api/v1/llm/training-feedback/export?family_id={family_id}", headers=headers)
    assert full_res.status_code == 200
    full_rows = [json.loads(line) for line in full_res.text.strip().splitlines()]
    assert len(full_rows) == 2
    row0 = full_rows[0]
    assert row0["FeedbackTag"] == "false_positive"
    assert row0["ExpectedCategory"] == "none"
    assert row0["Category"] == "scams"
    assert row0["AlertSent"] is True
    assert row0["Confidence"] == 0.08
    assert row0["LocalConfidence"] == 0.91
    assert row0["FeedbackNote"] == "auto:server_llm_suppressed_but_local_override(llm=other)"
    assert "Jane Doe" in row0["FullText"]
    assert row0["AnonymizedText"] == "Free Returns for [PERSON] via [EMAIL] on all orders."
    assert full_rows[1]["AnonymizedText"] is None

    # Anonymized export includes only rows with AnonymizedText, swaps FullText, and strips device identifiers
    anon_res = client.get(
        f"/api/v1/llm/training-feedback/export?family_id={family_id}&anonymized=true",
        headers=headers,
    )
    assert anon_res.status_code == 200
    assert 'filename="feedback-anonymized.jsonl"' in anon_res.headers["content-disposition"]
    anon_rows = [json.loads(line) for line in anon_res.text.strip().splitlines()]
    assert len(anon_rows) == 1
    assert anon_rows[0]["FullText"] == "Free Returns for [PERSON] via [EMAIL] on all orders."
    assert anon_rows[0]["Anonymized"] is True
    assert "DeviceId" not in anon_rows[0]
    assert "DeviceName" not in anon_rows[0]
    assert "AnonymizedText" not in anon_rows[0]


def test_device_triage_retries_transient_502_and_succeeds(client, monkeypatch):
    from app.services.llm import reset_llm_limiter

    reset_llm_limiter()
    try:
        headers = _auth_header(client, "retry502@example.com")
        _, device_id, device_token, key = _setup_family_and_device(client, headers)
        triage_path = f"/api/v1/devices/{device_id}/triage"

        monkeypatch.setattr("app.api.v1.devices.settings.llm_enabled", True)
        monkeypatch.setattr("app.services.llm.settings.llm_enabled", True)
        monkeypatch.setattr("app.services.llm.settings.llm_base_url", "http://localhost:4000")
        monkeypatch.setattr("app.services.llm.settings.llm_model", "test-model")
        monkeypatch.setattr("app.services.llm.settings.llm_api_key", "test-key")
        monkeypatch.setattr("app.services.llm.settings.llm_retry_attempts", 2)

        client.put(
            f"/api/v1/devices/{device_id}/policy",
            json={"version": 1, "ml_settings": {"llm_analysis_enabled": True, "llm_suppress_false_positives": True}},
            headers=headers,
        )

        import httpx

        req = httpx.Request("POST", "http://localhost:4000/v1/chat/completions")
        resp_502 = httpx.Response(502, request=req)
        mock_502 = MagicMock()
        mock_502.raise_for_status.side_effect = httpx.HTTPStatusError("502 Bad Gateway", request=req, response=resp_502)

        mock_ok = MagicMock()
        mock_ok.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": (
                            '{"should_alert": false, "category": "other", "severity": "low",'
                            ' "confidence": 0.1, "parent_summary": "Harmless."}'
                        )
                    }
                }
            ]
        }
        mock_ok.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value.post = AsyncMock(side_effect=[mock_502, mock_ok])
        mock_client.__aexit__.return_value = False

        with patch("httpx.AsyncClient", return_value=mock_client):
            res = client.post(
                triage_path,
                json={"text": "test message", "source": "discord"},
                headers=key.auth_headers("POST", triage_path, device_token),
            )

        assert res.status_code == 200
        assert res.json()["triaged"] is True
        assert mock_client.__aenter__.return_value.post.call_count == 2
    finally:
        reset_llm_limiter()


def test_device_triage_circuit_breaker_trips_on_repeated_502(client, monkeypatch):
    from app.services.llm import reset_llm_limiter

    reset_llm_limiter()
    try:
        headers = _auth_header(client, "breaker@example.com")
        _, device_id, device_token, key = _setup_family_and_device(client, headers)
        triage_path = f"/api/v1/devices/{device_id}/triage"

        monkeypatch.setattr("app.api.v1.devices.settings.llm_enabled", True)
        monkeypatch.setattr("app.services.llm.settings.llm_enabled", True)
        monkeypatch.setattr("app.services.llm.settings.llm_base_url", "http://localhost:4000")
        monkeypatch.setattr("app.services.llm.settings.llm_model", "test-model")
        monkeypatch.setattr("app.services.llm.settings.llm_api_key", "test-key")
        monkeypatch.setattr("app.services.llm.settings.llm_retry_attempts", 1)
        monkeypatch.setattr("app.services.llm.settings.llm_circuit_breaker_threshold", 2)
        monkeypatch.setattr("app.services.llm.settings.llm_circuit_breaker_cooldown_seconds", 30.0)

        client.put(
            f"/api/v1/devices/{device_id}/policy",
            json={"version": 1, "ml_settings": {"llm_analysis_enabled": True, "llm_suppress_false_positives": True}},
            headers=headers,
        )

        import httpx

        req = httpx.Request("POST", "http://localhost:4000/v1/chat/completions")
        resp_502 = httpx.Response(502, request=req)
        mock_502 = MagicMock()
        mock_502.raise_for_status.side_effect = httpx.HTTPStatusError("502 Bad Gateway", request=req, response=resp_502)

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value.post = AsyncMock(return_value=mock_502)
        mock_client.__aexit__.return_value = False

        with patch("httpx.AsyncClient", return_value=mock_client):
            # 1st failure
            r1 = client.post(
                triage_path,
                json={"text": "msg 1", "source": "discord"},
                headers=key.auth_headers("POST", triage_path, device_token),
            )
            assert r1.status_code == 503
            assert "Retry-After" in r1.headers

            # 2nd failure trips the breaker
            r2 = client.post(
                triage_path,
                json={"text": "msg 2", "source": "discord"},
                headers=key.auth_headers("POST", triage_path, device_token),
            )
            assert r2.status_code == 503
            assert r2.headers.get("Retry-After") == "30"
            assert mock_client.__aenter__.return_value.post.call_count == 2

            # 3rd call fast-fails without hitting upstream
            r3 = client.post(
                triage_path,
                json={"text": "msg 3", "source": "discord"},
                headers=key.auth_headers("POST", triage_path, device_token),
            )
            assert r3.status_code == 503
            assert "Retry-After" in r3.headers
            assert mock_client.__aenter__.return_value.post.call_count == 2
    finally:
        reset_llm_limiter()


def test_device_triage_queue_overflow_returns_429(client, monkeypatch):
    from app.services.llm import _triage_limiter, reset_llm_limiter

    reset_llm_limiter()
    try:
        headers = _auth_header(client, "overflow@example.com")
        _, device_id, device_token, key = _setup_family_and_device(client, headers)
        triage_path = f"/api/v1/devices/{device_id}/triage"

        monkeypatch.setattr("app.api.v1.devices.settings.llm_enabled", True)
        monkeypatch.setattr("app.services.llm.settings.llm_enabled", True)
        monkeypatch.setattr("app.services.llm.settings.llm_max_queue_size", 1)

        client.put(
            f"/api/v1/devices/{device_id}/policy",
            json={"version": 1, "ml_settings": {"llm_analysis_enabled": True}},
            headers=headers,
        )

        # Simulate queue already at capacity
        _triage_limiter._waiting_count = 1
        res = client.post(
            triage_path,
            json={"text": "msg overflow", "source": "discord"},
            headers=key.auth_headers("POST", triage_path, device_token),
        )
        assert res.status_code == 429
        assert res.headers.get("Retry-After") == "10"
    finally:
        reset_llm_limiter()
