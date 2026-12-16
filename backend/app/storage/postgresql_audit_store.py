"""Transactional PostgreSQL persistence for audit events."""

import json
from datetime import datetime, timezone

from psycopg import Connection

from app.schemas.audit_event import AuditEvent


GENERATED_ID_PREFIX = "AUDIT-DA-2026-"

CORE_COLUMNS = (
    "event_id",
    "timestamp",
    "module",
    "action_type",
    "status",
    "risk_level",
    "decision",
    "reasons",
    "case_id",
    "user_message",
    "actor_id",
    "actor_type",
    "source_module",
    "action",
    "object_type",
    "object_id",
    "severity",
    "risk_score",
    "summary",
    "evidence_reference",
    "review_case_id",
    "correlation_id",
    "immutable_note",
    "metadata",
)

EVIDENCE_COLUMNS = (
    "event_id",
    "timestamp",
    "actor_id",
    "actor_type",
    "source_module",
    "action",
    "object_type",
    "object_id",
    "decision",
    "severity",
    "risk_score",
    "summary",
    "evidence_reference",
    "review_case_id",
    "correlation_id",
    "immutable_note",
    "metadata_json",
    "created_at",
)


def next_event_id(connection: Connection) -> str:
    row = connection.execute(
        """
        SELECT nextval(
            'core.audit_event_number_seq'::regclass
        ) AS number
        """
    ).fetchone()

    return f"{GENERATED_ID_PREFIX}{row['number']:03d}"


def write_core_event(
    connection: Connection,
    event: AuditEvent,
    *,
    replace: bool = True,
    ignore_conflict: bool = False,
) -> None:
    if replace and ignore_conflict:
        raise ValueError(
            "replace and ignore_conflict are mutually exclusive"
        )

    values = event.model_dump()

    values["reasons"] = json.dumps(event.reasons)
    values["metadata"] = json.dumps(event.metadata)

    columns = ", ".join(CORE_COLUMNS)
    placeholders = ", ".join(["%s"] * len(CORE_COLUMNS))

    sql = (
        f"INSERT INTO core.audit_events ({columns}) "
        f"VALUES ({placeholders})"
    )

    if replace:
        updates = ", ".join(
            f"{column} = EXCLUDED.{column}"
            for column in CORE_COLUMNS
            if column != "event_id"
        )

        sql += (
            " ON CONFLICT (event_id) DO UPDATE SET "
            + updates
        )

    if ignore_conflict:
        sql += " ON CONFLICT (event_id) DO NOTHING"

    connection.execute(
        sql,
        tuple(values[column] for column in CORE_COLUMNS),
    )


def write_evidence_event(
    connection: Connection,
    event: AuditEvent,
    *,
    replace: bool = True,
) -> None:
    values = (
        event.event_id,
        event.timestamp,
        event.actor_id,
        event.actor_type,
        event.source_module or event.module,
        event.action or event.action_type,
        event.object_type,
        event.object_id,
        event.decision,
        event.severity or event.risk_level,
        event.risk_score,
        event.summary or " ".join(event.reasons),
        event.evidence_reference,
        event.review_case_id or event.case_id,
        event.correlation_id,
        event.immutable_note,
        json.dumps(event.metadata),
        datetime.now(timezone.utc).isoformat(),
    )

    columns = ", ".join(EVIDENCE_COLUMNS)
    placeholders = ", ".join(
        ["%s"] * len(EVIDENCE_COLUMNS)
    )

    sql = (
        f"INSERT INTO evidence.audit_events ({columns}) "
        f"VALUES ({placeholders})"
    )

    if replace:
        updates = ", ".join(
            f"{column} = EXCLUDED.{column}"
            for column in EVIDENCE_COLUMNS
            if column not in ("event_id", "created_at")
        )

        sql += (
            " ON CONFLICT (event_id) DO UPDATE SET "
            + updates
        )

    connection.execute(sql, values)


def write_event(
    connection: Connection,
    event: AuditEvent,
    *,
    replace: bool = True,
) -> None:
    """Write both representations in the caller's transaction."""

    write_core_event(
        connection,
        event,
        replace=replace,
    )

    write_evidence_event(
        connection,
        event,
        replace=replace,
    )


def _core_row_to_event(row) -> AuditEvent:
    values = dict(row)
    values["reasons"] = json.loads(values["reasons"])
    values["metadata"] = json.loads(
        values["metadata"] or "{}"
    )

    return AuditEvent(**values)


def _evidence_row_to_event(row) -> AuditEvent:
    return AuditEvent(
        event_id=row["event_id"],
        timestamp=row["timestamp"],
        module=row["source_module"] or "audit_events",
        action_type=row["action"] or "stored_event",
        status="created",
        risk_level=row["severity"],
        decision=row["decision"],
        reasons=[row["summary"]] if row["summary"] else [],
        case_id=row["review_case_id"],
        user_message=(
            "Stored locally in PostgreSQL prototype storage."
        ),
        actor_id=row["actor_id"],
        actor_type=row["actor_type"],
        source_module=row["source_module"],
        action=row["action"],
        object_type=row["object_type"],
        object_id=row["object_id"],
        severity=row["severity"],
        risk_score=row["risk_score"],
        summary=row["summary"],
        evidence_reference=row["evidence_reference"],
        review_case_id=row["review_case_id"],
        correlation_id=row["correlation_id"],
        immutable_note=row["immutable_note"],
        metadata=json.loads(row["metadata_json"] or "{}"),
        persisted=True,
    )


def list_core_events(
    connection: Connection,
) -> list[AuditEvent]:
    columns = ", ".join(CORE_COLUMNS)

    rows = connection.execute(
        f"SELECT {columns} "
        "FROM core.audit_events "
        "ORDER BY event_id ASC"
    ).fetchall()

    return [_core_row_to_event(row) for row in rows]


def list_persisted_events(
    connection: Connection,
) -> list[AuditEvent]:
    columns = ", ".join(
        column
        for column in EVIDENCE_COLUMNS
        if column != "created_at"
    )

    rows = connection.execute(
        f"SELECT {columns} "
        "FROM evidence.audit_events "
        "ORDER BY event_id ASC"
    ).fetchall()

    return [_evidence_row_to_event(row) for row in rows]


def get_persisted_event(
    connection: Connection,
    event_id: str,
) -> AuditEvent | None:
    columns = ", ".join(
        column
        for column in EVIDENCE_COLUMNS
        if column != "created_at"
    )

    row = connection.execute(
        f"SELECT {columns} "
        "FROM evidence.audit_events "
        "WHERE event_id = %s",
        (event_id,),
    ).fetchone()

    return _evidence_row_to_event(row) if row else None
