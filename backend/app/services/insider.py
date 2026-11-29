"""Deterministic findings from trusted identity and access telemetry.

Metadata describes observed account activity, not a conclusion about a person.
The collector must derive scope, destination and change approval from policy.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.event import AttackEvent, EventType


class InsiderContext(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    actor_id: str = Field(min_length=1, max_length=128)
    role: Literal["employee", "administrator"]
    resource: str = Field(min_length=1, max_length=512)
    sensitive: bool = False
    outside_scope: bool = False
    honeytoken: bool = False
    records_accessed: int = Field(default=0, ge=0)
    bytes_transferred: int = Field(default=0, ge=0)
    destination: Literal["internal", "approved_external", "unapproved_external", "unknown"] = "unknown"
    admin_action: Literal["none", "privilege_change", "audit_disabled", "credential_export"] = "none"
    approved_change: bool = False
    # AI gateway: the prompt matched jailbreak / injection patterns.
    prompt_injection: bool = False
    # DLP: outbound content carries a marker planted only in decoy content.
    decoy_fingerprint: bool = False
    cloud_action: Literal["none", "identity_check", "list_storage", "read_object", "external_copy"] = "none"
    # Evidence only, e.g. the access key ID of a planted decoy credential.
    credential_id: str | None = Field(default=None, min_length=1, max_length=128)


ACCESS_EVENTS = (EventType.FILE_DOWNLOAD, EventType.FILE_UPLOAD, EventType.COMMAND, EventType.AI_PROMPT, EventType.CLOUD_API_CALL)


def assess_insider(event: AttackEvent, context: InsiderContext) -> dict:
    findings = []

    def add(rule: str, score: int, reason: str, technique: str, tactic: str):
        findings.append(dict(rule=rule, score=score, reason=reason, technique=technique, tactic=tactic))

    kind = event.event_type
    access = kind in ACCESS_EVENTS
    cloud = kind == EventType.CLOUD_API_CALL
    outbound = kind == EventType.FILE_UPLOAD or (cloud and context.cloud_action == "external_copy")

    # Generic findings first; more specific ones are appended after them so they
    # supply the primary MITRE tag when scores tie.
    if context.honeytoken and cloud:
        add("honey_credential_use", 90, "A designated decoy cloud credential was used to call a cloud API.", "T1552.001", "Credential Access")
    elif context.honeytoken and (access or kind == EventType.CANARY_TRIP):
        add("honeytoken_access", 90, "Account interacted with a designated decoy resource.", "T1213", "Collection")
    if kind == EventType.AI_PROMPT and context.prompt_injection:
        add("ai_guardrail_bypass", 75, "The prompt attempted to override the AI assistant's guardrails.", "AML.T0051", "Defense Evasion")
    if access and context.sensitive and context.outside_scope:
        add("out_of_scope_access", 70, "Sensitive resource access is outside the account's permitted scope.", "T1213", "Collection")
    if access and context.sensitive and (context.records_accessed >= 1000 or context.bytes_transferred >= 100_000_000):
        add("bulk_sensitive_access", 65, "Sensitive access reached 1,000 records or 100 MB in this event.", "T1213", "Collection")
    if cloud and context.honeytoken and context.cloud_action == "list_storage":
        add("cloud_storage_discovery", 90, "Cloud storage was enumerated with a decoy credential.", "T1619", "Discovery")
    if cloud and context.honeytoken and context.cloud_action == "read_object":
        add("cloud_decoy_object_read", 90, "A decoy cloud storage object was downloaded.", "T1530", "Collection")
    if outbound and context.sensitive and context.destination == "unapproved_external":
        add("unapproved_transfer", 85, "Sensitive data was transferred to an unapproved external destination.", "T1048", "Exfiltration")
    if cloud and context.cloud_action == "external_copy" and (context.sensitive or context.honeytoken) and context.destination != "internal":
        add("cloud_external_transfer", 90, "Cloud data was copied to a storage account outside the organization.", "T1537", "Exfiltration")
    if outbound and context.decoy_fingerprint and context.destination != "internal":
        add("decoy_content_egress", 95, "Outbound content matched a marker planted only in decoy content.", "T1567", "Exfiltration")
    if kind == EventType.COMMAND and context.role == "administrator" and not context.approved_change:
        actions = {
            "audit_disabled": (85, "Audit logging was disabled without an approved change.", "T1562.001", "Defense Evasion"),
            "privilege_change": (70, "Account privileges changed without an approved change.", "T1098", "Persistence"),
            "credential_export": (85, "Credentials were exported without an approved change.", "T1003", "Credential Access"),
        }
        if context.admin_action in actions:
            add(context.admin_action, *actions[context.admin_action])

    # max() keeps the first maximum, so reversing prefers the most specific finding.
    strongest = max(reversed(findings), key=lambda finding: finding["score"], default=None)
    # A legitimate internal login alone is not evidence of insider misuse.
    baseline = {EventType.CANARY_TRIP: 90, EventType.EXPLOIT_ATTEMPT: 70}.get(kind, 0)
    score = max(strongest["score"] if strongest else 0, baseline)
    event.threat_score = score
    event.mitre_technique = strongest["technique"] if strongest else None
    event.mitre_tactic = strongest["tactic"] if strongest else None
    assessment = {"score": score, "findings": findings, "policy_version": "insider-v2"}
    event.parsed_data = {**(event.parsed_data or {}), "insider": context.model_dump(), "insider_assessment": assessment}
    return assessment
