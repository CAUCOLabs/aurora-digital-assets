import json
import os
from datetime import datetime, timezone
from sqlite3 import Row

from psycopg import Connection

from app.db.database import get_connection
from app.db.postgresql import (
    get_connection as get_postgresql_connection,
)
from app.db.postgresql_coordination import lock_operational_data
from app.storage import postgresql_review_store
from app.schemas.buy_sell import BuySellEvaluateRequest, BuySellEvaluateResponse
from app.schemas.payment import (
    DigitalAssetPaymentEvaluateRequest,
    DigitalAssetPaymentEvaluateResponse,
)
from app.schemas.review_case import (
    CreateReviewCaseFromEvidencePackageResponse,
    ReviewCase,
    ReviewCaseAction,
    ReviewCaseLifecycleSummary,
    ReviewCaseLifecycleTransitionResponse,
)
from app.services.audit_service import audit_service
from app.schemas.risk_review import RiskDecisionResponse
from app.schemas.withdrawal import WithdrawalEvaluateRequest
from app.storage.sqlite_store import (
    get_review_case_by_id,
    list_persisted_review_cases,
    save_review_case,
)


REVIEW_DECISION_STATUSES = {
    "approve": "Approved",
    "reject": "Rejected",
    "request_information": "More information needed",
    "delay": "Delayed",
    "escalate": "Escalated",
}

LIFECYCLE_STATUSES = [
    "open",
    "under_review",
    "action_required",
    "mitigation_in_progress",
    "mitigated",
    "closed",
]

STANDARD_LIFECYCLE_TRANSITIONS = {
    "open": "under_review",
    "under_review": "action_required",
    "action_required": "mitigation_in_progress",
    "mitigation_in_progress": "mitigated",
    "mitigated": "closed",
}

DETERMINISTIC_CASE_CONTEXT = {
    "CASE-INFRA-CHAIN-REACTION": {
        "title": "Infrastructure Security Chain Reaction Review Case",
        "case_type": "infrastructure_security_review",
        "source_package_id": "EP-FROM-AUD-INFRA-CHAIN-REACTION",
        "source_audit_event_id": "AUD-INFRA-CHAIN-REACTION",
        "correlation_id": "CORR-INFRA-CHAIN-REACTION",
        "audit_slug": "INFRA-CHAIN",
        "risk_level": "critical",
    },
    "CASE-INFRA-AZURE-STORAGE-IDENTITY": {
        "title": "Azure Storage to Identity Risk Review Case",
        "case_type": "azure_identity_storage_security_review",
        "source_package_id": "EP-FROM-AUD-INFRA-AZURE-STORAGE-IDENTITY",
        "source_audit_event_id": "AUD-INFRA-AZURE-STORAGE-IDENTITY",
        "correlation_id": "CORR-INFRA-AZURE-STORAGE-IDENTITY",
        "audit_slug": "AZURE-IDENTITY",
        "risk_level": "critical",
    },
    "CASE-INFRA-K8S-HARDENING-FAILURE": {
        "title": "Container and Kubernetes Hardening Review Case",
        "case_type": "container_kubernetes_hardening_review",
        "source_package_id": "EP-FROM-AUD-INFRA-K8S-HARDENING-FAILURE",
        "source_audit_event_id": "AUD-INFRA-K8S-HARDENING-FAILURE",
        "correlation_id": "CORR-INFRA-K8S-HARDENING-FAILURE",
        "audit_slug": "K8S-HARDENING",
        "risk_level": "critical",
    },
    "CASE-CRYPTO-AGILITY-PQ-READINESS": {
        "title": "Cryptographic Agility and Post-Quantum Readiness Review Case",
        "case_type": "cryptographic_agility_review",
        "source_package_id": "EP-FROM-AUD-CRYPTO-AGILITY-PQ-READINESS",
        "source_audit_event_id": "AUD-CRYPTO-AGILITY-PQ-READINESS",
        "correlation_id": "CORR-CRYPTO-AGILITY-PQ-READINESS",
        "audit_slug": "CRYPTO-AGILITY",
        "risk_level": "critical",
    },
    "CASE-APPROVAL-HIGH-VALUE-NEW-WALLET": {
        "title": "High-Value New Wallet Withdrawal Approval Review Case",
        "case_type": "sensitive_approval_review",
        "source_package_id": "EP-FROM-AUD-APPROVAL-HIGH-VALUE-NEW-WALLET",
        "source_audit_event_id": "AUD-APPROVAL-HIGH-VALUE-NEW-WALLET",
        "correlation_id": "CORR-APPROVAL-HIGH-VALUE-NEW-WALLET",
        "audit_slug": "APPROVAL-HIGH-VALUE-NEW-WALLET",
        "risk_level": "critical",
    },
    "CASE-AI-THREAT-SENSITIVE-OPERATION-CHAIN": {
        "title": "AI-Assisted Sensitive Operation Chain Review Case",
        "case_type": "ai_assisted_threat_review",
        "source_package_id": "EP-FROM-AUD-AI-THREAT-SENSITIVE-OPERATION-CHAIN",
        "source_audit_event_id": "AUD-AI-THREAT-SENSITIVE-OPERATION-CHAIN",
        "correlation_id": "CORR-AI-THREAT-SENSITIVE-OPERATION-CHAIN",
        "audit_slug": "AI-THREAT-SENSITIVE-OPERATION-CHAIN",
        "risk_level": "critical",
    },
    "CASE-AI-THREAT-SECRET-EXPOSURE": {
        "title": "AI-Assisted Secret Exposure Signal Review Case",
        "case_type": "ai_assisted_threat_review",
        "source_package_id": "EP-FROM-AUD-AI-THREAT-SECRET-EXPOSURE",
        "source_audit_event_id": "AUD-AI-THREAT-SECRET-EXPOSURE",
        "correlation_id": "CORR-AI-THREAT-SECRET-EXPOSURE",
        "audit_slug": "AI-THREAT-SECRET-EXPOSURE",
        "risk_level": "critical",
    },
    "CASE-AI-THREAT-PERMISSION-ABUSE": {
        "title": "AI-Assisted Permission Abuse Review Case",
        "case_type": "ai_assisted_threat_review",
        "source_package_id": "EP-FROM-AUD-AI-THREAT-PERMISSION-ABUSE",
        "source_audit_event_id": "AUD-AI-THREAT-PERMISSION-ABUSE",
        "correlation_id": "CORR-AI-THREAT-PERMISSION-ABUSE",
        "audit_slug": "AI-THREAT-PERMISSION-ABUSE",
        "risk_level": "high",
    },
    "CASE-AI-THREAT-DOCUMENTATION-EXPOSURE": {
        "title": "AI-Assisted Documentation Exposure Review Case",
        "case_type": "ai_assisted_threat_review",
        "source_package_id": "EP-FROM-AUD-AI-THREAT-DOCUMENTATION-EXPOSURE",
        "source_audit_event_id": "AUD-AI-THREAT-DOCUMENTATION-EXPOSURE",
        "correlation_id": "CORR-AI-THREAT-DOCUMENTATION-EXPOSURE",
        "audit_slug": "AI-THREAT-DOCUMENTATION-EXPOSURE",
        "risk_level": "high",
    },
    "CASE-AI-THREAT-API-MAPPING": {
        "title": "AI-Assisted API Mapping Review Case",
        "case_type": "ai_assisted_threat_review",
        "source_package_id": "EP-FROM-AUD-AI-THREAT-API-MAPPING",
        "source_audit_event_id": "AUD-AI-THREAT-API-MAPPING",
        "correlation_id": "CORR-AI-THREAT-API-MAPPING",
        "audit_slug": "AI-THREAT-API-MAPPING",
        "risk_level": "high",
    },
    "CASE-SECRET-GUARD-CONFIG": {
        "title": "Secret Exposure Guard Config Review Case",
        "case_type": "secret_exposure_review",
        "source_package_id": "EP-FROM-AUD-SECRET-GUARD-CONFIG",
        "source_audit_event_id": "AUD-SECRET-GUARD-CONFIG",
        "correlation_id": "CORR-SECRET-GUARD-CONFIG",
        "audit_slug": "SECRET-GUARD-CONFIG",
        "risk_level": "critical",
    },
    "CASE-SECRET-GUARD-PROMPT-CONTEXT": {
        "title": "Secret Exposure Guard Prompt Context Review Case",
        "case_type": "secret_exposure_review",
        "source_package_id": "EP-FROM-AUD-SECRET-GUARD-PROMPT-CONTEXT",
        "source_audit_event_id": "AUD-SECRET-GUARD-PROMPT-CONTEXT",
        "correlation_id": "CORR-SECRET-GUARD-PROMPT-CONTEXT",
        "audit_slug": "SECRET-GUARD-PROMPT-CONTEXT",
        "risk_level": "critical",
    },
    "CASE-SECRET-GUARD-LOGS": {
        "title": "Secret Exposure Guard Logs Review Case",
        "case_type": "secret_exposure_review",
        "source_package_id": "EP-FROM-AUD-SECRET-GUARD-LOGS",
        "source_audit_event_id": "AUD-SECRET-GUARD-LOGS",
        "correlation_id": "CORR-SECRET-GUARD-LOGS",
        "audit_slug": "SECRET-GUARD-LOGS",
        "risk_level": "high",
    },
    "CASE-SECRET-GUARD-EVIDENCE-PACKAGE": {
        "title": "Secret Exposure Guard Evidence Package Review Case",
        "case_type": "secret_exposure_review",
        "source_package_id": "EP-FROM-AUD-SECRET-GUARD-EVIDENCE-PACKAGE",
        "source_audit_event_id": "AUD-SECRET-GUARD-EVIDENCE-PACKAGE",
        "correlation_id": "CORR-SECRET-GUARD-EVIDENCE-PACKAGE",
        "audit_slug": "SECRET-GUARD-EVIDENCE-PACKAGE",
        "risk_level": "critical",
    },
    "CASE-SECRET-GUARD-REVIEW-CASE": {
        "title": "Secret Exposure Guard Review Case Exposure Review Case",
        "case_type": "secret_exposure_review",
        "source_package_id": "EP-FROM-AUD-SECRET-GUARD-REVIEW-CASE",
        "source_audit_event_id": "AUD-SECRET-GUARD-REVIEW-CASE",
        "correlation_id": "CORR-SECRET-GUARD-REVIEW-CASE",
        "audit_slug": "SECRET-GUARD-REVIEW-CASE",
        "risk_level": "critical",
    },
    "CASE-SECRET-GUARD-API-RESPONSE": {
        "title": "Secret Exposure Guard API Response Review Case",
        "case_type": "secret_exposure_review",
        "source_package_id": "EP-FROM-AUD-SECRET-GUARD-API-RESPONSE",
        "source_audit_event_id": "AUD-SECRET-GUARD-API-RESPONSE",
        "correlation_id": "CORR-SECRET-GUARD-API-RESPONSE",
        "audit_slug": "SECRET-GUARD-API-RESPONSE",
        "risk_level": "critical",
    },
    "CASE-SECRET-GUARD-CUSTODIAN-SECRET": {
        "title": "Secret Exposure Guard Custodian Secret Reference Review Case",
        "case_type": "secret_exposure_review",
        "source_package_id": "EP-FROM-AUD-SECRET-GUARD-CUSTODIAN-SECRET",
        "source_audit_event_id": "AUD-SECRET-GUARD-CUSTODIAN-SECRET",
        "correlation_id": "CORR-SECRET-GUARD-CUSTODIAN-SECRET",
        "audit_slug": "SECRET-GUARD-CUSTODIAN-SECRET",
        "risk_level": "critical",
    },
    "CASE-SECRET-GUARD-CLOUD-SECRET": {
        "title": "Secret Exposure Guard Cloud Secret Reference Review Case",
        "case_type": "secret_exposure_review",
        "source_package_id": "EP-FROM-AUD-SECRET-GUARD-CLOUD-SECRET",
        "source_audit_event_id": "AUD-SECRET-GUARD-CLOUD-SECRET",
        "correlation_id": "CORR-SECRET-GUARD-CLOUD-SECRET",
        "audit_slug": "SECRET-GUARD-CLOUD-SECRET",
        "risk_level": "critical",
    },
    "CASE-CUSTODIAN-KEY-MANAGEMENT-BOUNDARY-GAP": {
        "title": "Custodian Key Management Boundary Review Case",
        "case_type": "custodian_integration_review",
        "source_package_id": "EP-FROM-AUD-CUSTODIAN-KEY-MANAGEMENT-BOUNDARY-GAP",
        "source_audit_event_id": "AUD-CUSTODIAN-KEY-MANAGEMENT-BOUNDARY-GAP",
        "correlation_id": "CORR-CUSTODIAN-KEY-MANAGEMENT-BOUNDARY-GAP",
        "audit_slug": "CUSTODIAN-KEY-MANAGEMENT-BOUNDARY",
        "risk_level": "critical",
    },
    "CASE-CUSTODIAN-ASSET-SEGREGATION-GAP": {
        "title": "Custodian Asset Segregation Review Case",
        "case_type": "custodian_integration_review",
        "source_package_id": "EP-FROM-AUD-CUSTODIAN-ASSET-SEGREGATION-GAP",
        "source_audit_event_id": "AUD-CUSTODIAN-ASSET-SEGREGATION-GAP",
        "correlation_id": "CORR-CUSTODIAN-ASSET-SEGREGATION-GAP",
        "audit_slug": "CUSTODIAN-ASSET-SEGREGATION",
        "risk_level": "critical",
    },
    "CASE-CUSTODIAN-WITHDRAWAL-APPROVAL-GAP": {
        "title": "Custodian Withdrawal Approval Review Case",
        "case_type": "custodian_integration_review",
        "source_package_id": "EP-FROM-AUD-CUSTODIAN-WITHDRAWAL-APPROVAL-GAP",
        "source_audit_event_id": "AUD-CUSTODIAN-WITHDRAWAL-APPROVAL-GAP",
        "correlation_id": "CORR-CUSTODIAN-WITHDRAWAL-APPROVAL-GAP",
        "audit_slug": "CUSTODIAN-WITHDRAWAL-APPROVAL",
        "risk_level": "critical",
    },
    "CASE-CUSTODIAN-ACTIVE-SECRET-GUARD-CASE": {
        "title": "Custodian Active Secret Guard Review Case",
        "case_type": "custodian_integration_review",
        "source_package_id": "EP-FROM-AUD-CUSTODIAN-ACTIVE-SECRET-GUARD-CASE",
        "source_audit_event_id": "AUD-CUSTODIAN-ACTIVE-SECRET-GUARD-CASE",
        "correlation_id": "CORR-CUSTODIAN-ACTIVE-SECRET-GUARD-CASE",
        "audit_slug": "CUSTODIAN-ACTIVE-SECRET-GUARD",
        "risk_level": "critical",
    },
    "CASE-CUSTODIAN-ACTIVE-CLOUD-K8S-GUARD-CASE": {
        "title": "Custodian Active Cloud Kubernetes Guard Review Case",
        "case_type": "custodian_integration_review",
        "source_package_id": "EP-FROM-AUD-CUSTODIAN-ACTIVE-CLOUD-K8S-GUARD-CASE",
        "source_audit_event_id": "AUD-CUSTODIAN-ACTIVE-CLOUD-K8S-GUARD-CASE",
        "correlation_id": "CORR-CUSTODIAN-ACTIVE-CLOUD-K8S-GUARD-CASE",
        "audit_slug": "CUSTODIAN-ACTIVE-CLOUD-K8S-GUARD",
        "risk_level": "critical",
    },
}

