"""Creates the whole VoxNerve folder skeleton.
Safe to re-run: it never overwrites a file that already exists."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# 1) Folders ----------------------------------------------------------------
FOLDERS = [
    "colab_notebooks", "data/raw", "data/processed", "data/knowledge_base", "data/seed",
    "scripts", "nlp/models/intent_model", "nlp/models/sentiment_model",
    "llm", "rag", "mcp_servers", "agents/prompts", "memory",
    "backend/api", "backend/db/migrations", "backend/admin_django",
    "observability", "evaluation", "frontend", "tests",
]

# 2) Python packages (get an empty __init__.py so imports work later) --------
PACKAGES = [
    "nlp", "llm", "rag", "mcp_servers", "agents", "memory",
    "backend", "backend/api", "backend/db", "observability", "evaluation", "tests",
]

# 3) Placeholder files: path -> the Step (of the 25-step plan) that fills it --
FILES = {
    "README.md": 25, "docker-compose.yml": 25, ".env.example": 10,
    "scripts/generate_mock_data.py": 6, "scripts/seed_database.py": 7,
    "scripts/build_vector_index.py": 14, "scripts/build_bm25_index.py": 14,
    "nlp/inference.py": 12, "nlp/ner.py": 12, "nlp/similarity.py": 13, "nlp/summarizer.py": 13,
    "llm/provider.py": 10, "llm/retry.py": 10,
    "rag/chunker.py": 14, "rag/embedder.py": 14, "rag/bm25_store.py": 14,
    "rag/qdrant_store.py": 14, "rag/query_rewriter.py": 14, "rag/reranker.py": 14,
    "rag/hybrid_retriever.py": 14,
    "mcp_servers/customer_db_server.py": 15, "mcp_servers/ticketing_server.py": 16,
    "mcp_servers/crm_server.py": 16, "mcp_servers/billing_server.py": 16,
    "mcp_servers/email_server.py": 16,
    "agents/state.py": 17, "agents/understanding_agent.py": 17,
    "agents/investigation_agent.py": 18, "agents/resolution_agent.py": 19,
    "agents/evaluator_agent.py": 20, "agents/supervisor.py": 21, "agents/graph.py": 22,
    "memory/conversation_memory.py": 23, "memory/customer_memory.py": 23,
    "memory/persistent_memory.py": 23,
    "backend/api/main.py": 23, "backend/api/routes_tickets.py": 23,
    "backend/api/routes_approvals.py": 23, "backend/api/routes_analytics.py": 23,
    "backend/db/models.py": 7, "backend/db/session.py": 7,
    "observability/tracing.py": 23, "observability/cost_tracker.py": 23,
    "evaluation/run_nlp_eval.py": 25, "evaluation/run_rag_eval.py": 25,
    "evaluation/run_agent_eval.py": 25,
}

GITIGNORE = """.venv/
__pycache__/
*.pyc
.env
*.db
nlp/models/
models.zip
data/raw/
.qdrant_storage/
node_modules/
.DS_Store
"""


def placeholder(path: str, step: int) -> str:
    note = f"{path} - to be implemented in Step {step} (see VoxNerve_25_Step_Plan.md)"
    if path.endswith(".py"):
        return f'"""{note}"""\n'
    if path.endswith((".yml", ".yaml", ".example")):
        return f"# {note}\n"
    return f"# {path}\n\nTo be written in Step {step}.\n"


def write_if_missing(path: Path, content: str) -> bool:
    """Returns True if the file was created, False if it already existed."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True


def print_tree() -> None:
    try:
        from rich import print as rprint
        from rich.tree import Tree
    except ImportError:
        print("rich is not installed. Run: pip install rich")
        return

    skip = {".venv", ".git", "__pycache__"}
    tree = Tree(f"[bold cyan]{ROOT.name}/")

    def walk(folder: Path, node) -> None:
        children = sorted(folder.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        for child in children:
            if child.name in skip:
                continue
            if child.is_dir():
                walk(child, node.add(f"[bold]{child.name}/"))
            else:
                node.add(child.name)

    walk(ROOT, tree)
    rprint(tree)


def main() -> None:
    created = skipped = 0
    for folder in FOLDERS:
        (ROOT / folder).mkdir(parents=True, exist_ok=True)
    for pkg in PACKAGES:
        if write_if_missing(ROOT / pkg / "__init__.py", ""):
            created += 1
        else:
            skipped += 1
    for rel, step in FILES.items():
        if write_if_missing(ROOT / rel, placeholder(rel, step)):
            created += 1
        else:
            skipped += 1
    if write_if_missing(ROOT / ".gitignore", GITIGNORE):
        created += 1
    else:
        skipped += 1

    print_tree()
    print(f"\nCreated {created} files, skipped {skipped} (already existed).")


if __name__ == "__main__":
    main()