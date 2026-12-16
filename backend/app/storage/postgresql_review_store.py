"""Transactional PostgreSQL persistence for review cases."""

import json

from psycopg import Connection

from app.schemas.review_case import ReviewCase


GENERATED_ID_PREFIX = "CASE-DA-2026-"

CORE_COLUMNS = (
    "case_id",
    "created_at",
    "case_type",
    "title",
    "status",
    "risk_level",
    "reasons",
    "customer",
    "action_type",
    "asset",
    "amount",
    "network",
    "destination_address",
    "wallet_type",
    "reviewer_decision",
    "reviewer_notes",
)

EVIDENCE_COLUMNS = (
    "review_case_id",
    "created_at",
    "source_module",
    "source_id",
    "source_action_id",
    "title",
    "summary",
    "priority",
    "status",
    "reviewer_id",
    "recommended_next_action",
    "audit_event_id",
    "correlation_id",
    "metadata_json",
)

METADATA_FIELDS = (
    "case_type",
    "risk_level",
    "reasons",
    "customer",
    "action_type",
    "asset",
    "amount",
    "network",
    "destination_address",
    "wallet_type",
    "reviewer_decision",
    "reviewer_notes",
)


def next_case_id(connection: Connection) -> str:
    row = connection.execute(
        """
        SELECT nextval(
            'core.review_case_number_seq'::regclass
        ) AS number
        """
    ).fetchone()

    return f"{GENERATED_ID_PREFIX}{row['number']:03d}"


def build_case_metadata(case: ReviewCase) -> dict:
    """Preserve trace metadata and synchronize business fields."""

    return {
        **case.metadata,
        **{
            field: getattr(case, field)
            for field in METADATA_FIELDS
        },
    }


def write_core_case(
    connection: Connection,
    case: ReviewCase,
    *,
    replace: bool = False,
) -> None:
    values = case.model_dump()
    values["reasons"] = json.dumps(case.reasons)

    columns = ", ".join(CORE_COLUMNS)
    placeholders = ", ".join(["%s"] * len(CORE_COLUMNS))

    sql = (
        f"INSERT INTO core.review_cases ({columns}) "
        f"VALUES ({placeholders})"
    )

    if replace:
        updates = ", ".join(
            f"{column} = EXCLUDED.{column}"
            for column in CORE_COLUMNS
            if column != "case_id"
        )

        sql += (
            " ON CONFLICT (case_id) DO UPDATE SET "
            + updates
        )

    connection.execute(
        sql,
        tuple(values[column] for column in CORE_COLUMNS),
    )


def write_evidence_case(
    connection: Connection,
    case: ReviewCase,
    *,
    replace: bool = False,
) -> None:
    metadata = build_case_metadata(case)

    values = (
        case.case_id,
        case.created_at,
        case.source_module,
        case.source_id,
        case.source_action_id,
        case.title,
        " ".join(case.reasons),
        case.risk_level,
        case.status,
        case.reviewer_id,
        case.recommended_next_action,
        case.audit_event_id,
        case.correlation_id,
        json.dumps(metadata),
    )

    columns = ", ".join(EVIDENCE_COLUMNS)
    placeholders = ", ".join(
        ["%s"] * len(EVIDENCE_COLUMNS)
    )

    sql = (
        f"INSERT INTO evidence.review_cases ({columns}) "
        f"VALUES ({placeholders})"
    )

    if replace:
        updates = ", ".join(
            f"{column} = EXCLUDED.{column}"
            for column in EVIDENCE_COLUMNS
            if column != "review_case_id"
        )

        sql += (
            " ON CONFLICT (review_case_id) DO UPDATE SET "
            + updates
        )

    connection.execute(sql, values)


def write_case(
    connection: Connection,
    case: ReviewCase,
    *,
    replace: bool = False,
) -> None:
    """Write both representations in the caller's transaction."""

    write_core_case(
        connection,
        case,
        replace=replace,
    )

    write_evidence_case(
        connection,
        case,
        replace=replace,
    )


