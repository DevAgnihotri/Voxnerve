"""Step 16 - Extra tables the write servers need. ensure_schema() is safe to call any number of times
(CREATE ... IF NOT EXISTS), so every write server calls it when it starts. Nothing to run by hand.

crm_log        : append-only history of everything said or done for a customer. TRIGGERS make UPDATE and DELETE impossible,
                 even for a buggy program. (Real CRMs work like this: you add a new entry, you never edit an old one.)
customer_notes : append-only too. The newest row is the "current" note, older rows are the history.
email_outbox   : every email that "was sent" (we do not really send, see email_server.py). idempotency_key stops a double send.
"""
from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS crm_log (
    log_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    customer_id TEXT NOT NULL REFERENCES customers (customer_id),
    channel     TEXT NOT NULL CHECK (channel IN ('chat', 'email', 'phone', 'system')),
    summary     TEXT NOT NULL,
    run_id      TEXT,
    actor       TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS crm_log_no_update BEFORE UPDATE ON crm_log
BEGIN SELECT RAISE(ABORT, 'crm_log is append-only: updates are not allowed'); END;
CREATE TRIGGER IF NOT EXISTS crm_log_no_delete BEFORE DELETE ON crm_log
BEGIN SELECT RAISE(ABORT, 'crm_log is append-only: deletes are not allowed'); END;

CREATE TABLE IF NOT EXISTS customer_notes (
    note_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    customer_id TEXT NOT NULL REFERENCES customers (customer_id),
    note        TEXT NOT NULL,
    author      TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS notes_no_update BEFORE UPDATE ON customer_notes
BEGIN SELECT RAISE(ABORT, 'customer_notes is append-only: updates are not allowed'); END;
CREATE TRIGGER IF NOT EXISTS notes_no_delete BEFORE DELETE ON customer_notes
BEGIN SELECT RAISE(ABORT, 'customer_notes is append-only: deletes are not allowed'); END;

CREATE TABLE IF NOT EXISTS email_outbox (
    email_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              TEXT NOT NULL,
    customer_id     TEXT NOT NULL REFERENCES customers (customer_id),
    to_addr         TEXT NOT NULL,
    subject         TEXT NOT NULL,
    body            TEXT NOT NULL,
    kind            TEXT NOT NULL,
    ticket_id       TEXT,
    refund_id       TEXT,
    file_path       TEXT,
    idempotency_key TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_crm_customer ON crm_log (customer_id, ts);
CREATE INDEX IF NOT EXISTS idx_notes_customer ON customer_notes (customer_id, ts);
CREATE INDEX IF NOT EXISTS idx_refunds_customer ON refunds (customer_id);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()