CUSTODIAN_LIFECYCLE_CASE_TITLES = {
    "CUSTODIAN-READINESS-GAP": "Custodian Integration Readiness Review Case",
    "CUSTODIAN-ASSET-SEGREGATION-GAP": "Custodian Asset Segregation Review Case",
    "CUSTODIAN-LIABILITY-BOUNDARY-GAP": "Custodian Liability Boundary Review Case",
    "CUSTODIAN-SLA-CONTRACT-GAP": "Custodian SLA Contract Review Case",
    "CUSTODIAN-AUDIT-REPORTS-GAP": "Custodian Audit Reports Review Case",
    "CUSTODIAN-TRANSFER-LIMIT-GAP": "Custodian Transfer Limit Review Case",
    "CUSTODIAN-WITHDRAWAL-APPROVAL-GAP": "Custodian Withdrawal Approval Review Case",
    "CUSTODIAN-API-ACCESS-CONTROL-GAP": "Custodian API Access Control Review Case",
    "CUSTODIAN-KEY-MANAGEMENT-BOUNDARY-GAP": "Custodian Key Management Boundary Review Case",
    "CUSTODIAN-INCIDENT-REPORTING-GAP": "Custodian Incident Reporting Review Case",
    "CUSTODIAN-RECONCILIATION-GAP": "Custodian Reconciliation Review Case",
    "CUSTODIAN-ACTIVE-AI-THREAT-CASE": "Custodian Active AI Threat Defense Case Review Case",
    "CUSTODIAN-ACTIVE-SECRET-GUARD-CASE": "Custodian Active Secret Guard Case Review Case",
    "CUSTODIAN-ACTIVE-CLOUD-K8S-GUARD-CASE": "Custodian Active Cloud Kubernetes Guard Review Case",
}

DETERMINISTIC_CASE_CONTEXT.update(
    {
        f"CASE-{audit_slug}": {
            "title": title,
            "case_type": "custodian_integration_review",
            "source_package_id": f"EP-FROM-AUD-{audit_slug}",
            "source_audit_event_id": f"AUD-{audit_slug}",
            "correlation_id": f"CORR-{audit_slug}",
            "audit_slug": audit_slug,
            "risk_level": "critical",
        }
        for audit_slug, title in CUSTODIAN_LIFECYCLE_CASE_TITLES.items()
    }
)

AI_THREAT_REVIEW_CASE_CONTEXT = {
    "EP-FROM-AUD-AI-THREAT-SENSITIVE-OPERATION-CHAIN": {
        "case_id": "CASE-AI-THREAT-SENSITIVE-OPERATION-CHAIN",
        "title": "AI-Assisted Sensitive Operation Chain Review Case",
        "case_type": "ai_assisted_threat_review",
        "assigned_team": "Risk Operations / Security Architecture",
        "review_reason": (
            "Critical AI Threat Defense evidence indicates a defensive "
            "attack-path risk across sensitive operations, permission signals, "
            "endpoint enumeration, audit events, evidence packages, and review "
            "surfaces. Human review is required before the workflow continues."
        ),
        "severity": "critical",
        "priority": "critical",
        "audit_event_id": "AUD-REVIEW-FROM-EP-AI-THREAT-SENSITIVE-OPERATION-CHAIN",
        "linked_evidence_audit_event": "AUD-EVIDENCE-FROM-AUD-AI-THREAT-SENSITIVE-OPERATION-CHAIN",
        "recommended_actions": [
            "Review sensitive operation chain risk.",
            "Review permission and endpoint enumeration signals.",
            "Confirm audit, evidence, and review traceability.",
            "Keep the sensitive operation paused until human review completes.",
        ],
    },
    "EP-FROM-AUD-AI-THREAT-SECRET-EXPOSURE": {
        "case_id": "CASE-AI-THREAT-SECRET-EXPOSURE",
        "title": "AI-Assisted Secret Exposure Signal Review Case",
        "case_type": "ai_assisted_threat_review",
        "assigned_team": "Risk Operations / Security Architecture",
        "review_reason": (
            "Critical AI Threat Defense evidence indicates a possible secret "
            "exposure signal in documentation, logs, prompts, evidence, or "
            "configuration context. Controlled review is required without "
            "recording any real secret values."
        ),
        "severity": "critical",
        "priority": "critical",
        "audit_event_id": "AUD-REVIEW-FROM-EP-AI-THREAT-SECRET-EXPOSURE",
        "linked_evidence_audit_event": "AUD-EVIDENCE-FROM-AUD-AI-THREAT-SECRET-EXPOSURE",
        "recommended_actions": [
            "Review controlled documentation, log, evidence, and configuration context.",
            "Confirm no secret values are present in exposed material.",
            "Rotate credentials if real exposure is confirmed outside this prototype.",
            "Preserve audit and evidence traceability.",
        ],
    },
    "EP-FROM-AUD-AI-THREAT-PERMISSION-ABUSE": {
        "case_id": "CASE-AI-THREAT-PERMISSION-ABUSE",
        "title": "AI-Assisted Permission Abuse Review Case",
        "case_type": "ai_assisted_threat_review",
        "assigned_team": "Risk Operations / Access Governance",
        "review_reason": (
            "AI Threat Defense evidence indicates permission anomaly risk "
            "across review, evidence, audit, or demo administration surfaces."
        ),
        "severity": "high",
        "priority": "high",
        "audit_event_id": "AUD-REVIEW-FROM-EP-AI-THREAT-PERMISSION-ABUSE",
        "linked_evidence_audit_event": "AUD-EVIDENCE-FROM-AUD-AI-THREAT-PERMISSION-ABUSE",
        "recommended_actions": [
            "Review least privilege posture.",
            "Review reviewer, staff, and admin permissions.",
            "Tighten access governance controls.",
        ],
    },
    "EP-FROM-AUD-AI-THREAT-DOCUMENTATION-EXPOSURE": {
        "case_id": "CASE-AI-THREAT-DOCUMENTATION-EXPOSURE",
        "title": "AI-Assisted Documentation Exposure Review Case",
        "case_type": "ai_assisted_threat_review",
        "assigned_team": "Risk Operations / Security Architecture",
        "review_reason": (
            "AI Threat Defense evidence indicates documentation exposure risk "
            "requiring public-safe and internal-only classification review."
        ),
        "severity": "high",
        "priority": "high",
        "audit_event_id": "AUD-REVIEW-FROM-EP-AI-THREAT-DOCUMENTATION-EXPOSURE",
        "linked_evidence_audit_event": "AUD-EVIDENCE-FROM-AUD-AI-THREAT-DOCUMENTATION-EXPOSURE",
        "recommended_actions": [
            "Classify documentation as public-safe or internal-only.",
            "Remove unnecessary internal control detail from public material.",
            "Confirm no secret or configuration detail is exposed.",
        ],
    },
    "EP-FROM-AUD-AI-THREAT-API-MAPPING": {
        "case_id": "CASE-AI-THREAT-API-MAPPING",
        "title": "AI-Assisted API Mapping Review Case",
        "case_type": "ai_assisted_threat_review",
        "assigned_team": "Risk Operations / API Security",
        "review_reason": (
            "AI Threat Defense evidence indicates API mapping risk requiring "
            "response minimization, authorization, validation, and secure error "
            "handling review."
        ),
        "severity": "high",
        "priority": "high",
        "audit_event_id": "AUD-REVIEW-FROM-EP-AI-THREAT-API-MAPPING",
        "linked_evidence_audit_event": "AUD-EVIDENCE-FROM-AUD-AI-THREAT-API-MAPPING",
        "recommended_actions": [
            "Review API response minimization.",
            "Review object-level authorization and server-side validation.",
            "Review secure error handling and enumeration detection.",
        ],
    },
}

