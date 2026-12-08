"""
Cached, rate-limited geocoding proxy for dashboard Saved Places search.

Uses OpenStreetMap Nominatim (or direct coordinate parsing) while keeping
Nominatim's 1 request/second rate limit and required User-Agent header on the
server side.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from app.core.config import Settings, settings

logger = logging.getLogger(__name__)

_COORDINATE_QUERY_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*[,;\s]\s*(-?\d+(?:\.\d+)?)\s*$")
_MAX_CACHE_ENTRIES = 256


@dataclass(frozen=True)
class GeocodeResult:
    name: str
    display_name: str
    latitude: float
    longitude: float


class GeocodingDisabledError(Exception):
    pass


class GeocodingUnavailableError(Exception):
    pass


def _parse_coordinate_query(query: str) -> GeocodeResult | None:
    match = _COORDINATE_QUERY_RE.match(query)
    if not match:
        return None
    try:
        lat = float(match.group(1))
        lon = float(match.group(2))
    except ValueError:
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return GeocodeResult(
        name=f"{lat:.5f}, {lon:.5f}",
        display_name=f"Coordinates ({lat:.5f}, {lon:.5f})",
        latitude=lat,
        longitude=lon,
    )


def _sanitize_accept_language(accept_language: str | None) -> str:
    if not accept_language:
        return "en"
    cleaned = "".join(ch for ch in accept_language if ch.isascii() and (ch.isalnum() or ch in ",;=. -"))
    cleaned = cleaned.strip()[:64]
    return cleaned or "en"


class GeocodingService:
    def __init__(
        self,
        config: Settings | None = None,
        clock: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
        http_get: Callable[[str, dict[str, str], dict[str, str], float], httpx.Response] | None = None,
    ) -> None:
        self._config = config or settings
        self._clock = clock or time.monotonic
        self._sleep = sleep or time.sleep
        self._http_get = http_get or self._default_http_get
        self._cache_lock = threading.Lock()
        self._outbound_lock = threading.Lock()
        self._cache: dict[tuple[str, int, str], tuple[float, list[GeocodeResult]]] = {}
        self._last_request_at: float | None = None

    def reset(self) -> None:
        with self._cache_lock:
            self._cache.clear()
        with self._outbound_lock:
            self._last_request_at = None

    def search(self, query: str, limit: int = 5, accept_language: str = "en") -> list[GeocodeResult]:
        if not self._config.geocode_enabled:
            raise GeocodingDisabledError("Location search is disabled")

        normalized = " ".join(query.strip().split())
        if len(normalized) < 2:
            return []

        clamped_limit = max(1, min(10, limit))
        lang = _sanitize_accept_language(accept_language)

        coord_result = _parse_coordinate_query(normalized)
        if coord_result is not None:
            return [coord_result]

        cache_key = (normalized.lower(), clamped_limit, lang.lower())
        now = self._clock()
        with self._cache_lock:
            cached = self._cache.get(cache_key)
            if cached is not None and (now - cached[0]) < self._config.geocode_cache_ttl_seconds:
                return list(cached[1])

        with self._outbound_lock:
            now = self._clock()
            with self._cache_lock:
                cached = self._cache.get(cache_key)
                if cached is not None and (now - cached[0]) < self._config.geocode_cache_ttl_seconds:
                    return list(cached[1])

            if self._last_request_at is not None:
                elapsed = now - self._last_request_at
                remaining = self._config.geocode_min_interval_seconds - elapsed
                if remaining > 0:
                    self._sleep(remaining)

            self._last_request_at = self._clock()
            user_agent = (
                (self._config.geocode_user_agent or "").strip()
                or f"SproutShield/{self._config.version} (+https://github.com/sproutshield/sproutshield)"
            )
            params = {
                "q": normalized,
                "format": "jsonv2",
                "limit": str(clamped_limit),
                "addressdetails": "0",
            }
            headers = {
                "User-Agent": user_agent,
                "Accept": "application/json",
                "Accept-Language": lang,
            }

            try:
                response = self._http_get(self._config.geocode_nominatim_url, params, headers, 6.0)
            except (httpx.HTTPError, ValueError, TypeError, OSError) as exc:
                logger.warning("Geocoding request failed: %s", exc)
                raise GeocodingUnavailableError("Location search service request failed") from exc

        if response.status_code != 200:
            logger.warning("Geocoding upstream returned status %s", response.status_code)
            raise GeocodingUnavailableError(f"Location search service returned HTTP {response.status_code}")

        try:
            payload = response.json()
        except (ValueError, TypeError) as exc:
            logger.warning("Geocoding response JSON decode failed: %s", exc)
            raise GeocodingUnavailableError("Invalid response from location search service") from exc

        if not isinstance(payload, list):
            raise GeocodingUnavailableError("Unexpected response format from location search service")

        results: list[GeocodeResult] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            try:
                lat = float(item["lat"])
                lon = float(item["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                continue

            display_name = str(item.get("display_name") or "").strip()
            short_name = (
                str(item.get("name") or "").strip()
                or (display_name.split(",")[0].strip() if display_name else "")
                or f"{lat:.5f}, {lon:.5f}"
            )
            full_label = display_name or short_name
            results.append(
                GeocodeResult(
                    name=short_name,
                    display_name=full_label,
                    latitude=lat,
                    longitude=lon,
                )
            )

        with self._cache_lock:
            if len(self._cache) >= _MAX_CACHE_ENTRIES:
                oldest_key = next(iter(self._cache))
                self._cache.pop(oldest_key, None)
            self._cache[cache_key] = (self._clock(), list(results))

        return results

    @staticmethod
    def _default_http_get(
        url: str,
        params: dict[str, str],
        headers: dict[str, str],
        timeout: float,
    ) -> httpx.Response:
        return httpx.get(url, params=params, headers=headers, timeout=timeout, follow_redirects=True)


geocoding_service = GeocodingService()
