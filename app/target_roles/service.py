"""Read and replace a candidate's complete direction under the profile confirmation lock."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.candidates.service import get_candidate_for_user
from app.db.models import Candidate, CandidateTargetRole
from app.target_roles import InputConflict, UnsupportedRole
from app.target_roles.schemas import Direction, DirectionChange, RoleCatalog, RoleLabel
from app.taxonomy.catalog import Catalog, Role
from app.taxonomy.service import installed_catalog


def list_roles(session: Session) -> RoleCatalog:
    catalog, _ = installed_catalog(session)
    return RoleCatalog(
        catalog_revision=catalog.revision, esco_version=catalog.esco_version, roles=catalog.roles
    )


@dataclass
class Preferences:
    candidate: Candidate
    catalog: Catalog
    occupation_ids: dict[str, UUID]
    targets: list[CandidateTargetRole]

    @property
    def selected(self) -> list[tuple[Role, CandidateTargetRole]]:
        if self.candidate.direction_mode != "SELECTED":
            return []
        active = {t.taxonomy_occupation_id: t for t in self.targets if t.is_active}
        pairs = [
            (role, active[self.occupation_ids[role.id]])
            for role in self.catalog.roles
            if self.occupation_ids[role.id] in active
        ]
        if not 1 <= len(pairs) <= 3 or len(pairs) != len(active):
            raise RuntimeError("Inconsistent target direction")
        return pairs

    def snapshot(self) -> Direction:
        return Direction(
            mode=self.candidate.direction_mode,
            revision=self.candidate.direction_revision,
            roles=[RoleLabel.model_validate(role) for role, _ in self.selected],
        )


def preferences(session: Session, owner: UUID) -> Preferences:
    # Confirmation, direction changes and generation all lock this row first. Reads
    # keep the lock until the complete, detached response has been assembled.
    candidate = get_candidate_for_user(session, owner, lock=True)
    catalog, occupation_ids = installed_catalog(session)
    targets = session.scalars(
        select(CandidateTargetRole).where(CandidateTargetRole.candidate_id == candidate.id)
    )
    return Preferences(candidate, catalog, occupation_ids, list(targets))


def replace(session: Session, owner: UUID, change: DirectionChange) -> Direction:
    prefs = preferences(session, owner)
    candidate = prefs.candidate
    requested = set(change.role_ids)
    if not requested.issubset(prefs.occupation_ids):
        raise UnsupportedRole
    current = prefs.snapshot()
    if current.mode == change.mode and {r.id for r in current.roles} == requested:
        return current
    if current.revision != change.observed_revision:
        raise InputConflict

    # Keep inactive targets because deleting them would cascade to earlier fits.
    by_occupation = {t.taxonomy_occupation_id: t for t in prefs.targets}
    names = {t.role_name for t in prefs.targets}
    for target in prefs.targets:
        target.is_active = False
    chosen = [r for r in prefs.catalog.roles if r.id in requested]
    for priority, role in enumerate(chosen, start=1):
        occupation = prefs.occupation_ids[role.id]
        target = by_occupation.get(occupation)
        if target is None:
            # A pre-catalog free-text target can already own this display name.
            # Leave its identity and any historical fits intact.
            name = role.label if role.label not in names else f"ESCO {role.id}"
            target = CandidateTargetRole(
                candidate_id=candidate.id,
                taxonomy_occupation_id=occupation,
                role_name=name,
            )
            session.add(target)
            prefs.targets.append(target)
        target.is_active = True
        target.priority = priority
    candidate.direction_mode = change.mode
    candidate.direction_revision += 1
    result = prefs.snapshot()
    session.commit()
    return result
