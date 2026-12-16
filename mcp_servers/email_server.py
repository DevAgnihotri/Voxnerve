"""Step 16 - MCP server 4/4: EMAIL.   Tool: send_email.
We do NOT send real email (free, safe). Each email is saved as a text file in data/outbox/ and a row in email_outbox.
(Optional later: point it at MailHog, a free local mail catcher on port 1025. Not needed for this project.)

Safety rules enforced in code:
  * the address always comes from the customer record. The agent cannot pick a recipient.
  * kind='refund_update' needs a refund_id that is already approved/executed (Policy TON-002: no promise before approval).
  * idempotency_key: sending the same key twice sends once.
Run as MCP server:  python mcp_servers/email_server.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mcp_servers.common import AuditLog, ToolError, guarded, new_mcp_server, open_db, v_choice, v_customer_id   # noqa: E402
from mcp_servers.ticketing_server import WRITE_CALLERS                                                      # noqa: E402
from mcp_servers.write_schema import ensure_schema                                                          # noqa: E402
from settings import get_settings                                                                           # noqa: E402

KINDS = ("acknowledgement", "resolution", "refund_update", "escalation_notice", "info")


class Email:
    server_name = "email"

    def __init__(self, db_path=None, outbox_dir: Path | None = None) -> None:
        self.settings = get_settings()
        self.outbox = Path(outbox_dir or os.getenv("OUTBOX_DIR") or self.settings.abs_path("data/outbox"))
        self.conn = open_db(read_only=False, path=db_path)
        ensure_schema(self.conn)
        self.audit = AuditLog(self.server_name, db_path)
        self.send_email = guarded(self.audit, {"send_email": WRITE_CALLERS})(self._send_email)

    def _send_email(self, customer_id: str, subject: str, body: str, kind: str = "info", ticket_id: str | None = None,
                    refund_id: str | None = None, idempotency_key: str | None = None) -> dict:
        cid = v_customer_id(customer_id)
        v_choice("kind", kind, KINDS, optional=False)
        if not isinstance(subject, str) or not 3 <= len(subject.strip()) <= 120:
            raise ToolError("VALIDATION_ERROR", "subject must be 3 to 120 characters")
        if not isinstance(body, str) or not 10 <= len(body.strip()) <= 4000:
            raise ToolError("VALIDATION_ERROR", "body must be 10 to 4000 characters")
        if idempotency_key:
            prev = self.conn.execute("SELECT email_id, file_path FROM email_outbox WHERE idempotency_key = ?", [idempotency_key]).fetchone()
            if prev is not None:
                return {"email_id": prev["email_id"], "file_path": prev["file_path"], "already_sent": True}
        cust = self.conn.execute("SELECT email FROM customers WHERE customer_id = ?", [cid]).fetchone()
        if cust is None:
            raise ToolError("NOT_FOUND", f"no customer {cid}")
        if kind == "refund_update":
            r = self.conn.execute("SELECT status FROM refunds WHERE refund_id = ? AND customer_id = ?", [refund_id, cid]).fetchone() if refund_id else None
            if r is None or r["status"] not in ("approved", "executed"):
                raise ToolError("BLOCKED", "a refund_update email needs an approved or executed refund of this customer (no promise before approval)")
        now = self.settings.now()
        self.outbox.mkdir(parents=True, exist_ok=True)
        cur = self.conn.execute("INSERT INTO email_outbox (ts, customer_id, to_addr, subject, body, kind, ticket_id, refund_id, idempotency_key) "
                                "VALUES (?,?,?,?,?,?,?,?,?)",
                                [now.strftime("%Y-%m-%d %H:%M:%S"), cid, cust["email"], subject.strip(), body.strip(), kind, ticket_id, refund_id, idempotency_key])
        path = self.outbox / f"email_{cur.lastrowid:05d}_{cid}.txt"
        path.write_text(f"To: {cust['email']}\nSubject: {subject.strip()}\nKind: {kind}\n\n{body.strip()}\n", encoding="utf-8")
        self.conn.execute("UPDATE email_outbox SET file_path = ? WHERE email_id = ?", [str(path), cur.lastrowid])
        self.conn.commit()
        return {"email_id": cur.lastrowid, "to": cust["email"], "file_path": str(path), "already_sent": False}


def build_server(impl: Email | None = None):
    impl = impl or Email()
    server = new_mcp_server("voxnerve-email")

    @server.tool()
    def send_email(customer_id: str, subject: str, body: str, kind: str = "info", ticket_id: str | None = None,
                   refund_id: str | None = None, idempotency_key: str | None = None, caller: str = "unknown") -> dict:
        """Send an email to the customer's address on file (saved to a local outbox). kind: acknowledgement, resolution, refund_update, escalation_notice, info."""
        return impl.send_email(customer_id, subject, body, kind, ticket_id, refund_id, idempotency_key, caller=caller)

    return server


if __name__ == "__main__":
    build_server().run()
