import json
import sqlite3
from datetime import datetime, timezone

from app.db.postgresql import (
    get_connection as get_postgresql_connection,
)
from app.services.audit_service import _audit_backend
from app.services.review_case_service import _review_backend
from app.storage import postgresql_demo_store, sqlite_demo_store
from app.schemas.audit_event import AuditEvent
from app.schemas.demo_admin import (
    DemoResetResponse,
    DemoSeedResponse,
    DemoStatusResponse,
)
from app.schemas.review_case import ReviewCase


def _demo_backend() -> str:
    audit_backend = _audit_backend()
    review_backend = _review_backend()

    if audit_backend != review_backend:
        raise RuntimeError(
            "Demo administration requires matching audit and review backends"
        )

    return audit_backend


class DemoAdminService:
    """Local prototype controls for seeded audit and compliance review data."""

    def get_status(self) -> DemoStatusResponse:
        if _demo_backend() == "postgresql":
            with get_postgresql_connection() as connection:
                counts = postgresql_demo_store.get_counts(connection)

            return DemoStatusResponse(
                **counts,
                database="PostgreSQL local prototype database",
                message="Local demo environment status loaded.",
            )

        with sqlite_demo_store.administrative_connection() as connection:
            counts = sqlite_demo_store.get_counts(connection)

        return DemoStatusResponse(
            **counts,
            database="SQLite local prototype database",
            message="Local demo environment status loaded.",
        )

    def reset_demo_data(self) -> DemoResetResponse:
        if _demo_backend() == "postgresql":
            with get_postgresql_connection() as connection:
                deleted_audit_events, deleted_review_cases = (
                    postgresql_demo_store.reset_data(connection)
                )

            return DemoResetResponse(
                status="cleared",
                deleted_audit_events=deleted_audit_events,
                deleted_review_cases=deleted_review_cases,
                message="Local demo audit events and review cases were cleared.",
            )

        with sqlite_demo_store.administrative_connection(
            write=True,
        ) as connection:
            deleted_audit_events, deleted_review_cases = (
                sqlite_demo_store.reset_data(connection)
            )

        return DemoResetResponse(
            status="cleared",
            deleted_audit_events=deleted_audit_events,
            deleted_review_cases=deleted_review_cases,
            message="Local demo audit events and review cases were cleared.",
        )

    def seed_demo_data(self) -> DemoSeedResponse:
        backend = _demo_backend()
        timestamp = datetime.now(timezone.utc).isoformat()
        review_cases = self._build_seed_cases(timestamp)
        audit_events = self._build_seed_audit_events(timestamp)

        if backend == "postgresql":
            with get_postgresql_connection() as connection:
                created_audit_events, created_review_cases = (
                    postgresql_demo_store.seed_data(
                        connection,
                        review_cases,
                        audit_events,
                    )
                )

            return DemoSeedResponse(
                status="seeded",
                created_audit_events=created_audit_events,
                created_review_cases=created_review_cases,
                message="Local demo audit events and review cases were seeded.",
            )

        with sqlite_demo_store.administrative_connection(
            write=True,
        ) as connection:
            sqlite_demo_store.reset_data(connection)
            self._insert_review_cases(connection, review_cases)
            self._insert_audit_events(connection, audit_events)

        return DemoSeedResponse(
            status="seeded",
            created_audit_events=len(audit_events),
            created_review_cases=len(review_cases),
            message="Local demo audit events and review cases were seeded.",
        )

    def _build_seed_cases(self, timestamp: str) -> list[ReviewCase]:
        return [
            ReviewCase(
                case_id="CASE-DA-2026-001",
                created_at=timestamp,
                case_type="external_withdrawal_review",
                title="External BTC withdrawal",
                status="Pending review",
                risk_level="medium",
                reasons=["first_time_external_address"],
                customer="Claudio Demo",
                action_type="withdrawal_pending_review",
                asset="BTC",
                amount=0.1,
                network="Bitcoin",
                destination_address="demo-btc-external-address",
                wallet_type="external_wallet",
            ),
            ReviewCase(
                case_id="CASE-DA-2026-002",
                created_at=timestamp,
                case_type="digital_asset_payment_review",
                title="Digital asset invoice payment",
                status="Approved",
                risk_level="medium",
                reasons=[
                    "eligible_business_recipient",
                    "high_value_digital_asset_payment",
                ],
                customer="Claudio Demo",
                action_type="digital_asset_payment_pending_review",
                asset="USDC",
                amount=750.0,
                network="banking settlement",
                destination_address="Aurora Telecom Oyj",
                wallet_type="verified_business_recipient",
                reviewer_decision="approve",
                reviewer_notes=(
                    "Simulated reviewer approved the payment after reviewing "
                    "the evidence timeline."
                ),
            ),
            ReviewCase(
                case_id="CASE-DA-2026-003",
                created_at=timestamp,
                case_type="buy_sell_review",
                title="Digital asset buy/sell review",
                status="Pending review",
                risk_level="medium",
                reasons=["supported_asset", "high_value_buy_request"],
                customer="Claudio Demo",
                action_type="buy_sell_pending_review",
                asset="BTC",
                amount=750.0,
                network="banking settlement",
                destination_address="Aurora Digital Assets Wallet",
                wallet_type="internal_custodial_wallet_concept",
            ),
        ]

    def _build_seed_audit_events(self, timestamp: str) -> list[AuditEvent]:
        return [
            AuditEvent(
                event_id="AUDIT-DA-2026-001",
                timestamp=timestamp,
                module="withdrawals",
                action_type="withdrawal_pending_review",
                status="pending_review",
                risk_level="medium",
                decision="pending_review",
                reasons=["first_time_external_address"],
                case_id="CASE-DA-2026-001",
                user_message=(
                    "Your external transfer request is pending security review."
                ),
            ),
            AuditEvent(
                event_id="AUDIT-DA-2026-002",
                timestamp=timestamp,
                module="payments",
                action_type="digital_asset_payment_pending_review",
                status="pending_review",
                risk_level="medium",
                decision="pending_review",
                reasons=[
                    "eligible_business_recipient",
                    "high_value_digital_asset_payment",
                ],
                case_id="CASE-DA-2026-002",
                user_message=(
                    "Your digital asset payment request is pending security review."
                ),
            ),
            AuditEvent(
                event_id="AUDIT-DA-2026-003",
                timestamp=timestamp,
                module="review_cases",
                action_type="reviewer_decision_recorded",
                status="Approved",
                reasons=[],
                case_id="CASE-DA-2026-002",
                user_message="Reviewer decision recorded.",
            ),
            AuditEvent(
                event_id="AUDIT-DA-2026-004",
                timestamp=timestamp,
                module="buy_sell",
                action_type="buy_sell_pending_review",
                status="pending_review",
                risk_level="medium",
                decision="pending_review",
                reasons=["supported_asset", "high_value_buy_request"],
                case_id="CASE-DA-2026-003",
                user_message="Your simulated buy request is pending security review.",
            ),
        ]

    def _insert_review_cases(
        self,
        connection: sqlite3.Connection,
        review_cases: list[ReviewCase],
    ) -> None:
        connection.executemany(
            """
            INSERT INTO main.review_cases (
                case_id,
                created_at,
                case_type,
                title,
                status,
                risk_level,
                reasons,
                customer,
                action_type,
                asset,
                amount,
                network,
                destination_address,
                wallet_type,
                reviewer_decision,
                reviewer_notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    case.case_id,
                    case.created_at,
                    case.case_type,
                    case.title,
                    case.status,
                    case.risk_level,
                    json.dumps(case.reasons),
                    case.customer,
                    case.action_type,
                    case.asset,
                    case.amount,
                    case.network,
                    case.destination_address,
                    case.wallet_type,
                    case.reviewer_decision,
                    case.reviewer_notes,
                )
                for case in review_cases
            ],
        )

    def _insert_audit_events(
        self,
        connection: sqlite3.Connection,
        audit_events: list[AuditEvent],
    ) -> None:
        connection.executemany(
            """
            INSERT INTO main.audit_events (
                event_id,
                timestamp,
                module,
                action_type,
                status,
                risk_level,
                decision,
                reasons,
                case_id,
                user_message
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    event.event_id,
                    event.timestamp,
                    event.module,
                    event.action_type,
                    event.status,
                    event.risk_level,
                    event.decision,
                    json.dumps(event.reasons),
                    event.case_id,
                    event.user_message,
                )
                for event in audit_events
            ],
        )


demo_admin_service = DemoAdminService()
