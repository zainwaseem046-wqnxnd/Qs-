"""Production safety: the service refuses unsafe settings, and readiness reports the real state."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings

GOOD = {
    "environment": "production",
    "jwt_secret": "x" * 48,
    "field_encryption_key": "q6Kc1n7b2l0pY2aZb0Jd1JmU3bW4tq2Cq1Zl8hJ9V0E=",
    "cookie_secure": True,
    "email_backend": "smtp",
    "smtp_password": "set-in-secret-manager",
    "email_from_address": "clearviewqs@gmail.com",
    "public_app_url": "https://app.example.com",
    "cors_origins": ["https://app.example.com"],
    "storage_backend": "s3",
    "s3_bucket": "qs-documents-us",
    "redis_url": "rediss://cache.internal:6379/0",
    "database_url": "postgresql+psycopg://qs_app:REDACTED@db.internal:5432/qs",
    "migration_database_url": "postgresql+psycopg://qs_owner:REDACTED@db.internal:5432/qs",
}


def test_safe_production_settings_are_accepted() -> None:
    s = Settings(_env_file=None, **GOOD)  # type: ignore[call-arg]
    assert s.environment == "production"


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"jwt_secret": "short"}, "QS_JWT_SECRET"),
        ({"cookie_secure": False}, "QS_COOKIE_SECURE"),
        ({"email_backend": "console"}, "QS_EMAIL_BACKEND"),
        ({"email_from_address": "no-reply@localhost"}, "QS_EMAIL_FROM_ADDRESS"),
        ({"public_app_url": "http://app.example.com"}, "QS_PUBLIC_APP_URL"),
        ({"cors_origins": ["*"]}, "QS_CORS_ORIGINS"),
        ({"cors_origins": ["https://localhost:3000"]}, "QS_CORS_ORIGINS"),
        ({"storage_backend": "local"}, "QS_STORAGE_BACKEND"),
        ({"rate_limit_enabled": False}, "QS_RATE_LIMIT_ENABLED"),
        ({"redis_url": None}, "QS_REDIS_URL"),
        ({"database_url": "postgresql+psycopg://qs_app:qs_app_dev@localhost:5432/qs_dev"}, "QS_DATABASE_URL"),
        ({"database_url": GOOD["migration_database_url"]}, "schema owner"),
    ],
)
def test_unsafe_production_settings_are_refused(override: dict, fragment: str) -> None:  # type: ignore[type-arg]
    with pytest.raises(ValidationError, match=fragment):
        Settings(_env_file=None, **{**GOOD, **override})  # type: ignore[call-arg]


def test_all_problems_reported_together() -> None:
    with pytest.raises(ValidationError) as e:
        Settings(_env_file=None, environment="staging")  # type: ignore[call-arg]
    message = str(e.value)
    for fragment in ("QS_JWT_SECRET", "QS_COOKIE_SECURE", "QS_STORAGE_BACKEND", "QS_PUBLIC_APP_URL"):
        assert fragment in message


def test_non_production_defaults_still_work() -> None:
    for env in ("development", "test"):
        assert Settings(_env_file=None, environment=env).environment == env  # type: ignore[call-arg]


def test_readiness_reports_database_migration_and_redis(client) -> None:  # type: ignore[no-untyped-def]
    r = client.get("/api/v1/health/ready")
    body = r.json()
    assert body["checks"]["database"] == "ok" and body["checks"]["migration"] == "ok"
    if r.status_code == 200:
        assert body["status"] == "ready"
    else:  # Redis not running in this environment: readiness must say so rather than claim ready
        assert r.status_code == 503 and body["checks"].get("redis") == "unreachable"
    assert client.get("/api/v1/health").json() == {"status": "ok", "database": "ok"}


def test_readiness_confirms_runtime_role_cannot_bypass_rls(client) -> None:  # type: ignore[no-untyped-def]
    assert client.get("/api/v1/health/ready").json()["checks"]["row_level_security"] == "ok"
