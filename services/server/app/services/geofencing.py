"""Geofence distance calculation and hysteresis state machine."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from app.db.models import Device
from app.schemas import SavedPlace

EARTH_RADIUS_METERS = 6_371_000.0
HYSTERESIS_FACTOR = 1.25
TRANSITION_COOLDOWN_SECONDS = 300


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS-84 points in meters."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_METERS * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def parse_saved_places(raw_rules: list[dict[str, Any]] | None) -> list[SavedPlace]:
    """Safely parse SavedPlace definitions from Policy.location_rules."""
    places: list[SavedPlace] = []
    for item in raw_rules or []:
        if not isinstance(item, dict):
            continue
        try:
            places.append(SavedPlace(**item))
        except (TypeError, ValueError):
            continue
    return places


def resolve_effective_places(device: Device) -> list[SavedPlace]:
    """Merge family-level Saved Places assigned to this device with any legacy device rules."""
    places: list[SavedPlace] = []
    seen_ids: set[str] = set()
    is_mobile = (device.platform or "").lower() != "windows"

    family = getattr(device, "family", None)
    if family is not None:
        for fp in getattr(family, "places", None) or []:
            explicit_ids = set(fp.device_ids or [])
            if (fp.apply_to_all_mobile and is_mobile) or (device.id in explicit_ids):
                places.append(
                    SavedPlace(
                        id=fp.id,
                        name=fp.name,
                        latitude=fp.latitude,
                        longitude=fp.longitude,
                        radius_meters=fp.radius_meters,
                        notify_on_enter=fp.notify_on_enter,
                        notify_on_exit=fp.notify_on_exit,
                    )
                )
                seen_ids.add(fp.id)

    legacy = parse_saved_places(device.policy.location_rules if device.policy else None)
    for place in legacy:
        if place.id not in seen_ids:
            places.append(place)
            seen_ids.add(place.id)

    return places


def resolve_device_actor_name(device: Device) -> str:
    """Return the assigned family member's name if linked, else the device name."""
    child_user_id = getattr(device, "child_user_id", None)
    family = getattr(device, "family", None)
    if child_user_id and family is not None:
        for member in getattr(family, "members", None) or []:
            if member.user_id == child_user_id and member.user and (member.user.name or "").strip():
                return member.user.name.strip()
    return device.name


def find_matching_place(lat: float, lon: float, places: list[SavedPlace]) -> SavedPlace | None:
    """Return the closest SavedPlace containing (lat, lon), or None."""
    best: SavedPlace | None = None
    best_dist = float("inf")
    for place in places:
        dist = haversine_meters(lat, lon, place.latitude, place.longitude)
        if dist <= place.radius_meters and dist < best_dist:
            best = place
            best_dist = dist
    return best


def evaluate_geofences(
    device: Device,
    lat: float,
    lon: float,
    now: datetime,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """
    Evaluate device coordinates against saved places using exit hysteresis
    and transition cooldowns to avoid GPS-jitter alert storms.
    """
    places = resolve_effective_places(device)
    actor = resolve_device_actor_name(device)
    device_detail = f", device: {device.name}" if actor != device.name else ""

    place_ids = {p.id for p in places}
    state: dict[str, Any] = {
        k: v for k, v in (device.geofence_state or {}).items() if k in place_ids
    }
    transitions: list[dict[str, str]] = []

    for place in places:
        dist = haversine_meters(lat, lon, place.latitude, place.longitude)
        prev = state.get(place.id)
        if prev is None:
            state[place.id] = {
                "inside": dist <= place.radius_meters,
                "updated_at": now.isoformat(),
            }
            continue

        was_inside = bool(prev.get("inside", False))
        cooldown_ok = True
        last_trans_raw = prev.get("last_transition_at")
        if isinstance(last_trans_raw, str) and last_trans_raw:
            try:
                last_dt = datetime.fromisoformat(last_trans_raw.replace("Z", ""))
                cooldown_ok = (now - last_dt).total_seconds() >= TRANSITION_COOLDOWN_SECONDS
            except ValueError:
                cooldown_ok = True

        if not was_inside and dist <= place.radius_meters:
            state[place.id] = {
                "inside": True,
                "last_transition_at": now.isoformat(),
                "updated_at": now.isoformat(),
            }
            if place.notify_on_enter and cooldown_ok:
                transitions.append(
                    {
                        "severity": "low",
                        "summary": f"{actor} arrived at {place.name}",
                        "details": (
                            f"Place: {place.name}, distance: {round(dist)}m, "
                            f"radius: {round(place.radius_meters)}m{device_detail}"
                        ),
                    }
                )
        elif was_inside and dist > place.radius_meters * HYSTERESIS_FACTOR:
            state[place.id] = {
                "inside": False,
                "last_transition_at": now.isoformat(),
                "updated_at": now.isoformat(),
            }
            if place.notify_on_exit and cooldown_ok:
                transitions.append(
                    {
                        "severity": "medium",
                        "summary": f"{actor} left {place.name}",
                        "details": (
                            f"Place: {place.name}, distance: {round(dist)}m, "
                            f"radius: {round(place.radius_meters)}m{device_detail}"
                        ),
                    }
                )

    return state, transitions
