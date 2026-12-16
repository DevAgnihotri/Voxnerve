"""Step 14 - Cut the knowledge-base markdown files into chunks (the pieces that get searched).

One chunk = one RULE (### REF-002 ...), because a rule is a complete idea. Two extra details:
  * every chunk text starts with a short header "[refund_policy | REF-002 Eligibility ...]" so a search for the rule's
    topic can match even when the body does not repeat it (this is called a "contextual" chunk).
  * a rule shorter than RAG_MIN_CHUNK_WORDS is merged with the NEXT rule of the same document, so tiny fragments
    never compete with full rules. The chunk then lists BOTH rule ids.
Each document's "Policy thresholds" table becomes its own chunk (rule id "THRESHOLDS:<doc_id>"), so a question like
"what is the auto approve limit" can find the numbers.
Every chunk carries metadata: doc_id, rule_ids, category, version, title.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
RULE_HEAD = re.compile(r"^### ([A-Z]{3}-\d{3})\s+(.*)$", re.M)


@dataclass
class Chunk:
    chunk_id: int
    doc_id: str
    category: str
    version: str
    doc_title: str
    rule_ids: list[str]
    title: str
    text: str                       # what gets searched and shown
    words: int = field(default=0)

    def payload(self) -> dict:
        return {"chunk_id": self.chunk_id, "doc_id": self.doc_id, "category": self.category, "version": self.version,
                "rule_ids": self.rule_ids, "title": self.title}


def parse_front_matter(raw: str) -> tuple[dict, str]:
    m = FRONT.match(raw)
    meta = {}
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
    return meta, raw[m.end():] if m else raw


def chunk_document(path: Path, min_words: int) -> list[dict]:
    meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
    doc_id, cat, ver, dtitle = meta["doc_id"], meta["category"], meta.get("version", "1"), meta.get("title", meta["doc_id"])
    pieces: list[dict] = []
    thr = re.search(r"## Policy thresholds\n(.*?)(?=\n## |\Z)", body, re.S)
    if thr and "|" in thr.group(1):
        pieces.append({"rule_ids": [f"THRESHOLDS:{doc_id}"], "title": "Policy thresholds table",
                       "body": thr.group(1).strip()})
    heads = list(RULE_HEAD.finditer(body))
    rules = []
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        rules.append({"rule_id": h.group(1), "title": h.group(2).strip(), "body": body[h.end():end].strip()})
    i = 0
    while i < len(rules):                                   # merge short rules with the next one
        cur = dict(rule_ids=[rules[i]["rule_id"]], title=rules[i]["title"], body=f'{rules[i]["title"]}. {rules[i]["body"]}')
        while len(cur["body"].split()) < min_words and i + 1 < len(rules):
            i += 1
            cur["rule_ids"].append(rules[i]["rule_id"])
            cur["title"] += " + " + rules[i]["title"]
            cur["body"] += f'\n{rules[i]["title"]}. {rules[i]["body"]}'
        pieces.append(cur)
        i += 1
    return [dict(p, doc_id=doc_id, category=cat, version=ver, doc_title=dtitle) for p in pieces]


def build_chunks(kb_dir: Path, min_words: int = 25) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(Path(kb_dir).glob("*.md")):
        for p in chunk_document(path, min_words):
            header = f'[{p["doc_id"]} | {" ".join(p["rule_ids"])} {p["title"]}]'
            text = f'{header}\n{p["body"]}'
            chunks.append(Chunk(len(chunks), p["doc_id"], p["category"], p["version"], p["doc_title"], p["rule_ids"],
                                p["title"], text, len(text.split())))
    return chunks


def kb_fingerprint(kb_dir: Path) -> str:
    """Hash of every KB file. If it changes, the saved indexes are stale and must be rebuilt."""
    h = hashlib.sha256()
    for path in sorted(Path(kb_dir).glob("*.md")):
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()[:16]
