# VoxNerve

![VoxNerve overview](docs/voxnerve-overview.png)

<p>
  <img alt="Status" src="https://img.shields.io/badge/status-active_build-22c55e?style=for-the-badge" />
  <img alt="Python" src="https://img.shields.io/badge/Python-3.13-3776AB?style=for-the-badge&logo=python&logoColor=white" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-backend-009688?style=for-the-badge&logo=fastapi&logoColor=white" />
  <img alt="React" src="https://img.shields.io/badge/React-dashboard-20232a?style=for-the-badge&logo=react&logoColor=61DAFB" />
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-agent_workflow-7c3aed?style=for-the-badge" />
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-system_of_record-0f766e?style=for-the-badge&logo=sqlite&logoColor=white" />
</p>

<a href="https://github.com/DevAgnihotri/Voxnerve">
  <img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=700&size=24&duration=3000&pause=1000&color=38BDF8&center=true&vCenter=true&width=720&lines=VoxNerve+%E2%80%94+Agentic+Support+Operations;Policy-Driven+Decisions.+Human-in-the-Loop+Control.;Understand+%E2%86%92+Investigate+%E2%86%92+Decide+%E2%86%92+Verify+%E2%86%92+Execute." alt="VoxNerve Typing Animation" />
</a>


**VoxNerve** is an agentic AI system for customer support operations. It takes a customer complaint, understands it, investigates the account, decides the right action using policy rules, checks its own draft, and then either resolves it automatically or pauses for human approval.

It is built for the messy middle of support work: refunds, outages, billing disputes, duplicates, escalations, and "please fix this now" messages where the answer has to be both fast and correct.

---

## What VoxNerve does

- **Understands the message** — detects intent, sentiment, urgency, entities, and duplicate signals from raw customer text.
- **Routes the case** — a supervisor decides whether the case needs full investigation, a direct escalation, or a lighter path.
- **Investigates with evidence** — pulls customer/billing/outage/ticket facts from the database and policy knowledge from the RAG layer.
- **Decides by policy, not vibes** — refunds, billing adjustments, escalations, and troubleshooting are driven by explicit rules in the policy engine.
- **Drafts a response** — the resolution agent turns the decision + evidence into a customer-facing reply.
- **Self-checks before acting** — an evaluator scores the draft and can send it back for a retry (with a loop limit).
- **Pauses for humans when money/risk is involved** — approval cases are parked safely and resumed only after a human decision.
- **Executes real actions** — creates/updates tickets, logs CRM activity, sends emails, and handles refund requests/execution through tool servers.
- **Leaves an audit trail** — traces, tool calls, run state, approvals, and outcomes are recorded for inspection.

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


## How a case flows

```text
Customer message
   │
   ▼
Understanding Agent
   │  intent · sentiment · urgency · entities · duplicate hint
   ▼
Supervisor
   │
   ├─ full / faq ───────────────┐
   │                            ▼
   │                     Investigation
   │                     (DB facts || RAG rules)
   │                            │
   └─ escalate_direct ──────────┤
                                ▼
                           Resolution Agent
                     (policy engine + reply draft)
                                │
                                ▼
                           Evaluator / Judge
                                │
          ┌─────────────────────┼─────────────────────┐
          │ pass                │ fail (loops left)   │ fail (no loops left)
          ▼                     └────── back to ─────►▼
   Action Gate                                      Hand Off
   (what kind of draft?)                        (human takes case)
      │
      ├─ auto-resolve ──► ticket / CRM / email / close
      ├─ escalate ──────► hand off
      └─ refund/adjust ─► request approval ─► WAIT (graph pauses)
                                                  │
                                            human approves/rejects
                                                  │
                                                  ▼
                                               Execute
                                   (idempotent refund, CRM, email, ticket)
```

<details>
<summary><b>Click to expand: the design choices behind the flow</b></summary>

- **Policy engine is deterministic.** Money/risk decisions are made in Python rules, not by the LLM's mood.
- **LLM is used where language helps.** Understanding, drafting, routing assistance, and evaluation use LLMs; actions and policy checks stay grounded.
- **Human-in-the-loop is a real pause.** The graph interrupts at approval points and resumes from saved state later.
- **Side effects are isolated.** Approval/request/execute nodes are separated so a resume does not repeat external actions.
- **Idempotency matters.** Refund execution is keyed so the same refund cannot be applied twice.
- **Loop guard prevents infinite retries.** Evaluator failures bounce back to resolution only up to `MAX_EVAL_LOOPS`.

</details>

---

## What's inside the dashboard

The React dashboard is the control surface for the system (queue, case detail, approvals, analytics).

- **Dispatch panel** — submit a customer complaint (or fire a one-click scenario) into the agent pipeline.
- **Live queue** — runs ordered by priority, with waiting-for-human cases surfaced first.
- **Case detail** — analysis, decision, evidence, evaluator verdict, and execution outcome for a run.
- **Trace timeline** — step-by-step agent spans/timing so you can see what happened and where time went.
- **Approvals** — pending refund/billing decisions for human review (approve/reject).
- **Analytics** — operational summary across runs and outcomes.

---

## Project structure

