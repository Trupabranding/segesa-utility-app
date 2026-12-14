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
