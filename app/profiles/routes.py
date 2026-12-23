"""Private CV-to-profile onboarding endpoints."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.identity.dependencies import get_current_user
from app.identity.service import LocalUser
from app.profiles import Conflict, NotFound
from app.profiles.openai import get_extractor
from app.profiles.schemas import (
    Confirmation,
    ExtractionStatus,
    GenerationRequest,
    ProfilePage,
    ProfileSnapshot,
)

User = Annotated[LocalUser, Depends(get_current_user)]
PRIVATE = {"Cache-Control": "private, no-store"}
MAX_REQUEST_BYTES = 512 * 1024


class PrivateProfileRoute(APIRoute):
    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def route(request: Request) -> Response:
            size = 0

            async def receive():
                nonlocal size
                message = await request.receive()
                size += len(message.get("body", b""))
                if size > MAX_REQUEST_BYTES:
                    raise HTTPException(413, "Profile request is too large")
                return message

            try:
                response = await handler(Request(request.scope, receive))
            except RequestValidationError:
                return JSONResponse({"detail": "Invalid profile request"}, 422, headers=PRIVATE)
            except StarletteHTTPException as error:
                return JSONResponse(
                    {"detail": error.detail},
                    error.status_code,
                    headers={**(error.headers or {}), **PRIVATE},
                )
            response.headers.update(PRIVATE)
            return response

        return route


@contextmanager
def _session() -> Iterator:
    try:
        # Keep database configuration away from application construction and liveness.
        from app.db.session import SessionLocal

        with SessionLocal() as session:
            yield session
    except NotFound:
        raise HTTPException(404, "Profile resource not found") from None
    except Conflict as error:
        raise HTTPException(409, str(error)) from None
    except Exception:  # noqa: BLE001 - prevent disclosure of request and provider details
        raise HTTPException(503, "Profile service unavailable") from None


router = APIRouter(prefix="/candidates/me", route_class=PrivateProfileRoute)


@router.post("/cv/documents/{document_id}/profile-extractions", status_code=202)
def generate(
    document_id: UUID,
    _data: GenerationRequest,
    user: User,
    response: Response,
) -> ExtractionStatus:
    from app.profiles import jobs

    with _session() as session:
        result = jobs.submit(session, UUID(user.id), document_id, lambda: get_extractor().spec)
    if result.status in {"FAILED", "SUCCEEDED"}:
        response.status_code = 200
    return result


@router.get("/cv/documents/{document_id}/profile-extractions")
def latest_extraction(document_id: UUID, user: User) -> ExtractionStatus:
    from app.profiles import jobs

    with _session() as session:
        return jobs.latest_for_document(
            session, UUID(user.id), document_id, lambda: get_extractor().spec
        )


@router.get("/profile-extractions/{run_id}")
def extraction(run_id: UUID, user: User) -> ExtractionStatus:
    from app.profiles import jobs

    with _session() as session:
        return jobs.get_status(session, UUID(user.id), run_id, lambda: get_extractor().spec)


@router.post("/profile-extractions/{run_id}/retry", status_code=202)
def retry_extraction(run_id: UUID, user: User) -> ExtractionStatus:
    from app.profiles import jobs

    with _session() as session:
        return jobs.retry(session, UUID(user.id), run_id)


@router.get("/profiles")
def profiles(
    user: User,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[int | None, Query(ge=1, le=2_147_483_647)] = None,
) -> ProfilePage:
    from app.profiles import service

    with _session() as session:
        return service.list_profiles(session, UUID(user.id), limit, cursor)


@router.get("/profiles/active")
def active_profile(user: User) -> ProfileSnapshot:
    from app.profiles import service

    with _session() as session:
        return service.get_profile(session, UUID(user.id), None)


@router.get("/profiles/{version_id}")
def profile(version_id: UUID, user: User) -> ProfileSnapshot:
    from app.profiles import service

    with _session() as session:
        return service.get_profile(session, UUID(user.id), version_id)


@router.post("/profiles/{draft_id}/confirm", status_code=201)
def confirm_profile(
    draft_id: UUID,
    data: Confirmation,
    user: User,
    response: Response,
) -> ProfileSnapshot:
    from app.profiles import service

    with _session() as session:
        result, created = service.confirm(session, UUID(user.id), draft_id, data)
    if not created:
        response.status_code = 200
    return result
