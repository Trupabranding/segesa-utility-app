import importlib
from types import SimpleNamespace


def test_configured_roles_are_grant_limited_and_admin_is_protected(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-key-for-invitation-policy-fixtures")
    auth = importlib.import_module("app.api.v1.endpoints.account_access")
    actor = SimpleNamespace(role_names=["manager"])
    configured = SimpleNamespace(name="reviewer", permissions=[SimpleNamespace(code="readings.review")])
    admin = SimpleNamespace(name="admin", permissions=[])
    assert auth.can_invite_role(configured, auth.invitation_grants(actor, {"readings.review"}))
    assert not auth.can_invite_role(configured, auth.invitation_grants(actor, {"users.invite"}))
    assert not auth.can_invite_role(admin, {"users.invite", "permissions.manage"})
    default_admin = SimpleNamespace(role_names=["admin"])
    inspector = SimpleNamespace(name="agent", permissions=[SimpleNamespace(code="readings.submit")])
    assert auth.can_invite_role(inspector, auth.invitation_grants(default_admin, {"users.invite"}))
