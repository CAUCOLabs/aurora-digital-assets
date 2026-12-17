"""PostgreSQL storage for prototype demo administration."""

from psycopg import Connection

from app.db.postgresql_coordination import lock_administrative_data
from app.schemas.audit_event import AuditEvent
from app.schemas.review_case import ReviewCase
from app.storage import (
    postgresql_audit_store,
    postgresql_review_store,
)


def get_counts(connection: Connection) -> dict[str, int]:
    """Count logical records using a single database snapshot."""

    return connection.execute(
        """
        WITH audit_ids AS (
            SELECT event_id
            FROM core.audit_events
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
            FROM core.review_cases AS c
            WHERE NOT EXISTS (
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


def _delete_records(connection: Connection) -> None:
    connection.execute("DELETE FROM evidence.audit_events")
    connection.execute("DELETE FROM core.audit_events")
    connection.execute("DELETE FROM evidence.review_cases")
    connection.execute("DELETE FROM core.review_cases")


def reset_data(connection: Connection) -> tuple[int, int]:
    """Clear both schemas within the caller's transaction."""

    lock_administrative_data(connection)

    counts = get_counts(connection)

    _delete_records(connection)

    return (
        counts["audit_events_count"],
        counts["review_cases_count"],
    )


def seed_data(
    connection: Connection,
    review_cases: list[ReviewCase],
    audit_events: list[AuditEvent],
) -> tuple[int, int]:
    """Replace demo records atomically without resetting sequences."""

    lock_administrative_data(connection)

    _delete_records(connection)

    for case in review_cases:
        postgresql_review_store.write_case(
            connection,
            case,
            replace=False,
        )

    for event in audit_events:
        postgresql_audit_store.write_event(
            connection,
            event,
            replace=False,
        )

    return len(audit_events), len(review_cases)
