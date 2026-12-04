"""Validate pasted CV evidence and expose only receipt metadata."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ingestion import CVFailureCode

MAX_CV_TEXT_LENGTH = 20_000


def normalize_text(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


class CVSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(strict=True, min_length=1, max_length=MAX_CV_TEXT_LENGTH)

    @field_validator("text")
    @classmethod
    def canonicalize_text(cls, value: str) -> str:
        text = normalize_text(value)
        if not text or "\x00" in text:
            raise ValueError("CV text must be nonblank and contain no NUL characters")
        text.encode("utf-8")
        return text


class CVReceipt(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_type: Literal["CV"] = "CV"
    status: Literal["PENDING"] = "PENDING"


class CVDocumentMetadata(BaseModel):
    id: UUID
    document_type: Literal["CV"] = "CV"
    original_filename: str | None
    mime_type: str | None
    created_at: datetime
    updated_at: datetime
    status: Literal["PENDING", "PROCESSING", "SUCCEEDED", "FAILED"]
    failure_code: CVFailureCode | None = None


class CVDocumentDetail(CVDocumentMetadata):
    extracted_text: str | None = None


class CVDocumentPage(BaseModel):
    items: list[CVDocumentMetadata]
    next_cursor: UUID | None
