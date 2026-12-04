"""Lazy CV persistence and private HTTP error responses."""

from __future__ import annotations

from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from tempfile import TemporaryFile
from typing import TYPE_CHECKING, Any
from uuid import UUID

from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.candidates import CandidateNotFound
from app.ingestion import (
    CVAlreadySubmitted,
    CVFailureCode,
    CVNotFound,
    CVNotRetryable,
    CVProcessingError,
    CVUploadTooLarge,
    InvalidCVCursor,
    InvalidCVUpload,
)
from app.ingestion.parsers import IsolatedCVParser
from app.ingestion.schemas import CVDocumentDetail, CVDocumentPage, CVReceipt, CVSubmission
from app.ingestion.upload import CVUpload, read_cv_upload

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class CVSubmissionRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle_request = super().get_route_handler()

        async def handle_private_body(request: Request) -> Response:
            try:
                return await handle_request(request)
            except RequestValidationError as error:
                # The default validation response includes submitted input.
                if any(item["loc"][0] != "body" for item in error.errors() if item["loc"]):
                    return JSONResponse(status_code=422, content={"detail": "Invalid CV request"})
            except StarletteHTTPException as error:
                if error.status_code != 400 or not isinstance(error.__cause__, UnicodeDecodeError):
                    raise
            return JSONResponse(
                status_code=422,
                content={"detail": [
                    {"loc": ["body"], "msg": "Invalid CV submission", "type": "value_error"},
                ]},
            )

        return handle_private_body


@contextmanager
def cv_session() -> Iterator[Session]:
    from app.db.session import SessionLocal

    with SessionLocal() as session:
        yield session


@contextmanager
def cv_http_errors() -> Iterator[None]:
    try:
        yield
    except CandidateNotFound:
        raise HTTPException(status_code=404, detail="Candidate not found") from None
    except CVAlreadySubmitted:
        raise HTTPException(status_code=409, detail="CV already submitted") from None
    except CVNotFound:
        raise HTTPException(status_code=404, detail="CV document not found") from None
    except CVNotRetryable:
        raise HTTPException(status_code=409, detail="Only failed CV documents can be retried") from None
    except InvalidCVCursor:
        raise HTTPException(status_code=422, detail="Invalid CV cursor") from None
    except InvalidCVUpload:
        raise HTTPException(status_code=422, detail="Invalid CV upload") from None
    except CVUploadTooLarge:
        raise HTTPException(status_code=413, detail="CV file exceeds 10 MiB") from None
    except CVProcessingError as error:
        if error.code == CVFailureCode.UNSUPPORTED_FORMAT:
            raise HTTPException(status_code=415, detail=error.code.value) from None
        if error.code in {CVFailureCode.STORAGE_UNAVAILABLE, CVFailureCode.PROCESSING_UNAVAILABLE}:
            raise HTTPException(status_code=503, detail="CV ingestion service unavailable") from None
        raise HTTPException(status_code=422, detail=error.code.value) from None
    except Exception:  # noqa: BLE001 - sanitize persistence and configuration failures
        raise HTTPException(status_code=503, detail="CV ingestion service unavailable") from None


def persist_cv(user_id: UUID, data: CVSubmission) -> CVReceipt:
    """Materialize the acceptance receipt before closing the dedicated session."""
    from app.ingestion.service import store_pasted_cv

    with cv_session() as session:
        return CVReceipt(id=store_pasted_cv(session, user_id, data).id)


def submit_owned_cv(user_id: UUID, data: CVSubmission) -> CVReceipt:
    with cv_http_errors():
        return persist_cv(user_id, data)


def persist_uploaded_cv(user_id: UUID, upload: CVUpload) -> CVReceipt:
    from app.ingestion.service import store_file_cv, validate_upload
    from app.ingestion.storage import get_cv_storage

    file_format = validate_upload(upload, IsolatedCVParser())
    with cv_session() as session:
        document = store_file_cv(session, user_id, upload, file_format, get_cv_storage)
        return CVReceipt(id=document.id)


async def upload_owned_cv(user_id: UUID, request: Request) -> CVReceipt:
    with cv_http_errors(), TemporaryFile(mode="w+b", buffering=0) as original:
        upload = await read_cv_upload(request, original)
        return await run_in_threadpool(persist_uploaded_cv, user_id, upload)


def list_owned_cvs(user_id: UUID, limit: int, cursor: UUID | None) -> CVDocumentPage:
    from app.ingestion.service import list_cv_documents

    with cv_http_errors(), cv_session() as session:
        return list_cv_documents(session, user_id, limit, cursor)


def get_owned_cv(user_id: UUID, document_id: UUID) -> CVDocumentDetail:
    from app.ingestion.service import get_cv_document

    with cv_http_errors(), cv_session() as session:
        return get_cv_document(session, user_id, document_id)


def retry_owned_cv(user_id: UUID, document_id: UUID) -> CVReceipt:
    from app.ingestion.service import retry_failed_cv

    with cv_http_errors(), cv_session() as session:
        retry_failed_cv(session, user_id, document_id)
        return CVReceipt(id=document_id)
