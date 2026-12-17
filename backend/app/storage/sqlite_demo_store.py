"""SQLite storage for prototype demo administration."""

import sqlite3
from contextlib import closing, contextmanager
from typing import Iterator

from app.db import database
from app.storage import sqlite_store


@contextmanager
def administrative_connection(
    *,
    write: bool = False,
) -> Iterator[sqlite3.Connection]:
    """Open both SQLite databases in a single transaction."""

    primary_path = database.DATABASE_PATH.resolve()
    evidence_path = sqlite_store.DATABASE_PATH.resolve()

    if primary_path == evidence_path:
        raise RuntimeError(
            "Primary and evidence databases must be distinct"
        )

    if not primary_path.is_file():
        raise RuntimeError("Primary SQLite database is missing")

    if not evidence_path.is_file():
        raise RuntimeError("Evidence SQLite database is missing")

    with closing(database.get_connection()) as connection:
        connection.execute(
            "ATTACH DATABASE ? AS evidence",
            (str(evidence_path),),
        )

        if write:
            for schema in ("main", "evidence"):
                journal = connection.execute(
                    f"PRAGMA {schema}.journal_mode"
                ).fetchone()[0]

                synchronous = connection.execute(
                    f"PRAGMA {schema}.synchronous"
                ).fetchone()[0]

                if journal != "delete" or synchronous < 2:
                    raise RuntimeError(
                        f"Unsupported administrative SQLite "
                        f"configuration for {schema}: "
                        f"journal={journal}, "
                        f"synchronous={synchronous}"
                    )

        with connection:
            connection.execute(
                "BEGIN IMMEDIATE" if write else "BEGIN"
            )
            yield connection


def get_counts(connection: sqlite3.Connection) -> dict[str, int]:
    """Count logical records without duplicating representations."""

    row = connection.execute(
        """
        WITH audit_ids AS (
            SELECT event_id
            FROM main.audit_events
            WHERE event_id IS NOT NULL

            UNION

            SELECT event_id
            FROM evidence.audit_events
            WHERE event_id IS NOT NULL
        ),
        logical_cases AS (
            SELECT review_case_id AS case_id, status
            FROM evidence.review_cases
            WHERE review_case_id IS NOT NULL

            UNION ALL

            SELECT c.case_id, c.status
            FROM main.review_cases AS c
            WHERE c.case_id IS NOT NULL
              AND NOT EXISTS (
                SELECT 1
                FROM evidence.review_cases AS e
                WHERE e.review_case_id = c.case_id
            )
        )
        SELECT
            (SELECT COUNT(*) FROM audit_ids)
                AS audit_events_count,
            COUNT(*) AS review_cases_count,
            COUNT(*) FILTER (
                WHERE status = 'Pending review'
            ) AS pending_cases_count,
            COUNT(*) FILTER (
                WHERE status = 'Approved'
            ) AS approved_cases_count,
            COUNT(*) FILTER (
                WHERE status = 'Rejected'
            ) AS rejected_cases_count
        FROM logical_cases
        """
    ).fetchone()

    return dict(row)


def reset_data(
    connection: sqlite3.Connection,
) -> tuple[int, int]:
    """Clear both databases within the caller's transaction."""

    if not connection.in_transaction:
        raise RuntimeError(
            "Administrative SQLite transaction required"
        )

    counts = get_counts(connection)

    connection.execute("DELETE FROM evidence.audit_events")
    connection.execute("DELETE FROM main.audit_events")
    connection.execute("DELETE FROM evidence.review_cases")
    connection.execute("DELETE FROM main.review_cases")

    return (
        counts["audit_events_count"],
        counts["review_cases_count"],
    )
