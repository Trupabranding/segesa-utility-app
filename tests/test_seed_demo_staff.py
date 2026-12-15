import importlib
from types import SimpleNamespace

import pytest


def module(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/disposable")
    monkeypatch.setenv("SECRET_KEY", "test-key-for-demo-staff")
    return importlib.import_module("app.seed_demo_staff")


def test_seed_requires_exact_staging_guards(monkeypatch):
    seed = module(monkeypatch)
    cfg = dict(app_env="staging", jwt_issuer="segesa-meter-api-staging",
               jwt_audience="segesa-meter-clients-staging",
               database_url="postgresql://localhost/disposable")
    env = dict(CONFIRM_STAGING_SEED="yes", CONFIRM_DEMO_DB="disposable")
    seed.ensure_safe(SimpleNamespace(**cfg), env)
    for changes in ({"app_env": "production"}, {"jwt_audience": "production"}):
        with pytest.raises(SystemExit):
            seed.ensure_safe(SimpleNamespace(**(cfg | changes)), env)
    for changes in ({"CONFIRM_STAGING_SEED": ""}, {"CONFIRM_DEMO_DB": "wrong"}):
        with pytest.raises(SystemExit):
            seed.ensure_safe(SimpleNamespace(**cfg), env | changes)


def test_fixture_roles_and_password_limits(monkeypatch):
    seed = module(monkeypatch)
    assert {row[0] for row in seed.DEMO_STAFF} == {"admin", "manager", "agent"}
    assert len({row[2] for row in seed.DEMO_STAFF}) == 3
    assert all(row[2].endswith("@example.com") for row in seed.DEMO_STAFF)
    for invalid in ("short", "a" * 73, "a" * 12 + chr(0)):
        with pytest.raises(SystemExit):
            seed.validate_password(invalid)


def test_shared_password_comes_from_one_hidden_prompt_or_secret(monkeypatch):
    seed = module(monkeypatch)
    prompts = []
    monkeypatch.setattr(seed, "getpass", lambda label: prompts.append(label) or "fixture-passphrase")
    assert seed.demo_password({}) == "fixture-passphrase"
    assert len(prompts) == 1
    assert seed.demo_password({"DEMO_STAFF_PASSWORD": "another-fixture-secret"}) == "another-fixture-secret"
    assert len(prompts) == 1
