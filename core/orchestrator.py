"""Graph-based Multi-Agent Orchestrator (Microsoft Agent Framework Pattern).

Implements a stateful 3-agent directed workflow with middleware & HITL gating:
  GuardrailMiddleware -> TriageAgent -> SOPGrounderAgent -> EscalationPlannerAgent -> HITL Gate

Designed to map 1:1 to Microsoft Agent Framework / Semantic Kernel + Azure AI Foundry.
"""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass
from typing import Any

from .config import AppConfig
from .guardrails import inspect_and_sanitize, requires_hitl_approval
from .llm_client import AzureFoundryClient
from .rag_engine import HybridSOPRetriever, RetrievedChunk
from .telemetry import WorkflowTracer
from .telemetry_db import TelemetryDB
from integrations.adaptive_card_template import build_incident_adaptive_card


@dataclass
class AgentState:
    """Shared mutable workflow state passed across graph nodes."""

    alarm: dict[str, Any]
    sanitized_summary: str = ""
    pii_redactions: dict[str, int] | None = None
    triage_diagnosis: dict[str, Any] | None = None
    sop_chunks: list[RetrievedChunk] | None = None
    escalation_plan: dict[str, Any] | None = None
    adaptive_card: dict[str, Any] | None = None
    audit_id: int | None = None
    hitl_required: bool = False
    hitl_reason: str = ""


