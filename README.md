# NetOps Copilot

**Multi-agent telecom incident triage and escalation, with grounded SOP retrieval, Responsible AI guardrails and human-in-the-loop approval.**

[![CI](https://github.com/ad1tyasingh1/netops-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/ad1tyasingh1/netops-copilot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Azure AI Foundry](https://img.shields.io/badge/Azure%20AI%20Foundry-ready-0078D4)
![Copilot Studio](https://img.shields.io/badge/Copilot%20Studio-connector-742774)
![License](https://img.shields.io/badge/license-MIT-green)

## The problem

Network operations teams in telecom get flooded with alarms. Engineers lose time deciding severity, finding the right runbook, and deciding who to escalate to. Doing this with an LLM alone is risky: it can hallucinate procedures, leak customer data, or trigger escalations with no human sign-off.

## The solution

NetOps Copilot runs every alarm through a governed multi-agent pipeline. It redacts sensitive data, classifies severity, retrieves **cited** SOP steps, drafts an escalation plan, and holds P1 or low-confidence cases at a **human approval gate** delivered as a Microsoft Teams Adaptive Card.

## Architecture

```mermaid
flowchart LR
    A[Network Alarm] --> G[GovernanceMiddleware<br/>PII redaction + injection check]
    G --> T[TriageAgent<br/>severity + category]
    T --> S[SOPGrounderAgent<br/>Hybrid RAG: BM25 + TF-IDF + RRF]
    S --> E[EscalationPlannerAgent]
    E --> H{HITL Gate<br/>P1 or low confidence?}
    H -- yes --> C[Teams Adaptive Card<br/>via Power Automate]
    H -- no --> R[Auto-resolve plan]
    C --> D[(SQLite audit store)]
    R --> D
    D --> B[Power BI CSV export]
```

## Key features

| Capability | Detail |
|---|---|
| Multi-agent graph | Stateful directed pipeline modeled on Microsoft Agent Framework / Semantic Kernel patterns |
| Hybrid RAG | BM25 sparse search + TF-IDF cosine similarity, merged with Reciprocal Rank Fusion; returns cited chunks and SLA targets |
| Responsible AI | PII/SPII redaction (MSISDN, IPv4, email), prompt-injection blocking, HITL policy for P1 and low-confidence cases |
| Observability | OpenTelemetry-style spans for each agent step, persisted to SQLite |
| Evaluation | Built-in 5-case AI evaluation harness exposed at `/api/evaluate` |
| Microsoft integration | OpenAPI 3.0 Copilot Studio custom connector, Power Automate escalation flow, Adaptive Card v1.5 |
| Analytics | Joined alarm + audit data exported as Power BI-ready CSV |
| Offline mode | Deterministic local simulator when no Azure credentials are set, so it runs at zero cost |

## Quickstart

```bash
git clone https://github.com/ad1tyasingh1/netops-copilot.git
cd netops-copilot
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5001 for the triage console.

To use live Azure AI Foundry inference, copy `.env.example` to `.env` and fill in the endpoint and key. Leave it blank to stay in local simulation mode.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Service and mode status |
| GET | `/api/alarms` | Seed alarms for the demo |
| POST | `/api/triage` | Run an alarm through the full pipeline |
| GET | `/api/audits` | List audit records |
| POST | `/api/audits/<id>/decision` | Approve or reject a HITL escalation |
| GET/POST | `/api/evaluate` | Run the AI evaluation suite |
| GET | `/api/export/powerbi.csv` | Download Power BI-ready export |

## Project structure

```
netops-copilot/
├── app.py                      Flask REST API + triage console
├── core/
│   ├── orchestrator.py         Multi-agent graph and HITL dispatch
│   ├── rag_engine.py           Hybrid BM25 + vector + RRF retriever
│   ├── guardrails.py           PII redaction, injection detection, HITL policy
│   ├── telemetry.py            Span tracer
│   ├── telemetry_db.py         SQLite alarm and audit store
│   ├── evaluator.py            Automated evaluation harness
│   └── llm_client.py           Azure OpenAI client with local fallback
├── integrations/               Copilot Studio OpenAPI, Power Automate flow, Adaptive Card
├── data/                       SOP runbooks and seed alarms
└── tests/
```

## Tests

```bash
python -m unittest discover -s tests -v
```

Five tests cover PII and injection guardrails, HITL gating, an end-to-end triage and approval flow, the evaluation suite, and the Power BI export. CI runs them on Python 3.10, 3.11 and 3.12.

## Design decisions

- **Grounding over generation:** escalation steps come from retrieved SOP chunks with citations, not from free-form model output.
- **Governance first:** the guardrail layer runs before any agent sees the alarm.
- **Human accountability:** high-impact actions need explicit approval, and every decision is audit-logged.
- **Runs anywhere:** the local fallback makes the project testable without cloud spend.

## Roadmap

- Swap TF-IDF for Azure AI Search vector embeddings
- Persist traces to Application Insights
- Add authentication to the approval endpoint

## Author

**Aditya Singh** · B.Tech CSE, KIIT · Built from hands-on exposure to telecom operations during an internship at Vodafone Idea Telecom Infrastructure Ltd.
