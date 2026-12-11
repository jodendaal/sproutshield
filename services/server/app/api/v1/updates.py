"""Client update manifest endpoint backed by cached GitHub Releases metadata."""

import re
import time

import httpx
from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel

from app.core.config import settings

router = APIRouter(prefix="/updates", tags=["updates"])

_release_cache: dict = {"fetched_at": 0.0, "data": None, "etag": None}


class UpdateManifestResponse(BaseModel):
    platform: str
    latest_version: str
    min_supported_version: str
    current_version: str | None = None
    update_available: bool
    required: bool
    download_url: str | None = None
    sha256: str | None = None
    release_url: str | None = None
    release_notes: str | None = None


def parse_version(raw: str | None) -> tuple[int, int, int] | None:
    if not raw:
        return None
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", raw.strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _parse_sha256sums(text: str) -> dict[str, str]:
    sums: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            filename = parts[1].lstrip("*")
            sums[filename] = parts[0].lower()
    return sums


async def _fetch_latest_release(force_refresh: bool = False) -> dict:
    now = time.monotonic()
    if (
        not force_refresh
        and _release_cache["data"] is not None
        and (now - _release_cache["fetched_at"]) < settings.update_cache_ttl_seconds
    ):
        return _release_cache["data"]

    url = f"https://api.github.com/repos/{settings.update_github_repo}/releases/latest"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "SproutShield-Server"}
    cached_etag = _release_cache.get("etag")
    if _release_cache["data"] is not None and isinstance(cached_etag, str) and cached_etag:
        headers["If-None-Match"] = cached_etag

    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            resp = await client.get(url, headers=headers)
            if resp.status_code == status.HTTP_304_NOT_MODIFIED and _release_cache["data"] is not None:
                _release_cache["fetched_at"] = now
                return _release_cache["data"]
            resp.raise_for_status()
            release = resp.json()
            raw_etag = resp.headers.get("etag")
            etag = raw_etag if isinstance(raw_etag, str) and raw_etag else None
        except httpx.HTTPError as exc:
            if _release_cache["data"] is not None:
                return _release_cache["data"]
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to fetch latest release: {exc}",
            ) from exc

        checksums: dict[str, str] = {}
        for asset in release.get("assets") or []:
            if asset.get("name") == "SHA256SUMS.txt" and asset.get("browser_download_url"):
                try:
                    sum_resp = await client.get(asset["browser_download_url"], follow_redirects=True)
                    if sum_resp.is_success:
                        checksums = _parse_sha256sums(sum_resp.text)
                except httpx.HTTPError:
                    pass
                break

    cached = {"release": release, "checksums": checksums}
    _release_cache["data"] = cached
    _release_cache["fetched_at"] = now
    _release_cache["etag"] = etag
    return cached


@router.get("/latest", response_model=UpdateManifestResponse)
async def get_latest_update(
    response: Response,
    platform: str = Query(..., pattern="^(windows|android)$"),
    current_version: str | None = Query(None, max_length=32),
    refresh: bool = Query(False),
):
    response.headers["Cache-Control"] = "no-store"
    cached = await _fetch_latest_release(force_refresh=refresh)
    release = cached["release"]
    checksums: dict[str, str] = cached["checksums"]

    tag = str(release.get("tag_name") or "").lstrip("vV")
    latest_tuple = parse_version(tag)
    min_supported = (
        settings.min_supported_windows_version
        if platform == "windows"
        else settings.min_supported_android_version
    )
    min_tuple = parse_version(min_supported)
    current_tuple = parse_version(current_version)

    update_available = bool(current_tuple and latest_tuple and current_tuple < latest_tuple)
    required = bool(current_tuple and min_tuple and current_tuple < min_tuple)

    download_url: str | None = None
    asset_sha256: str | None = None
    for asset in release.get("assets") or []:
        name = str(asset.get("name") or "")
        if platform == "windows" and name.endswith("-setup.exe"):
            download_url = asset.get("browser_download_url")
            asset_sha256 = checksums.get(name)
            break
        if platform == "android" and name.endswith(".apk"):
            download_url = asset.get("browser_download_url")
            asset_sha256 = checksums.get(name)
            break

    return UpdateManifestResponse(
        platform=platform,
        latest_version=tag or "0.0.0",
        min_supported_version=min_supported,
        current_version=current_version.lstrip("vV") if current_version else None,
        update_available=update_available,
        required=required,
        download_url=download_url,
        sha256=asset_sha256,
        release_url=release.get("html_url"),
        release_notes=(release.get("body") or "")[:1000] or None,
    )
