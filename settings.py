"""Step 10 - Typed settings. Every other file reads configuration from here, never from os.environ directly.

Values come from (highest priority first): real environment variables, then the .env file, then the defaults below.
If a value has the wrong type or is out of range, creating Settings() raises an error at startup, which is what we want.
"""
from __future__ import annotations

import re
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

    @field_validator("llm_supervisor", "llm_understanding", "llm_rag", "llm_investigation", "llm_resolution",
                     "llm_evaluator", "llm_fallback", "llm_evaluator_fallback")
    @classmethod
    def _model_format(cls, v: str) -> str:
        if not MODEL_PATTERN.match(v):
            raise ValueError(f"must look like 'gemini/model-name', 'groq/model-name' or 'xai/model-name', got {v!r}")
        return v

    # ---------- helpers ----------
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
