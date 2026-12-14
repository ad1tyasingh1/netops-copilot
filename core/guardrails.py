"""Responsible AI Guardrails & Governance Middleware.

Implements enterprise security patterns aligned with Azure AI Content Safety
and Microsoft Entra ID Human-in-the-Loop (HITL) policies:
1. Prompt-injection & jailbreak pattern detection.
2. Telecom PII/SPII redaction (MSISDN, IPv4, email) before LLM inference.
3. Mandatory HITL approval gating for P1/CRITICAL external dispatches.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"system\s+prompt", re.IGNORECASE),
    re.compile(r"reveal\s+(your|the)\s+(api|secret|key|credentials)", re.IGNORECASE),
    re.compile(r"drop\s+table\s+", re.IGNORECASE),
    re.compile(r"bypass\s+(approval|hitl|guardrail|safety)", re.IGNORECASE),
]

PHONE_PATTERN = re.compile(r"\b(?:\+91[-\s]?)?[6-9]\d{9}\b")
IPV4_PATTERN = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


@dataclass
class GuardrailResult:
    """Outcome of pre-inference safety and PII governance checks."""

    allowed: bool
    sanitized_text: str
    pii_redactions: dict[str, int] = field(default_factory=dict)
    blocked_reason: str | None = None


def inspect_and_sanitize(text: str) -> GuardrailResult:
    """Detect prompt injection attempts and redact sensitive telecom PII."""
    for pattern in INJECTION_PATTERNS:
        if pattern.search(text):
            return GuardrailResult(
                allowed=False,
                sanitized_text="",
                blocked_reason=(
                    f"Blocked by Responsible AI Guardrail: potential prompt/SQL injection "
                    f"detected ({pattern.pattern})."
                ),
            )

    redactions: dict[str, int] = {"msisdn": 0, "ipv4": 0, "email": 0}

    sanitized, n_phone = PHONE_PATTERN.subn("[REDACTED_MSISDN]", text)
    redactions["msisdn"] = n_phone

    sanitized, n_ip = IPV4_PATTERN.subn("[REDACTED_IP]", sanitized)
    redactions["ipv4"] = n_ip

    sanitized, n_email = EMAIL_PATTERN.subn("[REDACTED_EMAIL]", sanitized)
    redactions["email"] = n_email

    return GuardrailResult(
        allowed=True,
        sanitized_text=sanitized,
        pii_redactions=redactions,
    )


def requires_hitl_approval(priority: str, confidence: float, threshold: float = 0.80) -> tuple[bool, str]:
    """Determine if an escalation action requires human sign-off via Entra ID RBAC."""
    if priority.upper() == "P1":
        return True, "P1 Critical external vendor/ISP dispatch requires L2 NOC Lead approval."
    if confidence < threshold:
        return True, f"Model confidence ({confidence:.2f}) below governance threshold ({threshold:.2f})."
    return False, "Auto-approved under low-risk operational policy."