class NetOpsOrchestrator:
    """Coordinates Triage, Hybrid RAG SOP Grounding, and Escalation Planning."""

    def __init__(
        self,
        config: AppConfig,
        db: TelemetryDB,
        retriever: HybridSOPRetriever,
        llm: AzureFoundryClient,
    ) -> None:
        self.config = config
        self.db = db
        self.retriever = retriever
        self.llm = llm

    def _run_triage_agent(self, state: AgentState, tracer: WorkflowTracer) -> dict[str, Any]:
        """Agent 1: Inspect quantitative telemetry & classify root-cause domain."""
        alarm = state.alarm
        with tracer.span("triage_telemetry_analysis", agent="TriageAgent", alarm_id=alarm["alarm_id"]):
            optical = float(alarm.get("optical_rx_dbm", -15.0))
            prb = float(alarm.get("prb_utilization_pct", 40.0))
            loss = float(alarm.get("packet_loss_pct", 0.0))
            dc_v = float(alarm.get("dc_voltage_v", 53.5))
            affected = int(alarm.get("affected_sites", 1))
            summary_lower = state.sanitized_summary.lower()

            if optical <= -28.0 or re.search(r"\b(los|fiber|otdr)\b", summary_lower):
                domain = "Transport / Fiber Cut"
                priority = "P1" if affected >= 5 or loss >= 50.0 else "P2"
                confidence = 0.94
                signals = [f"Optical Rx {optical} dBm (<= -28 dBm)", f"Affected sites: {affected}"]
            elif dc_v <= 47.5 or re.search(r"\b(battery|mains|dg)\b", summary_lower):
                domain = "Passive Infra / Power & Battery"
                priority = "P1" if dc_v <= 47.5 or re.search(r"\b(hospital|vip)\b", summary_lower) else "P2"
                confidence = 0.92
                signals = [f"DC Bus Voltage {dc_v}V (<= 47.5V)", "DG/Battery autonomy risk"]
            elif loss >= 2.0 or re.search(r"\b(bgp|peering|isp)\b", summary_lower):
                domain = "Core / ISP Peering"
                priority = "P2" if loss < 15.0 else "P1"
                confidence = 0.90
                signals = [f"Packet Loss {loss}% (>= 2%)", "BGP Peering / Upstream Transit"]
            elif prb >= 85.0 or re.search(r"\b(prb|throughput)\b", summary_lower):
                domain = "RAN / Capacity Congestion"
                priority = "P2"
                confidence = 0.89
                signals = [f"PRB Utilization {prb}% (>= 85%)", "DL Throughput Degradation"]
            else:
                domain = "General Network Degradation"
                priority = "P3"
                confidence = 0.72
                signals = ["Manual telemetry correlation recommended"]

            fallback = {
                "fault_domain": domain,
                "priority": priority,
                "confidence": confidence,
                "key_signals": signals,
                "root_cause_hypothesis": (
                    f"{domain} detected on {alarm.get('site_id')} ({alarm.get('circle')}) "
                    f"impacting {affected} site(s)."
                ),
            }
            return self.llm.complete_json(
                system_prompt=(
                    "You are a Senior Telecom Triage Agent. Classify the fault_domain, priority (P1/P2/P3), "
                    "confidence (0-1), key_signals, and root_cause_hypothesis in JSON."
                ),
                user_prompt=f"Alarm: {json.dumps(alarm)}\nSanitized Summary: {state.sanitized_summary}",
                fallback_payload=fallback,
            )

    def _run_sop_grounder_agent(self, state: AgentState, tracer: WorkflowTracer) -> list[RetrievedChunk]:
        """Agent 2: Retrieve cited Telecom SOPs via Hybrid Search (BM25 + Vector + RRF)."""
        triage = state.triage_diagnosis or {}
        query = (
            f"{triage.get('fault_domain', '')} {state.alarm.get('alarm_type', '')} "
            f"{state.sanitized_summary}"
        )
        with tracer.span("hybrid_rag_sop_lookup", agent="SOPGrounderAgent", query_len=len(query)):
            return self.retriever.search(query=query, top_k=2)

    def _run_escalation_planner_agent(self, state: AgentState, tracer: WorkflowTracer) -> dict[str, Any]:
        """Agent 3: Draft actionable escalation plan, SLA target, and executive brief."""
        triage = state.triage_diagnosis or {}
        top_sop = state.sop_chunks[0] if state.sop_chunks else None
        priority = str(triage.get("priority", "P2"))
        team = top_sop.escalation_team if top_sop else "NOC Tier-2 Triage Desk"
        sla_minutes = top_sop.sla_minutes if top_sop else 30
        cited_doc = top_sop.doc_id if top_sop else "NONE"

        with tracer.span("escalation_plan_synthesis", agent="EscalationPlannerAgent", cited_sop=cited_doc):
            fallback = {
                "priority": priority,
                "escalation_team": team,
                "sla_minutes": sla_minutes,
                "cited_sop_id": cited_doc,
                "cited_sop_title": top_sop.title if top_sop else "General Triage",
                "recommended_actions": [
                    f"Acknowledge alarm {state.alarm['alarm_id']} within {sla_minutes} min SLA.",
                    f"Escalate circuit {state.alarm.get('circuit_id')} to {team}.",
                    f"Attach telemetry evidence: {', '.join(triage.get('key_signals', []))}.",
                ],
                "executive_report": (
                    f"[{priority}] {triage.get('fault_domain')} at {state.alarm.get('site_id')} "
                    f"({state.alarm.get('circle')}). Impact: {state.alarm.get('affected_sites')} site(s). "
                    f"Grounded in {cited_doc}: routing to {team} (SLA {sla_minutes}m)."
                ),
            }
            return self.llm.complete_json(
                system_prompt=(
                    "You are an Escalation Planner Agent. Ground recommendations strictly in the retrieved SOP. "
                    "Return JSON with priority, escalation_team, sla_minutes, cited_sop_id, "
                    "recommended_actions (list), and executive_report."
                ),
                user_prompt=json.dumps(
                    {
                        "triage": triage,
                        "sanitized_summary": state.sanitized_summary,
                        "retrieved_sops": [c.to_dict() for c in (state.sop_chunks or [])],
                    }
                ),
                fallback_payload=fallback,
            )

    def run(self, alarm_id: str | None = None, custom_alarm: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute the full multi-agent graph workflow for an existing or custom alarm."""
        tracer = WorkflowTracer(workflow_name="NetOpsIncidentTriageGraph")

        if custom_alarm is not None:
            alarm = custom_alarm
            self.db.upsert_alarm(alarm)
        elif alarm_id is not None:
            found = self.db.get_alarm(alarm_id)
            if not found:
                raise ValueError(f"Alarm '{alarm_id}' not found.")
            alarm = found
        else:
            raise ValueError("Either alarm_id or custom_alarm must be provided.")

        state = AgentState(alarm=alarm)

        # Node 0: Responsible AI Guardrail Middleware
        with tracer.span("responsible_ai_guardrail", agent="GovernanceMiddleware"):
            guard = inspect_and_sanitize(alarm["summary"])
            if not guard.allowed:
                return {
                    "blocked": True,
                    "blocked_reason": guard.blocked_reason,
                    "trace": tracer.summary(),
                }
            state.sanitized_summary = guard.sanitized_text
            state.pii_redactions = guard.pii_redactions

        # Node 1 -> Node 2 -> Node 3
        state.triage_diagnosis = self._run_triage_agent(state, tracer)
        state.sop_chunks = self._run_sop_grounder_agent(state, tracer)
        state.escalation_plan = self._run_escalation_planner_agent(state, tracer)

        # Node 4: HITL Gate + Audit Log + Adaptive Card
        priority = str(state.escalation_plan["priority"])
        confidence = float(state.triage_diagnosis.get("confidence", 0.85))
        hitl_req, hitl_reason = requires_hitl_approval(
            priority=priority,
            confidence=confidence,
            threshold=self.config.confidence_hitl_threshold,
        )
        state.hitl_required = hitl_req
        state.hitl_reason = hitl_reason
        approval_status = "PENDING_HITL_APPROVAL" if hitl_req else "AUTO_APPROVED_DISPATCHED"

        with tracer.span("audit_and_adaptive_card", agent="PowerPlatformBridge", hitl_required=hitl_req):
            state.audit_id = self.db.record_audit(
                alarm_id=alarm["alarm_id"],
                trace_id=tracer.trace_id,
                priority=priority,
                escalation_team=state.escalation_plan["escalation_team"],
                cited_sop=state.escalation_plan["cited_sop_id"],
                confidence=confidence,
                hitl_required=hitl_req,
                approval_status=approval_status,
            )
            state.adaptive_card = build_incident_adaptive_card(
                alarm=alarm,
                triage=state.triage_diagnosis,
                escalation=state.escalation_plan,
                hitl_required=hitl_req,
                hitl_reason=hitl_reason,
                audit_id=state.audit_id,
            )

        return {
            "blocked": False,
            "alarm": alarm,
            "sanitized_summary": state.sanitized_summary,
            "pii_redactions": state.pii_redactions,
            "triage_diagnosis": state.triage_diagnosis,
            "retrieved_sops": [c.to_dict() for c in state.sop_chunks],
            "escalation_plan": state.escalation_plan,
            "hitl_required": state.hitl_required,
            "hitl_reason": state.hitl_reason,
            "approval_status": approval_status,
            "audit_id": state.audit_id,
            "adaptive_card": state.adaptive_card,
            "trace": tracer.summary(),
        }

    def approve_and_dispatch(self, audit_id: int, approver: str, decision: str) -> dict[str, Any]:
        """Handle Human-in-the-Loop sign-off and optionally trigger Power Automate webhook."""
        updated = self.db.approve_audit(audit_id=audit_id, approver=approver, decision=decision)
        if not updated:
            raise ValueError(f"Audit ID {audit_id} not found.")

        webhook_status = "simulated-local-dispatch"
        if decision.lower() == "approve" and self.config.power_automate_webhook_url:
            try:
                payload = json.dumps(updated).encode("utf-8")
                req = urllib.request.Request(
                    self.config.power_automate_webhook_url,
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    webhook_status = f"power-automate-http-{resp.status}"
            except Exception as exc:
                webhook_status = f"webhook-error-logged: {exc}"

        return {"audit": updated, "webhook_status": webhook_status}
