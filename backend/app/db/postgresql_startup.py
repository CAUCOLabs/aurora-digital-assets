"""Read-only PostgreSQL startup validation."""

import psycopg

from app.db.postgresql import get_connection


REQUIRED_TABLES = (
    "core.bank_customers",
    "core.auth_challenges",
    "core.bank_sessions",
    "core.audit_events",
    "core.review_cases",
    "evidence.audit_events",
    "evidence.review_cases",
)

REQUIRED_SEQUENCES = (
    "core.audit_event_number_seq",
    "core.review_case_number_seq",
    "evidence.audit_events_id_seq",
    "evidence.review_cases_id_seq",
)


def validate_postgresql_startup() -> None:
    """Reject unavailable or incompatible PostgreSQL storage."""

    try:
        with get_connection() as connection:
            connection.execute("SET TRANSACTION READ ONLY")
            connection.execute("SET LOCAL statement_timeout = '5s'")

            identity = connection.execute(
                """
                SELECT
                    current_user AS role,
                    session_user AS session_role,
                    current_database() AS database
                """
            ).fetchone()

            if (
                identity["role"] != "aurora_app"
                or identity["session_role"] != "aurora_app"
                or identity["database"] != "aurora"
            ):
                raise RuntimeError(
                    "PostgreSQL application identity mismatch"
                )

            for schema in ("core", "evidence"):
                result = connection.execute(
                    """
                    SELECT has_schema_privilege(
                        current_user, %s, 'USAGE'
                    ) AS allowed
                    """,
                    (schema,),
                ).fetchone()

                if not result["allowed"]:
                    raise RuntimeError(
                        f"Missing PostgreSQL schema access: {schema}"
                    )

            for table in REQUIRED_TABLES:
                result = connection.execute(
                    """
                    SELECT
                        c.relkind IN ('r', 'p') AS valid_table,
                        has_table_privilege(
                            current_user, c.oid, 'SELECT'
                        ) AS can_select,
                        has_table_privilege(
                            current_user, c.oid, 'INSERT'
                        ) AS can_insert,
                        has_table_privilege(
                            current_user, c.oid, 'UPDATE'
                        ) AS can_update,
                        has_table_privilege(
                            current_user, c.oid, 'DELETE'
                        ) AS can_delete
                    FROM pg_catalog.pg_class AS c
                    WHERE c.oid = pg_catalog.to_regclass(%s)
                    """,
                    (table,),
                ).fetchone()

                if result is None or not result["valid_table"]:
                    raise RuntimeError(
                        f"Missing PostgreSQL table: {table}"
                    )

                if not all(
                    result[key]
                    for key in (
                        "can_select",
                        "can_insert",
                        "can_update",
                        "can_delete",
                    )
                ):
                    raise RuntimeError(
                        f"Insufficient PostgreSQL table privileges: {table}"
                    )

            for sequence in REQUIRED_SEQUENCES:
                result = connection.execute(
                    """
                    SELECT
                        c.relkind = 'S' AS valid_sequence,
                        has_sequence_privilege(
                            current_user, c.oid, 'USAGE'
                        ) AS allowed
                    FROM pg_catalog.pg_class AS c
                    WHERE c.oid = pg_catalog.to_regclass(%s)
                      AND c.relkind = 'S'
                    """,
                    (sequence,),
                ).fetchone()

                if result is None or not result["valid_sequence"]:
                    raise RuntimeError(
                        f"Missing PostgreSQL sequence: {sequence}"
                    )

                if not result["allowed"]:
                    raise RuntimeError(
                        f"Insufficient PostgreSQL sequence privileges: "
                        f"{sequence}"
                    )

    except psycopg.Error:
        raise RuntimeError(
            "PostgreSQL startup validation failed"
        ) from None