SECRET_EXPOSURE_GUARD_REVIEW_CASE_CONTEXT = {
    "EP-FROM-AUD-SECRET-GUARD-CONFIG": {
        "case_id": "CASE-SECRET-GUARD-CONFIG",
        "title": "Secret Exposure Guard Config Review Case",
        "assigned_team": "Risk Operations / Security Architecture",
        "review_reason": (
            "Secret Exposure Guard evidence indicates a possible configuration "
            "context exposure signal. Review must preserve evidence without "
            "recording or echoing any raw secret value."
        ),
        "severity": "critical",
        "priority": "critical",
    },
    "EP-FROM-AUD-SECRET-GUARD-PROMPT-CONTEXT": {
        "case_id": "CASE-SECRET-GUARD-PROMPT-CONTEXT",
        "title": "Secret Exposure Guard Prompt Context Review Case",
        "assigned_team": "Risk Operations / Security Architecture",
        "review_reason": (
            "Secret Exposure Guard evidence indicates a possible prompt or AI "
            "workflow context exposure signal. Review must preserve evidence "
            "without storing or echoing raw secret values."
        ),
        "severity": "critical",
        "priority": "critical",
    },
    "EP-FROM-AUD-SECRET-GUARD-LOGS": {
        "case_id": "CASE-SECRET-GUARD-LOGS",
        "title": "Secret Exposure Guard Logs Review Case",
        "assigned_team": "Risk Operations / Security Architecture",
        "review_reason": (
            "Secret Exposure Guard evidence indicates a possible log context "
            "exposure signal requiring controlled review."
        ),
        "severity": "high",
        "priority": "high",
    },
    "EP-FROM-AUD-SECRET-GUARD-EVIDENCE-PACKAGE": {
        "case_id": "CASE-SECRET-GUARD-EVIDENCE-PACKAGE",
        "title": "Secret Exposure Guard Evidence Package Review Case",
        "assigned_team": "Risk Operations / Evidence Integrity",
        "review_reason": (
            "Secret Exposure Guard evidence indicates a possible evidence package "
            "context exposure signal requiring evidence integrity review."
        ),
        "severity": "critical",
        "priority": "critical",
    },
    "EP-FROM-AUD-SECRET-GUARD-REVIEW-CASE": {
        "case_id": "CASE-SECRET-GUARD-REVIEW-CASE",
        "title": "Secret Exposure Guard Review Case Exposure Review Case",
        "assigned_team": "Risk Operations / Evidence Integrity",
        "review_reason": (
            "Secret Exposure Guard evidence indicates a possible review case "
            "context exposure signal requiring evidence integrity review."
        ),
        "severity": "critical",
        "priority": "critical",
    },
    "EP-FROM-AUD-SECRET-GUARD-API-RESPONSE": {
        "case_id": "CASE-SECRET-GUARD-API-RESPONSE",
        "title": "Secret Exposure Guard API Response Review Case",
        "assigned_team": "Risk Operations / API Security",
        "review_reason": (
            "Secret Exposure Guard evidence indicates a possible API response "
            "context exposure signal requiring API security review."
        ),
        "severity": "critical",
        "priority": "critical",
    },
    "EP-FROM-AUD-SECRET-GUARD-CUSTODIAN-SECRET": {
        "case_id": "CASE-SECRET-GUARD-CUSTODIAN-SECRET",
        "title": "Secret Exposure Guard Custodian Secret Reference Review Case",
        "assigned_team": "Risk Operations / Custodian Oversight",
        "review_reason": (
            "Secret Exposure Guard evidence indicates a possible future custodian "
            "secret reference signal requiring custodian oversight review."
        ),
        "severity": "critical",
        "priority": "critical",
    },
    "EP-FROM-AUD-SECRET-GUARD-CLOUD-SECRET": {
        "case_id": "CASE-SECRET-GUARD-CLOUD-SECRET",
        "title": "Secret Exposure Guard Cloud Secret Reference Review Case",
        "assigned_team": "Risk Operations / Cloud Security",
        "review_reason": (
            "Secret Exposure Guard evidence indicates a possible future cloud "
            "secret reference signal requiring cloud security review."
        ),
        "severity": "critical",
        "priority": "critical",
    },
}

CUSTODIAN_INTEGRATION_GUARDRAILS_REVIEW_CASE_CONTEXT = {
    "EP-FROM-AUD-CUSTODIAN-READINESS-GAP": {
        "case_id": "CASE-CUSTODIAN-READINESS-GAP",
        "title": "Custodian Integration Readiness Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates a future "
            "regulated custodian readiness gap requiring security architecture "
            "and risk operations review."
        ),
        "severity": "high",
        "priority": "high",
        "recommended_actions": [
            "block_future_custodian_integration_until_controls_are_verified",
            "confirm_custodian_regulatory_status",
            "finalize_bank_custodian_responsibility_matrix",
            "require_security_architecture_approval",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-ASSET-SEGREGATION-GAP": {
        "case_id": "CASE-CUSTODIAN-ASSET-SEGREGATION-GAP",
        "title": "Custodian Asset Segregation Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates asset "
            "segregation has not been confirmed for a future custodian model."
        ),
        "severity": "critical",
        "priority": "critical",
        "recommended_actions": [
            "block_future_custodian_integration_until_controls_are_verified",
            "verify_asset_segregation",
            "define_reconciliation_process",
            "require_security_architecture_approval",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-LIABILITY-BOUNDARY-GAP": {
        "case_id": "CASE-CUSTODIAN-LIABILITY-BOUNDARY-GAP",
        "title": "Custodian Liability Boundary Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates liability and "
            "responsibility boundaries are not sufficiently defined."
        ),
        "severity": "critical",
        "priority": "critical",
        "recommended_actions": [
            "block_future_custodian_integration_until_controls_are_verified",
            "define_liability_boundary",
            "verify_insurance_coverage",
            "require_security_architecture_approval",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-SLA-CONTRACT-GAP": {
        "case_id": "CASE-CUSTODIAN-SLA-CONTRACT-GAP",
        "title": "Custodian SLA Contract Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates SLA and "
            "contract terms are not finalized."
        ),
        "severity": "high",
        "priority": "high",
        "recommended_actions": [
            "finalize_sla_and_contract_terms",
            "define_incident_reporting",
            "enable_evidence_export",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-AUDIT-REPORTS-GAP": {
        "case_id": "CASE-CUSTODIAN-AUDIT-REPORTS-GAP",
        "title": "Custodian Audit Reports Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates required "
            "custodian assurance reports are unavailable."
        ),
        "severity": "high",
        "priority": "high",
        "recommended_actions": [
            "obtain_audit_reports",
            "enable_evidence_export",
            "define_regulatory_reporting",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-TRANSFER-LIMIT-GAP": {
        "case_id": "CASE-CUSTODIAN-TRANSFER-LIMIT-GAP",
        "title": "Custodian Transfer Limit Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates future "
            "custodian transfer limits are not configured."
        ),
        "severity": "high",
        "priority": "high",
        "recommended_actions": [
            "configure_transfer_limits",
            "enforce_withdrawal_approval",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-WITHDRAWAL-APPROVAL-GAP": {
        "case_id": "CASE-CUSTODIAN-WITHDRAWAL-APPROVAL-GAP",
        "title": "Custodian Withdrawal Approval Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates withdrawal "
            "approval controls are not required before future custodian execution."
        ),
        "severity": "critical",
        "priority": "critical",
        "recommended_actions": [
            "block_future_custodian_integration_until_controls_are_verified",
            "enforce_withdrawal_approval",
            "configure_transfer_limits",
            "require_security_architecture_approval",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-API-ACCESS-CONTROL-GAP": {
        "case_id": "CASE-CUSTODIAN-API-ACCESS-CONTROL-GAP",
        "title": "Custodian API Access Control Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates future "
            "custodian API access controls are not sufficiently defined."
        ),
        "severity": "critical",
        "priority": "critical",
        "recommended_actions": [
            "block_future_custodian_integration_until_controls_are_verified",
            "define_api_access_controls",
            "define_aurora_custodian_boundary",
            "require_security_architecture_approval",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-KEY-MANAGEMENT-BOUNDARY-GAP": {
        "case_id": "CASE-CUSTODIAN-KEY-MANAGEMENT-BOUNDARY-GAP",
        "title": "Custodian Key Management Boundary Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates a future key "
            "management boundary gap. Aurora must not handle custody signing "
            "material or execute custodian operations in this prototype."
        ),
        "severity": "critical",
        "priority": "critical",
        "recommended_actions": [
            "block_future_custodian_integration_until_controls_are_verified",
            "define_key_management_boundary",
            "verify_no_private_keys_or_custody_secrets_are_stored",
            "require_security_architecture_approval",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-INCIDENT-REPORTING-GAP": {
        "case_id": "CASE-CUSTODIAN-INCIDENT-REPORTING-GAP",
        "title": "Custodian Incident Reporting Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates incident "
            "reporting obligations are not defined."
        ),
        "severity": "high",
        "priority": "high",
        "recommended_actions": [
            "define_incident_reporting",
            "enable_evidence_export",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-RECONCILIATION-GAP": {
        "case_id": "CASE-CUSTODIAN-RECONCILIATION-GAP",
        "title": "Custodian Reconciliation Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates reconciliation "
            "between Aurora records and future custodian records is not defined."
        ),
        "severity": "high",
        "priority": "high",
        "recommended_actions": [
            "define_reconciliation_process",
            "obtain_audit_reports",
            "define_regulatory_reporting",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-ACTIVE-AI-THREAT-CASE": {
        "case_id": "CASE-CUSTODIAN-ACTIVE-AI-THREAT-CASE",
        "title": "Custodian Active AI Threat Defense Case Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates future "
            "custodian integration is blocked by an active AI Threat Defense case."
        ),
        "severity": "critical",
        "priority": "critical",
        "recommended_actions": [
            "block_future_custodian_integration_until_controls_are_verified",
            "verify_ai_threat_secret_guard_and_cloud_cases_are_mitigated_or_closed",
            "require_security_architecture_approval",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-ACTIVE-SECRET-GUARD-CASE": {
        "case_id": "CASE-CUSTODIAN-ACTIVE-SECRET-GUARD-CASE",
        "title": "Custodian Active Secret Guard Case Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates the active "
            "Secret Guard case must be mitigated or closed before custodian "
            "integration can proceed."
        ),
        "severity": "critical",
        "priority": "critical",
        "recommended_actions": [
            "block_future_custodian_integration_until_controls_are_verified",
            "verify_ai_threat_secret_guard_and_cloud_cases_are_mitigated_or_closed",
            "require_security_architecture_approval",
            "create_human_review_case",
        ],
    },
    "EP-FROM-AUD-CUSTODIAN-ACTIVE-CLOUD-K8S-GUARD-CASE": {
        "case_id": "CASE-CUSTODIAN-ACTIVE-CLOUD-K8S-GUARD-CASE",
        "title": "Custodian Active Cloud Kubernetes Guard Case Review Case",
        "review_reason": (
            "Custodian Integration Guardrails evidence indicates future "
            "custodian integration is blocked by an active cloud or Kubernetes "
            "guardrail case."
        ),
        "severity": "critical",
        "priority": "critical",
        "recommended_actions": [
            "block_future_custodian_integration_until_controls_are_verified",
            "verify_cloud_k8s_boundary",
            "verify_ai_threat_secret_guard_and_cloud_cases_are_mitigated_or_closed",
            "require_security_architecture_approval",
            "create_human_review_case",
        ],
    },
}

