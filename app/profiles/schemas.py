"""Profile review and extraction contracts."""

import unicodedata
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, JsonValue, model_validator

from app.db.enums import ProcessingStatus, SourceType


def _clean(value: str) -> str:
    value.encode("utf-8")
    if "\x00" in value or not value.strip():
        raise ValueError("Invalid profile text")
    return " ".join(value.split())


def skill_key(value: str) -> str:
    return _clean(unicodedata.normalize("NFKC", value)).casefold()


def _skills(values: list[str]) -> list[str]:
    skills = {}
    for value in values:
        key = skill_key(value)
        if len(key) > 255:
            raise ValueError("Invalid normalized skill")
        skills.setdefault(key, value)
    return [skills[key] for key in sorted(skills)]


def _years(value: str) -> str:
    return value if "." in value else f"{value}.0"


class PrivateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


ClaimText = Annotated[str, Field(min_length=1, max_length=400), AfterValidator(_clean)]
Role = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_clean)]
Skill = Annotated[str, Field(min_length=1, max_length=120), AfterValidator(_clean)]
Years = Annotated[
    str, Field(max_length=5, pattern=r"^(0|[1-9][0-9]{0,2})(\.[0-9])?$"), AfterValidator(_years)
]
Claims = Annotated[
    list[ClaimText], Field(max_length=20), AfterValidator(lambda v: list(dict.fromkeys(v)))
]
Skills = Annotated[list[Skill], Field(max_length=50), AfterValidator(_skills)]


class ProfileFields(PrivateInput):
    current_role: Role | None
    experience_years: Years | None
    skills: Skills
    projects: Claims
    domains: Claims
    achievements: Claims
    seniority_signals: Claims


class GenerationRequest(PrivateInput):
    authorize_external_processing: Literal[True]

    @model_validator(mode="before")
    @classmethod
    def require_json_true(cls, value: object) -> object:
        if isinstance(value, dict) and value.get("authorize_external_processing") is not True:
            raise ValueError("Authorization is required")
        return value


class Confirmation(PrivateInput):
    observed_active_version_id: Annotated[UUID | None, Field(strict=False)]
    fields: ProfileFields


class ExtractionStatus(BaseModel):
    id: UUID
    document_id: UUID
    status: ProcessingStatus
    failure_code: str | None
    draft_version_id: UUID | None
    new_revision_available: bool = False


class ProfileMetadata(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version: int
    source_document_id: UUID | None
    reviewed_draft_id: UUID | None
    is_user_confirmed: bool
    is_active: bool
    created_at: datetime


class ProfilePage(BaseModel):
    items: list[ProfileMetadata]
    next_cursor: int | None


class Evidence(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    field_name: str
    excerpt: str
    start_offset: int | None
    end_offset: int | None


class SnapshotFields(BaseModel):
    """Stored values can predate today's extraction and confirmation limits."""

    current_role: str | None
    experience_years: str | None
    skills: list[str]
    projects: JsonValue
    domains: JsonValue
    achievements: JsonValue
    seniority_signals: JsonValue


class ProfileSnapshot(ProfileMetadata):
    fields: SnapshotFields
    skill_sources: dict[str, SourceType]
    evidence: list[Evidence]
    corrected_fields: list[str]
    confirmed_version_id: UUID | None
    is_reviewable: bool
