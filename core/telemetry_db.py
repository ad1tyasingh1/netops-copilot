"""Relational telemetry & escalation audit database (SQLite / MySQL-compatible schema).

Stores network alarm records, degradation metrics, and Human-in-the-Loop (HITL)
escalation decisions, and supports Power BI-ready CSV export.
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class TelemetryDB:
    """Lightweight relational store for telecom alarms and agent escalation audits."""

    def __init__(self, db_path: Path, seed_alarms_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        self._seed_if_empty(seed_alarms_path)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS alarms (
                    alarm_id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    circle TEXT NOT NULL,
                    site_id TEXT NOT NULL,
                    circuit_id TEXT NOT NULL,
                    alarm_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    affected_sites INTEGER NOT NULL,
                    packet_loss_pct REAL NOT NULL,
                    optical_rx_dbm REAL NOT NULL,
                    prb_utilization_pct REAL NOT NULL,
                    dc_voltage_v REAL NOT NULL,
                    summary TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'OPEN'
                );

                CREATE TABLE IF NOT EXISTS escalation_audits (
                    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    alarm_id TEXT NOT NULL,
                    trace_id TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    escalation_team TEXT NOT NULL,
                    cited_sop TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    hitl_required INTEGER NOT NULL,
                    approval_status TEXT NOT NULL,
                    approved_by TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                """
            )

    def _seed_if_empty(self, seed_alarms_path: Path) -> None:
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM alarms").fetchone()[0]
            if count > 0 or not seed_alarms_path.exists():
                return
            with seed_alarms_path.open("r", encoding="utf-8") as fh:
                alarms = json.load(fh)
            for row in alarms:
                conn.execute(
                    """
                    INSERT INTO alarms (
                        alarm_id, timestamp, circle, site_id, circuit_id, alarm_type,
                        severity, affected_sites, packet_loss_pct, optical_rx_dbm,
                        prb_utilization_pct, dc_voltage_v, summary, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["alarm_id"],
                        row["timestamp"],
                        row["circle"],
                        row["site_id"],
                        row["circuit_id"],
                        row["alarm_type"],
                        row["severity"],
                        row["affected_sites"],
                        row["packet_loss_pct"],
                        row["optical_rx_dbm"],
                        row["prb_utilization_pct"],
                        row["dc_voltage_v"],
                        row["summary"],
                        row.get("status", "OPEN"),
                    ),
                )

    def list_alarms(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM alarms ORDER BY timestamp DESC").fetchall()
            return [dict(r) for r in rows]

    def get_alarm(self, alarm_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM alarms WHERE alarm_id = ?", (alarm_id,)).fetchone()
            return dict(row) if row else None

    def upsert_alarm(self, alarm: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO alarms (
                    alarm_id, timestamp, circle, site_id, circuit_id, alarm_type,
                    severity, affected_sites, packet_loss_pct, optical_rx_dbm,
                    prb_utilization_pct, dc_voltage_v, summary, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alarm["alarm_id"],
                    alarm.get("timestamp", "2026-12-13T15:00:00Z"),
                    alarm.get("circle", "Custom-Circle"),
                    alarm.get("site_id", "SITE-CUSTOM-01"),
                    alarm.get("circuit_id", "CKT-CUSTOM-01"),
                    alarm.get("alarm_type", "CUSTOM_INCIDENT"),
                    alarm.get("severity", "MAJOR"),
                    int(alarm.get("affected_sites", 1)),
                    float(alarm.get("packet_loss_pct", 0.0)),
                    float(alarm.get("optical_rx_dbm", -15.0)),
                    float(alarm.get("prb_utilization_pct", 50.0)),
                    float(alarm.get("dc_voltage_v", 53.5)),
                    alarm["summary"],
                    alarm.get("status", "OPEN"),
                ),
            )

    def record_audit(
        self,
        alarm_id: str,
        trace_id: str,
        priority: str,
        escalation_team: str,
        cited_sop: str,
        confidence: float,
        hitl_required: bool,
        approval_status: str,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO escalation_audits (
                    alarm_id, trace_id, priority, escalation_team, cited_sop,
                    confidence, hitl_required, approval_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alarm_id,
                    trace_id,
                    priority,
                    escalation_team,
                    cited_sop,
                    confidence,
                    1 if hitl_required else 0,
                    approval_status,
                ),
            )
            return int(cur.lastrowid)

    def approve_audit(self, audit_id: int, approver: str, decision: str) -> dict[str, Any] | None:
        status = "APPROVED_DISPATCHED" if decision.lower() == "approve" else "REJECTED_HELD"
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE escalation_audits
                SET approval_status = ?, approved_by = ?
                WHERE audit_id = ?
                """,
                (status, approver, audit_id),
            )
            row = conn.execute(
                "SELECT * FROM escalation_audits WHERE audit_id = ?", (audit_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_audits(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM escalation_audits ORDER BY audit_id DESC LIMIT 50"
            ).fetchall()
            return [dict(r) for r in rows]

    def export_powerbi_csv(self) -> str:
        """Export joined alarm + escalation audit table formatted for Power BI."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT a.alarm_id, a.circle, a.site_id, a.alarm_type, a.severity,
                       a.affected_sites, a.packet_loss_pct, a.optical_rx_dbm,
                       a.prb_utilization_pct, a.dc_voltage_v,
                       e.priority, e.escalation_team, e.cited_sop, e.confidence,
                       e.approval_status, e.approved_by, e.created_at
                FROM alarms a
                LEFT JOIN escalation_audits e ON a.alarm_id = e.alarm_id
                ORDER BY a.timestamp DESC, e.audit_id DESC
                """
            ).fetchall()

        output = io.StringIO()
        writer = csv.writer(output)
        headers = [
            "alarm_id", "circle", "site_id", "alarm_type", "severity",
            "affected_sites", "packet_loss_pct", "optical_rx_dbm",
            "prb_utilization_pct", "dc_voltage_v", "priority",
            "escalation_team", "cited_sop", "confidence",
            "approval_status", "approved_by", "created_at",
        ]
        writer.writerow(headers)
        for r in rows:
            writer.writerow([r[h] for h in headers])
        return output.getvalue()
