import importlib

import pytest
from pydantic import ValidationError


@pytest.fixture
def access(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-key-only-for-account-lifecycle-123456")
    return importlib.import_module("app.api.v1.endpoints.account_access")


def test_account_token_and_password_validation(access):
    valid = access.CompleteAccount(token="a" * 43, new_password="valid-password-123")
    assert valid.token.get_secret_value() == "a" * 43
    assert "valid-password-123" not in repr(valid)
    for token, password in [("short", "valid-password-123"), ("a" * 43, "short"),
                            ("a" * 43, "é" * 37), ("a" * 43, "valid-password\x00")]:
        with pytest.raises(ValidationError):
            access.CompleteAccount(token=token, new_password=password)


def test_invitation_cannot_assign_admin(access):
    with pytest.raises(ValidationError):
        access.InvitationRequest(email="staff@example.com", name="Staff", role="admin")


def test_account_routes_registered(access):
    main = importlib.import_module("app.main")
    paths = main.app.openapi()["paths"]
    for path in ("recovery/request", "recovery/confirm", "invitations", "invitations/accept"):
        assert "post" in paths["/api/v1/auth/" + path]
    assert "get" in paths["/api/v1/auth/capabilities"]


@pytest.mark.parametrize("env,origin,allowed", [
    ("local", "http://localhost:3000", True),
    ("local", "http://127.0.0.1:3000", True),
    ("local", "http://example.com", False),
    ("staging", "http://localhost:3000", False),
    ("production", "http://localhost:3000", False),
    ("production", "https://example.com", True),
    ("local", "http://localhost:3000/path", False),
])
def test_web_origin_policy(access, env, origin, allowed):
    from types import SimpleNamespace
    delivery = importlib.import_module("app.auth.account_delivery")
    assert delivery.valid_web_origin(SimpleNamespace(
        app_env=env, auth_web_origin=origin, cors_origins=[origin]
    )) is allowed


def test_new_routes_registered(access):
    paths = importlib.import_module("app.main").app.openapi()["paths"]
    for route in ("email/verification/request", "email/verification/confirm",
                  "invitations/resend", "invitations/revoke"):
        assert "post" in paths["/api/v1/auth/" + route]
    assert "get" in paths["/api/v1/auth/email/verification/status"]


@pytest.mark.asyncio
async def test_verification_rejects_wrong_account_and_replay(access, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from uuid import uuid4
    from fastapi import HTTPException, Response
    from datetime import timedelta

    user = SimpleNamespace(id=uuid4(), email="staff@example.com", credential_version=0,
                           status=access.UserStatus.ACTIVE, email_verified_at=None)
    monkeypatch.setattr(access, "throttle", AsyncMock())
    monkeypatch.setattr(access, "lock_email", AsyncMock())
    monkeypatch.setattr(access, "matching_users", AsyncMock(return_value=[user]))
    token = SimpleNamespace(purpose="verification", user_id=uuid4(), email=user.email,
                            consumed_at=None, expires_at=access.now()+timedelta(minutes=5),
                            credential_version=0)
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(
        scalar_one_or_none=lambda: token)), commit=AsyncMock(), add=lambda _: None)
    payload = access.AccountTokenInput(token="a"*43)
    for state in ("wrong_account", "expired", "consumed", "wrong_version"):
        token.user_id = uuid4() if state == "wrong_account" else user.id
        token.expires_at = access.now()+timedelta(minutes=-1 if state == "expired" else 5)
        token.consumed_at = access.now() if state == "consumed" else None
        token.credential_version = 1 if state == "wrong_version" else 0
        with pytest.raises(HTTPException) as rejected:
            await access.verification_confirm(payload, None, Response(), user, db)
        assert rejected.value.status_code == 400
    db.commit.assert_not_awaited()
    token.credential_version = 0
    result = await access.verification_confirm(payload, None, Response(), user, db)
    assert result == {"verified": True}
    assert user.email_verified_at is not None and token.consumed_at is not None
    db.commit.assert_awaited_once()
    with pytest.raises(HTTPException):
        await access.verification_confirm(payload, None, Response(), user, db)


@pytest.mark.asyncio
async def test_local_rate_limiting(access, monkeypatch):
    from types import SimpleNamespace
    from fastapi import HTTPException
    monkeypatch.setattr(access, "redis", access.LocalStore())
    request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))
    for _ in range(5):
        await access.throttle(request, "verification-test", "account")
    with pytest.raises(HTTPException) as rejected:
        await access.throttle(request, "verification-test", "account")
    assert rejected.value.status_code == 429
