"""Validate pasted CV evidence and expose only receipt metadata."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_CV_TEXT_LENGTH = 20_000


class CVSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(strict=True, min_length=1, max_length=MAX_CV_TEXT_LENGTH)

    @field_validator("text")
    @classmethod
    def canonicalize_text(cls, value: str) -> str:
        text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not text or "\x00" in text:
            raise ValueError("CV text must be nonblank and contain no NUL characters")
        return text


class CVReceipt(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_type: Literal["CV"]
    status: Literal["PENDING"]
