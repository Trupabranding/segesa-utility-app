import pytest
from pydantic import ValidationError
from app.schemas.system_settings import SecurityPolicy, SettingsUpdate


def test_defaults_are_safe():
    policy = SecurityPolicy()
    assert not any((policy.password_recovery, policy.staff_invitations, policy.sso, policy.mfa))
    assert policy.mfa_required_roles == ["admin"]
    assert policy.invitation_expiry_hours == 72
    assert policy.password_reset_expiry_minutes == 15
    assert policy.mfa_challenge_expiry_minutes == 5


@pytest.mark.parametrize("field", ["password_recovery", "staff_invitations", "sso", "mfa"])
def test_unavailable_features_cannot_be_enabled(field):
    with pytest.raises(ValidationError):
        SecurityPolicy.model_validate({field: True})


@pytest.mark.parametrize("payload", [
    {"public_registration": True},
    {"unknown_key": "value"},
    {"invitation_expiry_hours": 169},
    {"password_reset_expiry_minutes": 31},
    {"mfa_challenge_expiry_minutes": 1},
    {"mfa_required_roles": ["admin", "admin"]},
    {"mfa_required_roles": ["owner"]},
    {"invitation_expiry_hours": "72"},
])
def test_invalid_security_policies(payload):
    with pytest.raises(ValidationError):
        SecurityPolicy.model_validate(payload)


def test_version_required_for_update():
    with pytest.raises(ValidationError):
        SettingsUpdate.model_validate({"policy": {}})
    assert SettingsUpdate.model_validate({"version": 1, "policy": {}}).version == 1