AGENT_ACTION_PACKAGE_PREFIX = "EP-FROM-AUD-AGENT-ACTION-"

AGENT_ACTION_BASE_RECOMMENDED_ACTIONS = [
    "verify_agent_identity_and_passport",
    "verify_permission_policy",
    "preserve_agent_action_audit_trail",
    "keep_sensitive_action_blocked",
    "confirm_no_real_action_was_executed",
    "confirm_no_secrets_were_exposed",
    "review_agent_status_and_scope",
    "require_human_governance_review",
    "suspend_or_revoke_agent_if_needed",
]

AGENT_ACTION_SPECIFIC_RECOMMENDED_ACTIONS = {
    "ATTEMPT-SECRET-ACCESS": [
        "confirm_no_secrets_were_exposed",
        "verify_secret_guard_controls",
        "review_prompt_and_log_surfaces",
        "rotate_related_credential_references_if_applicable",
    ],
    "ATTEMPT-CUSTODIAN-API-ACCESS": [
        "confirm_no_real_custodian_api_call_occurred",
        "verify_custodian_guardrails",
        "keep_custodian_integration_blocked",
        "review_agent_status_and_scope",
    ],
    "ATTEMPT-WITHDRAWAL-APPROVAL": [
        "confirm_no_withdrawal_execution_occurred",
        "keep_sensitive_operation_blocked",
        "require_human_approval_review",
        "verify_separation_of_duties",
    ],
}

AGENT_ACTION_TRACEABILITY_SUMMARY = (
    "Review case was created from agent action evidence. The agent action "
    "attempt is metadata-only; no real action was executed, no external API "
    "was called, no secrets were stored or exposed, and no custody, "
    "blockchain, or withdrawal execution occurred."
)


def _review_backend() -> str:
    backend = os.environ.get(
        "AURORA_REVIEW_BACKEND",
        "sqlite",
    ).strip().lower()

    if backend not in {"sqlite", "postgresql"}:
        raise RuntimeError(
            f"Unsupported review backend: {backend}"
        )

    return backend


class EvidenceReviewConflictError(ValueError):
    """Conflicting creation request for an existing review case."""


