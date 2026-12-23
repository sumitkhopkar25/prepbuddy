"""Durable extraction state, dispatch reservations, and fenced completion."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import DocumentType, ProcessingStatus
from app.db.models import ExtractionRun, ProfileExtractionJob, SourceDocument
from app.ingestion.jobs import DISPATCH_BATCH_SIZE, MAX_ATTEMPTS, job_time, utc
from app.profiles import Conflict, NotFound
from app.profiles.extractor import (
    MAX_INPUT_CHARACTERS,
    ExtractionFailure,
    Extractor,
    ExtractorSpec,
    FailureCode,
    VerifiedProfile,
    verify_profile,
)
from app.profiles.schemas import ExtractionStatus
from app.profiles.service import lock_candidate, owned_candidate, owned_document, save_draft

TRANSIENT = {FailureCode.PROCESSING_INTERRUPTED, FailureCode.PROVIDER_UNAVAILABLE}
PROVIDER_TIMEOUT_SECONDS = 120
# Retain time for loading, verifying and committing the draft after a slow response.
LEASE_SECONDS = PROVIDER_TIMEOUT_SECONDS + 45


@dataclass(frozen=True)
class ProfileTicket:
    run_id: UUID
    generation: int
    attempt: int


@dataclass(frozen=True)
class Claim:
    revision: str
    text: str | None


def _status(
    job: ProfileExtractionJob,
    run: ExtractionRun,
    configured_spec: Callable[[], ExtractorSpec] | None = None,
) -> ExtractionStatus:
    new_revision = False
    if job.completed_at is not None and configured_spec is not None:
        try:
            new_revision = configured_spec().revision != run.profile_revision
        except ValueError:
            # Previous versions remain available when the extractor is unconfigured.
            pass
    return ExtractionStatus(
        id=run.id,
        document_id=run.source_document_id,
        status=run.status,
        failure_code=job.failure_code if run.status == ProcessingStatus.FAILED else None,
        draft_version_id=job.draft_id,
        new_revision_available=new_revision,
    )


def _usable(document: SourceDocument) -> bool:
    text = document.extracted_text
    return (
        document.status == ProcessingStatus.SUCCEEDED
        and text is not None
        and len(text) <= MAX_INPUT_CHARACTERS
        and bool(text.strip())
    )


def submit(
    session: Session,
    owner: UUID,
    document_id: UUID,
    configured_spec: Callable[[], ExtractorSpec],
) -> ExtractionStatus:
    candidate_id = owned_candidate(session, owner, lock=True)
    document = owned_document(session, candidate_id, document_id)
    if not _usable(document):
        raise Conflict("CV text is unavailable or exceeds the profile processing limit")
    spec = configured_spec()
    existing = session.execute(
        select(ProfileExtractionJob, ExtractionRun)
        .join(
            ExtractionRun,
            ExtractionRun.id == ProfileExtractionJob.run_id,
        )
        .where(
            ExtractionRun.source_document_id == document.id,
            ExtractionRun.profile_revision == spec.revision,
        )
    ).one_or_none()
    if existing is not None:
        return _status(*existing)

    now = job_time(session)
    run = ExtractionRun(
        source_document_id=document.id,
        status=ProcessingStatus.PENDING,
        prompt_version=spec.prompt,
        schema_version=spec.schema,
        profile_revision=spec.revision,
        model_provider=spec.provider,
        model_name=spec.model,
        authorized_at=now,
    )
    session.add(run)
    session.flush()
    job = ProfileExtractionJob(
        run_id=run.id, available_at=now, dispatch_at=now, generation=1, attempts=0
    )
    session.add(job)
    response = _status(job, run)
    session.commit()
    return response


def _owned_run(session: Session, owner: UUID, run_id: UUID, *, lock: bool = False):
    candidate_id = owned_candidate(session, owner)
    query = (
        select(ProfileExtractionJob, ExtractionRun, SourceDocument)
        .join(
            ExtractionRun,
            ExtractionRun.id == ProfileExtractionJob.run_id,
        )
        .join(SourceDocument, SourceDocument.id == ExtractionRun.source_document_id)
        .where(
            ProfileExtractionJob.run_id == run_id,
            SourceDocument.candidate_id == candidate_id,
            SourceDocument.document_type == DocumentType.CV,
        )
    )
    result = session.execute(
        query.with_for_update(of=ProfileExtractionJob) if lock else query
    ).one_or_none()
    if result is None:
        raise NotFound
    return result


def get_status(
    session: Session,
    owner: UUID,
    run_id: UUID,
    configured_spec: Callable[[], ExtractorSpec],
) -> ExtractionStatus:
    job, run, _document = _owned_run(session, owner, run_id)
    return _status(job, run, configured_spec)


def latest_for_document(
    session: Session,
    owner: UUID,
    document_id: UUID,
    configured_spec: Callable[[], ExtractorSpec],
) -> ExtractionStatus:
    document = owned_document(session, owned_candidate(session, owner), document_id)
    row = session.execute(
        select(ProfileExtractionJob, ExtractionRun)
        .join(
            ExtractionRun,
            ExtractionRun.id == ProfileExtractionJob.run_id,
        )
        .where(ExtractionRun.source_document_id == document.id)
        .order_by(
            ExtractionRun.started_at.desc(),
            ExtractionRun.id.desc(),
        )
        .limit(1)
    ).one_or_none()
    if row is None:
        raise NotFound
    job, run = row
    return _status(job, run, configured_spec)


def retry(session: Session, owner: UUID, run_id: UUID) -> ExtractionStatus:
    job, run, document = _owned_run(session, owner, run_id, lock=True)
    if job.completed_at is None or run.status != ProcessingStatus.FAILED or not _usable(document):
        raise Conflict("Profile extraction cannot be retried")
    now = job_time(session)
    job.generation += 1
    job.attempts = 0
    job.available_at = now
    job.dispatch_at = now
    job.failure_code = None
    job.completed_at = None
    run.completed_at = None
    run.status = ProcessingStatus.PENDING
    response = _status(job, run)
    session.commit()
    return response


def _locked_job(session: Session, ticket: ProfileTicket) -> ProfileExtractionJob | None:
    return session.scalar(
        select(ProfileExtractionJob)
        .where(
            ProfileExtractionJob.run_id == ticket.run_id,
            ProfileExtractionJob.generation == ticket.generation,
            ProfileExtractionJob.completed_at.is_(None),
        )
        .with_for_update()
    )


def claim(session: Session, ticket: ProfileTicket) -> Claim | None:
    job = _locked_job(session, ticket)
    if job is None:
        return None
    now = job_time(session)
    if (
        job.lease_expires_at is not None
        or job.attempts + 1 != ticket.attempt
        or job.attempts >= MAX_ATTEMPTS
        or utc(job.available_at) > now
    ):
        return None
    run = session.get(ExtractionRun, job.run_id)
    if run.status != ProcessingStatus.PENDING or run.authorized_at is None:
        return None
    document = session.get(SourceDocument, run.source_document_id)
    text = (
        document.extracted_text
        if document.document_type == DocumentType.CV and _usable(document)
        else None
    )
    job.attempts = ticket.attempt
    job.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
    run.status = ProcessingStatus.PROCESSING
    result = Claim(run.profile_revision, text)
    session.commit()
    return result


def _fail(job: ProfileExtractionJob, run: ExtractionRun, code: FailureCode, now) -> None:
    job.failure_code = code.value
    if code in TRANSIENT and job.attempts < MAX_ATTEMPTS:
        job.available_at = now + timedelta(seconds=5 * 2 ** (job.attempts - 1))
        job.dispatch_at = job.available_at
        run.status = ProcessingStatus.PENDING
    else:
        job.completed_at = run.completed_at = now
        run.status = ProcessingStatus.FAILED


def finish(session: Session, ticket: ProfileTicket, result: VerifiedProfile | FailureCode) -> bool:
    job = _locked_job(session, ticket)
    if job is None or job.lease_expires_at is None or job.attempts != ticket.attempt:
        return False
    now = job_time(session)
    if utc(job.lease_expires_at) <= now:
        return False
    run = session.get(ExtractionRun, job.run_id)
    if isinstance(result, FailureCode):
        job.lease_expires_at = None
        _fail(job, run, result, now)
    else:
        document = session.get(SourceDocument, run.source_document_id)
        lock_candidate(session, document.candidate_id)
        now = job_time(session)
        if utc(job.lease_expires_at) <= now:
            return False
        job.draft_id = save_draft(session, document.candidate_id, document.id, run.id, result)
        job.completed_at = run.completed_at = now
        job.lease_expires_at = None
        job.failure_code = None
        run.status = ProcessingStatus.SUCCEEDED
    session.commit()
    return True


def reserve(session: Session, redelivery_seconds: int) -> list[ProfileTicket]:
    now = job_time(session)
    expired = session.scalars(
        select(ProfileExtractionJob)
        .where(
            ProfileExtractionJob.lease_expires_at <= now,
        )
        .order_by(ProfileExtractionJob.lease_expires_at, ProfileExtractionJob.run_id)
        .limit(DISPATCH_BATCH_SIZE)
        .with_for_update(skip_locked=True)
    ).all()
    for job in expired:
        job.lease_expires_at = None
        _fail(job, session.get(ExtractionRun, job.run_id), FailureCode.PROCESSING_INTERRUPTED, now)
    session.flush()
    due = session.scalars(
        select(ProfileExtractionJob)
        .where(
            ProfileExtractionJob.completed_at.is_(None),
            ProfileExtractionJob.lease_expires_at.is_(None),
            ProfileExtractionJob.dispatch_at <= now,
        )
        .order_by(ProfileExtractionJob.dispatch_at, ProfileExtractionJob.run_id)
        .limit(DISPATCH_BATCH_SIZE)
        .with_for_update(skip_locked=True)
    ).all()
    tickets = []
    for job in due:
        job.dispatch_at = now + timedelta(seconds=redelivery_seconds)
        tickets.append(ProfileTicket(job.run_id, job.generation, job.attempts + 1))
    session.commit()
    return tickets


def _extract(
    claimed: Claim, load_extractor: Callable[[], Extractor]
) -> VerifiedProfile | FailureCode:
    if claimed.text is None:
        return FailureCode.INPUT_UNAVAILABLE
    try:
        extractor = load_extractor()
    except ValueError:
        return FailureCode.PROVIDER_CONFIGURATION
    if extractor.spec.revision != claimed.revision:
        return FailureCode.PROVIDER_CONFIGURATION
    try:
        return verify_profile(
            claimed.text, extractor.extract(claimed.text, PROVIDER_TIMEOUT_SECONDS)
        )
    except ExtractionFailure as error:
        return error.code


def process(
    sessions: Callable[[], Session], ticket: ProfileTicket, load_extractor: Callable[[], Extractor]
) -> None:
    with sessions() as session:
        claimed = claim(session, ticket)
    if claimed is not None:
        result = _extract(claimed, load_extractor)
        with sessions() as session:
            finish(session, ticket, result)
