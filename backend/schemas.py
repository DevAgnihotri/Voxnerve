"""Step 23 - Pydantic schemas = the exact shape of every API request. FastAPI rejects anything else with a clear 422 error."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SubmitRequest(BaseModel):
    message: str = Field(min_length=3, max_length=2000, description="What the customer wrote")
    customer_id: str | None = Field(None, pattern=r"^C\d{4,6}$", description="From the chat session, if known")
    session_id: str | None = Field(None, max_length=64)
    request_id: str | None = Field(None, min_length=6, max_length=64, pattern=r"^[\w\-]+$",
                                   description="Optional idempotency key. Sending the SAME request_id twice never starts a second run.")


class DecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    reviewer: str = Field(min_length=2, max_length=60)
    role: Literal["reviewer", "senior"] = "reviewer"
