"""Persist CV evidence using a caller-owned database session."""

from hashlib import sha256
from uuid import UUID

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.candidates.service import get_candidate_for_user
from app.db.enums import DocumentType, ProcessingStatus
from app.db.models import SourceDocument
from app.ingestion import CVAlreadySubmitted
from app.ingestion.schemas import CVSubmission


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
        )
        session.add(document)
        session.commit()
        return document
    except SQLAlchemyError as error:
        session.rollback()
        if (
            isinstance(error, IntegrityError)
            and getattr(error.orig, "sqlstate", None) == "23505"
            and getattr(getattr(error.orig, "diag", None), "constraint_name", None)
            == "uq_source_documents_candidate_id"
        ):
            raise CVAlreadySubmitted() from None
        raise