def _core_row_to_case(row) -> ReviewCase:
    values = dict(row)
    values["reasons"] = json.loads(values["reasons"])

    return ReviewCase(**values)


def _evidence_row_to_case(row) -> ReviewCase:
    metadata = json.loads(row["metadata_json"] or "{}")

    return ReviewCase(
        case_id=row["review_case_id"],
        created_at=row["created_at"],
        case_type=metadata.get(
            "case_type", "local_persisted_review"
        ),
        title=row["title"],
        status=row["status"],
        risk_level=row["priority"] or "medium",
        reasons=metadata.get(
            "reasons",
            [row["summary"]] if row["summary"] else [],
        ),
        customer=metadata.get(
            "customer", "Aurora Bank internal prototype"
        ),
        action_type=metadata.get(
            "action_type", "review_case_prepared"
        ),
        asset=metadata.get(
            "asset", "digital_assets_controls"
        ),
        amount=metadata.get("amount", 0.0),
        network=metadata.get(
            "network", "internal_review_workflow"
        ),
        destination_address=metadata.get(
            "destination_address", row["source_id"] or ""
        ),
        wallet_type=metadata.get(
            "wallet_type", "internal_review"
        ),
        reviewer_decision=metadata.get("reviewer_decision"),
        reviewer_notes=metadata.get("reviewer_notes"),
        persisted=True,
        source_module=row["source_module"],
        source_id=row["source_id"],
        source_action_id=row["source_action_id"],
        reviewer_id=row["reviewer_id"],
        recommended_next_action=row["recommended_next_action"],
        audit_event_id=row["audit_event_id"],
        correlation_id=row["correlation_id"],
        metadata=metadata,
    )


def list_core_cases(
    connection: Connection,
) -> list[ReviewCase]:
    columns = ", ".join(CORE_COLUMNS)

    rows = connection.execute(
        f"SELECT {columns} "
        "FROM core.review_cases "
        "ORDER BY case_id ASC"
    ).fetchall()

    return [_core_row_to_case(row) for row in rows]


def list_persisted_cases(
    connection: Connection,
) -> list[ReviewCase]:
    columns = ", ".join(EVIDENCE_COLUMNS)

    rows = connection.execute(
        f"SELECT {columns} "
        "FROM evidence.review_cases "
        "ORDER BY review_case_id ASC"
    ).fetchall()

    return [_evidence_row_to_case(row) for row in rows]


def get_core_case(
    connection: Connection,
    case_id: str,
) -> ReviewCase | None:
    columns = ", ".join(CORE_COLUMNS)

    row = connection.execute(
        f"SELECT {columns} "
        "FROM core.review_cases "
        "WHERE case_id = %s",
        (case_id,),
    ).fetchone()

    return _core_row_to_case(row) if row else None


def get_persisted_case(
    connection: Connection,
    case_id: str,
) -> ReviewCase | None:
    columns = ", ".join(EVIDENCE_COLUMNS)

    row = connection.execute(
        f"SELECT {columns} "
        "FROM evidence.review_cases "
        "WHERE review_case_id = %s",
        (case_id,),
    ).fetchone()

    return _evidence_row_to_case(row) if row else None


def lock_case(
    connection: Connection,
    case_id: str,
) -> None:
    """Serialize cooperative writers for a review case.

    The lock is automatically released at transaction end.
    It also protects identifiers without existing rows.
    """

    if connection.autocommit:
        raise RuntimeError(
            "Review case locking requires a transaction"
        )

    if not case_id or case_id != case_id.strip().upper():
        raise ValueError(
            "A normalized review case identifier is required"
        )

    connection.execute(
        """
        SELECT pg_catalog.pg_advisory_xact_lock(
            pg_catalog.hashtextextended(
                %s::text,
                0::bigint
            )
        )
        """,
        (f"aurora:review-case:{case_id}",),
    )
