import importlib
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4


def test_assignment_reference_is_separate_from_user_and_meter_identity(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-key-for-assignment-reference-fixtures")
    module = importlib.import_module("app.api.v1.endpoints.assignments")
    assigned_user = SimpleNamespace(id=uuid4(), name="Test Reader")
    profile = SimpleNamespace(id=uuid4(), user=assigned_user)
    meter = SimpleNamespace(id=uuid4(), serial_number="DEMO-01", address="Example site", location_id="D6")
    reading_job = SimpleNamespace(
        id=uuid4(), reference_code="ASG-100001", meter_id=meter.id,
        agent_profile_id=profile.id, agent_profile=profile, meter=meter,
        status="pending", estimated_time=10,
        assigned_at=datetime.now(timezone.utc), completed_at=None,
    )
    row = module.list_assignment(reading_job)
    assert row.reference_code == "ASG-100001"
    assert row.id == reading_job.id
    assert row.meter_id == meter.id
    assert row.assigned_user.id == assigned_user.id
    assert row.assigned_user.name == assigned_user.name
    assert row.agent_id == profile.id
    assert row.meter["location_id"] == "D6"
