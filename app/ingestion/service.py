"""Accept, retrieve, and retry CVs using a caller-owned database session."""

import logging
from collections.abc import Callable
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import literal, select, tuple_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, defer

from app.candidates.service import get_candidate_for_user
from app.db.enums import DocumentType, ProcessingStatus
from app.db.models import Candidate, CVIngestionJob, SourceDocument
from app.ingestion import (
    CVAlreadySubmitted,
    CVFailureCode,
    CVNotFound,
    CVNotRetryable,
    CVProcessingError,
    InvalidCVCursor,
)
from app.ingestion.jobs import job_time, reset_job
from app.ingestion.parsers import CVFormat, CVParser, detect_format, display_filename
from app.ingestion.schemas import CVDocumentDetail, CVDocumentMetadata, CVDocumentPage, CVSubmission
from app.ingestion.storage import CVStorage, delete_unreferenced, lock_original, original_key
from app.ingestion.upload import CVUpload

logger = logging.getLogger(__name__)


def _check_duplicate(error: Exception) -> None:
    if (
        isinstance(error, IntegrityError)
        and getattr(error.orig, "sqlstate", None) == "23505"
        and getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        == "uq_source_documents_candidate_id"
    ):
        raise CVAlreadySubmitted() from None


def store_pasted_cv(session: Session, user_id: UUID, data: CVSubmission) -> SourceDocument:
    """Commit one CV and let the database arbitrate concurrent duplicates."""
    candidate = get_candidate_for_user(session, user_id)
    try:
        document = SourceDocument(
            candidate_id=candidate.id,
            document_type=DocumentType.CV,
            content_hash=sha256(data.text.encode("utf-8")).hexdigest(),
            extracted_text=data.text,
            status=ProcessingStatus.PENDING,
            cv_job=CVIngestionJob(),
        )
        session.add(document)
        session.commit()
        return document
    except SQLAlchemyError as error:
        session.rollback()
        _check_duplicate(error)
        raise


def validate_upload(upload: CVUpload, parser: CVParser) -> CVFormat:
    if upload.size == 0:
        raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT)
    file_format = detect_format(upload.file, upload.media_type)
    parser.validate(upload.file, file_format)
    return file_format


def store_file_cv(
    session: Session,
    user_id: UUID,
    upload: CVUpload,
    file_format: CVFormat,
    storage_factory: Callable[[], CVStorage],
) -> SourceDocument:
    candidate = get_candidate_for_user(session, user_id)
    document_id = uuid4()
    key = original_key(document_id)
    document = SourceDocument(
        id=document_id,
        candidate_id=candidate.id,
        document_type=DocumentType.CV,
        content_hash=upload.content_hash,
        original_filename=display_filename(upload.filename, file_format),
        storage_key=key,
        mime_type=file_format.value,
        status=ProcessingStatus.PENDING,
        cv_job=CVIngestionJob(),
    )
    stored = False
    try:
        lock_original(session, document_id, wait=True)
        session.add(document)
        # A concurrent duplicate loses before it writes an object.
        session.flush()
        storage = storage_factory()
        storage.put(key, upload.file, upload.size, file_format)
        stored = True
        session.commit()
        return document
    except Exception as error:
        session.rollback()
        if stored:
            try:
                # The commit might have succeeded before its acknowledgment was lost.
                delete_unreferenced(session, storage, key)
            except Exception:  # noqa: BLE001 - let the reconciler revisit this key
                logger.warning("CV original cleanup deferred")
            finally:
                session.rollback()
        _check_duplicate(error)
        raise


def _owned_document_filters(user_id: UUID, document_id: UUID):
    return (
        Candidate.user_id == user_id,
        SourceDocument.document_type == DocumentType.CV,
        SourceDocument.id == document_id,
    )


def _metadata(document: SourceDocument, code: str | None) -> CVDocumentMetadata:
    file_format = next((item for item in CVFormat if item.value == document.mime_type), None)
    filename = (
        display_filename(document.original_filename, file_format)
        if document.original_filename and file_format else None
    )
    failure_code = None
    if document.status == ProcessingStatus.FAILED:
        try:
            failure_code = CVFailureCode(code)
        except ValueError:
            failure_code = CVFailureCode.PROCESSING_UNAVAILABLE
    return CVDocumentMetadata(
        id=document.id,
        original_filename=filename,
        mime_type=file_format,
        created_at=document.created_at,
        updated_at=document.updated_at,
        status=document.status,
        failure_code=failure_code,
    )


def list_cv_documents(
    session: Session, user_id: UUID, limit: int, cursor: UUID | None,
) -> CVDocumentPage:
    candidate = get_candidate_for_user(session, user_id)
    filters = (
        SourceDocument.candidate_id == candidate.id,
        SourceDocument.document_type == DocumentType.CV,
    )
    query = (
        select(SourceDocument, CVIngestionJob.failure_code)
        .outerjoin(CVIngestionJob, CVIngestionJob.document_id == SourceDocument.id)
        .options(defer(SourceDocument.extracted_text), defer(SourceDocument.error_message))
        .where(*filters)
        .order_by(SourceDocument.created_at.desc(), SourceDocument.id.desc())
        .limit(limit + 1)
    )
    if cursor is not None:
        anchor = select(SourceDocument.created_at).where(*filters, SourceDocument.id == cursor)
        if session.scalar(anchor) is None:
            raise InvalidCVCursor()
        query = query.where(
            tuple_(SourceDocument.created_at, SourceDocument.id)
            < tuple_(anchor.scalar_subquery(), literal(cursor)),
        )
    rows = session.execute(query).all()
    return CVDocumentPage(
        items=[_metadata(document, code) for document, code in rows[:limit]],
        next_cursor=rows[limit - 1][0].id if len(rows) > limit else None,
    )


def get_cv_document(session: Session, user_id: UUID, document_id: UUID) -> CVDocumentDetail:
    query = (
        select(SourceDocument, CVIngestionJob.failure_code)
        .join(Candidate)
        .outerjoin(CVIngestionJob, CVIngestionJob.document_id == SourceDocument.id)
        .where(*_owned_document_filters(user_id, document_id))
    )
    row = session.execute(query).one_or_none()
    if row is None:
        raise CVNotFound()
    document, code = row
    return CVDocumentDetail(
        **_metadata(document, code).model_dump(),
        extracted_text=document.extracted_text if document.status == ProcessingStatus.SUCCEEDED else None,
    )


def retry_failed_cv(session: Session, user_id: UUID, document_id: UUID) -> None:
    filters = _owned_document_filters(user_id, document_id)
    owned = select(SourceDocument).join(Candidate).where(*filters)
    # Job transitions always acquire the job row before updating the document.
    job = session.scalar(
        select(CVIngestionJob)
        .join(SourceDocument)
        .join(Candidate)
        .where(*filters)
        .with_for_update(of=CVIngestionJob),
    )
    if job is None:
        # Failed rows that predate the job table may start their first generation.
        owned = owned.with_for_update(of=SourceDocument)
    document = session.scalar(owned)
    if document is None:
        raise CVNotFound()
    if document.status != ProcessingStatus.FAILED:
        raise CVNotRetryable()
    if job is None:
        if session.get(CVIngestionJob, document_id) is not None:
            raise CVNotRetryable()
        document.cv_job = CVIngestionJob()
    else:
        reset_job(job, job_time(session))
    document.status = ProcessingStatus.PENDING
    document.error_message = None
    session.commit()
