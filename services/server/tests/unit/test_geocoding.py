import httpx
import pytest

from app.core.config import Settings
from app.services.geocoding import (
    GeocodingDisabledError,
    GeocodingService,
    GeocodingUnavailableError,
    geocoding_service,
)


class _FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_response(status_code: int, json_data: object) -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        json=json_data,
        request=httpx.Request("GET", "https://nominatim.openstreetmap.org/search"),
    )


def test_direct_coordinate_query_bypasses_network():
    called = 0

    def fake_get(url, params, headers, timeout):
        nonlocal called
        called += 1
        return _make_response(200, [])

    service = GeocodingService(config=Settings(), http_get=fake_get)
    results = service.search("51.43420, -0.50850")

    assert called == 0
    assert len(results) == 1
    assert results[0].latitude == pytest.approx(51.43420)
    assert results[0].longitude == pytest.approx(-0.50850)
    assert "51.43420" in results[0].name


def test_nominatim_parsing_skips_malformed_and_sets_user_agent():
    captured_headers: dict[str, str] = {}

    def fake_get(url, params, headers, timeout):
        captured_headers.update(headers)
        return _make_response(
            200,
            [
                {
                    "name": "Staines-upon-Thames",
                    "display_name": "Staines-upon-Thames, Spelthorne, Surrey, England, United Kingdom",
                    "lat": "51.4342",
                    "lon": "-0.5085",
                },
                {
                    "name": "",
                    "display_name": "Ashford, Surrey, England",
                    "lat": "51.4366",
                    "lon": "-0.4663",
                },
                {
                    "name": "Invalid",
                    "display_name": "Out of bounds",
                    "lat": "99.0",
                    "lon": "0.0",
                },
                {
                    "name": "Missing",
                    "display_name": "Missing coords",
                },
            ],
        )

    service = GeocodingService(config=Settings(), http_get=fake_get)
    results = service.search("Staines", limit=5)

    assert captured_headers["User-Agent"].startswith("SproutShield/")
    assert len(results) == 2
    assert results[0].name == "Staines-upon-Thames"
    assert results[0].latitude == pytest.approx(51.4342)
    assert results[0].longitude == pytest.approx(-0.5085)
    assert results[1].name == "Ashford"
    assert results[1].display_name == "Ashford, Surrey, England"


def test_ttl_caching_avoids_duplicate_http_requests():
    clock = _FakeClock()
    calls = 0

    def fake_get(url, params, headers, timeout):
        nonlocal calls
        calls += 1
        return _make_response(
            200,
            [{"name": "Heathrow", "display_name": "Heathrow Airport, London", "lat": "51.47", "lon": "-0.45"}],
        )

    service = GeocodingService(
        config=Settings(geocode_cache_ttl_seconds=60),
        clock=clock,
        http_get=fake_get,
    )

    first = service.search("Heathrow")
    clock.advance(10)
    second = service.search("  heathrow  ")

    assert calls == 1
    assert first == second

    clock.advance(60)
    third = service.search("Heathrow")
    assert calls == 2
    assert third == first


def test_rate_limit_throttles_consecutive_uncached_queries():
    clock = _FakeClock()
    sleeps: list[float] = []

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock.advance(seconds)

    def fake_get(url, params, headers, timeout):
        return _make_response(
            200,
            [{"name": params["q"], "display_name": params["q"], "lat": "51.5", "lon": "-0.1"}],
        )

    service = GeocodingService(
        config=Settings(geocode_min_interval_seconds=1.0),
        clock=clock,
        sleep=fake_sleep,
        http_get=fake_get,
    )

    service.search("First Place")
    clock.advance(0.25)
    service.search("Second Place")

    assert len(sleeps) == 1
    assert sleeps[0] == pytest.approx(0.75)


def test_disabled_geocoding_raises():
    service = GeocodingService(config=Settings(geocode_enabled=False))
    with pytest.raises(GeocodingDisabledError):
        service.search("Staines")


def test_upstream_failure_raises_unavailable():
    def fake_get(url, params, headers, timeout):
        raise httpx.ConnectError("connection failed")

    service = GeocodingService(config=Settings(), http_get=fake_get)
    with pytest.raises(GeocodingUnavailableError):
        service.search("Staines")


def test_geocode_endpoint_auth_success_and_error(client, monkeypatch):
    # 1. Unauthenticated request returns 401
    unauth = client.get("/api/v1/geocode/search?q=Staines")
    assert unauth.status_code == 401

    # 2. Register and log in as parent
    client.post(
        "/api/v1/auth/register",
        json={"email": "geo-parent@example.com", "password": "secure-password", "name": "Parent"},
    )
    login = client.post(
        "/api/v1/auth/login",
        data={"username": "geo-parent@example.com", "password": "secure-password"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    def fake_ok(url, params, headers, timeout):
        return _make_response(
            200,
            [
                {
                    "name": "Staines",
                    "display_name": "Staines-upon-Thames, Surrey, UK",
                    "lat": "51.4342",
                    "lon": "-0.5085",
                }
            ],
        )

    monkeypatch.setattr(geocoding_service, "_http_get", fake_ok)
    ok_res = client.get("/api/v1/geocode/search?q=Staines", headers=headers)
    assert ok_res.status_code == 200
    body = ok_res.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["name"] == "Staines"
    assert body["items"][0]["display_name"] == "Staines-upon-Thames, Surrey, UK"
    assert body["items"][0]["latitude"] == pytest.approx(51.4342)
    assert body["items"][0]["longitude"] == pytest.approx(-0.5085)

    # 3. Upstream HTTP error returns 502 with helpful message
    geocoding_service.reset()

    def fake_err(url, params, headers, timeout):
        return _make_response(503, {"error": "busy"})

    monkeypatch.setattr(geocoding_service, "_http_get", fake_err)
    err_res = client.get("/api/v1/geocode/search?q=Ashford", headers=headers)
    assert err_res.status_code == 502
    assert "click the map" in err_res.json()["detail"].lower()
