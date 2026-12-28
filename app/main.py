"""ASGI entry point for the PrepBuddy API."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Query, Request

from app.candidates.dependencies import create_owned_candidate, get_owned_candidate
from app.candidates.schemas import CandidateCreate, CandidateResponse
from app.identity.dependencies import get_current_user
from app.identity.service import LocalUser
from app.ingestion.dependencies import (
    CVSubmissionRoute,
    get_owned_cv,
    list_owned_cvs,
    retry_owned_cv,
    submit_owned_cv,
    upload_owned_cv,
)
from app.ingestion.schemas import CVDocumentDetail, CVDocumentPage, CVReceipt, CVSubmission
from app.profiles.routes import router as profile_routes
from app.target_roles.routes import router as target_routes

User = Annotated[LocalUser, Depends(get_current_user)]


def create_app() -> FastAPI:
    application = FastAPI(title="PrepBuddy", version="0.1.0")

    @application.get("/health")
    async def health() -> dict[str, str]:
        """Report process liveness without checking external dependencies."""
        return {"status": "ok"}

    @application.get("/me")
    async def me(
        user: Annotated[LocalUser, Depends(get_current_user)],
    ) -> dict[str, str]:
        """Return the persistent local identity for the verified external subject."""
        return {"id": user.id, "subject": user.subject}

    @application.post("/candidates", status_code=201, response_model=CandidateResponse)
    def create_candidate(
        data: CandidateCreate,
        user: Annotated[LocalUser, Depends(get_current_user)],
    ) -> CandidateResponse:
        """Create the authenticated user's candidate once."""
        return create_owned_candidate(UUID(user.id), data)

    @application.get("/candidates/me", response_model=CandidateResponse)
    def current_candidate(
        user: Annotated[LocalUser, Depends(get_current_user)],
    ) -> CandidateResponse:
        """Return the authenticated user's candidate baseline."""
        return get_owned_candidate(UUID(user.id))

    cv_routes = APIRouter(prefix="/candidates/me/cv", route_class=CVSubmissionRoute)

    @cv_routes.post("", status_code=202, response_model=CVReceipt)
    def submit_cv(data: CVSubmission, user: User) -> CVReceipt:
        """Store pasted CV evidence for the authenticated user's candidate."""
        return submit_owned_cv(UUID(user.id), data)

    @cv_routes.post(
        "/files", status_code=202, response_model=CVReceipt,
        openapi_extra={"requestBody": {"required": True, "content": {
            "multipart/form-data": {"schema": {
                "type": "object", "required": ["file"],
                "properties": {"file": {"type": "string", "format": "binary"}},
            }},
        }}},
    )
    async def upload_cv(request: Request, user: User) -> CVReceipt:
        """Store a PDF or DOCX original for background text extraction."""
        return await upload_owned_cv(UUID(user.id), request)

    @cv_routes.get("/documents", response_model=CVDocumentPage)
    def list_cvs(
        user: User,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        cursor: UUID | None = None,
    ) -> CVDocumentPage:
        """List the candidate's CVs from newest to oldest."""
        return list_owned_cvs(UUID(user.id), limit, cursor)

    @cv_routes.get("/documents/{document_id}", response_model=CVDocumentDetail)
    def cv_detail(document_id: UUID, user: User) -> CVDocumentDetail:
        """Return owned CV metadata and completed extraction text."""
        return get_owned_cv(UUID(user.id), document_id)

    @cv_routes.post("/documents/{document_id}/retry", status_code=202, response_model=CVReceipt)
    def retry_cv(document_id: UUID, user: User) -> CVReceipt:
        """Start a new processing generation for an owned failed CV."""
        return retry_owned_cv(UUID(user.id), document_id)

    application.include_router(cv_routes)
    application.include_router(profile_routes)
    application.include_router(target_routes)
    return application


app = create_app()
