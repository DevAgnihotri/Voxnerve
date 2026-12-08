"""Step 5 gate: loads both Colab-trained models on this laptop (CPU) and proves they work."""
import json
import sys
import time
from pathlib import Path

from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "nlp" / "models"
console = Console()

SAMPLES = [
    "Mera internet is hafte teesri baar band hua. Refund chahiye.",
    "My wifi has been down since morning and nobody is picking up my calls",
    "Why is my bill higher than my plan price?",
    "Please upgrade me to the gigabit plan",
    "I will take legal action if this is not fixed today",
    "Wifi ka password kaise badlu?",
]


def main() -> int:
    # 1) are all files there?
    needed = [
        MODELS / "intent_model" / "config.json",
        MODELS / "sentiment_model" / "config.json",
        MODELS / "labels.json",
        MODELS / "metrics.json",
    ]
    missing = [p for p in needed if not p.exists()]
    for name in ("intent_model", "sentiment_model"):
        folder = MODELS / name
        has_weights = any(folder.glob("*.safetensors")) or (folder / "pytorch_model.bin").exists()
        if folder.exists() and not has_weights:
            missing.append(folder / "<weights file>")
    if missing:
        console.print("[red]Missing files:[/red]")
        for p in missing:
            console.print(f"  - {p.relative_to(ROOT) if ROOT in p.parents else p}")
        console.print("Redo Step 5.4 (extract models.zip into nlp/models).")
        return 1

    # 2) load both models on CPU
    import transformers
    from transformers import pipeline

    metrics = json.loads((MODELS / "metrics.json").read_text(encoding="utf-8"))
    colab_v = metrics["colab_versions"]["transformers"]
    if colab_v.split(".")[:2] != transformers.__version__.split(".")[:2]:
        console.print(f"[yellow]WARN: Colab transformers {colab_v} vs local {transformers.__version__}. "
                      f"Usually fine; if loading fails, install the same version.[/yellow]")

    intent_clf = pipeline("text-classification", model=str(MODELS / "intent_model"), device=-1)
    sent_clf = pipeline("text-classification", model=str(MODELS / "sentiment_model"), device=-1)
    intent_clf("warm up")
    sent_clf("warm up")

    # 3) try the sample sentences
    table = Table(title="VoxNerve NLP models: local CPU check")
    table.add_column("Text", overflow="fold", max_width=48)
    table.add_column("Intent")
    table.add_column("Sentiment")
    table.add_column("ms", justify="right")
    for text in SAMPLES:
        t0 = time.perf_counter()
        i = intent_clf(text)[0]
        s = sent_clf(text)[0]
        ms = (time.perf_counter() - t0) * 1000
        table.add_row(text, f"{i['label']} ({i['score']:.2f})", f"{s['label']} ({s['score']:.2f})", f"{ms:.0f}")
    console.print(table)

    # 4) quality gates from the Colab evaluation
    mi, ms_ = metrics["intent"], metrics["sentiment"]
    gate_a = mi["synthetic_test_macro_f1"] >= 0.90 and ms_["synthetic_test_macro_f1"] >= 0.85
    gate_b = mi["handwritten_macro_f1"] >= 0.80 and ms_["handwritten_macro_f1"] >= 0.75
    console.print(f"Intent    macro-F1: synthetic {mi['synthetic_test_macro_f1']:.3f} | "
                  f"hand-written {mi['handwritten_macro_f1']:.3f}")
    console.print(f"Sentiment macro-F1: synthetic {ms_['synthetic_test_macro_f1']:.3f} | "
                  f"hand-written {ms_['handwritten_macro_f1']:.3f}")
    console.print(f"GATE A (synthetic test) : {'[green]PASS[/green]' if gate_a else '[red]FAIL[/red]'}")
    console.print(f"GATE B (hand-written)   : {'[green]PASS[/green]' if gate_b else '[yellow]WARN[/yellow]'}")

    if not gate_a:
        console.print("[red]Models are not good enough. Retrain (see troubleshooting).[/red]")
        return 1
    console.print("[bold green]Step 5 complete: models load and predict locally.[/bold green]")
    return 0


if __name__ == "__main__":
    sys.exit(main())