from unittest.mock import AsyncMock, MagicMock, patch

from app.api.v1.updates import _release_cache


def _auth_header(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "upd@example.com", "password": "TestPass123!", "name": "Updater"},
    )
    res = client.post(
        "/api/v1/auth/login",
        data={"username": "upd@example.com", "password": "TestPass123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_checkin_records_device_app_version(client):
    headers = _auth_header(client)
    fam = client.post("/api/v1/families", json={"name": "Ver Family"}, headers=headers).json()
    pair = client.post(
        "/api/v1/devices/pairing-code",
        json={"family_id": fam["id"], "name": "Test PC", "platform": "windows"},
        headers=headers,
    ).json()
    paired = client.post(
        "/api/v1/devices/pair",
        json={"pairing_code": pair["pairing_code"], "device_name": "Test PC"},
    ).json()

    res = client.post(
        f"/api/v1/devices/{paired['device_id']}/check-in",
        headers={
            "Authorization": f"Bearer {paired['access_token']}",
            "X-SproutShield-Version": "v0.1.59",
        },
    )
    assert res.status_code == 200

    fam_detail = client.get(f"/api/v1/families/{fam['id']}", headers=headers).json()
    assert fam_detail["devices"][0]["app_version"] == "0.1.59"


def test_updates_latest_manifest_parses_release_and_checksums(client, monkeypatch):
    _release_cache["data"] = None
    _release_cache["fetched_at"] = 0.0
    monkeypatch.setattr("app.api.v1.updates.settings.min_supported_windows_version", "0.1.50")

    release_json = {
        "tag_name": "v0.1.60",
        "html_url": "https://github.com/jodendaal/sproutshield/releases/tag/v0.1.60",
        "body": "Release notes here",
        "assets": [
            {
                "name": "sproutshield-child-agent-0.1.60-setup.exe",
                "browser_download_url": "https://example.com/setup.exe",
            },
            {
                "name": "app-debug.apk",
                "browser_download_url": "https://example.com/app-debug.apk",
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://example.com/SHA256SUMS.txt",
            },
        ],
    }
    sha = "a" * 64
    sums_text = f"{sha}  sproutshield-child-agent-0.1.60-setup.exe\n"

    mock_rel_resp = MagicMock()
    mock_rel_resp.json.return_value = release_json
    mock_rel_resp.raise_for_status = MagicMock()

    mock_sum_resp = MagicMock()
    mock_sum_resp.is_success = True
    mock_sum_resp.text = sums_text

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.get = AsyncMock(side_effect=[mock_rel_resp, mock_sum_resp])
    mock_client.__aexit__.return_value = False

    with patch("httpx.AsyncClient", return_value=mock_client):
        # Optional update (0.1.55 >= 0.1.50 min, < 0.1.60 latest)
        res = client.get("/api/v1/updates/latest?platform=windows&current_version=0.1.55")
        assert res.status_code == 200
        data = res.json()
        assert data["latest_version"] == "0.1.60"
        assert data["update_available"] is True
        assert data["required"] is False
        assert data["download_url"] == "https://example.com/setup.exe"
        assert data["sha256"] == sha

        # Required update (0.1.40 < 0.1.50 min) — served from cache!
        res2 = client.get("/api/v1/updates/latest?platform=windows&current_version=0.1.40")
        assert res2.status_code == 200
        assert res2.json()["required"] is True
        assert res2.json()["update_available"] is True
