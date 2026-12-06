"""Step 2 check: validates labels.json and prints it as a table."""
import json
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

PATH = Path(__file__).resolve().parent.parent / "labels.json"
console = Console()


def main() -> int:
    if not PATH.exists():
        console.print(f"[red]labels.json not found at {PATH}[/red]")
        return 1

    data = json.loads(PATH.read_text(encoding="utf-8"))
    problems = []

    for key in ("intents", "intent_descriptions", "sentiments", "urgency_levels"):
        if key not in data:
            problems.append(f"missing key: {key}")

    if not problems:
        for key in ("intents", "sentiments", "urgency_levels"):
            if len(set(data[key])) != len(data[key]):
                problems.append(f"duplicate values in {key}")
        if set(data["intent_descriptions"]) != set(data["intents"]):
            problems.append("intent_descriptions keys do not match intents")

    if problems:
        for p in problems:
            console.print(f"[red]X {p}[/red]")
        return 1

    table = Table(title="VoxNerve labels")
    table.add_column("ID", justify="right")
    table.add_column("Intent")
    table.add_column("Meaning")
    for i, name in enumerate(data["intents"]):
        table.add_row(str(i), name, data["intent_descriptions"][name])
    console.print(table)
    console.print(f"Sentiments : {data['sentiments']}")
    console.print(f"Urgency    : {data['urgency_levels']}")
    console.print(
        f"[green]OK: {len(data['intents'])} intents, "
        f"{len(data['sentiments'])} sentiments, {len(data['urgency_levels'])} urgency levels[/green]"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())