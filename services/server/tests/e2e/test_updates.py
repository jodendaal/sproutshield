from unittest.mock import AsyncMock, MagicMock, patch

from app.api.v1.updates import _release_cache
from tests.device_auth import pair_test_device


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
    paired, key = pair_test_device(client, headers, fam["id"], name="Test PC", platform="windows")

    path = f"/api/v1/devices/{paired['device_id']}/check-in"
    res = client.post(
        path,
        headers={
            **key.auth_headers("POST", path, paired["access_token"]),
            "X-SproutShield-Version": "v0.1.59",
        },
    )
    assert res.status_code == 200

    fam_detail = client.get(f"/api/v1/families/{fam['id']}", headers=headers).json()
    assert fam_detail["devices"][0]["app_version"] == "0.1.59"


def test_updates_latest_manifest_parses_release_and_checksums(client, monkeypatch):
    _release_cache["data"] = None
    _release_cache["fetched_at"] = 0.0
    _release_cache["etag"] = None
    monkeypatch.setattr("app.api.v1.updates.settings.min_supported_windows_version", "0.1.50")

    release_json = {
        "tag_name": "v0.1.60",
        "html_url": "https://github.com/sproutshield/sproutshield/releases/tag/v0.1.60",
        "body": "Release notes here",
        "assets": [
            {
                "name": "sproutshield-child-agent-0.1.60-setup.exe",
                "browser_download_url": "https://example.com/setup.exe",
            },
            {
                "name": "sproutshield-android.apk",
                "browser_download_url": "https://example.com/sproutshield-android.apk",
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
    mock_rel_resp.status_code = 200
    mock_rel_resp.headers = {"etag": '"v0.1.60-etag"'}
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
        assert res.headers.get("cache-control") == "no-store"
        data = res.json()
        assert data["latest_version"] == "0.1.60"
        assert data["update_available"] is True
        assert data["required"] is False
        assert data["download_url"] == "https://example.com/setup.exe"
        assert data["sha256"] == sha

        # Required update (0.1.40 < 0.1.50 min) — served from cache!
        res2 = client.get("/api/v1/updates/latest?platform=windows&current_version=0.1.40")
        assert res2.status_code == 200
        assert res2.headers.get("cache-control") == "no-store"
        assert res2.json()["required"] is True
        assert res2.json()["update_available"] is True


def test_updates_latest_refresh_bypasses_ttl_and_sends_etag(client):
    _release_cache["data"] = None
    _release_cache["fetched_at"] = 0.0
    _release_cache["etag"] = None

    sha_old = "a" * 64
    sha_new = "b" * 64
    old_release = {
        "tag_name": "v0.2.23",
        "html_url": "https://github.com/sproutshield/sproutshield/releases/tag/v0.2.23",
        "body": "Old release",
        "assets": [
            {
                "name": "sproutshield-android.apk",
                "browser_download_url": "https://example.com/v0.2.23/sproutshield-android.apk",
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://example.com/v0.2.23/SHA256SUMS.txt",
            },
        ],
    }
    new_release = {
        "tag_name": "v0.2.24",
        "html_url": "https://github.com/sproutshield/sproutshield/releases/tag/v0.2.24",
        "body": "New release",
        "assets": [
            {
                "name": "sproutshield-android.apk",
                "browser_download_url": "https://example.com/v0.2.24/sproutshield-android.apk",
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://example.com/v0.2.24/SHA256SUMS.txt",
            },
        ],
    }

    rel_old_resp = MagicMock()
    rel_old_resp.status_code = 200
    rel_old_resp.headers = {"etag": '"etag-0223"'}
    rel_old_resp.json.return_value = old_release
    rel_old_resp.raise_for_status = MagicMock()

    sum_old_resp = MagicMock()
    sum_old_resp.is_success = True
    sum_old_resp.text = f"{sha_old}  sproutshield-android.apk\n"

    rel_new_resp = MagicMock()
    rel_new_resp.status_code = 200
    rel_new_resp.headers = {"etag": '"etag-0224"'}
    rel_new_resp.json.return_value = new_release
    rel_new_resp.raise_for_status = MagicMock()

    sum_new_resp = MagicMock()
    sum_new_resp.is_success = True
    sum_new_resp.text = f"{sha_new}  sproutshield-android.apk\n"

    mock_get = AsyncMock(side_effect=[rel_old_resp, sum_old_resp, rel_new_resp, sum_new_resp])
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.get = mock_get
    mock_client.__aexit__.return_value = False

    with patch("httpx.AsyncClient", return_value=mock_client):
        res1 = client.get("/api/v1/updates/latest?platform=android&current_version=0.2.22")
        assert res1.status_code == 200
        assert res1.json()["latest_version"] == "0.2.23"

        # Without refresh=true, cache serves v0.2.23 without hitting GitHub
        res_cached = client.get("/api/v1/updates/latest?platform=android&current_version=0.2.22")
        assert res_cached.status_code == 200
        assert res_cached.json()["latest_version"] == "0.2.23"
        assert mock_get.call_count == 2

        # With refresh=true, cache is bypassed and If-None-Match is sent
        res_refreshed = client.get(
            "/api/v1/updates/latest?platform=android&current_version=0.2.22&refresh=true"
        )
        assert res_refreshed.status_code == 200
        data = res_refreshed.json()
        assert data["latest_version"] == "0.2.24"
        assert data["download_url"] == "https://example.com/v0.2.24/sproutshield-android.apk"
        assert data["sha256"] == sha_new
        assert mock_get.call_count == 4
        refresh_call_headers = mock_get.call_args_list[2].kwargs["headers"]
        assert refresh_call_headers["If-None-Match"] == '"etag-0223"'


def test_updates_latest_refresh_handles_304_not_modified(client):
    _release_cache["data"] = None
    _release_cache["fetched_at"] = 0.0
    _release_cache["etag"] = None

    sha = "c" * 64
    release_json = {
        "tag_name": "v0.2.24",
        "html_url": "https://github.com/sproutshield/sproutshield/releases/tag/v0.2.24",
        "body": "Latest",
        "assets": [
            {
                "name": "sproutshield-android.apk",
                "browser_download_url": "https://example.com/v0.2.24/sproutshield-android.apk",
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://example.com/v0.2.24/SHA256SUMS.txt",
            },
        ],
    }

    rel_resp = MagicMock()
    rel_resp.status_code = 200
    rel_resp.headers = {"etag": '"etag-0224"'}
    rel_resp.json.return_value = release_json
    rel_resp.raise_for_status = MagicMock()

    sum_resp = MagicMock()
    sum_resp.is_success = True
    sum_resp.text = f"{sha}  sproutshield-android.apk\n"

    not_modified_resp = MagicMock()
    not_modified_resp.status_code = 304
    not_modified_resp.headers = {}

    mock_get = AsyncMock(side_effect=[rel_resp, sum_resp, not_modified_resp])
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.get = mock_get
    mock_client.__aexit__.return_value = False

    with patch("httpx.AsyncClient", return_value=mock_client):
        res1 = client.get("/api/v1/updates/latest?platform=android&current_version=0.2.23")
        assert res1.status_code == 200
        assert res1.json()["latest_version"] == "0.2.24"

        res2 = client.get(
            "/api/v1/updates/latest?platform=android&current_version=0.2.23&refresh=true"
        )
        assert res2.status_code == 200
        assert res2.json()["latest_version"] == "0.2.24"
        assert res2.json()["sha256"] == sha
        # Only 1 extra GET (the conditional release check); SHA256SUMS.txt was not re-fetched
        assert mock_get.call_count == 3