```text
voxnerve/
├── agents/                 # The agent graph and decision logic
│   ├── graph.py            # LangGraph workflow: nodes, routing, interrupts/resume
│   ├── state.py            # Shared GraphState passed between agents
│   ├── supervisor.py       # Route/priority planning (full, faq, escalate_direct)
│   ├── understanding_agent.py  # Intent/sentiment/urgency/entity extraction
│   ├── investigation_agent.py  # Gathers DB facts + RAG evidence in parallel
│   ├── resolution_agent.py # Builds the decision draft + customer reply
│   ├── evaluator_agent.py  # Quality gate: pass/fail, score, feedback
│   ├── policy_engine.py    # Deterministic business rules (refund/billing/escalation)
│   ├── actions.py          # Safe execution helpers over MCP write tools
│   └── prompts/            # Prompt templates used by LLM-backed agents
│
├── backend/                # API + persistence layer
│   ├── api/                # FastAPI app and routes (tickets, runs, inbox, approvals, analytics)
│   ├── db/                 # SQLite schema/session helpers
│   ├── approvals.py        # Approval record handling
│   ├── inbox.py            # Priority queue / inbox ordering
│   ├── runs.py             # Run lifecycle records
│   └── schemas.py          # Request/response models
│
├── frontend/               # React + Vite + Tailwind dashboard
│   └── src/
│       ├── App.tsx         # Inbox/detail/approvals/analytics UI
│       ├── api.ts          # API client
│       └── index.css       # Styling
│
├── mcp_servers/            # Tool servers used by agents (the system's "hands")
│   ├── customer_db_server.py   # Read customer/ticket/invoice/outage data
│   ├── billing_server.py       # Refund request/execute operations
│   ├── ticketing_server.py     # Ticket create/update operations
│   ├── crm_server.py           # CRM interaction/note logging
│   ├── email_server.py         # Outbound email actions (outbox)
│   ├── common.py               # Shared DB/tool helpers
│   └── write_schema.py         # Write-tool schemas/contracts
│
├── rag/                    # Retrieval layer for policy/knowledge grounding
├── nlp/                    # NLP models/assets (intent classifier etc.)
├── memory/                 # Conversation/customer memory utilities
├── llm/                    # LLM provider/routing/call handling
├── observability/          # Tracing, spans, cost/call summaries
├── data/                   # Local data assets (knowledge base, seed/meta, indexes)
├── scripts/                # Utility/dev scripts
├── tests/                  # Test suite
├── docs/                   # Project visuals/assets
│   └── voxnerve-overview.png
│
├── settings.py             # Typed central config (env/.env + defaults)
├── labels.json             # Intent/sentiment/urgency label definitions
├── docker-compose.yml      # Container wiring
├── requirements.txt        # Python dependencies
└── .env.example            # Environment variable template
```

<details>
<summary><b>Click to expand: module-by-module detail</b></summary>

### `agents/` — the brain
This is the core of VoxNerve. `graph.py` wires the full LangGraph workflow: understanding → supervisor → investigation → resolution → evaluator → action/approval/handoff. `policy_engine.py` contains the hard business rules (refund eligibility, billing tolerance, SLA/escalation logic). `actions.py` is the only layer that performs side-effecting operations, and it does so through MCP tools with an explicit caller identity.

### `backend/` — the service layer
FastAPI exposes the system as an API: submit a ticket, inspect runs, view inbox, list/decide approvals, and read analytics. It also owns run/approval persistence and the "one graph run at a time" execution guard used by the local app.

### `mcp_servers/` — the hands
Agents don't poke the database or send emails directly. They go through MCP-style tool servers with clear contracts. This keeps actions auditable, permissioned, and easier to test. Write actions are especially constrained (e.g., execution node identity).

### `rag/` + `data/knowledge_base/` — the rulebook memory
RAG retrieves relevant policy/rule chunks (refund, SLA, billing, escalation, troubleshooting, etc.) so decisions and replies can cite grounded rules instead of guessing.

### `nlp/` + `llm/` — language understanding/generation
NLP components classify and extract signals from incoming messages; the LLM layer handles model routing/fallbacks across configured providers (Gemini/Groq/xAI) with role-based model selection.

### `observability/` — why did it do that?
Traces, spans, and call summaries make each run inspectable: which agent ran, how long it took, what model was used, and what the final outcome was.

### `frontend/` — the operator view
A small React dashboard for operating the system like a real support console: dispatch cases, watch the queue, inspect decisions, and approve/reject risky actions.

</details>

---

## Core concepts

| Concept | How VoxNerve handles it |
|---|---|
| **Multi-agent workflow** | Specialized agents (understanding, supervisor, investigation, resolution, evaluator) coordinated by LangGraph. |
| **Human-in-the-loop** | Risky actions pause the graph and wait for an explicit human decision, then resume. |
| **Deterministic policy** | Refund/billing/escalation outcomes come from rule-based logic with cited rule IDs. |
| **Grounded answers** | RAG + DB evidence provide facts/rules behind decisions. |
| **Safe execution** | MCP tool boundaries, caller identity, idempotent refund execution, and audit logging. |
| **Observability** | Per-run trace, span tree, and LLM call/cost summary. |
| **Memory** | Customer/run memory support for retaining useful context across interactions. |

---

## Tech stack

- **Backend:** Python, FastAPI
- **Agent orchestration:** LangGraph
- **Frontend:** React, TypeScript, Vite, Tailwind CSS
- **Data:** SQLite (system of record), Qdrant/BM25 artifacts (retrieval)
- **AI/NLP:** DistilBERT-based intent pipeline, embedding + reranker models, LLM routing (Gemini / Groq / xAI)
- **Tooling layer:** MCP-style servers for DB/CRM/ticketing/billing/email actions

---

## Project status

This repository is an active build of an end-to-end agentic support system (not just a prompt demo). The core pieces are wired: agent graph, policy engine, tool servers, API, dashboard, traces, and approval flow. Some environment/model components depend on local configuration and available model/API access.

---

## A note on the name

**Vox** (voice/message) + **Nerve** (nerve center) captures the original idea well: a central system that senses incoming customer signals and coordinates a response.
