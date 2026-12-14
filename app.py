"""Flask REST API and Interactive Console for NetOps Copilot."""

from __future__ import annotations

from flask import Flask, Response, jsonify, render_template, request
from flask_cors import CORS

from core.config import AppConfig, load_config
from core.evaluator import run_evaluation_suite
from core.llm_client import AzureFoundryClient
from core.orchestrator import NetOpsOrchestrator
from core.rag_engine import HybridSOPRetriever
from core.telemetry_db import TelemetryDB


def create_app(config: AppConfig | None = None) -> Flask:
    """Application factory enabling clean unit testing and production WSGI deployment."""
    cfg = config or load_config()
    app = Flask(__name__)
    CORS(app)

    db = TelemetryDB(db_path=cfg.db_path, seed_alarms_path=cfg.seed_alarms_path)
    retriever = HybridSOPRetriever(sop_path=cfg.sop_path)
    llm = AzureFoundryClient(config=cfg)
    orchestrator = NetOpsOrchestrator(config=cfg, db=db, retriever=retriever, llm=llm)

    app.config["NETOPS_ORCHESTRATOR"] = orchestrator
    app.config["NETOPS_DB"] = db
    app.config["NETOPS_CFG"] = cfg

    @app.route("/")
    def index() -> str:
        return render_template("index.html", azure_live=cfg.is_azure_live)

    @app.route("/api/health", methods=["GET"])
    def health() -> Response:
        return jsonify(
            {
                "status": "ok",
                "mode": "azure-ai-foundry-live" if cfg.is_azure_live else "local-deterministic-simulator",
                "deployment": cfg.azure_openai_deployment,
            }
        )

    @app.route("/api/alarms", methods=["GET"])
    def list_alarms() -> Response:
        return jsonify({"alarms": db.list_alarms()})

    @app.route("/api/triage", methods=["POST"])
    def triage() -> tuple[Response, int]:
        payload = request.get_json(silent=True) or {}
        try:
            if "custom_alarm" in payload:
                result = orchestrator.run(custom_alarm=payload["custom_alarm"])
            else:
                alarm_id = payload.get("alarm_id")
                result = orchestrator.run(alarm_id=alarm_id)
            status = 400 if result.get("blocked") else 200
            return jsonify(result), status
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 404

    @app.route("/api/audits", methods=["GET"])
    def list_audits() -> Response:
        return jsonify({"audits": db.list_audits()})

    @app.route("/api/audits/<int:audit_id>/decision", methods=["POST"])
    def audit_decision(audit_id: int) -> tuple[Response, int]:
        payload = request.get_json(silent=True) or {}
        approver = str(payload.get("approver", "L2-NOC-Lead"))
        decision = str(payload.get("decision", "approve"))
        try:
            result = orchestrator.approve_and_dispatch(
                audit_id=audit_id,
                approver=approver,
                decision=decision,
            )
            return jsonify(result), 200
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 404

    @app.route("/api/evaluate", methods=["GET", "POST"])
    def evaluate() -> Response:
        report = run_evaluation_suite(orchestrator)
        return jsonify(report)

    @app.route("/api/export/powerbi.csv", methods=["GET"])
    def export_powerbi() -> Response:
        csv_data = db.export_powerbi_csv()
        return Response(
            csv_data,
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=netops_powerbi_export.csv"},
        )

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=5001, debug=False)
