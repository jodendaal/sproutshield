from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db.models import Device, Family, Location, utc_now
from app.schemas import (
    DeviceLocationHistoryOut,
    LocationHistoryPointOut,
    LocationHistoryStopOut,
    LocationHistorySummaryOut,
    SavedPlace,
)
from app.services.geofencing import find_matching_place, haversine_meters

PrecisionFilter = Literal["all", "precise", "approximate", "check_in", "ip"]

STOP_RADIUS_METERS = 100.0
STOP_MIN_DWELL_SECONDS = 600
TRANSIT_MAX_GAP_SECONDS = 7200
TRANSIT_MIN_SEGMENT_METERS = 15.0
MOVING_MAX_SEGMENT_SECONDS = 1800
PRECISE_ACCURACY_THRESHOLD_METERS = 50.0


def format_utc_iso(dt: datetime) -> str:
    """Format a naive UTC or tz-aware datetime as ISO-8601 with trailing 'Z'."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC).replace(tzinfo=None)
    return f"{dt.isoformat()}Z"


def classify_precision(
    source: str | None = None,
    accuracy_meters: float | None = None,
    explicit_precision: str | None = None,
) -> str:
    """Classify a location fix into 'precise', 'approximate', 'ip', or 'unknown'."""
    if explicit_precision in ("precise", "approximate", "ip"):
        return explicit_precision

    norm_source = (source or "").strip().lower()
    if norm_source in ("geoip", "ip", "ipaddress"):
        return "ip"

    if accuracy_meters is not None and accuracy_meters >= 0:
        return "precise" if accuracy_meters <= PRECISE_ACCURACY_THRESHOLD_METERS else "approximate"

    if norm_source in ("gps", "satellite"):
        return "precise"
    if norm_source in ("network", "cell", "cellular", "wifi"):
        return "approximate"

    return "unknown"


def get_latest_location(db: Session, device_id: str) -> Location | None:
    """Return the most recent Location row for a device ordered by timestamp."""
    return (
        db.query(Location)
        .filter(Location.device_id == device_id)
        .order_by(desc(Location.timestamp), desc(Location.id))
        .first()
    )


def enforce_device_location_retention(
    db: Session,
    device: Device,
    latitude: float,
    longitude: float,
    *,
    source: str,
    precision: str,
    accuracy_meters: float | None = None,
    place_name: str | None = None,
    note: str | None = None,
    timestamp: datetime | None = None,
) -> Location:
    """Persist a location update while enforcing family retention_days rules.

    When retention_days == 0 ('off'), the single latest Location row is updated in-place
    and any older rows are removed so live location still works without keeping history.
    """
    ts = timestamp or utc_now()
    retention_days = device.family.location_history_retention_days if device.family else None

    if retention_days == 0:
        latest = get_latest_location(db, device.id)
        if latest is not None:
            latest.latitude = latitude
            latest.longitude = longitude
            latest.source = source
            latest.precision = precision
            latest.accuracy_meters = accuracy_meters
            latest.place_name = place_name
            latest.note = note
            latest.timestamp = ts
            db.query(Location).filter(
                Location.device_id == device.id,
                Location.id != latest.id,
            ).delete(synchronize_session=False)
            return latest

        loc = Location(
            device_id=device.id,
            latitude=latitude,
            longitude=longitude,
            source=source,
            precision=precision,
            accuracy_meters=accuracy_meters,
            place_name=place_name,
            note=note,
            timestamp=ts,
        )
        db.add(loc)
        return loc

    loc = Location(
        device_id=device.id,
        latitude=latitude,
        longitude=longitude,
        source=source,
        precision=precision,
        accuracy_meters=accuracy_meters,
        place_name=place_name,
        note=note,
        timestamp=ts,
    )
    db.add(loc)
    db.flush()

    if retention_days is not None and retention_days > 0:
        cutoff = utc_now() - timedelta(days=retention_days)
        db.query(Location).filter(
            Location.device_id == device.id,
            Location.id != loc.id,
            Location.timestamp < cutoff,
        ).delete(synchronize_session=False)

    return loc


def prune_family_location_history(
    db: Session,
    family: Family,
    *,
    device_id: str | None = None,
    before_date: datetime | None = None,
    keep_latest_only: bool = False,
) -> int:
    """Delete historical Location rows for a family while preserving each device's latest row."""
    target_devices = [d for d in family.devices if device_id is None or d.id == device_id]
    deleted_total = 0

    for dev in target_devices:
        latest = get_latest_location(db, dev.id)
        if latest is None:
            continue

        query = db.query(Location).filter(
            Location.device_id == dev.id,
            Location.id != latest.id,
        )
        if not keep_latest_only and before_date is not None:
            query = query.filter(Location.timestamp < before_date)

        deleted_total += query.delete(synchronize_session=False)

    return deleted_total


def _effective_row_precision(row: Location) -> str:
    if row.precision in ("precise", "approximate", "ip"):
        return row.precision
    return classify_precision(row.source, row.accuracy_meters, row.precision)


def _matches_filter(
    row: Location,
    precision_filter: PrecisionFilter,
    include_geoip: bool,
) -> bool:
    eff_precision = _effective_row_precision(row)
    is_ip = eff_precision == "ip" or (row.source or "").lower() in ("geoip", "ip")

    if precision_filter == "ip":
        return is_ip
    if is_ip and not include_geoip:
        return False
    if precision_filter == "check_in":
        return (row.source or "").lower() == "check_in"
    if precision_filter == "precise":
        return eff_precision == "precise"
    if precision_filter == "approximate":
        return eff_precision == "approximate"
    return True


