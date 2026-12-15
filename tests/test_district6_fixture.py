import runpy
from pathlib import Path


def test_synthetic_cycle_matches_pilot_size_and_route_order():
    path = Path(__file__).resolve().parents[1] / "scripts" / "build_district6_fixture.py"
    build_cycle = runpy.run_path(str(path))["build_cycle"]
    cycle = build_cycle()
    assert cycle == build_cycle()
    assert cycle["synthetic"] is True
    assert (cycle["district"], cycle["region"]) == (6, "RI")
    zones = cycle["zones"]
    assert len(zones) == len({zone["zone_id"] for zone in zones}) == 15
    points = [point for zone in zones for point in zone["points"]]
    assert len(points) == 756
    for zone in zones:
        assert [p["route_order"] for p in zone["points"]] == list(range(1, len(zone["points"]) + 1))
    for field in ("point_id", "account", "meter_serial", "customer_name", "address"):
        assert len({p[field] for p in points}) == 756
        assert all(p[field].startswith("DEMO") for p in points)
    assert all(p["current_reading"] is None and p["incident_code"] is None for p in points)
