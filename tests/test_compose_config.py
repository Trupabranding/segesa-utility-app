from pathlib import Path

import yaml


def test_api_container_receives_deployment_settings():
    compose = yaml.safe_load(
        (Path(__file__).resolve().parents[1] / "docker-compose.yml").read_text()
    )
    keys = {
        item.partition("=")[0]
        for item in compose["services"]["api"]["environment"]
    }
    assert {
        "DATABASE_URL", "SECRET_KEY", "TRUSTED_HOSTS", "CORS_ORIGINS",
        "CORS_ALLOW_CREDENTIALS", "ENABLE_ARCHIVED_APPROVALS",
    } <= keys
