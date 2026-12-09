from datetime import UTC, datetime, timedelta

from app.db.models import Device, Location
from app.schemas import SavedPlace
from app.services.location_history import build_device_location_history, classify_precision


def test_classify_precision_variants():
    assert classify_precision("gps", 12.0, None) == "precise"
    assert classify_precision("fused", 45.0, None) == "precise"
    assert classify_precision("fused", 180.0, None) == "approximate"
    assert classify_precision("network", None, None) == "approximate"
    assert classify_precision("geoip", None, None) == "ip"
    assert classify_precision("gps", 120.0, "precise") == "precise"
    assert classify_precision(None, None, None) == "unknown"


def test_build_history_detects_stops_and_filters_precision():
    t0 = datetime(2026, 12, 9, 8, 0, 0, tzinfo=UTC).replace(tzinfo=None)
    device = Device(id="dev-1", family_id="fam-1", name="Sam Phone", platform="android")
    places = [
        SavedPlace(
            id="home",
            name="Home",
            latitude=51.5000,
            longitude=-0.1000,
            radius_meters=150.0,
        )
    ]

    rows = [
        # Dwell at Home for 20 minutes (3 points within 15m)
        Location(
            id="1",
            device_id="dev-1",
            latitude=51.5000,
            longitude=-0.1000,
            source="gps",
            precision="precise",
            accuracy_meters=10.0,
            timestamp=t0,
        ),
        Location(
            id="2",
            device_id="dev-1",
            latitude=51.50005,
            longitude=-0.10005,
            source="gps",
            precision="precise",
            accuracy_meters=12.0,
            timestamp=t0 + timedelta(minutes=10),
        ),
        Location(
            id="3",
            device_id="dev-1",
            latitude=51.50008,
            longitude=-0.10002,
            source="gps",
            precision="precise",
            accuracy_meters=14.0,
            timestamp=t0 + timedelta(minutes=20),
        ),
        # Coarse cell tower jump in transit
        Location(
            id="4",
            device_id="dev-1",
            latitude=51.5120,
            longitude=-0.1120,
            source="network",
            precision="approximate",
            accuracy_meters=420.0,
            timestamp=t0 + timedelta(minutes=28),
        ),
        # Check-in at destination (even single point becomes a stop)
        Location(
            id="5",
            device_id="dev-1",
            latitude=51.5200,
            longitude=-0.1200,
            source="check_in",
            precision="precise",
            accuracy_meters=8.0,
            place_name="School",
            note="Arrived safely",
            timestamp=t0 + timedelta(minutes=35),
        ),
        # GeoIP point (excluded by default)
        Location(
            id="6",
            device_id="dev-1",
            latitude=51.6000,
            longitude=-0.2000,
            source="geoip",
            precision="ip",
            timestamp=t0 + timedelta(minutes=40),
        ),
    ]

    all_hist = build_device_location_history(device, rows, places, person_name="Sam", precision_filter="all")
    assert all_hist.summary.point_count == 5  # geoip excluded
    assert len(all_hist.stops) == 2
    assert all_hist.stops[0].place_name == "Home"
    assert all_hist.stops[0].duration_seconds == 1200
    assert all_hist.stops[1].has_check_in is True
    assert all_hist.stops[1].check_in_notes == ["Arrived safely"]
    assert all_hist.summary.total_distance_meters > 2000

    precise_hist = build_device_location_history(device, rows, places, person_name="Sam", precision_filter="precise")
    assert precise_hist.summary.point_count == 4
    assert all(p.precision == "precise" for p in precise_hist.points)

    approx_hist = build_device_location_history(device, rows, places, person_name="Sam", precision_filter="approximate")
    assert approx_hist.summary.point_count == 1
    assert approx_hist.points[0].accuracy_meters == 420.0

    checkin_hist = build_device_location_history(device, rows, places, person_name="Sam", precision_filter="check_in")
    assert checkin_hist.summary.point_count == 1
    assert checkin_hist.points[0].note == "Arrived safely"
