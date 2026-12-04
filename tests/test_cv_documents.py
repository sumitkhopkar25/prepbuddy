"""Owned CV status, text retrieval, cursor pagination, and retry contracts."""

from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.db.enums import ProcessingStatus
from app.db.models import CVIngestionJob, SourceDocument
from app.identity.dependencies import get_token_validator
from app.identity.service import UnconfiguredTokenValidator
from app.ingestion import CVFailureCode
from app.ingestion.jobs import DispatchTicket, claim_cv, finish_cv
from app.main import create_app

CV_PATH = "/candidates/me/cv"
DOCUMENTS = CV_PATH + "/documents"


def submit(client, text, **kwargs):
    response = client.post(CV_PATH, json={"text": text}, **kwargs)
    assert response.status_code == 202
    return response.json()["id"]


def test_lists_owned_cvs_newest_first_and_validates_pagination(cv_client):
    assert cv_client.get(DOCUMENTS, headers={"x-test-owner": "2"}).status_code == 404
    assert cv_client.get(DOCUMENTS).json() == {"items": [], "next_cursor": None}
    ids = {submit(cv_client, f"Synthetic CV {index}") for index in range(3)}
    foreign_id = submit(cv_client, "Synthetic CV for another owner", headers={"x-test-owner": "1"})

    all_items = cv_client.get(DOCUMENTS).json()["items"]
    assert {item["id"] for item in all_items} == ids
    assert all_items == sorted(all_items, key=lambda row: (row["created_at"], row["id"]), reverse=True)
    first = cv_client.get(DOCUMENTS, params={"limit": 2}).json()
    assert first["items"] == all_items[:2]
    assert first["next_cursor"] == all_items[1]["id"]
    second = cv_client.get(DOCUMENTS, params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert second == {"items": all_items[2:], "next_cursor": None}
    assert all("extracted_text" not in item and "storage_key" not in item for item in all_items)
    for params in [
        {"limit": 0}, {"limit": 101}, {"limit": "invalid"}, {"cursor": "invalid"},
        {"cursor": foreign_id}, {"cursor": str(uuid4())},
    ]:
        assert cv_client.get(DOCUMENTS, params=params).status_code == 422


def test_detail_redacts_text_until_succeeded_and_retry_only_accepts_failed(
    cv_client, cv_sessions,
):
    text = "Synthetic CV evidence"
    document_id = submit(cv_client, text)
    detail_path = f"{DOCUMENTS}/{document_id}"
    retry_path = detail_path + "/retry"
    ticket = DispatchTicket(UUID(document_id), 1, 1)
    with cv_sessions() as session:
        document = session.get(SourceDocument, ticket.document_id)
        document.error_message = "private legacy exception"
        session.commit()

    def current():
        response = cv_client.get(detail_path)
        assert response.status_code == 200
        assert "private legacy" not in response.text
        return response.json()

    assert current()["status"] == "PENDING" and current()["extracted_text"] is None
    assert cv_client.post(retry_path).status_code == 409
    with cv_sessions() as session:
        assert claim_cv(session, ticket, 90)
    assert current()["status"] == "PROCESSING" and current()["extracted_text"] is None
    assert cv_client.post(retry_path).status_code == 409
    with cv_sessions() as session:
        assert finish_cv(session, ticket, CVFailureCode.INVALID_DOCUMENT)
    failed = current()
    assert failed["status"] == "FAILED"
    assert failed["failure_code"] == "INVALID_DOCUMENT" and failed["extracted_text"] is None
    assert cv_client.get(DOCUMENTS).json()["items"][0]["failure_code"] == "INVALID_DOCUMENT"

    response = cv_client.post(retry_path)
    assert response.status_code == 202
    assert response.json() == {"id": document_id, "document_type": "CV", "status": "PENDING"}
    assert current()["failure_code"] is None
    ticket = DispatchTicket(UUID(document_id), 2, 1)
    with cv_sessions() as session:
        assert claim_cv(session, ticket, 90)
        assert finish_cv(session, ticket, text)
    detail = current()
    assert detail["status"] == "SUCCEEDED" and detail["extracted_text"] == text
    assert detail["failure_code"] is None
    assert cv_client.post(retry_path).status_code == 409


def test_missing_and_foreign_documents_share_generic_404(cv_client, cv_sessions):
    document_id = submit(cv_client, "Synthetic CV")
    with cv_sessions() as session:
        document = session.get(SourceDocument, UUID(document_id))
        document.status = ProcessingStatus.FAILED
        session.commit()
    for path, method in [("", cv_client.get), ("/retry", cv_client.post)]:
        foreign = method(f"{DOCUMENTS}/{document_id}{path}", headers={"x-test-owner": "1"})
        missing = method(f"{DOCUMENTS}/{uuid4()}{path}")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json() == {"detail": "CV document not found"}


def test_legacy_failed_document_can_be_retried(cv_client, cv_sessions):
    document_id = UUID(submit(cv_client, "Synthetic legacy CV"))
    with cv_sessions() as session:
        document = session.get(SourceDocument, document_id)
        document.status = ProcessingStatus.FAILED
        session.delete(session.get(CVIngestionJob, document_id))
        session.commit()
    assert cv_client.post(f"{DOCUMENTS}/{document_id}/retry").status_code == 202
    with cv_sessions() as session:
        job = session.get(CVIngestionJob, document_id)
        assert job.generation == 1 and job.attempts == 0


@pytest.mark.parametrize("authorization", [None, "Bearer invalid-cv-test-token"])
def test_new_cv_routes_require_authentication_even_for_invalid_upload(authorization):
    application = create_app()
    application.dependency_overrides[get_token_validator] = UnconfiguredTokenValidator
    headers = {"Authorization": authorization} if authorization else {}
    with TestClient(application) as client:
        for verb, path in [
            ("POST", CV_PATH + "/files"),
            ("GET", DOCUMENTS),
            ("GET", f"{DOCUMENTS}/{uuid4()}"),
            ("POST", f"{DOCUMENTS}/{uuid4()}/retry"),
        ]:
            response = client.request(verb, path, headers=headers)
            assert response.status_code == 401
            assert response.headers["www-authenticate"] == "Bearer"


def test_document_persistence_error_is_sanitized(cv_client, monkeypatch, caplog):
    private = "private database configuration"
    monkeypatch.setattr("app.ingestion.service.list_cv_documents", Mock(side_effect=RuntimeError(private)))
    response = cv_client.get(DOCUMENTS)
    assert response.status_code == 503
    assert response.json() == {"detail": "CV ingestion service unavailable"}
    assert private not in caplog.text
