"""Generate synthetic District 6 data for local review; never writes to the API."""

import json


def build_cycle() -> dict:
    zones = []
    for zone_number in range(1, 16):
        zone_id = f"DEMO-D6-Z{zone_number:02d}"
        points = []
        for order in range(1, 52 if zone_number <= 6 else 51):
            point_id = f"{zone_id}-P{order:03d}"
            points.append({
                "route_order": order,
                "point_id": point_id,
                "account": f"DEMO-ACCOUNT-{zone_number:02d}-{order:03d}",
                "meter_serial": f"DEMO-METER-{zone_number:02d}-{order:03d}",
                "customer_name": f"DEMO Customer {zone_number:02d}-{order:03d}",
                "address": f"DEMO Site {zone_number:02d}-{order:03d}",
                "previous_reading": zone_number * 100 + order,
                "previous_reading_date": "2026-11-12",
                "current_reading": None,
                "reading_date": None,
                "incident_code": None,
                "observations": None,
            })
        zones.append({"zone_id": zone_id, "name": f"DEMO Zone {zone_number:02d}", "points": points})

    return {
        "synthetic": True,
        "purpose": "review_fixture_only",
        "format": "district6-review-fixture-v1",
        "cycle": "DEMO-DIC-2026",
        "region": "RI",
        "district": 6,
        "timezone": "Africa/Malabo",
        "zones": zones,
    }


if __name__ == "__main__":
    print(json.dumps(build_cycle(), ensure_ascii=False, indent=2))
