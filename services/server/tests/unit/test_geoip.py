import httpx
from starlette.requests import Request

from app.core.config import Settings
from app.core.geoip import IpGeolocationService, extract_client_ip, geoip_service
from tests.device_auth import pair_test_device


def _make_request(client_host: str = "127.0.0.1", headers: dict[str, str] | None = None) -> Request:
    raw_headers = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/devices/dev-1/location",
        "headers": raw_headers,
        "client": (client_host, 12345),
    }
    return Request(scope)


def test_extract_client_ip_prefers_proxy_headers():
    req = _make_request(
        client_host="10.0.0.5",
        headers={
            "CF-Connecting-IP": "198.51.100.10",
            "X-Forwarded-For": "203.0.113.20, 10.0.0.5",
        },
    )
    assert extract_client_ip(req, trust_proxy_headers=True) == "198.51.100.10"
    assert extract_client_ip(req, trust_proxy_headers=False) == "10.0.0.5"

    req_xff = _make_request(
        client_host="10.0.0.5",
        headers={"X-Forwarded-For": "203.0.113.20, 10.0.0.5"},
    )
    assert extract_client_ip(req_xff, trust_proxy_headers=True) == "203.0.113.20"


def test_service_throttles_per_device_and_caches_per_ip():
    now = [1000.0]
    calls: list[str] = []

    def fake_get(url: str, timeout: float) -> httpx.Response:
        calls.append(url)
        return httpx.Response(200, json={"success": True, "latitude": 51.5074, "longitude": -0.1278})

    cfg = Settings(
        ip_geo_enabled=True,
        ip_geo_min_interval_seconds=1800,
        ip_geo_cache_ttl_seconds=3600,
    )
    svc = IpGeolocationService(config=cfg, clock=lambda: now[0], http_get=fake_get)

    req = _make_request(client_host="8.8.8.8")
    loc1 = svc.resolve_for_request(req, "device-1")
    assert loc1 is not None
    assert loc1.latitude == 51.5074
    assert len(calls) == 1

    # Second call for the same device within 30 minutes is throttled (no lookup).
    now[0] += 60.0
    assert svc.should_lookup_for_device("device-1") is False
    assert svc.resolve_for_request(req, "device-1") is None
    assert len(calls) == 1

    # Different device on the same public IP hits the IP cache (still 1 HTTP call total).
    loc2 = svc.resolve_for_request(req, "device-2")
    assert loc2 is not None
    assert loc2.latitude == 51.5074
    assert len(calls) == 1

    # After the 30-minute device throttle expires (still within 1-hour IP cache),
    # device-1 can refresh using the cached IP result without another HTTP call.
    now[0] += 1800.0
    assert svc.should_lookup_for_device("device-1") is True
    loc3 = svc.resolve_for_request(req, "device-1")
    assert loc3 is not None
    assert len(calls) == 1


def test_lan_ip_uses_cached_public_ip_echo():
    now = [2000.0]
    calls: list[str] = []

    def fake_get(url: str, timeout: float) -> httpx.Response:
        calls.append(url)
        if "ipify" in url:
            return httpx.Response(200, text="8.8.4.4")
        return httpx.Response(200, json={"success": True, "latitude": 37.3861, "longitude": -122.0839})

    cfg = Settings(
        ip_geo_enabled=True,
        ip_geo_min_interval_seconds=600,
        ip_geo_cache_ttl_seconds=3600,
        ip_geo_public_ip_echo_url="https://api.ipify.org",
    )
    svc = IpGeolocationService(config=cfg, clock=lambda: now[0], http_get=fake_get)

    lan_req = _make_request(client_host="192.168.1.42")
    loc1 = svc.resolve_for_request(lan_req, "dev-a")
    assert loc1 is not None
    assert loc1.ip == "8.8.4.4"
    assert loc1.latitude == 37.3861
    assert len(calls) == 2  # 1 ipify + 1 ipwho.is

    # Another LAN device reuses both the cached public IP and cached GeoIP result.
    loc2 = svc.resolve_for_request(lan_req, "dev-b")
    assert loc2 is not None
    assert loc2.ip == "8.8.4.4"
    assert len(calls) == 2


def test_location_endpoint_uses_throttled_server_ip_fallback(client, monkeypatch):
    # Register parent, create family, and pair a Windows device.
    client.post(
        "/api/v1/auth/register",
        json={"email": "geo@example.com", "password": "secure-password", "name": "Geo Parent"},
    )
    login = client.post(
        "/api/v1/auth/login",
        data={"username": "geo@example.com", "password": "secure-password"},
    )
    parent_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    family_id = client.post("/api/v1/families", json={"name": "Geo Family"}, headers=parent_headers).json()["id"]
    paired, key = pair_test_device(client, parent_headers, family_id, name="Kid PC", platform="windows")
    device_id = paired["device_id"]
    loc_path = f"/api/v1/devices/{device_id}/location"

    calls: list[str] = []

    def fake_get(url: str, timeout: float) -> httpx.Response:
        calls.append(url)
        return httpx.Response(200, json={"success": True, "latitude": 52.52, "longitude": 13.405})

    monkeypatch.setattr(geoip_service, "_http_get", fake_get)

    # First 0,0 location report triggers server-side IP lookup.
    res1 = client.post(
        loc_path,
        json={"latitude": 0.0, "longitude": 0.0},
        headers={**key.auth_headers("POST", loc_path, paired["access_token"]), "X-Forwarded-For": "8.8.8.8"},
    )
    assert res1.status_code == 200
    assert res1.json()["source"] == "ipwhois"
    assert len(calls) == 1

    # Second immediate 0,0 report is throttled and does NOT overwrite the stored coordinates.
    res2 = client.post(
        loc_path,
        json={"latitude": 0.0, "longitude": 0.0},
        headers={**key.auth_headers("POST", loc_path, paired["access_token"]), "X-Forwarded-For": "8.8.8.8"},
    )
    assert res2.status_code == 200
    assert res2.json()["source"] == "throttled"
    assert len(calls) == 1

    stored = client.get(loc_path, headers=key.auth_headers("GET", loc_path, paired["access_token"])).json()
    assert stored["latitude"] == 52.52
    assert stored["longitude"] == 13.405
