-- VoxNerve database schema (SQLite). Single source of truth for all tables and indexes.
-- Dates are stored as TEXT: 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM:SS'. ISO text sorts correctly,
-- so  ORDER BY / >= / <=  on dates just work.
-- Foreign keys are enforced only when the connection runs PRAGMA foreign_keys=ON
-- (backend/db/session.py does that for you).

CREATE TABLE service_plans (
    plan_id         TEXT PRIMARY KEY,
    name            TEXT    NOT NULL,
    speed_mbps      INTEGER NOT NULL CHECK (speed_mbps > 0),
    monthly_price   INTEGER NOT NULL CHECK (monthly_price > 0),
    sla_hours       INTEGER NOT NULL CHECK (sla_hours > 0),
    refund_eligible INTEGER NOT NULL CHECK (refund_eligible IN (0, 1))
);

CREATE TABLE customers (
    customer_id   TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    phone         TEXT NOT NULL,
    city          TEXT NOT NULL,
    signup_date   TEXT NOT NULL,
    segment       TEXT NOT NULL CHECK (segment IN ('standard', 'premium', 'business')),
    tenure_months INTEGER NOT NULL CHECK (tenure_months >= 0)
);

CREATE TABLE subscriptions (
    sub_id      TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers (customer_id),
    plan_id     TEXT NOT NULL REFERENCES service_plans (plan_id),
    start_date  TEXT NOT NULL,
    end_date    TEXT,                       -- NULL while the subscription is still running
    status      TEXT NOT NULL CHECK (status IN ('active', 'suspended', 'cancelled'))
);

CREATE TABLE invoices (
    invoice_id  TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers (customer_id),
    amount      INTEGER NOT NULL CHECK (amount >= 0),
    issue_date  TEXT NOT NULL,
    due_date    TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('paid', 'unpaid', 'overdue', 'refunded')),
    paid_date   TEXT
);

CREATE TABLE outages (
    outage_id  TEXT PRIMARY KEY,
    city       TEXT NOT NULL,               -- outages are city-level
    start_time TEXT NOT NULL,
    end_time   TEXT,
    cause      TEXT NOT NULL CHECK (cause IN ('fibre_cut', 'power', 'maintenance', 'congestion')),
    severity   INTEGER NOT NULL CHECK (severity BETWEEN 1 AND 3)
);

CREATE TABLE tickets (
    ticket_id   TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers (customer_id),
    category    TEXT NOT NULL,              -- one of the 10 intents in labels.json
    description TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('open', 'in_progress', 'resolved', 'closed')),
    created_at  TEXT NOT NULL,
    resolved_at TEXT,
    resolution  TEXT,
    sentiment   TEXT CHECK (sentiment IN ('negative', 'neutral', 'positive'))
);

CREATE TABLE refunds (
    refund_id       TEXT PRIMARY KEY,
    customer_id     TEXT NOT NULL REFERENCES customers (customer_id),
    ticket_id       TEXT REFERENCES tickets (ticket_id),
    amount          INTEGER NOT NULL CHECK (amount > 0),
    status          TEXT NOT NULL CHECK (status IN ('draft', 'pending_approval', 'approved', 'executed', 'rejected')),
    approved_by     TEXT,
    created_at      TEXT NOT NULL,
    idempotency_key TEXT UNIQUE             -- Step 16: the same refund can never be executed twice
);

-- ---- tables the running system writes to (empty after seeding) ----
CREATE TABLE agent_runs (
    run_id          TEXT PRIMARY KEY,
    ticket_id       TEXT REFERENCES tickets (ticket_id),
    customer_id     TEXT REFERENCES customers (customer_id),
    started_at      TEXT NOT NULL,
    trace_json      TEXT,
    final_decision  TEXT,
    evaluator_score REAL
);

CREATE TABLE approvals (
    approval_id     TEXT PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES agent_runs (run_id),
    proposed_action TEXT NOT NULL,          -- JSON: the draft the human is approving
    status          TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
    reviewer        TEXT,
    decided_at      TEXT
);

CREATE TABLE memory_facts (
    fact_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id   TEXT NOT NULL REFERENCES customers (customer_id),
    fact          TEXT NOT NULL,
    source_run_id TEXT,
    created_at    TEXT NOT NULL
);

CREATE TABLE mcp_audit_log (                -- Step 15/16: every MCP tool call is recorded here
    log_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    server       TEXT NOT NULL,
    tool         TEXT NOT NULL,
    caller_agent TEXT,
    args_json    TEXT,
    ok           INTEGER NOT NULL CHECK (ok IN (0, 1)),
    error        TEXT
);

-- ---- indexes (B-trees): every one of these matches a real query the MCP tools will run ----
CREATE INDEX idx_tickets_customer_created ON tickets (customer_id, created_at);
CREATE INDEX idx_tickets_status           ON tickets (status);
CREATE INDEX idx_invoices_customer_status ON invoices (customer_id, status);
CREATE INDEX idx_outages_city_start       ON outages (city, start_time);
CREATE INDEX idx_refunds_customer         ON refunds (customer_id);
CREATE INDEX idx_subscriptions_customer   ON subscriptions (customer_id);
CREATE INDEX idx_memory_customer          ON memory_facts (customer_id);
CREATE INDEX idx_audit_ts                 ON mcp_audit_log (ts);
