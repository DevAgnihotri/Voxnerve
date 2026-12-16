"""Step 11 - Health check: do your API keys, models and local parts really work?

Run:  python scripts/check_env.py                 full check (about 1-2 minutes, uses a few free requests)
      python scripts/check_env.py --quick         only the "reply OK" ping per model (fewest requests)
      python scripts/check_env.py --list-models   ask Gemini and Groq which model names your key can use
      python scripts/check_env.py --selftest      run the checker against a FAKE LLM (no keys, no internet) to see how it works

For every LLM model in your .env it runs 3 tiny tests:
  Ping   : "reply with OK"                                    -> the key works and the model name exists
  Tools  : forced function-calling prompt                     -> agents need tool calling (some free models are weak at it)
  JSON   : "answer as a JSON object"                          -> agents need structured output
Then the local parts (intent/sentiment model, Qdrant, SQLite) and finally the FALLBACK CHAIN of every agent role.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pydantic import ValidationError   # noqa: E402
from rich.console import Console       # noqa: E402
from rich.table import Table           # noqa: E402

import llm.provider as provider        # noqa: E402
from llm.retry import TokenBucket, retry_call   # noqa: E402
from settings import ROLES, Settings   # noqa: E402

console = Console()
OK, BAD, SKIP = "[green]✔[/green]", "[red]✘[/red]", "-"

TOOLS = [{"type": "function", "function": {
    "name": "get_ticket_status", "description": "Look up the status of a support ticket by its id.",
    "parameters": {"type": "object", "properties": {"ticket_id": {"type": "string", "description": "e.g. T01973"}},
                   "required": ["ticket_id"]}}}]


def explain(exc: Exception) -> str:
    """Turn a scary library error into one plain sentence."""
    name, text = type(exc).__name__, str(exc).lower()
    if "authentication" in name.lower() or "api key" in text or "api_key" in text or "401" in text or "permission" in text:
        return "KEY REJECTED: copy the key again into .env (no spaces or quotes)"
    if "notfound" in name.lower() or "not found" in text or "does not exist" in text or "404" in text or "is not supported" in text:
        return "MODEL NAME NOT FOUND: run  python scripts/check_env.py --list-models  and fix the name in .env"
    if "ratelimit" in name.lower() or "429" in text or "quota" in text or "resource_exhausted" in text:
        return "RATE LIMITED: the key works but the free quota is used up. Wait a minute (or a day) and run again"
    if "timeout" in name.lower():
        return "TIMEOUT: network slow, run again"
    return f"{name}: {str(exc)[:110]}"


def run_llm_tests(s: Settings, model: str, quick: bool, call) -> dict:
    """Returns {key, ping, tools, json, latency, note}. `call` is provider._call_model (or a fake)."""
    prov = provider.provider_of(model) if hasattr(provider, "provider_of") else s.provider_of(model)
    res = {"model": model, "provider": prov, "key": False, "ping": False, "tools": None, "json": None, "latency": None, "note": ""}
    why = s.key_problem(prov)
    if why:
        res["note"] = f"{prov.upper()}_API_KEY {why}"
        return res
    res["key"] = True
    bucket = TokenBucket(s.rpm_for(prov), burst=s.rpm_for(prov))      # full bucket at the start, then paced to the free limit

    def one(messages, tools=None, response_format=None):
        def attempt():
            bucket.acquire()
            return call(model, messages, tools, response_format, 0.0, None, s.llm_timeout_seconds, s.key_for(prov))
        t0 = time.perf_counter()
        out = retry_call(attempt, attempts=3, is_retryable=provider.is_retryable, base=2.0)
        return out, time.perf_counter() - t0

    try:
        out, dt = one([{"role": "user", "content": "Reply with exactly the word OK."}])
        res["ping"], res["latency"] = "ok" in out["text"].lower(), dt
        if not res["ping"]:
            res["note"] = f"odd reply: {out['text'][:40]!r}"
    except Exception as exc:                                        # noqa: BLE001
        res["note"] = explain(exc)
        return res
    if quick:
        return res
    try:
        out, _ = one([{"role": "user", "content": "What is the status of ticket T01973? Use the tool."}], tools=TOOLS)
        res["tools"] = bool(out["tool_calls"]) and out["tool_calls"][0]["name"] == "get_ticket_status"
        if not res["tools"]:
            res["note"] = "model answered in text instead of calling the tool (weak at tool calling)"
    except Exception as exc:                                        # noqa: BLE001
        res["tools"], res["note"] = False, explain(exc)
    try:
        out, _ = one([{"role": "user", "content": 'Classify "my internet is down" and answer ONLY as JSON like '
                                                  '{"intent": "...", "confidence": 0.9}.'}], response_format={"type": "json_object"})
        try:
            res["json"] = isinstance(json.loads(out["text"]), dict)
        except json.JSONDecodeError:
            res["json"] = False
            res["note"] = (res["note"] + "; " if res["note"] else "") + "JSON reply was not clean JSON"
    except Exception as exc:                                        # noqa: BLE001
        res["json"], res["note"] = False, explain(exc)
    return res


def status_of(r: dict, quick: bool) -> str:
    if not r["key"]:
        return "[yellow]SKIPPED[/yellow]" if "empty" in r["note"] else "[red]BAD KEY[/red]"
    if not r["ping"]:
        return "[red]FAILED[/red]"
    if quick:
        return "[green]READY (ping only)[/green]"
    if r["tools"] and r["json"]:
        return "[green]READY[/green]"
    return "[yellow]PARTIAL[/yellow]"


def list_models(s: Settings) -> None:
    def get(url, headers=None):
        req = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode())
    for prov in ("gemini", "groq"):
        if s.key_problem(prov):
            console.print(f"[yellow]{prov}: no usable key in .env, skipped.[/yellow]")
            continue
        try:
            if prov == "gemini":
                data = get(f"https://generativelanguage.googleapis.com/v1beta/models?pageSize=200&key={s.key_for('gemini')}")
                names = sorted(m["name"].split("/", 1)[1] for m in data.get("models", [])
                               if "generateContent" in m.get("supportedGenerationMethods", []))
            else:
                data = get("https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {s.key_for('groq')}"})
                names = sorted(m["id"] for m in data.get("data", []))
            t = Table(title=f"{prov}: model names your key can use (write them in .env as {prov}/<name>)")
            t.add_column("name")
            for n in names:
                t.add_row(n + ("   <- used now" if f"{prov}/{n}" in {s.model_for(r) for r in ROLES} | {s.llm_fallback, s.llm_evaluator_fallback} else ""))
            console.print(t)
        except urllib.error.HTTPError as exc:
            console.print(f"[red]{prov}: HTTP {exc.code}. The key is probably wrong.[/red]")
        except Exception as exc:                                    # noqa: BLE001
            console.print(f"[red]{prov}: could not list models ({exc})[/red]")


def local_checks(s: Settings) -> list[tuple]:
    """(name, ok, ms, note). Never raises."""
    rows = []
    for name in ("intent_model", "sentiment_model"):
        folder = s.models_path() / name
        if not (folder / "config.json").exists():
            rows.append((name, False, None, f"missing {folder.relative_to(ROOT) if ROOT in folder.parents else folder} (finish Step 5)"))
            continue
        try:
            from transformers import pipeline
            clf = pipeline("text-classification", model=str(folder), device=-1)
            clf("warm up")
            t0 = time.perf_counter()
            clf("my internet is down since morning")
            rows.append((name, True, (time.perf_counter() - t0) * 1000, ""))
        except Exception as exc:                                    # noqa: BLE001
            rows.append((name, False, None, f"{type(exc).__name__}: {str(exc)[:80]}"))
    try:
        from qdrant_client import QdrantClient
        path = s.abs_path(s.qdrant_path)
        path.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()
        client = QdrantClient(path=str(path))
        names = [c.name for c in client.get_collections().collections]
        client.close()
        rows.append(("Qdrant (embedded)", True, (time.perf_counter() - t0) * 1000, f"collections: {names or 'none yet (Step 14 creates them)'}"))
    except Exception as exc:                                        # noqa: BLE001
        rows.append(("Qdrant (embedded)", False, None, f"{type(exc).__name__}: {str(exc)[:80]} (pip install qdrant-client)"))
    try:
        from backend.db.session import get_connection
        t0 = time.perf_counter()
        n = get_connection(read_only=True).execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        rows.append(("SQLite (read-only)", n > 0, (time.perf_counter() - t0) * 1000, f"{n} customers"))
    except Exception as exc:                                        # noqa: BLE001
        rows.append(("SQLite (read-only)", False, None, f"{type(exc).__name__}: {str(exc)[:80]} (run Step 7)"))
    return rows


def fake_call(model, messages, tools, response_format, temperature, max_tokens, timeout, api_key):
    """Used only by --selftest. It behaves like three different models so every status can be seen once."""
    if "weak" in model:
        return {"text": "OK", "tool_calls": [], "prompt_tokens": 5, "completion_tokens": 1} if not response_format else \
               {"text": "Sure! {intent: down}", "tool_calls": [], "prompt_tokens": 5, "completion_tokens": 5}
    if "gone" in model:
        raise type("NotFoundError", (Exception,), {})("model gone: 404 not found")
    if tools:
        return {"text": "", "tool_calls": [{"id": "1", "name": "get_ticket_status", "arguments": {"ticket_id": "T01973"}}],
                "prompt_tokens": 5, "completion_tokens": 5}
    if response_format:
        return {"text": '{"intent": "network_outage", "confidence": 0.95}', "prompt_tokens": 5, "completion_tokens": 5, "tool_calls": []}
    return {"text": "OK", "tool_calls": [], "prompt_tokens": 5, "completion_tokens": 1}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--list-models", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    try:
        s = Settings(_env_file=None, gemini_api_key="fake_gemini_key_for_selftest", groq_api_key="fake_groq_key_for_selftest",
                     llm_supervisor="gemini/good-model", llm_understanding="gemini/good-model", llm_rag="gemini/good-model",
                     llm_investigation="gemini/good-model", llm_resolution="gemini/weak-model", llm_evaluator="groq/good-model",
                     llm_fallback="groq/gone-model", llm_evaluator_fallback="gemini/good-model") if args.selftest else Settings()
    except ValidationError as exc:
        console.print("[bold red]A setting in .env has a bad value:[/bold red]")
        for err in exc.errors():
            console.print(f"  - {'.'.join(str(p) for p in err['loc']).upper()}: {err['msg']}")
        return 1
    if args.list_models:
        list_models(s)
        return 0
    if args.selftest:
        console.print("[bold cyan]SELFTEST: a fake LLM is used. Nothing here is real.[/bold cyan]")
    call = fake_call if args.selftest else provider._call_model

    models = []                                   # every distinct model once, in a stable order
    for m in [s.model_for(r) for r in ROLES] + [s.fallback_for(r) for r in ROLES]:
        if m not in models:
            models.append(m)
    console.print(f"Testing {len(models)} model(s). Free limits are small, so this takes a minute: please wait ...")
    results = {m: run_llm_tests(s, m, args.quick, call) for m in models}

    t = Table(title="LLM providers")
    for col in ("Provider", "Model", "Key", "Ping", "Tools", "JSON", "Latency", "Status", "Note"):
        t.add_column(col, overflow="fold")
    for m, r in results.items():
        mark = lambda v: SKIP if v is None else (OK if v else BAD)       # noqa: E731
        t.add_row(r["provider"], m.split("/", 1)[1], OK if r["key"] else BAD, mark(r["ping"] if r["key"] else None),
                  mark(r["tools"]), mark(r["json"]), f"{r['latency']:.1f}s" if r["latency"] else "-", status_of(r, args.quick), r["note"])
    for prov in ("xai",):
        if not any(r["provider"] == prov for r in results.values()):
            t.add_row("xai", "-", BAD if s.key_problem(prov) else OK, "-", "-", "-", "-",
                      "[yellow]SKIPPED[/yellow]", "optional, not used by any role" if not s.key_problem(prov) else "no key (fine, optional)")
    console.print(t)

    local = Table(title="Local parts")
    for col in ("Part", "Status", "Time", "Note"):
        local.add_column(col, overflow="fold")
    for name, ok, ms, note in ([] if args.selftest else local_checks(s)):
        local.add_row(name, "[green]READY[/green]" if ok else "[red]PROBLEM[/red]", f"{ms:.0f} ms" if ms else "-", note)
    if not args.selftest:
        console.print(local)

    def usable(m: str) -> bool:
        r = results[m]
        return bool(r["ping"]) and (args.quick or (r["tools"] and r["json"]))

    chain = Table(title="Fallback chain per agent role (an agent first uses the main model, and if it keeps failing, the fallback)")
    for col in ("Role", "Main", "Fallback", "Verdict"):
        chain.add_column(col, overflow="fold")
    all_ok = True
    for role in ROLES:
        main_m, fb = s.model_for(role), s.fallback_for(role)
        a, b = usable(main_m), usable(fb)
        verdict = "[green]OK, 2 working models[/green]" if a and b else "[yellow]main works, NO working fallback[/yellow]" if a else \
                  "[yellow]main broken, fallback will carry it[/yellow]" if b else "[red]NOTHING works for this role[/red]"
        all_ok &= a or b
        chain.add_row(role, ("✔ " if a else "✘ ") + main_m, ("✔ " if b else "✘ ") + fb, verdict)
    console.print(chain)
    mains_ready = all(usable(s.model_for(r)) for r in ROLES)
    console.print("[bold green]Step 11 complete: every agent role has a READY main model.[/bold green]" if mains_ready else
                  "[bold red]Step 11 NOT complete: fix the red rows above (see the Note column), then run again.[/bold red]" if not all_ok else
                  "[bold yellow]Roles are covered by fallbacks, but a main model is not READY. Fix it for best results.[/bold yellow]")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
