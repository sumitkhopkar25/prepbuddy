"""Contracts for demonstrated readiness, evidence pointers, and preparation priorities."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.target_roles.schemas import Direction, Revision, RoleLabel


class GenerateBaseline(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    observed_active_version_id: Annotated[UUID, Field(strict=False)]
    observed_direction_revision: Revision


class EvidenceLink(BaseModel):
    field_name: str
    source: Literal["CV", "USER", "CONFIRMED"]
    label: str


class Dimension(BaseModel):
    name: str
    score: int
    maximum: int
    evidence: list[EvidenceLink]
    unknowns: list[str]
    action: str | None


class Comparison(BaseModel):
    role: RoleLabel
    score: int
    covered_dimensions: int
    dimensions: list[Dimension]


class Priority(BaseModel):
    role: RoleLabel
    dimension: str
    action: str


class Result(BaseModel):
    id: UUID
    comparisons: list[Comparison]
    roadmap: list[Priority]


class Baseline(BaseModel):
    status: Literal[
        "NO_ACTIVE_PROFILE", "NO_DIRECTION", "UNDECIDED", "NOT_GENERATED", "CURRENT", "STALE"
    ]
    active_profile_id: UUID | None
    profile_version: int | None
    direction: Direction
    catalog_revision: str
    scoring_policy_version: str
    result: Result | None = None
