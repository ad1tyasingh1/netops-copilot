"""Microsoft Teams Adaptive Card v1.5 builder for Copilot Studio & Power Automate."""

from __future__ import annotations

from typing import Any


def build_incident_adaptive_card(
    alarm: dict[str, Any],
    triage: dict[str, Any],
    escalation: dict[str, Any],
    hitl_required: bool,
    hitl_reason: str,
    audit_id: int,
) -> dict[str, Any]:
    """Generate a valid Microsoft Adaptive Card v1.5 JSON payload for Teams."""
    priority = escalation.get("priority", "P2")
    color = "Attention" if priority == "P1" else "Warning"

    card: dict[str, Any] = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.5",
        "body": [
            {
                "type": "TextBlock",
                "text": f"[{priority}] NetOps Copilot Escalation — {alarm.get('site_id')}",
                "weight": "Bolder",
                "size": "Medium",
                "color": color,
                "wrap": True,
            },
            {
                "type": "TextBlock",
                "text": escalation.get("executive_report", ""),
                "wrap": True,
                "spacing": "Small",
            },
            {
                "type": "FactSet",
                "facts": [
                    {"title": "Alarm ID", "value": str(alarm.get("alarm_id"))},
                    {"title": "Fault Domain", "value": str(triage.get("fault_domain"))},
                    {"title": "Confidence", "value": f"{float(triage.get('confidence', 0)):.0%}"},
                    {"title": "Escalation Team", "value": str(escalation.get("escalation_team"))},
                    {"title": "SOP Grounding", "value": str(escalation.get("cited_sop_id"))},
                    {"title": "SLA Target", "value": f"{escalation.get('sla_minutes')} minutes"},
                    {"title": "HITL Gate", "value": "Required" if hitl_required else "Auto-Approved"},
                ],
            },
            {
                "type": "TextBlock",
                "text": f"Governance Note: {hitl_reason}",
                "isSubtle": True,
                "wrap": True,
                "size": "Small",
            },
        ],
    }

    if hitl_required:
        card["actions"] = [
            {
                "type": "Action.Http",
                "title": "Approve & Dispatch ISP Crew",
                "method": "POST",
                "url": f"/api/audits/{audit_id}/decision",
                "body": '{"approver": "L2-NOC-Lead", "decision": "approve"}',
            },
            {
                "type": "Action.Http",
                "title": "Hold / Reject Escalation",
                "method": "POST",
                "url": f"/api/audits/{audit_id}/decision",
                "body": '{"approver": "L2-NOC-Lead", "decision": "reject"}',
            },
        ]

    return card
