from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.api.v1.api import api_router
from app.schemas.meter_assignment import BulkAssignmentRequest, MeterAssignmentCreate


@pytest.mark.parametrize("selector", ["user_id", "agent_id"])
@pytest.mark.parametrize("bulk", [False, True])
def test_assignment_write_accepts_one_selector(selector, bulk):
    assignee = uuid4()
    payload = {selector: assignee}
    if bulk:
        result = BulkAssignmentRequest(meter_ids=[uuid4()], **payload)
    else:
        result = MeterAssignmentCreate(meter_id=uuid4(), **payload)
    assert getattr(result, selector) == assignee


def test_assignment_selectors_are_unambiguous():
    ids = {"user_id": uuid4(), "agent_id": uuid4()}
    with pytest.raises(ValidationError):
        MeterAssignmentCreate(meter_id=uuid4(), **ids)
    with pytest.raises(ValidationError):
        MeterAssignmentCreate(meter_id=uuid4())
    with pytest.raises(ValidationError):
        BulkAssignmentRequest(meter_ids=[uuid4()], **ids)
    auto = BulkAssignmentRequest(meter_ids=[uuid4()])
    assert auto.user_id is None and auto.agent_id is None


def test_canonical_and_legacy_routes_are_registered():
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
