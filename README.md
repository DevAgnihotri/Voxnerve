<div align="center">

<img src="docs/voxnerve-overview.png" alt="VoxNerve Overview" width="100%" />

<br />

<a href="https://github.com/DevAgnihotri/Voxnerve">
  <img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=700&size=24&duration=3000&pause=1000&color=38BDF8&center=true&vCenter=true&width=720&lines=VoxNerve+%E2%80%94+Agentic+Support+Operations;Policy-Driven+Decisions.+Human-in-the-Loop+Control.;Understand+%E2%86%92+Investigate+%E2%86%92+Decide+%E2%86%92+Verify+%E2%86%92+Execute." alt="VoxNerve Typing Animation" />
</a>

<p>
  <img alt="Status" src="https://img.shields.io/badge/Status-Active_Build-22c55e?style=for-the-badge" />
  <img alt="Python" src="https://img.shields.io/badge/Python-3.13-3776AB?style=for-the-badge&logo=python&logoColor=white" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-Backend-009688?style=for-the-badge&logo=fastapi&logoColor=white" />
  <img alt="React" src="https://img.shields.io/badge/React-Dashboard-20232a?style=for-the-badge&logo=react&logoColor=61DAFB" />
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-Orchestration-7c3aed?style=for-the-badge" />
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-System_of_Record-0f766e?style=for-the-badge&logo=sqlite&logoColor=white" />
</p>

</div>

---

## 🎯 The Motto

> **Policy-driven, not vibes-driven.**
> Use LLMs where language helps — understanding messy complaints, drafting empathetic replies, and evaluating quality. Keep money, refunds, and risk **100% deterministic** in Python policy rules, with real human-in-the-loop pauses before any irreversible action fires.

**VoxNerve** is built for the messy middle of customer support operations: refunds, outages, billing disputes, duplicate tickets, and urgent escalations where the response has to be both **fast** and **provably correct**.

---

## ✨ What VoxNerve Does

- **Understands raw complaints** — Extracts intent, sentiment, urgency, entities, and duplicate signals from incoming customer messages.
- **Routes intelligently** — A supervisor agent decides between full investigation, FAQ/lightweight handling, or direct escalation.
- **Investigates with real evidence** — Queries customer, billing, outage, and ticket records from SQLite in parallel with policy knowledge from the RAG layer.
- **Decides by explicit policy** — Refunds, billing adjustments, troubleshooting, and escalations are governed by deterministic rules.
- **Self-checks before acting** — An evaluator/judge scores every draft against policy and tone, looping back for a retry if needed.
- **Pauses safely for humans** — High-risk or money-moving actions interrupt the graph, wait for a human decision in the Approvals UI, and resume from saved state.
- **Executes idempotent actions** — Dispatches real ticket updates, CRM logs, emails, and refunds through MCP tool servers without double-charging.
- **Full observability** — Every trace, tool call, run state, and approval outcome is recorded for inspection.

---

## 📸 Inside the App

### 1. Live Inbox & Complaint Dispatch
One-click customer complaint scenarios, live dispatch form, and real-time queue tracking.

<div align="center">
  <img src="docs/screenshot-dashboard.png" alt="VoxNerve Inbox and Dashboard" width="95%" />
</div>

### 2. Human-in-the-Loop Approvals
Cases involving refunds or policy-sensitive actions pause cleanly and surface here for human review before execution.

<div align="center">
  <img src="docs/screenshot-approvals.png" alt="VoxNerve Approvals View" width="95%" />
</div>

### 3. Analytics & Observability
Real-time metrics across case volume, resolution paths, evaluation scores, and system performance.

<div align="center">
  <img src="docs/screenshot-analytics.png" alt="VoxNerve Analytics View" width="95%" />
</div>

---

## 🔄 How a Case Flows

```mermaid
flowchart TD
    A["📩 Customer Message"] --> B["🧠 Understanding Agent<br/>(intent · sentiment · urgency · entities)"]
    B --> C{"🧭 Supervisor"}
    C -->|"full / faq"| D["🔍 Investigation<br/>(SQLite Facts || RAG Policy)"]
    C -->|"escalate_direct"| E["✍️ Resolution Agent<br/>(Policy Engine + Draft)"]
    D --> E
    E --> F{"⚖️ Evaluator / Judge"}
    F -->|"fail (retries left)"| E
    F -->|"fail (no retries)"| G["🙋 Human Hand-Off"]
    F -->|"pass"| H{"🚧 Action Gate"}
    H -->|"auto-resolve"| I["⚡ Execute<br/>(Ticket · CRM · Email · Close)"]
    H -->|"escalate"| G
    H -->|"refund / adjust"| J["⏸️ Request Approval<br/>(Graph Pauses)"]
    J -->|"Human Approves / Rejects"| K["✅ Idempotent Execute<br/>(Refund · CRM · Email · Ticket)"]
```

<details>
<summary><b>Design principles behind the architecture</b></summary>

- **Deterministic policy engine:** Money and risk decisions live in Python rules, never in LLM guesswork.
- **Real graph interrupts:** Human-in-the-loop is not a mock flag — LangGraph checkpoints and pauses the run until resumed.
- **Isolated side effects:** Requesting approval and executing actions are separate nodes so resuming never duplicates external calls.
- **Idempotent execution:** Refund execution is keyed so the same refund cannot be applied twice.

</details>

---

## 📁 Project Structure

```text
voxnerve/
├── agents/            # LangGraph workflow: understanding, supervisor, investigation, resolution, evaluator & action gate
├── backend/           # FastAPI server exposing case dispatch, queue, approvals, and analytics endpoints
├── frontend/          # React + Vite dashboard (Inbox, Approvals, Analytics)
├── mcp_servers/       # Tool servers for tickets, CRM, email, and idempotent refund execution
├── nlp/               # Local intent & sentiment classification models and inference wrappers
├── rag/               # Policy document indexing, embeddings, and hybrid retrieval (BM25 + vector)
├── memory/            # Checkpointing, conversation state, and case memory
├── llm/               # LLM client abstractions, caching, and structured output helpers
├── observability/     # Tracing, run logs, and evaluation telemetry
├── evaluation/        # Evaluation sets, judge rubrics, and benchmark scripts
├── data/              # Seed datasets (tickets, invoices, customers, subscriptions) and SQLite DB
├── colab_notebooks/   # Training notebooks for fine-tuning intent and sentiment models
├── scripts/           # Data generation, seeding, and evaluation utilities
├── tests/             # Automated unit and integration tests
├── docs/              # Architecture overview and UI screenshots
├── settings.py        # Central configuration and environment settings
└── start.bat          # One-click local launcher for the API and React dashboard
```

---

<div align="center">
  <sub>Built with LangGraph, FastAPI, React, and deterministic policy guardrails.</sub>
</div>
