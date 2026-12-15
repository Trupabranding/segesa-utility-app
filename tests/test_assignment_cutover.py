import importlib
from uuid import uuid4

import pytest
from pydantic import ValidationError

@pytest.fixture
def api_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-signing-key-for-assignment-cutover")



@pytest.mark.parametrize("selector", ["user_id", "agent_id"])
@pytest.mark.parametrize("bulk", [False, True])
def test_assignment_write_accepts_one_selector(selector, bulk, api_environment):
    from app.schemas.meter_assignment import BulkAssignmentRequest, MeterAssignmentCreate

    assignee = uuid4()
    payload = {selector: assignee}
    if bulk:
        result = BulkAssignmentRequest(meter_ids=[uuid4()], **payload)
    else:
        result = MeterAssignmentCreate(meter_id=uuid4(), **payload)
    assert getattr(result, selector) == assignee


def test_assignment_selectors_are_unambiguous(api_environment):
    from app.schemas.meter_assignment import BulkAssignmentRequest, MeterAssignmentCreate

    ids = {"user_id": uuid4(), "agent_id": uuid4()}
    with pytest.raises(ValidationError):
        MeterAssignmentCreate(meter_id=uuid4(), **ids)
    with pytest.raises(ValidationError):
        MeterAssignmentCreate(meter_id=uuid4())
    with pytest.raises(ValidationError):
        BulkAssignmentRequest(meter_ids=[uuid4()], **ids)
    auto = BulkAssignmentRequest(meter_ids=[uuid4()])
    assert auto.user_id is None and auto.agent_id is None


def test_canonical_and_legacy_routes_are_registered(api_environment):
    api_router = importlib.import_module('app.api.v1.api').api_router
    routes = {
        (method, route.path)
        for route in api_router.routes
        for method in route.methods
    }
    assert {
        ("GET", "/assignments/eligible-users"),
        ("GET", "/assignments/workload"),
        ("GET", "/users/{user_id}/assignment-settings"),
        ("PUT", "/users/{user_id}/assignment-settings"),
        ("PUT", "/users/me/assignment-status"),
        ("PUT", "/users/me/field-location"),
        ("GET", "/reports/field-performance"),
        ("GET", "/reports/field-performance/{user_id}"),
        ("GET", "/agents/available"),
        ("GET", "/assignments/agent/{agent_id}"),
        ("GET", "/reports/agent-performance"),
    } <= routes


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["start", "end", "both"])
async def test_performance_date_filter_builds_sql(mode, api_environment):
    from datetime import datetime, timezone
    from unittest.mock import AsyncMock, Mock

    from app.api.v1.endpoints.reports import get_agent_performance_report

    db = AsyncMock()
    db.execute.return_value = Mock()
    db.execute.return_value.all.return_value = []
    date = datetime(2025, 1, 1, tzinfo=timezone.utc)
    result = await get_agent_performance_report(
        start_date=date if mode in {"start", "both"} else None,
        end_date=date if mode in {"end", "both"} else None,
        current_user=None, db=db,
    )
    assert result.data == {"agent_performance": []}
    query = db.execute.await_args.args[0]
    assert query.whereclause is not None
