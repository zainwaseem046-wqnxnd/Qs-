"""Database bootstrap for managed PostgreSQL: the runtime role is always subject to Row-Level Security.

Needs a server admin connection to create a throwaway owner role and database: set QS_TEST_ADMIN_URL (CI sets it to
its disposable PostgreSQL service). Skipped otherwise, with the reason shown.
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, text

from app.ops.bootstrap_db import bootstrap

ADMIN = os.environ.get("QS_TEST_ADMIN_URL")
pytestmark = pytest.mark.skipif(not ADMIN, reason="QS_TEST_ADMIN_URL not set (CI provides a disposable admin)")


@pytest.fixture
def scratch():  # type: ignore[no-untyped-def]
    suffix = uuid.uuid4().hex[:8]
    owner, db, app_role = f"boot_owner_{suffix}", f"boot_db_{suffix}", f"boot_app_{suffix}"
    admin = create_engine(ADMIN, isolation_level="AUTOCOMMIT")  # type: ignore[arg-type]
    with admin.connect() as c:
        c.execute(text(f"CREATE ROLE {owner} LOGIN CREATEROLE PASSWORD 'owner-test-only-pw'"))
        c.execute(text(f"CREATE DATABASE {db} OWNER {owner}"))
        c.execute(text(f"CREATE ROLE unsafe_{suffix} LOGIN BYPASSRLS PASSWORD 'pre-existing-unsafe-role'"))
    base = ADMIN.rsplit("/", 1)[0].split("://", 1)[1].split("@", 1)[1]  # type: ignore[union-attr]
    # A plain PostgreSQL server needs a superuser for pgvector (Cloud SQL lets the owner create it).
    scratch_admin = create_engine(ADMIN.rsplit("/", 1)[0] + f"/{db}", isolation_level="AUTOCOMMIT")  # type: ignore[union-attr]
    with scratch_admin.connect() as c:
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    scratch_admin.dispose()
    yield {"owner_url": f"postgresql+psycopg://{owner}:owner-test-only-pw@{base}/{db}", "app_role": app_role,
           "db": db, "base": base, "unsafe": f"unsafe_{suffix}"}
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)"))
        for r in (app_role, f"unsafe_{suffix}", owner):
            c.execute(text(f"DROP ROLE IF EXISTS {r}"))
    admin.dispose()


def test_bootstrap_creates_a_runtime_role_that_cannot_bypass_rls(scratch) -> None:  # type: ignore[no-untyped-def]
    done = bootstrap(scratch["owner_url"], scratch["app_role"], "a-strong-runtime-password-123")
    assert any("NOBYPASSRLS" in d for d in done)
    eng = create_engine(scratch["owner_url"])
    with eng.connect() as c:
        flags = c.execute(text("SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole FROM pg_roles "
                               "WHERE rolname = :r"), {"r": scratch["app_role"]}).one()
        assert tuple(flags) == (False, False, False, False)
        assert c.execute(text("SELECT count(*) FROM pg_extension WHERE extname IN ('vector', 'pg_trgm')")).scalar() == 2
    eng.dispose()
    app = create_engine(f"postgresql+psycopg://{scratch['app_role']}:a-strong-runtime-password-123@"
                        f"{scratch['base']}/{scratch['db']}")
    with app.connect() as c:  # the new password works
        assert c.execute(text("SELECT current_user")).scalar() == scratch["app_role"]
    app.dispose()
    assert bootstrap(scratch["owner_url"], scratch["app_role"], "a-strong-runtime-password-123")  # idempotent


def test_bootstrap_refuses_a_role_it_did_not_create(scratch) -> None:  # type: ignore[no-untyped-def]
    # e.g. a user created through a cloud console with BYPASSRLS: refused, never silently trusted
    with pytest.raises(RuntimeError, match="Delete that database user"):
        bootstrap(scratch["owner_url"], scratch["unsafe"], "a-strong-runtime-password-123")


def test_bootstrap_rejects_bad_input(scratch) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError, match="16 characters"):
        bootstrap(scratch["owner_url"], scratch["app_role"], "short")
    with pytest.raises(ValueError, match="invalid role"):
        bootstrap(scratch["owner_url"], "qs_app; DROP TABLE x", "a-strong-runtime-password-123")
