"""Lazy CV persistence and private HTTP error responses."""

from collections.abc import Callable, Coroutine
from typing import Any
from uuid import UUID

from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.candidates import CandidateNotFound
from app.ingestion import CVAlreadySubmitted
from app.ingestion.schemas import CVReceipt, CVSubmission


class CVSubmissionRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle_request = super().get_route_handler()

        async def handle_private_body(request: Request) -> Response:
            try:
                return await handle_request(request)
            except RequestValidationError:
                # The default validation response includes submitted input.
                pass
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


def persist_cv(user_id: UUID, data: CVSubmission) -> CVReceipt:
    """Materialize the receipt before closing the dedicated session."""
    from app.db.session import SessionLocal
    from app.ingestion.service import store_pasted_cv

    with SessionLocal() as session:
        document = store_pasted_cv(session, user_id, data)
        return CVReceipt.model_validate(document)


def submit_owned_cv(user_id: UUID, data: CVSubmission) -> CVReceipt:
    try:
        return persist_cv(user_id, data)
    except CandidateNotFound:
        raise HTTPException(status_code=404, detail="Candidate not found") from None
    except CVAlreadySubmitted:
        raise HTTPException(status_code=409, detail="CV already submitted") from None
    except Exception:  # noqa: BLE001 - sanitize persistence and configuration failures
        raise HTTPException(status_code=503, detail="CV ingestion service unavailable") from None
