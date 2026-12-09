"""Seed the local SproutShield stack with the demo "Maple family" data.

The documentation screenshots (website/docs/, website/faq/) show this exact
demo data, so the docs pages and the running portal stay consistent.

Run from the repository root with the server virtualenv:

    services/server/.venv/Scripts/python.exe media-src/seed_demo.py

Requires the API server on http://localhost:8000 (./scripts/setup.sh minimal).
Idempotent: if the demo family already exists the script exits without changes.
To reset, delete services/server/sproutshield.db and restart the server.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

BASE = "http://localhost:8000/api/v1"
EMAIL = "rowan@maple.family"
PASSWORD = "MapleDemo#2026"
FAMILY_NAME = "Maple family"

HOME = (51.5074, -0.1278)
SCHOOL = (51.5155, -0.1415)
GRANDMAS = (51.4900, -0.1300)


def step(msg: str) -> None:
    print(f"  - {msg}")


def check(resp: httpx.Response, what: str) -> dict:
    if resp.status_code >= 400:
        print(f"FAILED: {what} -> {resp.status_code} {resp.text[:300]}", file=sys.stderr)
        sys.exit(1)
    return resp.json()


def make_device_key() -> tuple[ec.EllipticCurvePrivateKey, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    der = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return key, base64.b64encode(der).decode("ascii")


def dev_request(
    dev_client: httpx.Client,
    private_key: ec.EllipticCurvePrivateKey,
    access_token: str,
    method: str,
    path: str,
    what: str,
    json: dict | None = None,
    extra_headers: dict[str, str] | None = None,
) -> dict:
    """Call a device endpoint with a signed X-Device-Proof header."""
    ts = str(int(time.time()))
    nonce = secrets.token_urlsafe(16)
    token_hash = hashlib.sha256(access_token.encode("utf-8")).hexdigest()
    message = f"{method.upper()}\n/api/v1{path}\n{ts}\n{nonce}\n{token_hash}"
    sig = private_key.sign(message.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    headers = {"X-Device-Proof": f"{ts}.{nonce}.{sig_b64}"}
    if extra_headers:
        headers.update(extra_headers)
    resp = dev_client.request(method, path, json=json, headers=headers)
    return check(resp, what)


def iso(hours_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()


def iso_today(minutes_ago: float) -> str:
    local_now = datetime.now().astimezone()
    local_midnight = local_now.replace(hour=0, minute=5, second=0, microsecond=0)
    target = max(local_now - timedelta(minutes=minutes_ago), local_midnight)
    return target.astimezone(timezone.utc).isoformat()


def main() -> int:
    client = httpx.Client(base_url=BASE, timeout=30)

    # --- auth -------------------------------------------------------------
    try:
        client.post("/auth/register", json={"email": EMAIL, "password": PASSWORD, "name": "Rowan Maple"})
    except httpx.HTTPError:
        pass
    token = check(client.post("/auth/login", data={"username": EMAIL, "password": PASSWORD}), "login")["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    step(f"logged in as {EMAIL}")

    families = check(client.get("/families"), "list families")
    if any(f.get("name") == FAMILY_NAME for f in families):
        print(f"Demo family '{FAMILY_NAME}' already exists - nothing to do.")
        print("To reset: delete services/server/sproutshield.db and restart the server.")
        return 0

    # --- family -----------------------------------------------------------
    family = check(client.post("/families", json={"name": FAMILY_NAME}), "create family")
    fid = family["id"]
    step(f"created family '{FAMILY_NAME}'")

    check(
        client.post(
            f"/families/{fid}/parents",
            json={"name": "Jordan Maple", "email": "jordan@maple.family", "password": PASSWORD},
        ),
        "add second parent",
    )
    step("added second parent Jordan Maple")

    ash = check(
        client.post(f"/families/{fid}/children", json={"name": "Ash Maple", "role": "child"}),
        "add child",
    )
    step("added child Ash Maple")

    check(
        client.post(f"/families/{fid}/children", json={"name": "Evelyn Maple", "role": "elder"}),
        "add older adult",
    )
    step("added older adult Evelyn Maple")

    # --- devices ----------------------------------------------------------
    devices: dict[str, str] = {}  # name -> device_id
    tokens: dict[str, str] = {}  # name -> device access token
    keys: dict[str, ec.EllipticCurvePrivateKey] = {}  # name -> signing key
    for name, platform in (("Family phone", "android"), ("Study laptop", "windows")):
        code = check(
            client.post(
                "/devices/pairing-code",
                json={"family_id": fid, "name": name, "platform": platform, "child_user_id": ash["user_id"]},
            ),
            f"pairing code for {name}",
        )["pairing_code"]
        key, pub = make_device_key()
        paired = check(
            client.post(
                "/devices/pair",
                json={"pairing_code": code, "device_name": name, "public_key": pub},
            ),
            f"pair {name}",
        )
        devices[name] = paired["device_id"]
        tokens[name] = paired["access_token"]
        keys[name] = key
        step(f"paired {name} ({platform})")

    phone = devices["Family phone"]
    laptop = devices["Study laptop"]

    # --- family places (geofences) -----------------------------------------
    places = [
        {"name": "Home", "latitude": HOME[0], "longitude": HOME[1], "radius_meters": 150, "apply_to_all_mobile": True},
        {"name": "School", "latitude": SCHOOL[0], "longitude": SCHOOL[1], "radius_meters": 200, "apply_to_all_mobile": True},
        {"name": "Grandma's house", "latitude": GRANDMAS[0], "longitude": GRANDMAS[1], "radius_meters": 250, "apply_to_all_mobile": False, "device_ids": [phone]},
    ]
    for place in places:
        check(client.post(f"/families/{fid}/places", json=place), f"place {place['name']}")
    step("created family places: Home, School, Grandma's house")

    # sync the same places onto the phone as device geofences
    check(
        client.put(
            f"/devices/{phone}/geofences",
            json={
                "geofences": [
                    {"id": "home", "name": "Home", "latitude": HOME[0], "longitude": HOME[1], "radius_meters": 150},
                    {"id": "school", "name": "School", "latitude": SCHOOL[0], "longitude": SCHOOL[1], "radius_meters": 200},
                    {"id": "grandmas", "name": "Grandma's house", "latitude": GRANDMAS[0], "longitude": GRANDMAS[1], "radius_meters": 250},
                ]
            },
        ),
        "device geofences",
    )
    step("synced geofences to Family phone")

    # --- location trail (generates geofence enter/exit alerts) --------------
    phone_dev = httpx.Client(base_url=BASE, timeout=30, headers={"Authorization": f"Bearer {tokens['Family phone']}"})
    laptop_dev = httpx.Client(base_url=BASE, timeout=30, headers={"Authorization": f"Bearer {tokens['Study laptop']}"})
    dev_by_name = {
        "Family phone": (phone_dev, keys["Family phone"], tokens["Family phone"]),
        "Study laptop": (laptop_dev, keys["Study laptop"], tokens["Study laptop"]),
    }

    def send(
        name: str,
        dev_id: str,
        method: str,
        path: str,
        what: str,
        json: dict | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict:
        dev, key, token = dev_by_name[name]
        return dev_request(dev, key, token, method, path, what, json=json, extra_headers=extra_headers)

    version_file = Path(__file__).resolve().parents[1] / "VERSION"
    app_version = version_file.read_text(encoding="utf-8").strip() if version_file.exists() else "0.2.3"

    send(
        "Family phone",
        phone,
        "POST",
        f"/devices/{phone}/check-in",
        "phone check-in",
        json={
            "protection_status": {
                "web_shield": "active",
                "accessibility": "active",
                "notification_listener": "active",
                "always_on_vpn": True,
                "browser_doh_locked": True,
                "parent_pin_set": True,
            }
        },
        extra_headers={"X-SproutShield-Version": app_version},
    )
    send(
        "Study laptop",
        laptop,
        "POST",
        f"/devices/{laptop}/check-in",
        "laptop check-in",
        json={
            "protection_status": {
                "web_shield": "active",
                "accessibility": "unknown",
                "notification_listener": "unknown",
                "browser_doh_locked": True,
                "nrpt_active": True,
                "parent_pin_set": True,
            }
        },
        extra_headers={"X-SproutShield-Version": app_version},
    )
    step(f"sent device heartbeats (v{app_version}, Protected)")

    for lat, lng in (HOME, SCHOOL, HOME):
        send("Family phone", phone, "POST", f"/devices/{phone}/location", "phone location", json={"latitude": lat, "longitude": lng})
    send("Study laptop", laptop, "POST", f"/devices/{laptop}/location", "laptop location", json={"latitude": HOME[0], "longitude": HOME[1]})
    step("sent location trail (Home -> School -> Home)")

    send(
        "Family phone", phone, "POST", f"/devices/{phone}/location/check-in", "check-in",
        json={"latitude": 51.5140, "longitude": -0.1350, "note": "Left school, heading home"},
    )
    step("sent a check-in from Family phone")

    # --- alerts -------------------------------------------------------------
    alerts = [
        ("Family phone", phone, {
            "category": "scam", "severity": "high",
            "summary": "Scam SMS in Messages: 'HMRC refund of £289.40 - claim now at hmrc-refund[.]example'",
            "details": "Sender: +447700900123. Message contains a suspicious link. Do not tap it.",
            "app_name": "Messages", "confidence": 0.95,
        }),
        ("Family phone", phone, {
            "category": "adult", "severity": "medium",
            "summary": "Adult content detected on screen in Chrome",
            "details": "Screen text analysis flagged adult content on reddit.com.",
            "app_name": "Chrome", "confidence": 0.82,
        }),
        ("Family phone", phone, {
            "category": "gambling", "severity": "medium",
            "summary": "Gambling site blocked by Web Shield: betexample.com",
            "details": "DNS filtering blocked the request before the page loaded.",
            "app_name": "Web Shield", "confidence": 0.90,
        }),
        ("Family phone", phone, {
            "category": "violence", "severity": "low",
            "summary": "Scary video content detected in YouTube Shorts",
            "details": "On-device ML flagged violent imagery in a short video.",
            "app_name": "YouTube", "confidence": 0.61,
        }),
        ("Study laptop", laptop, {
            "category": "scam", "severity": "high",
            "summary": "Phishing email in Mail: 'Urgent: verify your Microsoft account password within 24h'",
            "details": "Email asks for credentials via a link to a lookalike login page.",
            "app_name": "Mail", "confidence": 0.91,
        }),
        ("Study laptop", laptop, {
            "category": "malware_phishing", "severity": "high",
            "summary": "Web Shield blocked a known malware domain: free-crypto-claim[.]xyz",
            "details": "Domain matched the malware/phishing category pack.",
            "app_name": "Web Shield", "confidence": 0.97,
        }),
    ]
    for name, dev_id, payload in alerts:
        send(name, dev_id, "POST", f"/devices/{dev_id}/alerts", f"alert {payload['category']}", json=payload)
    step(f"seeded {len(alerts)} alerts")

    # acknowledge the two lower-severity ones so the review queue stays focused
    alert_list = check(client.get(f"/families/{fid}/alerts"), "list alerts")
    acked = 0
    for alert in alert_list["items"]:
        if alert.get("category") in ("gambling", "violence") and not alert.get("acknowledged_at"):
            check(client.put(f"/families/{fid}/alerts/{alert['id']}/acknowledge"), "acknowledge alert")
            acked += 1
    step(f"acknowledged {acked} alerts")

    # --- usage ---------------------------------------------------------------
    phone_usage = [
        ("YouTube", "YouTube", iso_today(15), 3900),
        ("Instagram", "Instagram", iso_today(40), 2100),
        ("Messages", "Messages", iso_today(75), 1200),
        ("TikTok", "TikTok", iso(26), 2700),
        ("Chrome", "Chrome - New Tab", iso(29), 2400),
        ("Minecraft", "Minecraft Launcher", iso(50), 4500),
    ]
    laptop_usage = [
        ("Chrome", "Chrome - Study resources", iso_today(20), 4800),
        ("Microsoft Teams", "Teams - Class", iso_today(55), 3600),
        ("Minecraft", "Minecraft", iso(28), 5400),
        ("Roblox", "Roblox", iso(51), 3000),
        ("VS Code", "Visual Studio Code", iso(54), 2700),
    ]
    for name, dev_id, entries in (("Family phone", phone, phone_usage), ("Study laptop", laptop, laptop_usage)):
        send(
            name, dev_id, "POST", f"/devices/{dev_id}/usage", "usage entries",
            json={"entries": [
                {"process_name": p, "window_title": w, "started_at": started, "duration_seconds": d}
                for p, w, started, d in entries
            ]},
        )
    step("seeded app usage for today and the last 3 days")

    # --- policies --------------------------------------------------------------
    ml_settings = {
        "screen_text_analysis_enabled": True,
        "risk_threshold": 0.8,
        "category_settings": {
            "scam": {"enabled": True, "threshold": 0.6},
            "adult": {"enabled": True, "threshold": 0.7},
            "gambling": {"enabled": True, "threshold": 0.7},
            "violence": {"enabled": True, "threshold": 0.8},
        },
        "show_scam_warning_banner": True,
    }
    web_filtering = {
        "enabled": True,
        "dns_profile": "family",
        "blocked_categories": ["adult", "malware_phishing", "gambling"],
    }

    check(
        client.put(
            f"/devices/{phone}/policy",
            json={
                "version": 1,
                "rules": [
                    {"type": "app", "action": "block", "target": "roblox", "details": {}},
                    {"type": "web", "action": "block", "target": "omegle.com", "details": {}},
                    {"type": "web", "action": "allow", "target": "khanacademy.org", "details": {}},
                ],
                "app_rules": [], "web_rules": [], "time_rules": [], "location_rules": [],
                "ml_settings": ml_settings,
                "web_filtering": web_filtering,
                "screen_time": {
                    "internet_paused": False,
                    "daily_limit_minutes": 120,
                    "app_limits": [
                        {"target": "tiktok", "daily_minutes": 60},
                        {"target": "youtube", "daily_minutes": 90},
                    ],
                    "schedules": [
                        {
                            "id": "school-nights",
                            "name": "School nights",
                            "enabled": True,
                            "days_of_week": [7, 1, 2, 3, 4],
                            "start_time": "21:00",
                            "end_time": "07:00",
                            "mode": "block_selected",
                            "blocked_apps": ["tiktok", "instagram", "youtube", "roblox"],
                        }
                    ],
                },
                "override_shared_web_filtering": False,
            },
        ),
        "phone policy",
    )
    check(
        client.put(
            f"/devices/{laptop}/policy",
            json={
                "version": 1,
                "rules": [], "app_rules": [], "web_rules": [], "time_rules": [], "location_rules": [],
                "ml_settings": ml_settings,
                "web_filtering": web_filtering,
                "screen_time": {
                    "internet_paused": False,
                    "daily_limit_minutes": 180,
                    "app_limits": [{"target": "Roblox", "daily_minutes": 45}],
                    "schedules": [
                        {
                            "id": "study-hours",
                            "name": "Study hours",
                            "days_of_week": [1, 2, 3, 4, 5],
                            "start_time": "09:00",
                            "end_time": "16:00",
                            "mode": "block_selected",
                            "blocked_apps": ["Roblox", "Minecraft"],
                        }
                    ],
                },
                "override_shared_web_filtering": False,
            },
        ),
        "laptop policy",
    )
    step("applied screen time, app limits and Web Shield policies")

    # --- shared policy profiles -------------------------------------------------
    profiles = [
        {
            "name": "School nights",
            "description": "Weeknights after 9pm: social and games blocked, family DNS filtering.",
            "web_filtering": {"enabled": True, "dns_profile": "family", "blocked_categories": ["adult", "malware_phishing", "gambling"]},
            "web_rules": [],
        },
        {
            "name": "Weekend chill",
            "description": "Weekends: malware and phishing blocking only, social media allowed.",
            "web_filtering": {"enabled": True, "dns_profile": "malware", "blocked_categories": ["malware_phishing"]},
            "web_rules": [],
        },
    ]
    created_profiles: dict[str, str] = {}
    for profile in profiles:
        res = check(client.post(f"/families/{fid}/profiles", json=profile), f"profile {profile['name']}")
        created_profiles[profile["name"]] = res["id"]
    if "School nights" in created_profiles:
        check(
            client.put(f"/devices/{laptop}/profile", json={"policy_profile_id": created_profiles["School nights"]}),
            "assign School nights profile to Study laptop",
        )
    step("created shared policy profiles: School nights (assigned to Study laptop), Weekend chill")

    print()
    print("Demo data ready. Open the parent portal at http://localhost:3000 and sign in with:")
    print(f"  {EMAIL} / {PASSWORD}")
    return 0


if __name__ == "__main__":
    sys.exit(main())