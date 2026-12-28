"""Pinned ESCO occupation identities and PrepBuddy-authored criteria."""

from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ARTIFACT = Path(__file__).with_name("roles_v1.json")
URI_PREFIX = "http://data.europa.eu/esco/occupation/"
Label = Annotated[str, Field(min_length=1, max_length=200)]
RoleId = Annotated[str, Field(pattern=r"^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$")]


class Criterion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    skill: Label
    exercise: Label


class Role(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: RoleId
    label: Label
    description: Label
    esco_label: Label
    criteria: list[Criterion] = Field(min_length=4, max_length=4)
    titles: list[Label] = Field(min_length=1)
    years: int = Field(strict=True, gt=0)
    project: Label

    @property
    def skills(self) -> list[str]:
        return [criterion.skill for criterion in self.criteria]

    @property
    def uri(self) -> str:
        return URI_PREFIX + self.id


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    esco_version: Literal["1.2.0"]
    roles: list[Role] = Field(min_length=5, max_length=5)

    @model_validator(mode="after")
    def check_criteria(self):
        for labels in (
            [r.id for r in self.roles],
            [r.label for r in self.roles],
            [r.esco_label for r in self.roles],
            *(r.skills for r in self.roles),
        ):
            if len({label.casefold() for label in labels}) != len(labels):
                raise ValueError("Duplicate role or criterion")
        return self

    @property
    def revision(self) -> str:
        return sha256(self.model_dump_json().encode()).hexdigest()


def load_catalog() -> Catalog:
    try:
        return Catalog.model_validate_json(ARTIFACT.read_bytes())
    except (OSError, ValueError):
        raise RuntimeError("Missing or invalid target role catalog") from None
