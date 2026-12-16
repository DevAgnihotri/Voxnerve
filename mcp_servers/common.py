"""Step 15 - Shared building blocks for every MCP server (this file is reused by the 4 write servers in Step 16).

* Envelope  : every tool returns the SAME shape, so agents never have to guess:
                 {"ok": true,  "data": {...}}
                 {"ok": false, "error": {"code": "VALIDATION_ERROR", "message": "..."}}
* Validation: strict checks BEFORE any database work (id format, number ranges, allowed words, dates).
* Audit log : every call (tool, caller agent, arguments, ok/error, time) is written to the mcp_audit_log table.
              The read-only server uses a SEPARATE tiny writer connection that is only ever used for this one INSERT.
"""
from __future__ import annotations

import functools
import inspect
import json
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

from backend.db.session import db_path

CUSTOMER_ID = re.compile(r"^C\d{4,6}$")
DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d")


def open_db(read_only: bool, path=None) -> sqlite3.Connection:
    """Like backend.db.session.get_connection, but the connection may be used from other threads.
    The MCP library runs each tool call in a worker thread, and sqlite refuses cross-thread use unless told otherwise.
    That is safe here because every call goes through ONE lock (see guarded)."""
    p = Path(path) if path else db_path()
    conn = (sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False) if read_only
            else sqlite3.connect(p, check_same_thread=False))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")        # wait up to 5 s if another process is writing, instead of failing at once
    return conn


def new_mcp_server(name: str):
    """Create an MCP server object. Works with the MCP Python SDK v2 (MCPServer) and v1 (FastMCP)."""
    try:
        from mcp.server.mcpserver import MCPServer as Server
    except ImportError:
        from mcp.server.fastmcp import FastMCP as Server
    return Server(name)


class ToolError(Exception):
    """Raise this inside a tool to return a clean error to the agent."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def ok(data) -> dict:
    return {"ok": True, "data": data}


def fail(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


# ---------- validators: each returns the clean value or raises ToolError ----------
def v_customer_id(value) -> str:
    if not isinstance(value, str) or not CUSTOMER_ID.match(value.strip().upper()):
        raise ToolError("VALIDATION_ERROR", "customer_id must look like C1042 (letter C and 4 to 6 digits)")
    return value.strip().upper()


def v_int(name: str, value, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise ToolError("VALIDATION_ERROR", f"{name} must be a whole number between {lo} and {hi}")
    return value


def v_choice(name: str, value, allowed: tuple, optional: bool = True):
    if value is None and optional:
        return None
    if value not in allowed:
        raise ToolError("VALIDATION_ERROR", f"{name} must be one of {list(allowed)}")
    return value


def v_text(name: str, value, max_len: int = 60) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_len or not re.match(r"^[\w .'\-]+$", value):
        raise ToolError("VALIDATION_ERROR", f"{name} must be plain text (letters, digits, space, . ' -) up to {max_len} characters")
    return value.strip()


def v_date(name: str, value) -> str:
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(str(value), fmt).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    raise ToolError("VALIDATION_ERROR", f"{name} must look like 2026-11-24 or 2026-11-24 13:30:00")


class AuditLog:
    """Writes one row per tool call into mcp_audit_log."""

    def __init__(self, server: str, db_path=None) -> None:
        self.server, self.db_path, self._conn = server, db_path, None
        self.lock = threading.RLock()                       # one call at a time through the shared connections

    def _writer(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = open_db(read_only=False, path=self.db_path)
        return self._conn

    def record(self, tool: str, caller: str, args: dict, ok_: bool, error: str | None, now: datetime | None = None) -> None:
        try:                                                   # an audit problem must never break the real call
            conn = self._writer()
            conn.execute("INSERT INTO mcp_audit_log (ts, server, tool, caller_agent, args_json, ok, error) VALUES (?,?,?,?,?,?,?)",
                         [(now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S"), self.server, tool, caller,
                          json.dumps(args, default=str)[:2000], 1 if ok_ else 0, error])
            conn.commit()
        except sqlite3.Error:
            pass


def guarded(audit: AuditLog, permissions: dict[str, set[str]] | None = None) -> Callable:
    """Decorator for tool functions. Adds: audit logging, ToolError -> envelope, unexpected errors -> envelope (no stack traces leak).
    permissions = {"tool_name": {"allowed_caller", ...}}. A tool that is listed refuses every other caller with PERMISSION_DENIED.
    (`caller` is a label our own agents pass. It stops mistakes, like the Evaluator calling a write tool. It is not login security.)"""
    def wrap(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def inner(*args, caller: str = "unknown", **kwargs) -> dict:
            logged = dict(inspect.signature(fn).bind_partial(*args, **kwargs).arguments)   # positional AND keyword arguments
            try:
                allowed = (permissions or {}).get(fn.__name__.lstrip("_"))
                if allowed and caller not in allowed:
                    raise ToolError("PERMISSION_DENIED", f"caller {caller!r} may not use this tool. Allowed: {sorted(allowed)}")
                with audit.lock:
                    result = ok(fn(*args, **kwargs))
                audit.record(fn.__name__.lstrip("_"), caller, logged, True, None)
                return result
            except ToolError as exc:
                audit.record(fn.__name__.lstrip("_"), caller, logged, False, f"{exc.code}: {exc.message}")
                return fail(exc.code, exc.message)
            except sqlite3.Error as exc:
                audit.record(fn.__name__.lstrip("_"), caller, logged, False, f"DB_ERROR: {exc}")
                return fail("DB_ERROR", "database error (see the audit log)")
            except Exception as exc:                           # noqa: BLE001
                audit.record(fn.__name__.lstrip("_"), caller, logged, False, f"INTERNAL: {type(exc).__name__}")
                return fail("INTERNAL_ERROR", "unexpected error (see the audit log)")
        return inner
    return wrap
