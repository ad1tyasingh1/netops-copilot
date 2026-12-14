"""OpenTelemetry-style distributed tracing for multi-agent workflows.

Mirrors Azure AI Foundry Tracing spans so every agent step, tool call,
RAG retrieval, and guardrail check emits structured latency and metadata.
"""

from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator


@dataclass
class TraceSpan:
    """Represents a single observable execution span in an agent workflow."""

    span_id: str
    name: str
    agent: str
    start_ms: float
    end_ms: float = 0.0
    duration_ms: float = 0.0
    status: str = "OK"
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "span_id": self.span_id,
            "name": self.name,
            "agent": self.agent,
            "duration_ms": round(self.duration_ms, 2),
            "status": self.status,
            "attributes": self.attributes,
        }


class WorkflowTracer:
    """Collects ordered spans for a single end-to-end multi-agent invocation."""

    def __init__(self, workflow_name: str) -> None:
        self.trace_id: str = f"tr-{uuid.uuid4().hex[:12]}"
        self.workflow_name: str = workflow_name
        self.started_at: float = time.perf_counter()
        self.spans: list[TraceSpan] = []

    @contextmanager
    def span(self, name: str, agent: str, **attributes: Any) -> Iterator[TraceSpan]:
        """Context manager that times an operation and records any exception status."""
        t0 = time.perf_counter()
        record = TraceSpan(
            span_id=f"sp-{uuid.uuid4().hex[:8]}",
            name=name,
            agent=agent,
            start_ms=(t0 - self.started_at) * 1000.0,
            attributes=dict(attributes),
        )
        try:
            yield record
        except Exception as exc:
            record.status = "ERROR"
            record.attributes["error"] = str(exc)
            raise
        finally:
            t1 = time.perf_counter()
            record.end_ms = (t1 - self.started_at) * 1000.0
            record.duration_ms = (t1 - t0) * 1000.0
            self.spans.append(record)

    def summary(self) -> dict[str, Any]:
        total_ms = (time.perf_counter() - self.started_at) * 1000.0
        return {
            "trace_id": self.trace_id,
            "workflow": self.workflow_name,
            "total_duration_ms": round(total_ms, 2),
            "span_count": len(self.spans),
            "spans": [s.to_dict() for s in self.spans],
        }
