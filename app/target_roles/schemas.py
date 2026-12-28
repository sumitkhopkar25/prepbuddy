"""Public role and direction contracts."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.taxonomy.catalog import RoleId

Revision = Annotated[int, Field(ge=0, le=2_147_483_647)]


class RoleLabel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: RoleId
    label: str


class RoleSummary(RoleLabel):
    description: str
    esco_label: str
    skills: list[str]


class RoleCatalog(BaseModel):
    catalog_revision: str
    esco_version: str
    roles: list[RoleSummary]


class Direction(BaseModel):
    mode: Literal["UNCONFIGURED", "SELECTED", "UNDECIDED"]
    revision: Revision
    roles: list[RoleLabel]


class DirectionChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    observed_revision: Revision
    mode: Literal["SELECTED", "UNDECIDED"]
    role_ids: list[RoleId] = Field(max_length=3)

    @model_validator(mode="after")
    def check_selection(self):
        if (self.mode == "SELECTED") != bool(self.role_ids):
            raise ValueError("Invalid direction")
        if len(set(self.role_ids)) != len(self.role_ids):
            raise ValueError("Duplicate roles")
        return self
