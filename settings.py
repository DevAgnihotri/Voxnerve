"""Step 10 (extended in Steps 11-14) - Typed settings. Every other file reads configuration from here, never from os.environ directly.

Values come from (highest priority first): real environment variables, then the .env file, then the defaults below.
If a value has the wrong type or is out of range, creating Settings() raises an error at startup, which is what we want.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent
ROLES = ("supervisor", "understanding", "rag", "investigation", "resolution", "evaluator")
PROVIDERS = ("gemini", "groq", "xai")
MODEL_PATTERN = re.compile(r"^(gemini|groq|xai)/\S+$")
PLACEHOLDERS = {"your_key_here", "your-key-here", "changeme", "xxx", "xxxx", "none", "null", "todo", "<key>", "your_api_key"}


class ConfigError(RuntimeError):
    pass


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore",
                                      case_sensitive=False)

    # keys
    gemini_api_key: str = ""
    groq_api_key: str = ""
    xai_api_key: str = ""
    # models per agent role
    llm_supervisor: str = "gemini/gemini-3.5-flash-lite"
    llm_understanding: str = "gemini/gemini-3.5-flash-lite"
    llm_rag: str = "gemini/gemini-3.5-flash-lite"
    llm_investigation: str = "gemini/gemini-3.5-flash-lite"
    llm_resolution: str = "gemini/gemini-3.8-flash"
    llm_evaluator: str = "groq/llama-3.3-70b-versatile"
    llm_fallback: str = "groq/llama-3.1-8b-instant"
    llm_evaluator_fallback: str = "gemini/gemini-3.5-flash-lite"
    # rate limits (requests per minute)
    gemini_rpm: int = Field(5, ge=1, le=600)
    groq_rpm: int = Field(20, ge=1, le=600)
    xai_rpm: int = Field(10, ge=1, le=600)
    # rules
    auto_approve_limit: int = Field(500, gt=0)
    max_eval_loops: int = Field(3, ge=1, le=5)
    # paths and misc
    db_path: str = "data/voxnerve.db"
    qdrant_path: str = ".qdrant_storage"
    llm_cache_dir: str = ".llm_cache"
    llm_timeout_seconds: int = Field(60, ge=5, le=300)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # "now": the mock data was made around a fixed date (data/seed/meta.json). Using the same date keeps
    # "last 7 days" style questions correct. Set USE_REFERENCE_NOW=false to use the real clock.
    use_reference_now: bool = True
    # ---- Step 12: NLP ----
    nlp_models_dir: str = "nlp/models"
    checkpoint_db: str = "data/checkpoints.sqlite"                     # Step 22: where paused graph runs are saved
    memory_turns: int = Field(6, ge=2, le=50)                          # Step 23: conversation memory keeps this many recent turns
    memory_dedup_threshold: float = Field(0.90, ge=0.5, le=1.0)        # Step 23: a new fact this similar to an old one updates it
    customer_cache_size: int = Field(256, ge=1)                        # Step 23: LRU size for customer lookups
    trace_ring_size: int = Field(50, ge=5)                             # Step 23: how many recent run traces stay in memory
    api_cors_origins: str = "http://localhost:5177"                    # Step 24: the frontend's address (comma separated)
    nlp_backend: str = "models"                                        # models (your DistilBERT) | rules (keyword fallback, for testing)
    intent_confidence_threshold: float = Field(0.55, ge=0.0, le=1.0)   # below this: general_inquiry + low_confidence flag
    urgency_high_score: float = Field(0.60, ge=0.0, le=1.0)
    urgency_medium_score: float = Field(0.30, ge=0.0, le=1.0)
    ner_model: str = ""                                                # optional HuggingFace NER model, empty = off
    # ---- Step 13: embeddings + duplicates ----
    embedder_backend: Literal["bge", "hash"] = "bge"                   # "hash" = tiny offline fallback (no download)
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache_dir: str = ".embed_cache"
    duplicate_threshold: float = Field(0.85, ge=0.0, le=1.0)           # tickets of DIFFERENT customers
    duplicate_threshold_same_customer: float = Field(0.55, ge=0.0, le=1.0)   # same customer + same category + still open
    # ---- Step 14: RAG ----
    reranker_backend: Literal["cross_encoder", "lexical"] = "cross_encoder"   # "lexical" = offline fallback
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    rag_candidates: int = Field(20, ge=5, le=100)                      # how many each retriever returns before fusing
    rag_rerank_top_n: int = Field(20, ge=3, le=50)                     # how many fused hits go to the reranker
    rag_top_k: int = Field(3, ge=1, le=10)                             # final answer size
    rrf_k: int = Field(60, ge=1, le=200)                               # RRF constant
    rag_min_chunk_words: int = Field(25, ge=5, le=200)                 # a rule shorter than this is merged with the next one
    bm25_index_path: str = "data/bm25_index.pkl"
    kb_dir: str = "data/knowledge_base"

    @field_validator("llm_supervisor", "llm_understanding", "llm_rag", "llm_investigation", "llm_resolution",
                     "llm_evaluator", "llm_fallback", "llm_evaluator_fallback")
    @classmethod
    def _model_format(cls, v: str) -> str:
        if not MODEL_PATTERN.match(v):
            raise ValueError(f"must look like 'gemini/model-name', 'groq/model-name' or 'xai/model-name', got {v!r}")
        return v

    # ---------- helpers ----------
    def models_path(self) -> Path:
        return self.abs_path(self.nlp_models_dir)

    def now(self) -> datetime:
        """The "current time" for all business questions (see use_reference_now above)."""
        if self.use_reference_now:
            meta = self.abs_path("data/seed/meta.json")
            if meta.exists():
                return datetime.strptime(json.loads(meta.read_text(encoding="utf-8"))["reference_now"], "%Y-%m-%d %H:%M:%S")
        return datetime.now().replace(microsecond=0)

    def thresholds(self) -> dict:
        """Business thresholds written by generate_mock_data.py (Step 6)."""
        return json.loads(self.abs_path("data/seed/thresholds.json").read_text(encoding="utf-8"))
    def model_for(self, role: str) -> str:
        if role not in ROLES:
            raise ConfigError(f"unknown agent role {role!r}; use one of {ROLES}")
        return getattr(self, f"llm_{role}")

    def fallback_for(self, role: str) -> str:
        return self.llm_evaluator_fallback if role == "evaluator" else self.llm_fallback

    def key_for(self, provider: str) -> str:
        return getattr(self, f"{provider}_api_key")

    def rpm_for(self, provider: str) -> int:
        return getattr(self, f"{provider}_rpm")

    def abs_path(self, value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else ROOT / p

    @staticmethod
    def provider_of(model: str) -> str:
        return model.split("/", 1)[0]

    def key_problem(self, provider: str) -> str | None:
        """None if the key looks usable, otherwise a short reason."""
        key = self.key_for(provider).strip()
        if not key:
            return "is empty"
        if key.lower() in PLACEHOLDERS or key.lower().startswith("your"):
            return "still has a placeholder value"
        if re.search(r"\s|['\"]", key):
            return "contains spaces or quotes (remove them)"
        return None

    def required_providers(self) -> set[str]:
        return {self.provider_of(self.model_for(r)) for r in ROLES}

    def startup_problems(self) -> list[str]:
        """Things that must be fixed before any agent can call an LLM."""
        out = []
        for prov in sorted(self.required_providers()):
            why = self.key_problem(prov)
            if why:
                env = f"{prov.upper()}_API_KEY"
                used_by = [r for r in ROLES if self.provider_of(self.model_for(r)) == prov]
                out.append(f"{env} {why} (needed by: {', '.join(used_by)})")
        return out


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
