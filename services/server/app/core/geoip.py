"""
Throttled, cached server-side IP geolocation fallback.

Used for desktop devices (such as Windows PCs) that cannot always report an OS/GPS
location. Avoids per-request lookups by combining:
  - Per-device minimum interval throttling (default 30 min)
  - Per-IP result caching (default 1 hour)
  - Cached HTTPS public-IP echo (e.g., api.ipify.org) only when the client connects
    from a private/LAN IP (e.g., self-hosted on a home network)
  - Optional local MaxMind/DB-IP .mmdb database before any external HTTPS lookup
"""

from __future__ import annotations

import ipaddress
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx
from fastapi import Request

from app.core.config import Settings, settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IpLocation:
    latitude: float
    longitude: float
    ip: str
    source: str  # "mmdb" | "ipwhois"


def is_public_ip(ip_str: str | None) -> bool:
    if not ip_str:
        return False
    try:
        return ipaddress.ip_address(ip_str.strip()).is_global
    except ValueError:
        return False


def extract_client_ip(request: Request, trust_proxy_headers: bool = True) -> str | None:
    if trust_proxy_headers:
        cf_ip = request.headers.get("cf-connecting-ip")
        if cf_ip and cf_ip.strip():
            return cf_ip.strip()

        xff = request.headers.get("x-forwarded-for")
        if xff:
            first = xff.split(",")[0].strip()
            if first:
                return first

    if request.client and request.client.host:
        return request.client.host.strip()

    return None


class IpGeolocationService:
    def __init__(
        self,
        config: Settings | None = None,
        clock: Callable[[], float] | None = None,
        http_get: Callable[[str, float], httpx.Response] | None = None,
    ) -> None:
        self._config = config or settings
        self._clock = clock or time.monotonic
        self._http_get = http_get or self._default_http_get
        self._lock = threading.Lock()
        self._device_last_lookup: dict[str, float] = {}
        self._ip_cache: dict[str, tuple[float, IpLocation | None]] = {}
        self._public_ip_cache: tuple[float, str | None] | None = None

    def reset(self) -> None:
        with self._lock:
            self._device_last_lookup.clear()
            self._ip_cache.clear()
            self._public_ip_cache = None

    def should_lookup_for_device(self, device_id: str) -> bool:
        if not self._config.ip_geo_enabled:
            return False

        now = self._clock()
        with self._lock:
            last = self._device_last_lookup.get(device_id)
            if last is not None and (now - last) < self._config.ip_geo_min_interval_seconds:
                return False
        return True

    def resolve_for_request(self, request: Request, device_id: str) -> IpLocation | None:
        if not self._config.ip_geo_enabled:
            return None

        now = self._clock()
        with self._lock:
            last = self._device_last_lookup.get(device_id)
            if last is not None and (now - last) < self._config.ip_geo_min_interval_seconds:
                return None
            # Record attempt timestamp up front so failures don't retry on every API call.
            self._device_last_lookup[device_id] = now

        client_ip = extract_client_ip(request, self._config.ip_geo_trust_proxy_headers)
        target_ip = client_ip if is_public_ip(client_ip) else self._get_public_ip_for_lan()
        if not target_ip:
            return None

        return self.lookup_ip(target_ip)

    def lookup_ip(self, ip_str: str) -> IpLocation | None:
        if not is_public_ip(ip_str):
            return None

        now = self._clock()
        with self._lock:
            cached = self._ip_cache.get(ip_str)
            if cached is not None and (now - cached[0]) < self._config.ip_geo_cache_ttl_seconds:
                return cached[1]

        result = self._lookup_mmdb(ip_str)
        if result is None and self._config.ip_geo_external_lookup_enabled:
            result = self._lookup_external(ip_str)

        with self._lock:
            self._ip_cache[ip_str] = (self._clock(), result)
        return result

    def _get_public_ip_for_lan(self) -> str | None:
        echo_url = (self._config.ip_geo_public_ip_echo_url or "").strip()
        if not echo_url:
            return None

        now = self._clock()
        with self._lock:
            if (
                self._public_ip_cache is not None
                and (now - self._public_ip_cache[0]) < self._config.ip_geo_cache_ttl_seconds
            ):
                return self._public_ip_cache[1]

        resolved: str | None = None
        try:
            response = self._http_get(echo_url, 3.0)
            if response.status_code == 200:
                candidate = response.text.strip()
                if is_public_ip(candidate):
                    resolved = candidate
        except (httpx.HTTPError, ValueError, OSError) as exc:
            logger.debug("Public IP echo lookup failed: %s", exc)

        with self._lock:
            self._public_ip_cache = (self._clock(), resolved)
        return resolved

    def _lookup_mmdb(self, ip_str: str) -> IpLocation | None:
        mmdb_path = (self._config.ip_geo_mmdb_path or "").strip()
        if not mmdb_path:
            return None

        try:
            import maxminddb  # type: ignore[import-not-found]

            with maxminddb.open_database(mmdb_path) as reader:
                record = reader.get(ip_str)
            if isinstance(record, dict):
                loc = record.get("location") or {}
                lat = loc.get("latitude")
                lon = loc.get("longitude")
                if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
                    if lat != 0.0 or lon != 0.0:
                        return IpLocation(float(lat), float(lon), ip_str, source="mmdb")
        except (ImportError, OSError, ValueError) as exc:
            logger.debug("Local MMDB lookup failed for %s: %s", ip_str, exc)

        return None

    def _lookup_external(self, ip_str: str) -> IpLocation | None:
        try:
            response = self._http_get(f"https://ipwho.is/{ip_str}", 3.0)
            if response.status_code != 200:
                return None
            data = response.json()
            if data.get("success") is False:
                return None
            lat = data.get("latitude")
            lon = data.get("longitude")
            if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
                if lat != 0.0 or lon != 0.0:
                    return IpLocation(float(lat), float(lon), ip_str, source="ipwhois")
        except (httpx.HTTPError, ValueError, OSError) as exc:
            logger.debug("External IP geolocation lookup failed for %s: %s", ip_str, exc)

        return None

    @staticmethod
    def _default_http_get(url: str, timeout: float) -> httpx.Response:
        return httpx.get(url, timeout=timeout, follow_redirects=True)


geoip_service = IpGeolocationService()
