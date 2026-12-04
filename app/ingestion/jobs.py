"""PostgreSQL owns the CV dispatch, claim, retry, and completion state."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.enums import DocumentType, ProcessingStatus
from app.db.models import CVIngestionJob, SourceDocument
from app.ingestion import CVFailureCode

MAX_ATTEMPTS = 3
DISPATCH_BATCH_SIZE = 100
TRANSIENT_FAILURES = {
    CVFailureCode.STORAGE_UNAVAILABLE,
    CVFailureCode.PROCESSING_UNAVAILABLE,
    CVFailureCode.PROCESSING_INTERRUPTED,
}


@dataclass(frozen=True)
class DispatchTicket:
    document_id: UUID
    generation: int
    attempt: int


@dataclass(frozen=True)
class ClaimedCV:
    ticket: DispatchTicket
    storage_key: str | None
    mime_type: str | None
    content_hash: str
    pasted_text: str | None


def job_time(session: Session) -> datetime:
    if session.get_bind().dialect.name == "postgresql":
        return session.scalar(select(func.clock_timestamp()))
    return datetime.now(UTC)


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def reset_job(job: CVIngestionJob, now: datetime) -> None:
    job.generation += 1
    job.attempts = 0
    job.available_at = now
    job.dispatch_at = now
    job.lease_expires_at = None
    job.completed_at = None
    job.failure_code = None


def _record_failure(
    job: CVIngestionJob, document: SourceDocument, code: CVFailureCode, now: datetime,
) -> None:
    job.lease_expires_at = None
    job.failure_code = code.value
    if code in TRANSIENT_FAILURES and job.attempts < MAX_ATTEMPTS:
        # Five seconds after the first claim, ten after the second.
        job.available_at = now + timedelta(seconds=5 * 2 ** (job.attempts - 1))
        job.dispatch_at = job.available_at
        document.status = ProcessingStatus.PENDING
    else:
        job.completed_at = now
        document.status = ProcessingStatus.FAILED


def _lock_job(session: Session, ticket: DispatchTicket) -> CVIngestionJob | None:
    return session.scalar(
        select(CVIngestionJob)
        .join(SourceDocument)
        .where(
            CVIngestionJob.document_id == ticket.document_id,
            CVIngestionJob.generation == ticket.generation,
            CVIngestionJob.completed_at.is_(None),
            SourceDocument.document_type == DocumentType.CV,
        )
        .with_for_update(of=CVIngestionJob),
    )


def claim_cv(session: Session, ticket: DispatchTicket, lease_seconds: int) -> ClaimedCV | None:
    job = _lock_job(session, ticket)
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
    document = session.get(SourceDocument, ticket.document_id)
    if document.status != ProcessingStatus.PENDING:
        return None
    job.attempts = ticket.attempt
    job.lease_expires_at = now + timedelta(seconds=lease_seconds)
    document.status = ProcessingStatus.PROCESSING
    claim = ClaimedCV(
        ticket, document.storage_key, document.mime_type, document.content_hash,
        document.extracted_text if document.storage_key is None else None,
    )
    session.commit()
    return claim


def finish_cv(
    session: Session, ticket: DispatchTicket, result: str | CVFailureCode,
) -> bool:
    job = _lock_job(session, ticket)
    if job is None or job.lease_expires_at is None or job.attempts != ticket.attempt:
        return False
    now = job_time(session)
    if utc(job.lease_expires_at) <= now:
        return False
    document = session.get(SourceDocument, ticket.document_id)
    if isinstance(result, CVFailureCode):
        _record_failure(job, document, result, now)
    else:
        document.extracted_text = result
        document.status = ProcessingStatus.SUCCEEDED
        job.lease_expires_at = None
        job.completed_at = now
        job.failure_code = None
    session.commit()
    return True


def recover_and_reserve(session: Session, redelivery_seconds: int) -> list[DispatchTicket]:
    """Reclaim expired leases and split queue I/O from the dispatch transaction."""
    now = job_time(session)
    expired = session.scalars(
        select(CVIngestionJob)
        .where(CVIngestionJob.lease_expires_at <= now)
        .order_by(CVIngestionJob.lease_expires_at, CVIngestionJob.document_id)
        .limit(DISPATCH_BATCH_SIZE)
        .with_for_update(skip_locked=True),
    ).all()
    for job in expired:
        document = session.get(SourceDocument, job.document_id)
        _record_failure(job, document, CVFailureCode.PROCESSING_INTERRUPTED, now)
    session.flush()

    due = session.scalars(
        select(CVIngestionJob)
        .where(
            CVIngestionJob.completed_at.is_(None),
            CVIngestionJob.lease_expires_at.is_(None),
            CVIngestionJob.dispatch_at <= now,
        )
        .order_by(CVIngestionJob.dispatch_at, CVIngestionJob.document_id)
        .limit(DISPATCH_BATCH_SIZE)
        .with_for_update(skip_locked=True),
    ).all()
    tickets = []
    for job in due:
        job.dispatch_at = now + timedelta(seconds=redelivery_seconds)
        tickets.append(DispatchTicket(job.document_id, job.generation, job.attempts + 1))
    session.commit()
    return tickets
