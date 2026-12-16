"""Step 10 - Load the settings and print a summary. Fails loudly if something is wrong.

Run:  python scripts/show_settings.py             (strict: missing API keys are an error)
      python scripts/show_settings.py --lenient   (keys may be empty for now; used before Step 11)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))            # lets "from settings import ..." work from inside scripts/

from pydantic import ValidationError      # noqa: E402
from rich.console import Console          # noqa: E402
from rich.table import Table              # noqa: E402

from settings import ROLES, Settings      # noqa: E402

console = Console()


def mask(key: str) -> str:
    return "(empty)" if not key else f"{key[:4]}...{key[-2:]} ({len(key)} chars)" if len(key) > 8 else "(set, short)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lenient", action="store_true", help="do not fail on missing API keys")
    args = ap.parse_args()

    try:
        s = Settings()
    except ValidationError as exc:
        console.print("[bold red]STARTUP FAILED: a setting has a bad value[/bold red]")
        for err in exc.errors():
            console.print(f"  [red]-[/red] {'.'.join(str(p) for p in err['loc']).upper()}: {err['msg']}")
        console.print("Fix the value in your .env file (or in the environment variable) and run again.")
        return 1

    env_exists = (ROOT / ".env").exists()
    console.print(f".env file: {'[green]found[/green]' if env_exists else '[yellow]not found (using defaults). Copy .env.example to .env[/yellow]'}")

    t = Table(title="Which model each agent uses")
    for col in ("Role", "Main model", "Fallback model", "Main key"):
        t.add_column(col)
    for role in ROLES:
        prov = s.provider_of(s.model_for(role))
        why = s.key_problem(prov)
        t.add_row(role, s.model_for(role), s.fallback_for(role), "[green]ok[/green]" if not why else f"[red]{why}[/red]")
    console.print(t)

    k = Table(title="Providers")
    for col in ("Provider", "API key", "Requests/min", "Needed by a main model"):
        k.add_column(col)
    needed = s.required_providers()
    for prov in ("gemini", "groq", "xai"):
        k.add_row(prov, mask(s.key_for(prov)), str(s.rpm_for(prov)), "yes" if prov in needed else "no (optional)")
    console.print(k)

    o = Table(title="Other settings")
    o.add_column("Setting")
    o.add_column("Value")
    for name, val in [("AUTO_APPROVE_LIMIT", f"{s.auto_approve_limit} INR"), ("MAX_EVAL_LOOPS", s.max_eval_loops),
                      ("DB_PATH", s.abs_path(s.db_path).relative_to(ROOT) if s.abs_path(s.db_path).is_relative_to(ROOT) else s.db_path),
                      ("QDRANT_PATH", s.qdrant_path), ("LLM_CACHE_DIR", s.llm_cache_dir),
                      ("LLM_TIMEOUT_SECONDS", s.llm_timeout_seconds), ("LOG_LEVEL", s.log_level)]:
        o.add_row(name, str(val))
    console.print(o)

    # the approval limit lives in three places; make sure they agree
    warnings = []
    thr = ROOT / "data" / "seed" / "thresholds.json"
    if thr.exists():
        data_limit = json.loads(thr.read_text(encoding="utf-8"))["values"]["auto_approve_limit_inr"]
        if data_limit != s.auto_approve_limit:
            warnings.append(f"AUTO_APPROVE_LIMIT is {s.auto_approve_limit} but data/seed/thresholds.json says {data_limit}")
    for prov in ("gemini", "groq", "xai"):
        if prov not in needed and s.key_for(prov) and s.key_problem(prov):
            warnings.append(f"{prov.upper()}_API_KEY is set but looks invalid: {s.key_problem(prov)}")
    for role in ROLES:
        fb_prov = s.provider_of(s.fallback_for(role))
        if s.key_problem(fb_prov):
            warnings.append(f"fallback for {role} ({s.fallback_for(role)}) cannot be used: {fb_prov.upper()}_API_KEY {s.key_problem(fb_prov)}")
    for w in dict.fromkeys(warnings):
        console.print(f"[yellow]WARN:[/yellow] {w}")

    problems = s.startup_problems()
    if problems and not args.lenient:
        console.print("[bold red]STARTUP FAILED: missing or invalid API keys[/bold red]")
        for p in problems:
            console.print(f"  [red]-[/red] {p}")
        console.print("Add the keys to your .env file (Step 11 shows how), or run with --lenient for now.")
        return 1
    if problems:
        console.print(f"[yellow]Lenient mode: {len(problems)} key problem(s) ignored for now.[/yellow]")
    console.print("[bold green]Settings loaded OK.[/bold green]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
