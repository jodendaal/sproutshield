#!/usr/bin/env python3
"""Idempotent local development seed script for SproutShield.

Creates a standard local test parent (dev@example.com / devpassword123),
a "Demo Family", and two paired devices (ALEX-PC and SAM-PHONE) with sample
screen-time schedules, app limits, and usage history.

Usage:
    services/server/.venv/Scripts/python.exe scripts/seed-local-dev.py
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import secrets
import sys
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

DEFAULT_EMAIL = "dev@example.com"
DEFAULT_PASSWORD = "devpassword123"
DEFAULT_PARENT_NAME = "Dev Parent"
DEFAULT_FAMILY_NAME = "Demo Family"


class SeedDeviceKey:
    """In-memory ECDSA P-256 device keypair for signing X-Device-Proof headers."""

    def __init__(self) -> None:
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        pub_der = self.private_key.public_key().public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        self.public_key_b64 = base64.b64encode(pub_der).decode("ascii")

    def auth_headers(self, method: str, path: str, token: str) -> dict[str, str]:
        ts = int(time.time())
        nonce = secrets.token_hex(12)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        message = f"{method.upper()}\n{path}\n{ts}\n{nonce}\n{token_hash}".encode()
        sig_der = self.private_key.sign(message, ec.ECDSA(hashes.SHA256()))
        sig_b64url = base64.urlsafe_b64encode(sig_der).rstrip(b"=").decode("ascii")
        return {
            "Authorization": f"Bearer {token}",
            "X-Device-Proof": f"{ts}.{nonce}.{sig_b64url}",
        }


def is_loopback_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def ensure_parent_token(client: httpx.Client) -> str:
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": DEFAULT_EMAIL,
            "password": DEFAULT_PASSWORD,
            "name": DEFAULT_PARENT_NAME,
        },
    )
    if reg.status_code not in (201, 409):
        raise RuntimeError(f"Register failed ({reg.status_code}): {reg.text}")

    login = client.post(
        "/api/v1/auth/login",
        data={"username": DEFAULT_EMAIL, "password": DEFAULT_PASSWORD},
    )
    if login.status_code != 200:
        raise RuntimeError(f"Login failed ({login.status_code}): {login.text}")
    return login.json()["access_token"]


def ensure_family(client: httpx.Client, headers: dict[str, str]) -> dict:
    families = client.get("/api/v1/families", headers=headers)
    families.raise_for_status()
    for fam in families.json():
        if fam.get("name") == DEFAULT_FAMILY_NAME:
            return fam

    created = client.post(
        "/api/v1/families",
        json={"name": DEFAULT_FAMILY_NAME},
        headers=headers,
    )
    created.raise_for_status()
    return created.json()


def pair_and_populate_device(
    client: httpx.Client,
    parent_headers: dict[str, str],
    family_id: str,
    name: str,
    platform: str,
    configure_screen_time: bool = False,
) -> str:
    key = SeedDeviceKey()
    code_res = client.post(
        "/api/v1/devices/pairing-code",
        json={"family_id": family_id, "name": name, "platform": platform},
        headers=parent_headers,
    )
    code_res.raise_for_status()
    code = code_res.json()["pairing_code"]

    pair_res = client.post(
        "/api/v1/devices/pair",
        json={
            "pairing_code": code,
            "device_name": name,
            "public_key": key.public_key_b64,
        },
    )
    pair_res.raise_for_status()
    pair_data = pair_res.json()
    device_id = pair_data["device_id"]
    device_token = pair_data["access_token"]

    checkin_path = f"/api/v1/devices/{device_id}/check-in"
    client.post(
        checkin_path,
        json={
            "protection_status": {
                "web_shield": "active",
                "nrpt_active": platform == "windows",
                "parent_pin_set": True,
            },
            "app_version": "0.1.93",
        },
        headers=key.auth_headers("POST", checkin_path, device_token),
    ).raise_for_status()

    loc_path = f"/api/v1/devices/{device_id}/location"
    client.post(
        loc_path,
        json={"latitude": 51.5074, "longitude": -0.1278},
        headers=key.auth_headers("POST", loc_path, device_token),
    ).raise_for_status()

    now = datetime.now(UTC)
    usage_path = f"/api/v1/devices/{device_id}/usage"
    client.post(
        usage_path,
        json={
            "entries": [
                {
                    "process_name": "roblox" if platform == "windows" else "com.roblox.client",
                    "window_title": "Roblox",
                    "duration_seconds": 1920,
                    "started_at": (now - timedelta(minutes=45)).isoformat(),
                },
                {
                    "process_name": "youtube" if platform == "windows" else "com.google.android.youtube",
                    "window_title": "YouTube",
                    "duration_seconds": 1380,
                    "started_at": (now - timedelta(minutes=20)).isoformat(),
                },
                {
                    "process_name": "chrome" if platform == "windows" else "com.android.chrome",
                    "window_title": "Google Chrome",
                    "duration_seconds": 960,
                    "started_at": (now - timedelta(minutes=5)).isoformat(),
                },
            ]
        },
        headers=key.auth_headers("POST", usage_path, device_token),
    ).raise_for_status()

    if configure_screen_time:
        policy_res = client.get(
            f"/api/v1/devices/{device_id}/policy/parent",
            headers=parent_headers,
        )
        policy_res.raise_for_status()
        policy = policy_res.json()
        policy["screen_time"] = {
            "internet_paused": False,
            "pause_until": None,
            "daily_limit_minutes": 120,
            "app_limits": [{"target": "roblox", "daily_minutes": 45}],
            "schedules": [
                {
                    "id": "seed-bedtime",
                    "name": "School Night Bedtime",
                    "enabled": True,
                    "days_of_week": [7, 1, 2, 3, 4],
                    "start_time": "21:00",
                    "end_time": "07:00",
                    "mode": "pause_internet",
                    "blocked_apps": [],
                    "allowed_apps": [],
                    "blocked_categories": [],
                    "blocked_domains": [],
                },
                {
                    "id": "seed-homework",
                    "name": "Homework Focus",
                    "enabled": True,
                    "days_of_week": [1, 2, 3, 4, 5],
                    "start_time": "16:00",
                    "end_time": "17:30",
                    "mode": "block_selected",
                    "blocked_apps": ["roblox", "youtube", "tiktok"],
                    "allowed_apps": [],
                    "blocked_categories": ["gaming", "video_streaming"],
                    "blocked_domains": [],
                },
            ],
        }
        client.put(
            f"/api/v1/devices/{device_id}/policy",
            json=policy,
            headers=parent_headers,
        ).raise_for_status()

    return device_id


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed local SproutShield dev database.")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000", help="Backend API base URL")
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="Allow seeding a non-loopback server URL (use with caution)",
    )
    args = parser.parse_args()

    if not args.allow_remote and not is_loopback_url(args.api_url):
        print(
            f"Refusing to seed non-loopback URL {args.api_url!r}. Pass --allow-remote to override.",
            file=sys.stderr,
        )
        return 1

    with httpx.Client(base_url=args.api_url.rstrip("/"), timeout=15.0) as client:
        token = ensure_parent_token(client)
        parent_headers = {"Authorization": f"Bearer {token}"}

        family = ensure_family(client, parent_headers)
        family_id = family["id"]

        fam_detail_res = client.get(f"/api/v1/families/{family_id}", headers=parent_headers)
        fam_detail_res.raise_for_status()
        existing_by_name = {
            d["name"]: d["id"] for d in fam_detail_res.json().get("devices", [])
        }

        alex_id = existing_by_name.get("ALEX-PC")
        if not alex_id:
            alex_id = pair_and_populate_device(
                client,
                parent_headers,
                family_id,
                name="ALEX-PC",
                platform="windows",
                configure_screen_time=True,
            )

        sam_id = existing_by_name.get("SAM-PHONE")
        if not sam_id:
            sam_id = pair_and_populate_device(
                client,
                parent_headers,
                family_id,
                name="SAM-PHONE",
                platform="android",
                configure_screen_time=False,
            )

    print("Local SproutShield dev environment seeded:")
    print(f"  Email:       {DEFAULT_EMAIL}")
    print(f"  Password:    {DEFAULT_PASSWORD}")
    print(f"  Family:      {DEFAULT_FAMILY_NAME} ({family_id})")
    print(f"  ALEX-PC:     {alex_id}")
    print(f"  SAM-PHONE:   {sam_id}")
    print(f"  Policy URL:  http://localhost:3000/dashboard/devices/{alex_id}/policy")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
