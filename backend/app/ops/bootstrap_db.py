"""One-time / idempotent database preparation for managed PostgreSQL (e.g. Google Cloud SQL).

Run as the schema owner (QS_MIGRATION_DATABASE_URL) before `alembic upgrade head`:

    QS_APP_DB_PASSWORD=... python -m app.ops.bootstrap_db

It makes sure that:
* the runtime role (settings.app_db_role) is created BY THIS OWNER (never through a cloud console), can log in
  with QS_APP_DB_PASSWORD, and is NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE — so Row-Level Security always
  applies to it. A pre-existing role it cannot administer is refused with instructions;
* the pgvector and pg_trgm extensions exist;
* PUBLIC has no rights on the public schema and the runtime role may only use it.

The password is passed as a bound parameter to a quoting function, never interpolated into SQL text.
"""

from __future__ import annotations

import os
import re
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings

_ROLE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def bootstrap(owner_url: str, role: str, password: str) -> list[str]:
    if not _ROLE.match(role):
        raise ValueError("invalid role name")
    if len(password) < 16:
        raise ValueError("QS_APP_DB_PASSWORD must be at least 16 characters")
    done: list[str] = []
    engine = create_engine(owner_url, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}).scalar()
        literal = conn.execute(text("SELECT quote_literal(:p)"), {"p": password}).scalar()
        if not exists:
            # Roles created by a non-superuser can never have BYPASSRLS, and the creator administers them.
            conn.execute(text(f"CREATE ROLE {role} LOGIN PASSWORD {literal} NOSUPERUSER NOCREATEDB NOCREATEROLE"))
            done.append(f"created role {role} (NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE)")
        else:
            try:
                conn.execute(text(f"ALTER ROLE {role} LOGIN PASSWORD {literal}"))
            except DBAPIError as exc:
                raise RuntimeError(
                    f"role {role} already exists but was not created by this owner (for example through the cloud "
                    f"console), so its attributes cannot be guaranteed. Delete that database user and run the "
                    f"bootstrap again."
                ) from exc
            done.append(f"updated password for {role}")
        for ext in ("vector", "pg_trgm"):
            conn.execute(text(f"CREATE EXTENSION IF NOT EXISTS {ext}"))
        done.append("extensions vector, pg_trgm present")
        conn.execute(text("REVOKE ALL ON SCHEMA public FROM PUBLIC"))
        conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {role}"))
        done.append(f"schema public: PUBLIC revoked, USAGE granted to {role}")
        unsafe = conn.execute(
            text("SELECT rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname = :r"),
            {"r": role},
        ).scalar()
        if unsafe:
            raise RuntimeError(
                f"{role} has superuser, bypass-RLS, create-database or create-role rights; it must have none. "
                f"Delete that database user and run the bootstrap again."
            )
        done.append(f"verified: {role} cannot bypass Row-Level Security")
    engine.dispose()
    return done


def main() -> int:
    settings = get_settings()
    password = os.environ.get("QS_APP_DB_PASSWORD", "")
    try:
        for line in bootstrap(settings.migration_database_url, settings.app_db_role, password):
            print(line)
    except Exception as exc:
        print(f"bootstrap failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