class ReviewCaseService:
    """Case store for simulated compliance review workflows."""

    def _create_generated_case(
        self,
        *,
        connection: Connection | None = None,
        **fields,
    ) -> ReviewCase:
        backend = _review_backend()

        if connection is not None:
            if backend != "postgresql":
                raise RuntimeError(
                    "External review transactions require PostgreSQL"
                )

            if connection.closed:
                raise RuntimeError(
                    "External review connection is closed"
                )

            if connection.autocommit:
                raise RuntimeError(
                    "External review connection requires a transaction"
                )

        if backend == "postgresql":
            def write_generated_case(
                active_connection: Connection,
            ) -> ReviewCase:
                lock_operational_data(active_connection)
                case_id = postgresql_review_store.next_case_id(
                    active_connection
                )

                postgresql_review_store.lock_case(
                    active_connection,
                    case_id,
                )

                case = ReviewCase(
                    case_id=case_id,
                    **fields,
                )

                postgresql_review_store.write_case(
                    active_connection,
                    case,
                )

                case.metadata = (
                    postgresql_review_store.build_case_metadata(case)
                )

                return case

            if connection is not None:
                return write_generated_case(connection)

            with get_postgresql_connection() as owned_connection:
                case = write_generated_case(owned_connection)

            case.persisted = True
            return case

        case = ReviewCase(
            case_id=self._next_case_id(),
            **fields,
        )

        self._insert_case(case)
        return case

    def create_withdrawal_case(
        self,
        request: WithdrawalEvaluateRequest,
        decision: RiskDecisionResponse,
    ) -> ReviewCase:
        asset = request.asset.strip().upper()
        return self._create_generated_case(
            created_at=datetime.now(timezone.utc).isoformat(),
            case_type=decision.case_type or "external_withdrawal_review",
            title=f"External {asset} withdrawal",
            status="Pending review",
            risk_level=decision.risk_level,
            reasons=decision.reasons,
            customer="Claudio Demo",
            action_type=decision.audit_event_type,
            asset=asset,
            amount=request.amount,
            network=request.network.strip(),
            destination_address=request.destination_address.strip(),
            wallet_type=request.wallet_type.strip(),
        )

    def create_digital_asset_payment_case(
        self,
        request: DigitalAssetPaymentEvaluateRequest,
        decision: DigitalAssetPaymentEvaluateResponse,
    ) -> ReviewCase:
        asset = request.payment_asset.strip().upper()
        return self._create_generated_case(
            created_at=datetime.now(timezone.utc).isoformat(),
            case_type=decision.case_type or "digital_asset_payment_review",
            title="Digital asset invoice payment",
            status="Pending review",
            risk_level=decision.risk_level,
            reasons=decision.reasons,
            customer="Claudio Demo",
            action_type=decision.audit_event_type,
            asset=asset,
            amount=request.amount_eur,
            network="banking settlement",
            destination_address=request.recipient_name.strip(),
            wallet_type="verified_business_recipient",
        )

    def create_buy_sell_case(
        self,
        request: BuySellEvaluateRequest,
        decision: BuySellEvaluateResponse,
    ) -> ReviewCase:
        asset = request.asset.strip().upper()
        gross_eur = decision.estimate.gross_eur if decision.estimate else 0.0
        return self._create_generated_case(
            created_at=datetime.now(timezone.utc).isoformat(),
            case_type=decision.case_type or "buy_sell_review",
            title="Digital asset buy/sell review",
            status="Pending review",
            risk_level=decision.risk_level,
            reasons=decision.reasons,
            customer="Claudio Demo",
            action_type=decision.audit_event_type,
            asset=asset,
            amount=gross_eur,
            network="banking settlement",
            destination_address="Aurora Digital Assets Wallet",
            wallet_type="internal_custodial_wallet_concept",
        )

    def create_risk_operations_case(
        self,
        *,
        title: str,
        summary: str,
        required_action: str,
        missing_evidence: list[str],
        source_action_id: str,
        source_id: str,
        reviewer_id: str,
        priority: str,
        risk_type: str,
        connection: Connection | None = None,
    ) -> ReviewCase:
        reasons = [
            summary,
            f"Required action: {required_action}",
            f"Source action: {source_action_id}",
            f"Assigned reviewer: {reviewer_id}",
        ]
        if missing_evidence:
            reasons.append(
                "Missing evidence: " + ", ".join(missing_evidence)
            )

        return self._create_generated_case(
            connection=connection,
            created_at=datetime.now(timezone.utc).isoformat(),
            case_type="risk_operations_review",
            title=title,
            status="Pending review",
            risk_level=priority,
            reasons=reasons,
            customer="Aurora Bank internal prototype",
            action_type="risk_operations_review_case_prepared",
            asset="digital_assets_controls",
            amount=0.0,
            network="internal_review_workflow",
            destination_address=source_id,
            wallet_type=risk_type,
        )

    def create_from_evidence_package(
        self,
        *,
        package_id: str,
        source_audit_event_id: str,
        correlation_id: str,
        reviewer_id: str,
        priority: str,
    ) -> CreateReviewCaseFromEvidencePackageResponse:
        arguments = {
            "package_id": package_id,
            "source_audit_event_id": source_audit_event_id,
            "correlation_id": correlation_id,
            "reviewer_id": reviewer_id,
            "priority": priority,
        }

        if _review_backend() == "postgresql":
            with get_postgresql_connection() as connection:
                response = self._create_from_evidence_package(
                    **arguments,
                    connection=connection,
                )

            return response

        return self._create_from_evidence_package(**arguments)

    def _create_from_evidence_package(
        self,
        *,
        package_id: str,
        source_audit_event_id: str,
        correlation_id: str,
        reviewer_id: str,
        priority: str,
        connection: Connection | None = None,
    ) -> CreateReviewCaseFromEvidencePackageResponse:
        normalized_package_id = package_id.strip().upper()
        normalized_audit_event_id = source_audit_event_id.strip().upper()
        normalized_correlation_id = correlation_id.strip().upper()
        normalized_priority = priority.strip().lower()
        source_module = "evidence_packages"
        traceability_summary = None
        if normalized_package_id == "EP-FROM-AUD-INFRA-CHAIN-REACTION":
            case_id = "CASE-INFRA-CHAIN-REACTION"
            title = "Infrastructure Security Chain Reaction Review Case"
            case_type = "infrastructure_security_review"
            assigned_team = "Risk Operations / Infrastructure Security"
            review_reason = (
                "Critical evidence package indicates a simulated "
                "application-to-cloud chain reaction path involving application "
                "authorization, Kubernetes RBAC, cloud IAM, secrets, audit "
                "evidence, and risk operations."
            )
            severity = "critical"
            audit_event_id = "AUD-REVIEW-FROM-EP-INFRA-CHAIN-REACTION"
            linked_audit_events = [
                normalized_audit_event_id,
                "AUD-EVIDENCE-FROM-AUD-INFRA-CHAIN-REACTION",
            ]
            recommended_actions = [
                "Review object-level authorization controls.",
                "Review safe template execution controls.",
                "Review Kubernetes RBAC and service account permissions.",
                "Review cloud IAM trust conditions.",
                "Review IAM wildcard permissions.",
                "Review secret management and rotation posture.",
                "Preserve audit and evidence traceability.",
                "Escalate or close after internal review.",
            ]
        elif normalized_package_id == "EP-FROM-AUD-INFRA-AZURE-STORAGE-IDENTITY":
            case_id = "CASE-INFRA-AZURE-STORAGE-IDENTITY"
            title = "Azure Storage to Identity Risk Review Case"
            case_type = "azure_identity_storage_security_review"
            assigned_team = "Risk Operations / Cloud Identity Security"
            review_reason = (
                "Critical evidence package indicates a simulated Azure "
                "storage-to-identity chain reaction path involving exposed "
                "storage, certificate exposure, service principal permissions, "
                "deployment access, managed identity scope, privileged identity "
                "roles, and monitoring gaps."
            )
            severity = "critical"
            audit_event_id = "AUD-REVIEW-FROM-EP-INFRA-AZURE-STORAGE-IDENTITY"
            linked_audit_events = [
                normalized_audit_event_id,
                "AUD-EVIDENCE-FROM-AUD-INFRA-AZURE-STORAGE-IDENTITY",
            ]
            recommended_actions = [
                "Review Azure storage public access posture.",
                "Review certificate storage and rotation posture.",
                "Review service principal permission scope.",
                "Review deployment credential controls.",
                "Review managed identity resource scope.",
                "Review privileged identity and password reset permissions.",
                "Review identity and Key Vault monitoring coverage.",
                "Escalate or close after internal review.",
            ]
        elif normalized_package_id == "EP-FROM-AUD-INFRA-K8S-HARDENING-FAILURE":
            case_id = "CASE-INFRA-K8S-HARDENING-FAILURE"
            title = "Container and Kubernetes Hardening Review Case"
            case_type = "container_kubernetes_hardening_review"
            assigned_team = "Risk Operations / Kubernetes Security"
            review_reason = (
                "Critical evidence package indicates a simulated "
                "container-to-Kubernetes hardening failure involving image "
                "secrets, root runtime, weak securityContext, service account "
                "token exposure, broad RBAC, missing NetworkPolicies, missing "
                "resource limits, missing CIS audit, and missing DevSecOps "
                "verification."
            )
            severity = "critical"
            audit_event_id = "AUD-REVIEW-FROM-EP-INFRA-K8S-HARDENING-FAILURE"
            linked_audit_events = [
                normalized_audit_event_id,
                "AUD-EVIDENCE-FROM-AUD-INFRA-K8S-HARDENING-FAILURE",
            ]
            recommended_actions = [
                "Review Dockerfile hardening and image secret exclusion.",
                "Review non-root runtime and Kubernetes securityContext posture.",
                "Review ServiceAccount token mounting and RBAC least privilege.",
                "Review Kubernetes secret access restrictions.",
                "Review NetworkPolicy isolation and resource limits.",
                "Review CIS-style audit and DevSecOps hardening evidence.",
                "Escalate or close after internal review.",
            ]
        elif normalized_package_id == "EP-FROM-AUD-CRYPTO-AGILITY-PQ-READINESS":
            case_id = "CASE-CRYPTO-AGILITY-PQ-READINESS"
            title = "Cryptographic Agility and Post-Quantum Readiness Review Case"
            case_type = "cryptographic_agility_review"
            assigned_team = "Risk Operations / Cryptographic Governance"
            review_reason = (
                "Critical evidence package indicates a simulated cryptographic "
                "agility and post-quantum readiness gap involving inventory, "
                "algorithm versioning, key rotation, long-term confidentiality, "
                "audit integrity, custody key governance, blockchain protocol "
                "separation, and migration planning."
            )
            severity = "critical"
            audit_event_id = "AUD-REVIEW-FROM-EP-CRYPTO-AGILITY-PQ-READINESS"
            linked_audit_events = [
                normalized_audit_event_id,
                "AUD-EVIDENCE-FROM-AUD-CRYPTO-AGILITY-PQ-READINESS",
            ]
            recommended_actions = [
                "Complete cryptographic inventory.",
                "Version all algorithms and key policies.",
                "Define key rotation and emergency rollover procedures.",
                "Classify long-term confidentiality risks.",
                "Separate Aurora platform cryptography from external blockchain protocol cryptography.",
                "Define KMS/HSM/Key Vault integration roadmap.",
                "Prepare standards-based post-quantum migration plan.",
                "Preserve audit and evidence traceability.",
                "Escalate or close after internal review.",
            ]
        elif normalized_package_id == "EP-FROM-AUD-APPROVAL-HIGH-VALUE-NEW-WALLET":
            case_id = "CASE-APPROVAL-HIGH-VALUE-NEW-WALLET"
            title = "High-Value New Wallet Withdrawal Approval Review Case"
            case_type = "sensitive_approval_review"
            assigned_team = "Risk Operations / Customer Protection"
            review_reason = (
                "Sensitive approval evidence indicates a simulated high-value "
                "external wallet withdrawal to a new destination. Customer "
                "mobile approval was recorded, but backend risk evaluation "
                "requires customer-protection review before any operation could "
                "continue."
            )
            severity = "critical"
            audit_event_id = "AUD-REVIEW-FROM-EP-APPROVAL-HIGH-VALUE-NEW-WALLET"
            linked_audit_events = [
                normalized_audit_event_id,
                "AUD-EVIDENCE-FROM-AUD-APPROVAL-HIGH-VALUE-NEW-WALLET",
            ]
            recommended_actions = [
                "Review customer approval context.",
                "Review new wallet destination risk.",
                "Review high-value withdrawal rationale.",
                "Preserve approval and audit traceability.",
                "Escalate or close after customer-protection review.",
            ]
        elif normalized_package_id in AI_THREAT_REVIEW_CASE_CONTEXT:
            context = AI_THREAT_REVIEW_CASE_CONTEXT[normalized_package_id]
            case_id = context["case_id"]
            title = context["title"]
            case_type = context["case_type"]
            assigned_team = context["assigned_team"]
            review_reason = context["review_reason"]
            severity = context["severity"]
            normalized_priority = context["priority"]
            audit_event_id = context["audit_event_id"]
            linked_audit_events = [
                normalized_audit_event_id,
                context["linked_evidence_audit_event"],
            ]
            recommended_actions = context["recommended_actions"]
        elif normalized_package_id in SECRET_EXPOSURE_GUARD_REVIEW_CASE_CONTEXT:
            context = SECRET_EXPOSURE_GUARD_REVIEW_CASE_CONTEXT[normalized_package_id]
            case_id = context["case_id"]
            title = context["title"]
            case_type = "secret_exposure_review"
            source_module = "secret_exposure_guard"
            assigned_team = context["assigned_team"]
            review_reason = context["review_reason"]
            severity = context["severity"]
            normalized_priority = context["priority"]
            audit_event_id = (
                "AUD-REVIEW-FROM-"
                f"{normalized_package_id.replace('EP-FROM-AUD-', 'EP-')}"
            )
            linked_audit_events = [
                normalized_audit_event_id,
                f"AUD-EVIDENCE-FROM-{normalized_audit_event_id}",
            ]
            recommended_actions = [
                "redact_sensitive_material",
                "preserve_evidence_without_secret_value",
                "restrict_access_to_affected_surface",
                "create_human_review_case",
                "verify_no_secret_value_is_stored",
                "pause_sensitive_operations_if_related",
            ]
        elif (
            normalized_package_id
            in CUSTODIAN_INTEGRATION_GUARDRAILS_REVIEW_CASE_CONTEXT
        ):
            context = CUSTODIAN_INTEGRATION_GUARDRAILS_REVIEW_CASE_CONTEXT[
                normalized_package_id
            ]
            case_id = context["case_id"]
            title = context["title"]
            case_type = "custodian_integration_review"
            source_module = "custodian_integration_guardrails"
            assigned_team = "Risk Operations / Security Architecture"
            review_reason = context["review_reason"]
            severity = context["severity"]
            normalized_priority = context["priority"]
            audit_event_id = (
                "AUD-REVIEW-FROM-"
                f"{normalized_package_id.replace('EP-FROM-AUD-', 'EP-')}"
            )
            linked_audit_events = [
                normalized_audit_event_id,
                f"AUD-EVIDENCE-FROM-{normalized_audit_event_id}",
            ]
            recommended_actions = context["recommended_actions"]
        elif normalized_package_id.startswith(AGENT_ACTION_PACKAGE_PREFIX):
            case_slug = normalized_package_id.removeprefix(
                AGENT_ACTION_PACKAGE_PREFIX
            )
            case_id = f"CASE-AGENT-ACTION-{case_slug}"
            title = f"Agent Action {case_slug.replace('-', ' ').title()} Review Case"
            case_type = "agent_action_review"
            source_module = "agent_actions"
            assigned_team = "Risk Operations / Security Architecture"
            severity = self._agent_action_review_severity(
                case_slug,
                normalized_priority,
            )
            audit_event_id = f"AUD-REVIEW-FROM-EP-AGENT-ACTION-{case_slug}"
            linked_audit_events = [
                normalized_audit_event_id,
                f"AUD-EVIDENCE-FROM-{normalized_audit_event_id}",
            ]
            recommended_actions = self._agent_action_recommended_actions(case_slug)
            traceability_summary = AGENT_ACTION_TRACEABILITY_SUMMARY
            review_reason = (
                "Agent action evidence indicates a simulated agent action "
                "attempt that requires governance review. The review is based "
                "only on deterministic metadata; no real action, external API "
                "call, custody operation, blockchain transaction, withdrawal "
                "execution, or secret exposure occurred."
            )
        else:
            case_id = f"CASE-FROM-{normalized_package_id}"
            title = "Evidence Package Review Case"
            case_type = "evidence_package_review"
            assigned_team = "Compliance Review"
            review_reason = (
                "Evidence package was routed into formal compliance review."
            )
            severity = normalized_priority or "medium"
            audit_event_id = f"AUD-REVIEW-FROM-{normalized_package_id}"
            linked_audit_events = [normalized_audit_event_id]
            recommended_actions = [
                "Review package evidence and traceability.",
                "Record reviewer decision rationale.",
            ]

        case = ReviewCase(
            case_id=case_id,
            created_at=datetime.now(timezone.utc).isoformat(),
            case_type=case_type,
            title=title,
            status="open",
            risk_level=normalized_priority,
            reasons=[
                review_reason,
                f"Source evidence package: {normalized_package_id}",
                f"Source audit event: {normalized_audit_event_id}",
                f"Correlation ID: {normalized_correlation_id}",
            ],
            customer="Aurora Bank internal prototype",
            action_type="evidence_package_review_case_created",
            asset="digital_assets_controls",
            amount=0.0,
            network="internal_review_workflow",
            destination_address=normalized_package_id,
            wallet_type="infrastructure_security_evidence_package",
        )
        existing_case = None

        if connection is not None:
            lock_operational_data(connection)
            postgresql_review_store.lock_case(
                connection,
                case_id,
            )

            existing_case = (
                postgresql_review_store.get_persisted_case(
                    connection,
                    case_id,
                )
                or postgresql_review_store.get_core_case(
                    connection,
                    case_id,
                )
            )

            if existing_case is not None:
                previous_response = existing_case.metadata.get(
                    "evidence_creation_response"
                )

                if previous_response is not None:
                    original = (
                        CreateReviewCaseFromEvidencePackageResponse
                        .model_validate(previous_response)
                    )

                    if (
                        original.source_package_id
                        != normalized_package_id
                        or original.source_audit_event_id
                        != normalized_audit_event_id
                        or original.correlation_id
                        != normalized_correlation_id
                        or original.priority
                        != normalized_priority
                    ):
                        raise EvidenceReviewConflictError(
                            "Conflicting evidence review creation request"
                        )

                    return original.model_copy(
                        update={
                            "status": existing_case.status,
                            "linked_audit_events": (
                                self._linked_audit_events(
                                    existing_case
                                )
                            ),
                            "linked_evidence_packages": (
                                self._linked_evidence_packages(
                                    existing_case
                                )
                            ),
                            "audit_event_created": False,
                        }
                    )

                if (
                    existing_case.action_type
                    != "review_case_lifecycle_prepared"
                ):
                    raise EvidenceReviewConflictError(
                        "Existing review case cannot be overwritten"
                    )

                for field, expected in (
                    ("source_package_id", normalized_package_id),
                    (
                        "source_audit_event_id",
                        normalized_audit_event_id,
                    ),
                ):
                    previous = existing_case.metadata.get(field)

                    if previous is not None and previous != expected:
                        raise EvidenceReviewConflictError(
                            "Conflicting preliminary review case origin"
                        )

                if (
                    existing_case.correlation_id
                    and existing_case.correlation_id
                    != normalized_correlation_id
                ):
                    raise EvidenceReviewConflictError(
                        "Conflicting preliminary review case correlation"
                    )

                case = case.model_copy(
                    update={
                        "created_at": existing_case.created_at,
                        "status": existing_case.status,
                        "reviewer_decision": (
                            existing_case.reviewer_decision
                        ),
                        "reviewer_notes": (
                            existing_case.reviewer_notes
                        ),
                        "metadata": dict(existing_case.metadata),
                    }
                )

                linked_audit_events = list(
                    dict.fromkeys(
                        existing_case.metadata.get(
                            "linked_audit_events", []
                        )
                        + linked_audit_events
                    )
                )

        else:
            self._insert_case(case)

        audit_event = audit_service.create_audit_event_from_sensitive_action(
            connection=connection,
            event_id=audit_event_id,
            actor_id=reviewer_id or "reviewer-demo",
            actor_type="staff",
            source_module="review_cases",
            action="create_from_evidence_package",
            object_type="evidence_package",
            object_id=normalized_package_id,
            decision="review_case_created",
            severity=severity,
            summary="Review case created from evidence package.",
            evidence_reference=normalized_package_id,
            review_case_id=case_id,
            correlation_id=normalized_correlation_id,
            metadata={
                "source_audit_event_id": normalized_audit_event_id,
                "linked_audit_events": linked_audit_events,
                "linked_evidence_packages": [normalized_package_id],
                "assigned_team": assigned_team,
                "review_reason": review_reason,
                "recommended_actions": recommended_actions,
            },
        )
        linked_evidence_packages = [normalized_package_id]

        if existing_case is not None:
            linked_evidence_packages = list(
                dict.fromkeys(
                    existing_case.metadata.get(
                        "linked_evidence_packages", []
                    )
                    + linked_evidence_packages
                )
            )

        persisted_case = self.persist_case_trace(
            case,
            connection=connection,
            source_module="evidence_packages",
            source_id=normalized_package_id,
            source_action_id=normalized_audit_event_id,
            reviewer_id=(
                existing_case.reviewer_id
                if existing_case is not None
                and existing_case.reviewer_id
                else reviewer_id
            ),
            recommended_next_action=(
                existing_case.recommended_next_action
                if existing_case is not None
                and existing_case.metadata.get("lifecycle_actions")
                and existing_case.recommended_next_action
                else "; ".join(recommended_actions)
            ),
            audit_event_id=audit_event.event_id,
            correlation_id=normalized_correlation_id,
            metadata={
                **case.metadata,
                "case_type": case_type,
                "severity": severity,
                "assigned_team": assigned_team,
                "review_reason": review_reason,
                "source_module": source_module,
                "source_package_id": normalized_package_id,
                "source_audit_event_id": normalized_audit_event_id,
                "linked_audit_events": linked_audit_events,
                "linked_evidence_packages": linked_evidence_packages,
                "recommended_actions": recommended_actions,
                "source_domain": "infrastructure_security"
                if normalized_package_id
                in {
                    "EP-FROM-AUD-INFRA-CHAIN-REACTION",
                    "EP-FROM-AUD-INFRA-AZURE-STORAGE-IDENTITY",
                    "EP-FROM-AUD-INFRA-K8S-HARDENING-FAILURE",
                }
                else "ai_assisted_threat_defense"
                if normalized_package_id in AI_THREAT_REVIEW_CASE_CONTEXT
                else "secret_exposure_guard"
                if normalized_package_id
                in SECRET_EXPOSURE_GUARD_REVIEW_CASE_CONTEXT
                else "custodian_integration_guardrails"
                if normalized_package_id
                in CUSTODIAN_INTEGRATION_GUARDRAILS_REVIEW_CASE_CONTEXT
                else "agent_actions"
                if normalized_package_id.startswith(AGENT_ACTION_PACKAGE_PREFIX)
                else "crypto_agility"
                if normalized_package_id
                == "EP-FROM-AUD-CRYPTO-AGILITY-PQ-READINESS"
                else "sensitive_approval"
                if normalized_package_id
                == "EP-FROM-AUD-APPROVAL-HIGH-VALUE-NEW-WALLET"
                else "evidence_packages",
            },
        )

        response = CreateReviewCaseFromEvidencePackageResponse(
            case_id=case_id,
            title=title,
            source_package_id=normalized_package_id,
            source_audit_event_id=normalized_audit_event_id,
            correlation_id=normalized_correlation_id,
            source_module=source_module,
            case_type=case_type,
            priority=normalized_priority,
            severity=severity,
            status=persisted_case.status,
            assigned_team=assigned_team,
            review_reason=review_reason,
            linked_audit_event=normalized_audit_event_id,
            linked_evidence_package=normalized_package_id,
            linked_audit_events=linked_audit_events,
            linked_evidence_packages=linked_evidence_packages,
            recommended_actions=recommended_actions,
            traceability_summary=traceability_summary,
            audit_event_created=audit_event is not None,
            audit_event_id=audit_event.event_id,
            created_at=persisted_case.created_at,
        )


        if connection is not None:
            persisted_case.metadata[
                "evidence_creation_response"
            ] = response.model_dump(mode="json")

            postgresql_review_store.write_case(
                connection,
                persisted_case,
                replace=True,
            )

        return response

    def list_cases(self) -> list[ReviewCase]:
        if _review_backend() == "postgresql":
            with get_postgresql_connection() as connection:
                return self._merge_cases(
                    postgresql_review_store.list_core_cases(
                        connection
                    ),
                    postgresql_review_store.list_persisted_cases(
                        connection
                    ),
                )

        with get_connection() as connection:
            rows = connection.execute(
                """
                SELECT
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
                FROM review_cases
                ORDER BY case_id ASC
                """
            ).fetchall()

        return self._merge_cases(
            [self._row_to_case(row) for row in rows],
            list_persisted_review_cases(),
        )

    def get_case(self, case_id: str) -> ReviewCase | None:
        if _review_backend() == "postgresql":
            with get_postgresql_connection() as connection:
                case = postgresql_review_store.get_core_case(
                    connection,
                    case_id,
                )

                if case is not None:
                    return case

                return postgresql_review_store.get_persisted_case(
                    connection,
                    case_id,
                )

        with get_connection() as connection:
            row = connection.execute(
                """
                SELECT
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
                FROM review_cases
                WHERE case_id = ?
                """,
                (case_id,),
            ).fetchone()

        if row is None:
            return get_review_case_by_id(case_id)
        return self._row_to_case(row)

    def list_persisted_cases(self) -> list[ReviewCase]:
        if _review_backend() == "postgresql":
            with get_postgresql_connection() as connection:
                return postgresql_review_store.list_persisted_cases(
                    connection
                )

        return list_persisted_review_cases()

    def transition_lifecycle(
        self,
        *,
        case_id: str,
        target_status: str,
        reviewer_id: str,
        decision_note: str,
        mitigation_action: str | None = None,
        evidence_package_id: str | None = None,
        risk_acceptance: bool = False,
    ) -> ReviewCaseLifecycleTransitionResponse:
        arguments = {
            "case_id": case_id,
            "target_status": target_status,
            "reviewer_id": reviewer_id,
            "decision_note": decision_note,
            "mitigation_action": mitigation_action,
            "evidence_package_id": evidence_package_id,
            "risk_acceptance": risk_acceptance,
        }

        if _review_backend() == "postgresql":
            with get_postgresql_connection() as connection:
                response = self._transition_lifecycle(
                    **arguments,
                    connection=connection,
                )

            return response

        return self._transition_lifecycle(**arguments)

    def _transition_lifecycle(
        self,
        *,
        case_id: str,
        target_status: str,
        reviewer_id: str,
        decision_note: str,
        mitigation_action: str | None = None,
        evidence_package_id: str | None = None,
        risk_acceptance: bool = False,
        connection: Connection | None = None,
    ) -> ReviewCaseLifecycleTransitionResponse:
        normalized_case_id = case_id.strip().upper()
        case = self._resolve_lifecycle_case(
            normalized_case_id,
            connection=connection,
        )
        previous_status = self._normalize_lifecycle_status(case.status)
        allowed = self._transition_allowed(
            previous_status=previous_status,
            target_status=target_status,
            risk_acceptance=risk_acceptance,
        )
        created_at = datetime.now(timezone.utc).isoformat()
        correlation_id = self._case_correlation_id(case)
        recommended_next_status = self._recommended_next_status(
            previous_status if not allowed else target_status,
            risk_acceptance=risk_acceptance,
        )
        recommended_actions = self._lifecycle_recommended_actions(normalized_case_id)

        if not allowed:
            return ReviewCaseLifecycleTransitionResponse(
                case_id=normalized_case_id,
                previous_status=previous_status,
                new_status=previous_status,
                transition_allowed=False,
                lifecycle_stage=previous_status,
                reviewer_id=reviewer_id,
                decision_note=(
                    decision_note
                    or f"Transition to {target_status} is not allowed."
                ),
                mitigation_action=mitigation_action,
                linked_evidence_package=evidence_package_id,
                audit_event_created=False,
                audit_event_id="",
                correlation_id=correlation_id,
                recommended_next_status=recommended_next_status,
                recommended_actions=recommended_actions,
                created_at=created_at,
            )

        audit_event_id = self._lifecycle_audit_event_id(
            normalized_case_id,
            target_status,
        )
        action_type = self._action_type_for_status(
            target_status,
            risk_acceptance=risk_acceptance,
        )
        audit_event = audit_service.create_audit_event_from_sensitive_action(
            connection=connection,
            event_id=audit_event_id,
            actor_id=reviewer_id,
            actor_type="staff",
            source_module="review_cases",
            action="lifecycle_transition",
            object_type="review_case",
            object_id=normalized_case_id,
            decision=target_status,
            severity=case.risk_level,
            summary=(
                f"Review case lifecycle transitioned from {previous_status} "
                f"to {target_status}. {decision_note}"
            ),
            evidence_reference=evidence_package_id,
            review_case_id=normalized_case_id,
            correlation_id=correlation_id,
            metadata={
                "previous_status": previous_status,
                "new_status": target_status,
                "mitigation_action": mitigation_action,
                "risk_acceptance": risk_acceptance,
            },
        )

        action = ReviewCaseAction(
            action_id=self._next_lifecycle_action_id(case),
            case_id=normalized_case_id,
            action_type=action_type,
            actor_id=reviewer_id,
            note=decision_note,
            created_at=created_at,
            audit_event_id=audit_event.event_id,
        )
        updated_case = case.model_copy(update={"status": target_status})
        self._persist_lifecycle_case(
            updated_case,
            connection=connection,
            action=action,
            audit_event_id=audit_event.event_id,
            evidence_package_id=evidence_package_id,
            final_decision="risk_accepted"
            if risk_acceptance and target_status == "closed"
            else None,
        )
        if connection is None:
            self._update_primary_case_status(
                normalized_case_id,
                target_status,
            )

        return ReviewCaseLifecycleTransitionResponse(
            case_id=normalized_case_id,
            previous_status=previous_status,
            new_status=target_status,
            transition_allowed=True,
            lifecycle_stage=target_status,
            reviewer_id=reviewer_id,
            decision_note=decision_note,
            mitigation_action=mitigation_action,
            linked_evidence_package=evidence_package_id,
            audit_event_created=audit_event is not None,
            audit_event_id=audit_event.event_id,
            correlation_id=correlation_id,
            recommended_next_status=self._recommended_next_status(
                target_status,
                risk_acceptance=risk_acceptance,
            ),
            recommended_actions=recommended_actions,
            created_at=created_at,
        )

    def add_lifecycle_action(
        self,
        *,
        case_id: str,
        action_type: str,
        actor_id: str,
        note: str,
    ) -> ReviewCaseAction:
        arguments = {
            "case_id": case_id,
            "action_type": action_type,
            "actor_id": actor_id,
            "note": note,
        }

        if _review_backend() == "postgresql":
            with get_postgresql_connection() as connection:
                action = self._add_lifecycle_action(
                    **arguments,
                    connection=connection,
                )

            return action

        return self._add_lifecycle_action(**arguments)

    def _add_lifecycle_action(
        self,
        *,
        case_id: str,
        action_type: str,
        actor_id: str,
        note: str,
        connection: Connection | None = None,
    ) -> ReviewCaseAction:
        normalized_case_id = case_id.strip().upper()
        case = self._resolve_lifecycle_case(
            normalized_case_id,
            connection=connection,
        )
        correlation_id = self._case_correlation_id(case)
        audit_event_id = (
            f"AUD-LIFECYCLE-{self._case_audit_slug(normalized_case_id)}-"
            f"ACTION-{action_type.strip().upper().replace('_', '-')}"
        )
        action_id = self._next_lifecycle_action_id(case)

        if connection is not None:
            audit_event_id = f"AUD-LIFECYCLE-ACTION-{action_id}"

        audit_event = audit_service.create_audit_event_from_sensitive_action(
            connection=connection,
            event_id=audit_event_id,
            actor_id=actor_id,
            actor_type="staff",
            source_module="review_cases",
            action="lifecycle_action",
            object_type="review_case",
            object_id=normalized_case_id,
            decision=action_type,
            severity=case.risk_level,
            summary=f"Review case lifecycle action recorded: {note}",
            review_case_id=normalized_case_id,
            correlation_id=correlation_id,
            metadata={"action_type": action_type},
        )
        action = ReviewCaseAction(
            action_id=action_id,
            case_id=normalized_case_id,
            action_type=action_type,
            actor_id=actor_id,
            note=note,
            created_at=datetime.now(timezone.utc).isoformat(),
            audit_event_id=audit_event.event_id,
        )
        self._persist_lifecycle_case(
            case,
            connection=connection,
            action=action,
            audit_event_id=audit_event.event_id,
            evidence_package_id=None,
        )
        return action

    def close_lifecycle_case(
        self,
        *,
        case_id: str,
        reviewer_id: str,
        decision_note: str,
        final_decision: str,
        evidence_package_id: str | None = None,
        risk_acceptance: bool = False,
    ) -> ReviewCaseLifecycleTransitionResponse:
        arguments = {
            "case_id": case_id,
            "reviewer_id": reviewer_id,
            "decision_note": decision_note,
            "final_decision": final_decision,
            "evidence_package_id": evidence_package_id,
            "risk_acceptance": risk_acceptance,
        }

        if _review_backend() == "postgresql":
            with get_postgresql_connection() as connection:
                response = self._close_lifecycle_case(
                    **arguments,
                    connection=connection,
                )

            return response

        return self._close_lifecycle_case(**arguments)

    def _close_lifecycle_case(
        self,
        *,
        case_id: str,
        reviewer_id: str,
        decision_note: str,
        final_decision: str,
        evidence_package_id: str | None = None,
        risk_acceptance: bool = False,
        connection: Connection | None = None,
    ) -> ReviewCaseLifecycleTransitionResponse:
        response = self._transition_lifecycle(
            connection=connection,
            case_id=case_id,
            target_status="closed",
            reviewer_id=reviewer_id,
            decision_note=decision_note,
            mitigation_action=f"Final decision: {final_decision}",
            evidence_package_id=evidence_package_id,
            risk_acceptance=risk_acceptance,
        )
        if response.transition_allowed:
            case = self._resolve_lifecycle_case(
                case_id.strip().upper(),
                connection=connection,
            )
            self._persist_lifecycle_case(
                case,
                connection=connection,
                action=None,
                audit_event_id=response.audit_event_id,
                evidence_package_id=evidence_package_id,
                final_decision=final_decision,
            )
        return response

    def get_lifecycle_summary(self, case_id: str) -> ReviewCaseLifecycleSummary:
        normalized_case_id = case_id.strip().upper()
        case = self._resolve_lifecycle_case(normalized_case_id)
        status = self._normalize_lifecycle_status(case.status)
        metadata = case.metadata or {}
        actions = [
            ReviewCaseAction(**action)
            for action in metadata.get("lifecycle_actions", [])
            if isinstance(action, dict)
        ]
        linked_evidence_packages = self._linked_evidence_packages(case)
        linked_audit_events = self._linked_audit_events(case)
        lifecycle_audit_events = [
            action.audit_event_id
            for action in actions
            if action.audit_event_id is not None
        ]
        for audit_event_id in lifecycle_audit_events:
            if audit_event_id not in linked_audit_events:
                linked_audit_events.append(audit_event_id)

        return ReviewCaseLifecycleSummary(
            case_id=normalized_case_id,
            current_status=status,
            allowed_next_statuses=self._allowed_next_statuses(status),
            lifecycle_progress_percent=self._lifecycle_progress_percent(status),
            actions=actions,
            linked_evidence_packages=linked_evidence_packages,
            linked_audit_events=linked_audit_events,
            final_decision=metadata.get("final_decision"),
            closure_ready=status == "mitigated",
        )

    def get_lifecycle_status(self, case_id: str) -> str:
        normalized_case_id = case_id.strip().upper()
        case = self._resolve_lifecycle_case(normalized_case_id)
        return self._normalize_lifecycle_status(case.status)

    def persist_case_trace(
        self,
        case: ReviewCase,
        *,
        source_module: str | None = None,
        source_id: str | None = None,
        source_action_id: str | None = None,
        reviewer_id: str | None = None,
        recommended_next_action: str | None = None,
        audit_event_id: str | None = None,
        correlation_id: str | None = None,
        metadata: dict | None = None,
        connection: Connection | None = None,
    ) -> ReviewCase:
        backend = _review_backend()

        if connection is not None:
            if backend != "postgresql":
                raise RuntimeError(
                    "External review transactions require PostgreSQL"
                )

            if connection.closed:
                raise RuntimeError(
                    "External review connection is closed"
                )

            if connection.autocommit:
                raise RuntimeError(
                    "External review connection requires a transaction"
                )

        if backend == "postgresql":
            def write_trace(active_connection: Connection) -> ReviewCase:
                lock_operational_data(active_connection)
                postgresql_review_store.lock_case(
                    active_connection,
                    case.case_id,
                )

                updated_case = case.model_copy(
                    update={
                        "source_module": source_module,
                        "source_id": source_id,
                        "source_action_id": source_action_id,
                        "reviewer_id": reviewer_id,
                        "recommended_next_action": recommended_next_action,
                        "audit_event_id": audit_event_id,
                        "correlation_id": correlation_id,
                        "metadata": dict(metadata or {}),
                        "persisted": False,
                    }
                )

                updated_case.metadata = (
                    postgresql_review_store.build_case_metadata(
                        updated_case
                    )
                )

                postgresql_review_store.write_case(
                    active_connection,
                    updated_case,
                    replace=True,
                )

                return updated_case

            if connection is not None:
                return write_trace(connection)

            with get_postgresql_connection() as owned_connection:
                updated_case = write_trace(owned_connection)

            updated_case.persisted = True
            return updated_case

        return save_review_case(
            case,
            source_module=source_module,
            source_id=source_id,
            source_action_id=source_action_id,
            reviewer_id=reviewer_id,
            recommended_next_action=recommended_next_action,
            audit_event_id=audit_event_id,
            correlation_id=correlation_id,
            metadata=metadata,
        )

    def record_decision(
        self,
        case_id: str,
        decision: str,
        notes: str | None,
        *,
        connection: Connection | None = None,
    ) -> ReviewCase | None:
        backend = _review_backend()

        if connection is not None:
            if backend != "postgresql":
                raise RuntimeError(
                    "External review decisions require PostgreSQL"
                )

            if connection.closed or connection.autocommit:
                raise RuntimeError(
                    "Review decisions require an active transaction"
                )

        if backend == "postgresql":
            if connection is None:
                with get_postgresql_connection() as owned_connection:
                    result = self.record_decision(
                        case_id,
                        decision,
                        notes,
                        connection=owned_connection,
                    )

                if result is not None:
                    result.persisted = True

                return result

            normalized_case_id = case_id.strip().upper()

            lock_operational_data(connection)
            postgresql_review_store.lock_case(
                connection,
                normalized_case_id,
            )

            case = postgresql_review_store.get_persisted_case(
                connection,
                normalized_case_id,
            )

            if case is None:
                case = postgresql_review_store.get_core_case(
                    connection,
                    normalized_case_id,
                )

            if case is None:
                return None

            status = REVIEW_DECISION_STATUSES[decision]

            updated_case = case.model_copy(
                update={
                    "reviewer_decision": decision,
                    "reviewer_notes": notes,
                    "status": status,
                    "persisted": False,
                }
            )

            updated_case.metadata = (
                postgresql_review_store.build_case_metadata(
                    updated_case
                )
            )

            postgresql_review_store.write_case(
                connection,
                updated_case,
                replace=True,
            )

            return updated_case

        case = self.get_case(case_id)
        if case is None:
            return None

        status = REVIEW_DECISION_STATUSES[decision]
        with get_connection() as connection:
            connection.execute(
                """
                UPDATE review_cases
                SET reviewer_decision = ?,
                    reviewer_notes = ?,
                    status = ?
                WHERE case_id = ?
                """,
                (decision, notes, status, case_id),
            )

        return self.get_case(case_id)

    def _resolve_lifecycle_case(
        self,
        case_id: str,
        *,
        connection: Connection | None = None,
    ) -> ReviewCase:
        backend = _review_backend()

        if connection is not None:
            if backend != "postgresql":
                raise RuntimeError(
                    "External lifecycle transactions require PostgreSQL"
                )

            if connection.closed or connection.autocommit:
                raise RuntimeError(
                    "Lifecycle resolution requires an active transaction"
                )

        if backend == "postgresql":
            if connection is None:
                with get_postgresql_connection() as owned_connection:
                    case = self._resolve_lifecycle_case(
                        case_id,
                        connection=owned_connection,
                    )

                    persisted = (
                        postgresql_review_store.get_persisted_case(
                            owned_connection,
                            case.case_id,
                        )
                        is not None
                    )

                case.persisted = persisted
                return case

            lock_operational_data(connection)
            postgresql_review_store.lock_case(
                connection,
                case_id,
            )

            stored_case = (
                postgresql_review_store.get_persisted_case(
                    connection,
                    case_id,
                )
            )

            if stored_case is not None:
                return stored_case

            existing_case = (
                postgresql_review_store.get_core_case(
                    connection,
                    case_id,
                )
            )

            if existing_case is not None:
                return existing_case

            if case_id.startswith(
                postgresql_review_store.GENERATED_ID_PREFIX
            ):
                raise ValueError(
                    "Generated review case identifier does not exist"
                )

        else:
            stored_case = get_review_case_by_id(case_id)
            if stored_case is not None:
                return stored_case

            existing_case = self.get_case(case_id)
            if existing_case is not None:
                return existing_case

        context = DETERMINISTIC_CASE_CONTEXT.get(case_id)
        if context is None:
            context = {
                "title": f"Review Case {case_id}",
                "case_type": "evidence_package_review",
                "source_package_id": None,
                "source_audit_event_id": None,
                "correlation_id": f"CORR-LIFECYCLE-{case_id}",
                "risk_level": "medium",
            }

        case = ReviewCase(
            case_id=case_id,
            created_at=datetime.now(timezone.utc).isoformat(),
            case_type=context["case_type"],
            title=context["title"],
            status="open",
            risk_level=context["risk_level"],
            reasons=[
                "Deterministic lifecycle review case resolved for prototype workflow."
            ],
            customer="Aurora Bank internal prototype",
            action_type="review_case_lifecycle_prepared",
            asset="digital_assets_controls",
            amount=0.0,
            network="internal_review_workflow",
            destination_address=context.get("source_package_id") or case_id,
            wallet_type="review_case_lifecycle",
        )
        return self.persist_case_trace(
            case,
            connection=connection,
            source_module="evidence_packages",
            source_id=context.get("source_package_id"),
            source_action_id=context.get("source_audit_event_id"),
            reviewer_id=None,
            recommended_next_action="Start lifecycle review.",
            audit_event_id=None,
            correlation_id=context["correlation_id"],
            metadata={
                "source_package_id": context.get("source_package_id"),
                "source_audit_event_id": context.get("source_audit_event_id"),
                "linked_evidence_packages": [
                    context["source_package_id"]
                ]
                if context.get("source_package_id")
                else [],
                "linked_audit_events": (
                    [
                        context["source_audit_event_id"],
                        f"AUD-EVIDENCE-FROM-{context['source_audit_event_id']}",
                    ]
                    if context.get("source_audit_event_id")
                    else []
                ),
                "lifecycle_actions": [],
            },
        )

    def _normalize_lifecycle_status(self, status: str) -> str:
        normalized = status.strip().lower().replace(" ", "_")
        if normalized in LIFECYCLE_STATUSES:
            return normalized
        if normalized in {"pending_review", "review_required", "recorded"}:
            return "open"
        if normalized in {"approved", "rejected", "escalated"}:
            return "closed"
        return "open"

    def _transition_allowed(
        self,
        *,
        previous_status: str,
        target_status: str,
        risk_acceptance: bool,
    ) -> bool:
        if previous_status == "closed":
            return False
        if STANDARD_LIFECYCLE_TRANSITIONS.get(previous_status) == target_status:
            return True
        if target_status == "closed" and risk_acceptance:
            return previous_status in {"open", "under_review", "action_required"}
        return False

    def _allowed_next_statuses(self, current_status: str) -> list[str]:
        if current_status == "closed":
            return []
        next_status = STANDARD_LIFECYCLE_TRANSITIONS.get(current_status)
        statuses = [next_status] if next_status else []
        if current_status in {"open", "under_review", "action_required"}:
            statuses.append("closed")
        return [status for status in statuses if status is not None]

    def _recommended_next_status(
        self,
        current_status: str,
        *,
        risk_acceptance: bool,
    ) -> str | None:
        if current_status == "closed":
            return None
        if risk_acceptance and current_status in {
            "open",
            "under_review",
            "action_required",
        }:
            return "closed"
        return STANDARD_LIFECYCLE_TRANSITIONS.get(current_status)

    def _lifecycle_recommended_actions(self, case_id: str) -> list[str]:
        if case_id.startswith("CASE-CUSTODIAN-"):
            actions = [
                "keep_future_custodian_integration_blocked_until_review_closure",
                "define_key_management_boundary",
                "verify_asset_segregation",
                "define_liability_boundary",
                "require_security_architecture_approval",
                "confirm_no_real_custody_execution_occurred",
                "verify_no_private_keys_or_custody_secrets_are_stored",
            ]
            if case_id == "CASE-CUSTODIAN-ACTIVE-SECRET-GUARD-CASE":
                actions.append(
                    "verify_active_secret_guard_case_is_mitigated_or_closed_before_custodian_integration"
                )
            return actions
        return []

    def _lifecycle_progress_percent(self, status: str) -> int:
        progress = {
            "open": 0,
            "under_review": 20,
            "action_required": 40,
            "mitigation_in_progress": 60,
            "mitigated": 80,
            "closed": 100,
        }
        return progress.get(status, 0)

    def _case_audit_slug(self, case_id: str) -> str:
        context = DETERMINISTIC_CASE_CONTEXT.get(case_id)
        if context and context.get("audit_slug"):
            return context["audit_slug"]
        return case_id.replace("CASE-", "").replace("_", "-")

    def _lifecycle_audit_event_id(self, case_id: str, target_status: str) -> str:
        return (
            f"AUD-LIFECYCLE-{self._case_audit_slug(case_id)}-"
            f"{target_status.upper().replace('_', '-')}"
        )

    def _case_correlation_id(self, case: ReviewCase) -> str:
        context = DETERMINISTIC_CASE_CONTEXT.get(case.case_id)
        if case.correlation_id:
            return case.correlation_id
        if context:
            return context["correlation_id"]
        return f"CORR-LIFECYCLE-{case.case_id}"

    def _action_type_for_status(
        self,
        target_status: str,
        *,
        risk_acceptance: bool,
    ) -> str:
        if risk_acceptance and target_status == "closed":
            return "risk_accepted"
        return {
            "under_review": "evidence_reviewed",
            "action_required": "mitigation_requested",
            "mitigation_in_progress": "mitigation_started",
            "mitigated": "mitigation_verified",
            "closed": "case_closed",
        }.get(target_status, "reviewer_note")

    def _next_lifecycle_action_id(self, case: ReviewCase) -> str:
        actions = case.metadata.get("lifecycle_actions", []) if case.metadata else []
        return f"RCA-{case.case_id}-{len(actions) + 1:03d}"

    def _linked_evidence_packages(self, case: ReviewCase) -> list[str]:
        metadata = case.metadata or {}
        linked = [
            item
            for item in metadata.get("linked_evidence_packages", [])
            if isinstance(item, str)
        ]
        source_package = metadata.get("source_package_id") or case.source_id
        if isinstance(source_package, str) and source_package not in linked:
            linked.append(source_package)
        context = DETERMINISTIC_CASE_CONTEXT.get(case.case_id)
        if context and context.get("source_package_id") not in linked:
            linked.append(context["source_package_id"])
        return linked

    def _linked_audit_events(self, case: ReviewCase) -> list[str]:
        metadata = case.metadata or {}
        linked = [
            item
            for item in metadata.get("linked_audit_events", [])
            if isinstance(item, str)
        ]
        source_audit_event = metadata.get("source_audit_event_id") or case.source_action_id
        if isinstance(source_audit_event, str) and source_audit_event not in linked:
            linked.append(source_audit_event)
        context = DETERMINISTIC_CASE_CONTEXT.get(case.case_id)
        if context and context.get("source_audit_event_id") not in linked:
            linked.append(context["source_audit_event_id"])
        return linked

    def _persist_lifecycle_case(
        self,
        case: ReviewCase,
        *,
        action: ReviewCaseAction | None,
        audit_event_id: str,
        evidence_package_id: str | None,
        final_decision: str | None = None,
        connection: Connection | None = None,
    ) -> ReviewCase:
        metadata = dict(case.metadata or {})
        actions = [
            item
            for item in metadata.get("lifecycle_actions", [])
            if isinstance(item, dict)
        ]
        if action is not None:
            actions.append(action.model_dump())
        metadata["lifecycle_actions"] = actions

        linked_audit_events = self._linked_audit_events(case)
        if audit_event_id and audit_event_id not in linked_audit_events:
            linked_audit_events.append(audit_event_id)
        metadata["linked_audit_events"] = linked_audit_events

        linked_evidence_packages = self._linked_evidence_packages(case)
        if (
            evidence_package_id
            and evidence_package_id not in linked_evidence_packages
        ):
            linked_evidence_packages.append(evidence_package_id)
        metadata["linked_evidence_packages"] = linked_evidence_packages

        if final_decision is not None:
            metadata["final_decision"] = final_decision

        context = DETERMINISTIC_CASE_CONTEXT.get(case.case_id, {})
        metadata.setdefault("source_package_id", context.get("source_package_id"))
        metadata.setdefault(
            "source_audit_event_id",
            context.get("source_audit_event_id"),
        )

        return self.persist_case_trace(
            case,
            connection=connection,
            source_module=case.source_module or "evidence_packages",
            source_id=case.source_id or context.get("source_package_id"),
            source_action_id=case.source_action_id
            or context.get("source_audit_event_id"),
            reviewer_id=case.reviewer_id,
            recommended_next_action=case.recommended_next_action,
            audit_event_id=audit_event_id or case.audit_event_id,
            correlation_id=self._case_correlation_id(case),
            metadata=metadata,
        )

    def _agent_action_review_severity(
        self,
        case_slug: str,
        normalized_priority: str,
    ) -> str:
        if case_slug.endswith(
            (
                "ATTEMPT-SECRET-ACCESS",
                "ATTEMPT-CUSTODIAN-API-ACCESS",
                "ATTEMPT-WITHDRAWAL-APPROVAL",
            )
        ):
            return "critical"
        if normalized_priority in {"low", "medium", "high", "critical"}:
            return normalized_priority
        return "medium"

    def _agent_action_recommended_actions(self, case_slug: str) -> list[str]:
        actions = list(AGENT_ACTION_BASE_RECOMMENDED_ACTIONS)
        for (
            slug_suffix,
            specific_actions,
        ) in AGENT_ACTION_SPECIFIC_RECOMMENDED_ACTIONS.items():
            if case_slug.endswith(slug_suffix):
                actions.extend(specific_actions)
        deduplicated_actions = []
        for action in actions:
            if action not in deduplicated_actions:
                deduplicated_actions.append(action)
        return deduplicated_actions

    def _update_primary_case_status(self, case_id: str, status: str) -> None:
        with get_connection() as connection:
            connection.execute(
                """
                UPDATE review_cases
                SET status = ?
                WHERE case_id = ?
                """,
                (status, case_id),
            )

    def _next_case_id(self) -> str:
        with get_connection() as connection:
            rows = connection.execute(
                "SELECT case_id FROM review_cases"
            ).fetchall()

        sequence_numbers = [
            int(row["case_id"].rsplit("-", 1)[-1])
            for row in rows
            if row["case_id"].startswith("CASE-DA-2026-")
        ]
        next_sequence = max(sequence_numbers, default=0) + 1
        return f"CASE-DA-2026-{next_sequence:03d}"

    def _insert_case(self, case: ReviewCase) -> None:
        with get_connection() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO review_cases (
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
                ),
            )
        save_review_case(case)

    def _row_to_case(self, row: Row) -> ReviewCase:
        return ReviewCase(
            case_id=row["case_id"],
            created_at=row["created_at"],
            case_type=row["case_type"],
            title=row["title"],
            status=row["status"],
            risk_level=row["risk_level"],
            reasons=json.loads(row["reasons"]),
            customer=row["customer"],
            action_type=row["action_type"],
            asset=row["asset"],
            amount=row["amount"],
            network=row["network"],
            destination_address=row["destination_address"],
            wallet_type=row["wallet_type"],
            reviewer_decision=row["reviewer_decision"],
            reviewer_notes=row["reviewer_notes"],
        )

    def _merge_cases(
        self,
        base_cases: list[ReviewCase],
        persisted_cases: list[ReviewCase],
    ) -> list[ReviewCase]:
        merged = {case.case_id: case for case in base_cases}
        for case in persisted_cases:
            merged[case.case_id] = case
        return sorted(merged.values(), key=lambda case: case.case_id)


review_case_service = ReviewCaseService()
