"""Provision Aurora's operational PostgreSQL credentials."""

import sys
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.storage_config import resolve_dsn


PROVISION_LOCK_ID = 731820260002


def provision():
    admin_dsn = resolve_dsn("AURORA_MIGRATION_DSN")
    app_dsn = resolve_dsn("AURORA_POSTGRES_DSN")

    admin_config = conninfo_to_dict(admin_dsn)
    app_config = conninfo_to_dict(app_dsn)

    if admin_config.get("user") != "aurora_admin":
        raise RuntimeError("Invalid administrative identity")

    if app_config.get("user") != "aurora_app":
        raise RuntimeError("Invalid application identity")

    for key in ("host", "port", "dbname"):
        if admin_config.get(key) != app_config.get(key):
            raise RuntimeError("PostgreSQL connection targets differ")

    if admin_config.get("dbname") != "aurora":
        raise RuntimeError("Invalid PostgreSQL database")

    password = app_config.get("password")

    if not password or password == admin_config.get("password"):
        raise RuntimeError("Invalid application credentials")

    with psycopg.connect(
        admin_dsn,
        row_factory=dict_row,
        connect_timeout=5,
    ) as connection:
        connection.execute(
            "SET LOCAL search_path TO pg_catalog"
        )

        connection.execute(
            "SELECT pg_advisory_xact_lock(%s)",
            (PROVISION_LOCK_ID,),
        )

        identity = connection.execute(
            """
            SELECT current_user AS role,
                   session_user AS session_role,
                   current_database() AS database
            """
        ).fetchone()

        if identity != {
            "role": "aurora_admin",
            "session_role": "aurora_admin",
            "database": "aurora",
        }:
            raise RuntimeError("Unexpected administrative identity")

        roles = connection.execute(
            """
            SELECT rolname, rolcanlogin, rolsuper,
                   rolcreatedb, rolcreaterole,
                   rolreplication, rolbypassrls
            FROM pg_roles
            WHERE rolname IN ('aurora_app', 'aurora_migrator')
            """
        ).fetchall()

        roles = {row["rolname"]: row for row in roles}

        if set(roles) != {"aurora_app", "aurora_migrator"}:
            raise RuntimeError("Incomplete PostgreSQL bootstrap: roles")

        for role in roles.values():
            if any(
                role[flag]
                for flag in (
                    "rolsuper",
                    "rolcreatedb",
                    "rolcreaterole",
                    "rolreplication",
                    "rolbypassrls",
                )
            ):
                raise RuntimeError("Unexpected elevated role privileges")

        if roles["aurora_migrator"]["rolcanlogin"]:
            raise RuntimeError("Migration owner must not allow login")

        schemas = connection.execute(
            """
            SELECT nspname, pg_get_userbyid(nspowner) AS owner
            FROM pg_namespace
            WHERE nspname IN ('core', 'evidence', 'migration')
            """
        ).fetchall()

        if {
            row["nspname"]: row["owner"]
            for row in schemas
        } != {
            "core": "aurora_migrator",
            "evidence": "aurora_migrator",
            "migration": "aurora_migrator",
        }:
            raise RuntimeError("Incomplete PostgreSQL bootstrap: schemas")

        registry = connection.execute(
            """
            SELECT c.relkind,
                   pg_get_userbyid(c.relowner) AS owner
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'migration'
              AND c.relname = 'schema_migrations'
            """
        ).fetchone()

        if registry != {
            "relkind": "r",
            "owner": "aurora_migrator",
        }:
            raise RuntimeError("Incomplete PostgreSQL bootstrap: registry")

        created_login = not roles["aurora_app"]["rolcanlogin"]

        if created_login:
            connection.execute(
                sql.SQL(
                    "ALTER ROLE aurora_app LOGIN PASSWORD {}"
                ).format(sql.Literal(password))
            )

    with psycopg.connect(
        app_dsn,
        row_factory=dict_row,
        connect_timeout=5,
    ) as connection:
        identity = connection.execute(
            """
            SELECT current_user AS role,
                   session_user AS session_role,
                   current_database() AS database
            """
        ).fetchone()

        if identity != {
            "role": "aurora_app",
            "session_role": "aurora_app",
            "database": "aurora",
        }:
            raise RuntimeError("Unexpected application identity")

    if created_login:
        print("SUCCESS: application login provisioned")
    else:
        print("SUCCESS: existing application credentials verified")


if __name__ == "__main__":
    try:
        provision()
    except psycopg.Error:
        raise SystemExit(
            "ERROR: PostgreSQL provisioning failed"
        ) from None
