"""Owned profile reads, draft creation, and transactional confirmation."""

import hashlib
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.enums import DocumentType, SourceType
from app.db.models import (
    Candidate,
    CandidateProfileVersion,
    CandidateSkill,
    EvidenceReference,
    ProfileExtractionJob,
    SourceDocument,
    UserCorrection,
)
from app.profiles import Conflict, NotFound
from app.profiles.extractor import VerifiedProfile, supports_claim
from app.profiles.schemas import (
    Confirmation,
    Evidence,
    ProfileFields,
    ProfileMetadata,
    ProfilePage,
    ProfileSnapshot,
    SnapshotFields,
    skill_key,
)

ENTITY = "candidate_profile_version"


def owned_candidate(session: Session, owner: UUID, *, lock: bool = False) -> UUID:
    query = select(Candidate.id).where(Candidate.user_id == owner)
    candidate_id = session.scalar(query.with_for_update() if lock else query)
    if candidate_id is None:
        raise NotFound
    return candidate_id


def lock_candidate(session: Session, candidate_id: UUID) -> None:
    if (
        session.scalar(select(Candidate.id).where(Candidate.id == candidate_id).with_for_update())
        is None
    ):
        raise NotFound


def version_query(candidate_id: UUID):
    return select(CandidateProfileVersion).where(
        CandidateProfileVersion.candidate_id == candidate_id
    )


def _active(session: Session, candidate_id: UUID) -> CandidateProfileVersion | None:
    return session.scalar(version_query(candidate_id).where(CandidateProfileVersion.is_active))


def _version(session: Session, candidate_id: UUID, version_id: UUID) -> CandidateProfileVersion:
    version = session.scalar(
        version_query(candidate_id).where(CandidateProfileVersion.id == version_id)
    )
    if version is None:
        raise NotFound
    return version


def _confirmation(session: Session, candidate_id: UUID, draft_id: UUID):
    return session.scalar(
        version_query(candidate_id).where(
            CandidateProfileVersion.reviewed_draft_id == draft_id,
        )
    )


def _read_fields(
    session: Session,
    version: CandidateProfileVersion,
) -> tuple[SnapshotFields, dict[str, SourceType]]:
    skills = session.scalars(
        select(CandidateSkill).where(CandidateSkill.candidate_profile_version_id == version.id)
    ).all()
    sources = {}
    for skill in sorted(
        skills, key=lambda skill: (skill.normalized_name, skill.skill_name, skill.id)
    ):
        sources.setdefault(skill.skill_name, skill.source_type)
    fields = SnapshotFields(
        current_role=version.current_role,
        experience_years=str(version.experience_years)
        if version.experience_years is not None
        else None,
        skills=list(sources),
        projects=version.projects,
        domains=version.domains,
        achievements=version.achievements,
        seniority_signals=version.seniority_signals,
    )
    return fields, sources


def _evidence(
    session: Session,
    version: CandidateProfileVersion,
    fields: SnapshotFields,
) -> list[Evidence]:
    rows = session.scalars(
        select(EvidenceReference)
        .join(
            SourceDocument,
            SourceDocument.id == EvidenceReference.source_document_id,
        )
        .where(
            EvidenceReference.entity_type == ENTITY,
            EvidenceReference.entity_id == version.id,
            EvidenceReference.source_document_id == version.source_document_id,
            SourceDocument.candidate_id == version.candidate_id,
        )
        .order_by(EvidenceReference.field_name, EvidenceReference.start_offset)
    ).all()
    if not rows:
        return []
    text = session.scalar(
        select(SourceDocument.extracted_text).where(
            SourceDocument.id == version.source_document_id,
            SourceDocument.candidate_id == version.candidate_id,
        )
    )
    if text is None:
        return []

    references = []
    for row in rows:
        field, _, index = row.field_name.partition(".")
        value = getattr(fields, field, None) if field in SnapshotFields.model_fields else None
        if index:
            if not isinstance(value, list) or not index.isascii() or not index.isdecimal():
                continue
            position = int(index)
            value = value[position] if position < len(value) else None
        if isinstance(value, str):
            reference = Evidence.model_validate(row)
            if supports_claim(field, value, text, reference):
                references.append(reference)
    return references


def _is_generated_draft(session: Session, version: CandidateProfileVersion) -> bool:
    return not version.is_user_confirmed and bool(
        session.scalar(
            select(ProfileExtractionJob.run_id).where(
                ProfileExtractionJob.draft_id == version.id,
                ProfileExtractionJob.run_id == version.extraction_run_id,
            )
        )
    )


def _snapshot(session: Session, version: CandidateProfileVersion) -> ProfileSnapshot:
    fields, sources = _read_fields(session, version)
    confirmation = _confirmation(session, version.candidate_id, version.id)
    corrections = session.scalars(
        select(UserCorrection.field_name)
        .where(
            UserCorrection.candidate_id == version.candidate_id,
            UserCorrection.entity_type == ENTITY,
            UserCorrection.entity_id == version.id,
        )
        .order_by(UserCorrection.field_name)
    ).all()
    return ProfileSnapshot(
        **ProfileMetadata.model_validate(version).model_dump(),
        fields=fields,
        skill_sources=sources,
        evidence=_evidence(session, version, fields),
        corrected_fields=list(corrections),
        confirmed_version_id=confirmation.id if confirmation else None,
        is_reviewable=confirmation is None and _is_generated_draft(session, version),
    )