def _detect_stops(
    device_id: str,
    rows: list[Location],
    places: list[SavedPlace],
) -> tuple[list[LocationHistoryStopOut], list[tuple[datetime, datetime]]]:
    """Group consecutive nearby points into dwell stops (>= 10 min or explicit check-in)."""
    if not rows:
        return [], []

    clusters: list[list[Location]] = []
    current: list[Location] = [rows[0]]
    centroid_lat = rows[0].latitude
    centroid_lon = rows[0].longitude

    for row in rows[1:]:
        dist = haversine_meters(centroid_lat, centroid_lon, row.latitude, row.longitude)
        if dist <= STOP_RADIUS_METERS:
            current.append(row)
            n = len(current)
            centroid_lat = sum(p.latitude for p in current) / n
            centroid_lon = sum(p.longitude for p in current) / n
        else:
            clusters.append(current)
            current = [row]
            centroid_lat = row.latitude
            centroid_lon = row.longitude
    clusters.append(current)

    stops: list[LocationHistoryStopOut] = []
    stop_windows: list[tuple[datetime, datetime]] = []

    for idx, cluster in enumerate(clusters):
        started_at = cluster[0].timestamp
        ended_at = cluster[-1].timestamp
        duration_seconds = max(0, int((ended_at - started_at).total_seconds()))
        has_check_in = any((p.source or "").lower() == "check_in" for p in cluster)

        if duration_seconds < STOP_MIN_DWELL_SECONDS and not has_check_in:
            continue

        avg_lat = sum(p.latitude for p in cluster) / len(cluster)
        avg_lon = sum(p.longitude for p in cluster) / len(cluster)

        matched_place = find_matching_place(avg_lat, avg_lon, places) if places else None
        snapshot_place = next((p.place_name for p in cluster if p.place_name), None)
        place_name = matched_place.name if matched_place else snapshot_place

        notes: list[str] = []
        for p in cluster:
            if p.note and p.note not in notes:
                notes.append(p.note)

        stops.append(
            LocationHistoryStopOut(
                id=f"{device_id}-stop-{idx}-{int(started_at.timestamp())}",
                device_id=device_id,
                latitude=avg_lat,
                longitude=avg_lon,
                place_name=place_name,
                started_at=format_utc_iso(started_at),
                ended_at=format_utc_iso(ended_at),
                duration_seconds=duration_seconds,
                point_count=len(cluster),
                has_check_in=has_check_in,
                check_in_notes=notes,
            )
        )
        stop_windows.append((started_at, ended_at))

    return stops, stop_windows


def _downsample_rows(rows: list[Location], max_points: int) -> list[Location]:
    if len(rows) <= max_points:
        return rows
    step = len(rows) / float(max_points)
    kept: list[Location] = []
    seen_ids: set[str] = set()

    # Always preserve check-ins, first, and last points.
    for i, r in enumerate(rows):
        is_edge = i == 0 or i == len(rows) - 1
        is_checkin = (r.source or "").lower() == "check_in"
        if is_edge or is_checkin:
            kept.append(r)
            seen_ids.add(r.id)

    pos = 0.0
    while int(pos) < len(rows) and len(kept) < max_points:
        r = rows[int(pos)]
        if r.id not in seen_ids:
            kept.append(r)
            seen_ids.add(r.id)
        pos += step

    kept.sort(key=lambda r: (r.timestamp, r.id))
    return kept


def build_device_location_history(
    device: Device,
    rows: list[Location],
    places: list[SavedPlace],
    person_id: str | None = None,
    person_name: str | None = None,
    is_self: bool = False,
    precision_filter: PrecisionFilter = "all",
    include_geoip: bool = False,
    max_points: int = 5000,
) -> DeviceLocationHistoryOut:
    """Transform chronological Location rows into points, stops, and summary metrics."""
    filtered = [
        r
        for r in rows
        if (r.latitude != 0.0 or r.longitude != 0.0) and _matches_filter(r, precision_filter, include_geoip)
    ]
    filtered.sort(key=lambda r: (r.timestamp, r.id))

    stops, stop_windows = _detect_stops(device.id, filtered, places)

    total_distance = 0.0
    moving_seconds = 0
    for i in range(1, len(filtered)):
        prev_r = filtered[i - 1]
        curr_r = filtered[i]
        dt = int((curr_r.timestamp - prev_r.timestamp).total_seconds())
        if dt <= 0 or dt > TRANSIT_MAX_GAP_SECONDS:
            continue
        seg_dist = haversine_meters(prev_r.latitude, prev_r.longitude, curr_r.latitude, curr_r.longitude)
        if seg_dist >= TRANSIT_MIN_SEGMENT_METERS:
            total_distance += seg_dist
        in_stop = any(s_start <= prev_r.timestamp and curr_r.timestamp <= s_end for s_start, s_end in stop_windows)
        if not in_stop and dt <= MOVING_MAX_SEGMENT_SECONDS:
            moving_seconds += dt

    sampled = _downsample_rows(filtered, max_points=max_points)
    point_outs = [
        LocationHistoryPointOut(
            id=r.id,
            latitude=r.latitude,
            longitude=r.longitude,
            timestamp=format_utc_iso(r.timestamp),
            source=r.source or "gps",
            precision=_effective_row_precision(r),
            accuracy_meters=r.accuracy_meters,
            place_name=r.place_name,
            note=r.note,
        )
        for r in sampled
    ]

    return DeviceLocationHistoryOut(
        device_id=device.id,
        device_name=device.name,
        person_id=person_id,
        person_name=person_name,
        is_self=is_self,
        platform=device.platform,
        points=point_outs,
        stops=stops,
        summary=LocationHistorySummaryOut(
            total_distance_meters=round(total_distance, 1),
            stop_count=len(stops),
            point_count=len(filtered),
            moving_seconds=moving_seconds,
        ),
    )