def list_profiles(session: Session, owner: UUID, limit: int, cursor: int | None) -> ProfilePage:
    candidate_id = owned_candidate(session, owner)
    query = version_query(candidate_id)
    if cursor is not None:
        query = query.where(CandidateProfileVersion.version < cursor)
    rows = session.scalars(
        query.order_by(CandidateProfileVersion.version.desc()).limit(limit + 1)
    ).all()
    return ProfilePage(
        items=[ProfileMetadata.model_validate(row) for row in rows[:limit]],
        next_cursor=rows[limit - 1].version if len(rows) > limit else None,
    )


def get_profile(session: Session, owner: UUID, version_id: UUID | None) -> ProfileSnapshot:
    candidate_id = owned_candidate(session, owner)
    version = (
        _version(session, candidate_id, version_id)
        if version_id
        else _active(session, candidate_id)
    )
    if version is None:
        raise NotFound
    return _snapshot(session, version)


def _insert_version(
    session: Session,
    *,
    candidate_id: UUID,
    document_id: UUID | None,
    run_id: UUID | None,
    fields: ProfileFields,
    evidence: list[Evidence],
    unchanged_skills: set[str],
    draft_id: UUID | None = None,
    confirmation_hash: str | None = None,
) -> CandidateProfileVersion:
    latest = session.scalar(
        select(func.max(CandidateProfileVersion.version)).where(
            CandidateProfileVersion.candidate_id == candidate_id,
        )
    )
    values = fields.model_dump(exclude={"skills"})
    version = CandidateProfileVersion(
        candidate_id=candidate_id,
        source_document_id=document_id,
        extraction_run_id=run_id,
        version=(latest or 0) + 1,
        reviewed_draft_id=draft_id,
        confirmation_hash=confirmation_hash,
        is_active=draft_id is not None,
        is_user_confirmed=draft_id is not None,
        **values,
    )
    session.add(version)
    session.flush()
    session.add_all(
        [
            CandidateSkill(
                candidate_profile_version_id=version.id,
                skill_name=label,
                normalized_name=skill_key(label),
                skill_type="CORE",
                source_type=SourceType.CV if label in unchanged_skills else SourceType.USER,
            )
            for label in fields.skills
        ]
    )
    session.add_all(
        [
            EvidenceReference(
                source_document_id=document_id,
                entity_type=ENTITY,
                entity_id=version.id,
                **reference.model_dump(),
            )
            for reference in evidence
        ]
    )
    session.flush()
    return version


def save_draft(
    session: Session,
    candidate_id: UUID,
    document_id: UUID,
    run_id: UUID,
    profile: VerifiedProfile,
) -> UUID:
    return _insert_version(
        session,
        candidate_id=candidate_id,
        document_id=document_id,
        run_id=run_id,
        fields=profile.fields,
        evidence=profile.evidence,
        unchanged_skills=set(profile.fields.skills),
    ).id


def _retained_evidence(
    old: SnapshotFields,
    new: ProfileFields,
    evidence: list[Evidence],
) -> list[Evidence]:
    retained = []
    for reference in evidence:
        name, _, index = reference.field_name.partition(".")
        previous, current = getattr(old, name), getattr(new, name)
        if index:
            value = previous[int(index)]
            if value in current:
                retained.append(
                    reference.model_copy(update={"field_name": f"{name}.{current.index(value)}"})
                )
        elif previous == current:
            retained.append(reference)
    return retained


def confirm(
    session: Session,
    owner: UUID,
    draft_id: UUID,
    request: Confirmation,
) -> tuple[ProfileSnapshot, bool]:
    candidate_id = owned_candidate(session, owner, lock=True)
    draft = _version(session, candidate_id, draft_id)
    # Only a successfully generated draft may create a confirmation.
    if not _is_generated_draft(session, draft):
        raise Conflict("Profile version is not a reviewable draft")
    digest = hashlib.sha256(request.model_dump_json().encode()).hexdigest()
    existing = _confirmation(session, candidate_id, draft_id)
    if existing is not None:
        if digest != existing.confirmation_hash:
            raise Conflict("This draft has already been confirmed")
        return _snapshot(session, existing), False

    active = _active(session, candidate_id)
    if (active.id if active else None) != request.observed_active_version_id:
        raise Conflict("The active profile changed during review")
    if active is not None:
        active.is_active = False
        session.flush()

    old, sources = _read_fields(session, draft)
    new = request.fields
    evidence = _retained_evidence(old, new, _evidence(session, draft, old))
    supported_skills = {
        new.skills[int(reference.field_name.removeprefix("skills."))]
        for reference in evidence
        if reference.field_name.startswith("skills.")
    }
    confirmed = _insert_version(
        session,
        candidate_id=candidate_id,
        document_id=draft.source_document_id,
        run_id=draft.extraction_run_id,
        fields=new,
        evidence=evidence,
        unchanged_skills={
            label for label in supported_skills if sources.get(label) == SourceType.CV
        },
        draft_id=draft_id,
        confirmation_hash=digest,
    )
    old_values, new_values = old.model_dump(mode="json"), new.model_dump(mode="json")
    session.add_all(
        [
            UserCorrection(
                candidate_id=candidate_id,
                entity_type=ENTITY,
                entity_id=confirmed.id,
                field_name=name,
                previous_value=old_values[name],
                corrected_value=value,
            )
            for name, value in new_values.items()
            if old_values[name] != value
        ]
    )
    session.flush()
    response = _snapshot(session, confirmed)
    session.commit()
    return response, True


def owned_document(session: Session, candidate_id: UUID, document_id: UUID) -> SourceDocument:
    document = session.scalar(
        select(SourceDocument).where(
            SourceDocument.id == document_id,
            SourceDocument.candidate_id == candidate_id,
            SourceDocument.document_type == DocumentType.CV,
        )
    )
    if document is None:
        raise NotFound
    return document
