"""Pasted CV validation, privacy, ownership, and persistence."""

import sys
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import UniqueConstraint, create_engine, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.candidates import CandidateNotFound
from app.db.base import Base
from app.db.enums import DocumentType, ProcessingStatus
from app.db.models import Candidate, CVIngestionJob, SourceDocument, User
from app.identity import dependencies as identity_dependencies
from app.identity.dependencies import get_current_principal, get_current_user, get_token_validator
from app.identity.service import AuthenticatedPrincipal, LocalUser, UnconfiguredTokenValidator
from app.ingestion.schemas import MAX_CV_TEXT_LENGTH, CVSubmission
from app.ingestion.service import store_pasted_cv
from app.main import create_app

CV_PATH = "/candidates/me/cv"
CV_TEXT = "Synthetic CV sample\nBackend Engineer\nRésumé example"
PASTED_TEXT = " \tSynthetic CV sample\r\nBackend Engineer\rRésumé example\n "


@pytest.fixture
def owner_id():
    return uuid4()


@pytest.fixture
def client(owner_id):
    application = create_app()
    application.dependency_overrides[get_current_user] = lambda: LocalUser(
        id=str(owner_id), subject="cv-test-owner"
    )
    with TestClient(application) as client:
        yield client


@pytest.fixture
def dedicated_session(monkeypatch, owner_id):
    session = Mock(spec=Session)
    session.scalar.return_value = Candidate(id=uuid4(), user_id=owner_id)
    context = MagicMock()
    context.__enter__.return_value = session
    factory = Mock(return_value=context)
    monkeypatch.setitem(sys.modules, "app.db.session", SimpleNamespace(SessionLocal=factory))
    return session, context, factory


def test_submission_returns_only_detached_receipt(client, dedicated_session):
    session, context, factory = dedicated_session
    document_id = uuid4()

    def commit():
        session.add.call_args.args[0].id = document_id

    def close(*args):
        session.add.call_args.args[0].id = None

    session.commit.side_effect = commit
    context.__exit__.side_effect = close
    response = client.post(CV_PATH, json={"text": PASTED_TEXT})

    assert response.status_code == 202
    assert response.json() == {"id": str(document_id), "document_type": "CV", "status": "PENDING"}
    factory.assert_called_once_with()
    session.add.assert_called_once()
    session.commit.assert_called_once_with()
    context.__exit__.assert_called_once_with(None, None, None)
    document = session.add.call_args.args[0]
    assert document.candidate_id == session.scalar.return_value.id
    assert document.document_type == DocumentType.CV
    assert document.status == ProcessingStatus.PENDING
    assert document.extracted_text == CV_TEXT
    assert isinstance(document.cv_job, CVIngestionJob)
    assert document.content_hash == sha256(CV_TEXT.encode("utf-8")).hexdigest()
    assert document.storage_key is document.original_filename is document.mime_type is None


def test_missing_candidate_rejects_submission(client, dedicated_session):
    session, context, _ = dedicated_session
    session.scalar.return_value = None
    response = client.post(CV_PATH, json={"text": CV_TEXT}, params={"candidate_id": str(uuid4())})
    assert response.status_code == 404
    assert response.json() == {"detail": "Candidate not found"}
    session.add.assert_not_called()
    session.commit.assert_not_called()
    context.__exit__.assert_called_once()


@pytest.mark.parametrize("authorization", [None, "Bearer invalid-cv-test-token"])
def test_submission_requires_bearer_authentication(authorization, dedicated_session, monkeypatch):
    _, _, factory = dedicated_session
    resolution = Mock(side_effect=AssertionError("Unexpected identity lookup"))
    monkeypatch.setattr(identity_dependencies, "resolve_local_user", resolution)
    application = create_app()
    application.dependency_overrides[get_token_validator] = UnconfiguredTokenValidator
    headers = {} if authorization is None else {"Authorization": authorization}
    with TestClient(application) as client:
        response = client.post(CV_PATH, json={"text": CV_TEXT}, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication required"}
    assert response.headers["www-authenticate"] == "Bearer"
    resolution.assert_not_called()
    factory.assert_not_called()


def test_submission_preserves_identity_service_error(dedicated_session, monkeypatch, caplog):
    _, _, factory = dedicated_session
    application = create_app()
    application.dependency_overrides[get_current_principal] = lambda: AuthenticatedPrincipal(
        subject="cv-test-owner"
    )
    monkeypatch.setattr(identity_dependencies, "resolve_local_user", Mock(
        side_effect=RuntimeError("private identity configuration"),
    ))
    with TestClient(application) as client:
        response = client.post(CV_PATH, json={"text": CV_TEXT})

    assert response.status_code == 503
    assert response.json() == {"detail": "Identity service unavailable"}
    assert "private" not in caplog.text
    factory.assert_not_called()


@pytest.mark.parametrize("body", [
    pytest.param({}, id="missing-text"),
    pytest.param({"text": " \t\r\n"}, id="blank"),
    pytest.param({"text": "x" * (MAX_CV_TEXT_LENGTH + 1)}, id="oversized"),
    pytest.param({"text": (" " * MAX_CV_TEXT_LENGTH) + "x"}, id="oversized-before-trimming"),
    pytest.param({"text": 123}, id="non-string"),
    pytest.param({"text": CV_TEXT + "\x00"}, id="nul-character"),
    pytest.param([CV_TEXT], id="non-object"),
])
def test_invalid_bodies_are_redacted(client, dedicated_session, caplog, body):
    _, _, factory = dedicated_session
    response = client.post(CV_PATH, json=body)
    assert response.status_code == 422
    assert response.json() == {"detail": [
        {"loc": ["body"], "msg": "Invalid CV submission", "type": "value_error"},
    ]}
    assert CV_TEXT not in caplog.text
    factory.assert_not_called()


@pytest.mark.parametrize("field", ["candidate_id", "user_id", "status", "content_hash", "other"])
def test_submission_rejects_unknown_fields(client, dedicated_session, field):
    _, _, factory = dedicated_session
    response = client.post(CV_PATH, json={"text": CV_TEXT, field: "private field value"})
    assert response.status_code == 422
    assert "private field value" not in response.text
    assert "input" not in response.json()["detail"][0]
    factory.assert_not_called()


@pytest.mark.parametrize("body", [
    b'{"text":"synthetic private text",',
    b'{"text":"synthetic private text\xff"}',
    br'{"text":"synthetic private text \ud800"}',
])
def test_malformed_bodies_are_redacted(client, dedicated_session, body):
    _, _, factory = dedicated_session
    response = client.post(CV_PATH, content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert "synthetic private text" not in response.text
    factory.assert_not_called()


def test_text_limit_counts_unicode_characters():
    text = "é" * MAX_CV_TEXT_LENGTH
    assert CVSubmission(text=text).text == text


@pytest.mark.parametrize("failure", ["configuration", "session", "query", "commit"])
def test_persistence_errors_are_sanitized(client, dedicated_session, monkeypatch, caplog, failure):
    session, context, factory = dedicated_session
    if failure == "configuration":
        class BrokenConfiguration:
            def __getattr__(self, name):
                raise RuntimeError("private database configuration")

        monkeypatch.setitem(sys.modules, "app.db.session", BrokenConfiguration())
    elif failure == "session":
        factory.side_effect = RuntimeError("private database URL")
    else:
        operation = session.scalar if failure == "query" else session.commit
        operation.side_effect = OperationalError("private SQL", {"text": CV_TEXT}, Exception())

    response = client.post(CV_PATH, json={"text": CV_TEXT})
    assert response.status_code == 503
    assert response.json() == {"detail": "CV ingestion service unavailable"}
    assert "private" not in caplog.text
    assert CV_TEXT not in caplog.text
    if failure in {"query", "commit"}:
        session.rollback.assert_called_once_with()
        context.__exit__.assert_called_once()
    if failure == "query":
        session.commit.assert_not_called()


@pytest.mark.parametrize("sqlstate, columns_match, status, detail", [
    ("23505", True, 409, "CV already submitted"),
    ("23505", False, 503, "CV ingestion service unavailable"),
    ("23503", True, 503, "CV ingestion service unavailable"),
])
def test_only_postgresql_content_uniqueness_conflict_returns_409(
    client, dedicated_session, caplog, sqlstate, columns_match, status, detail,
):
    session, context, _ = dedicated_session
    constraint = next(
        constraint for constraint in SourceDocument.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
        and tuple(constraint.columns.keys()) == ("candidate_id", "document_type", "content_hash")
    )
    original = Exception("private duplicate details")
    original.sqlstate = sqlstate
    original.diag = SimpleNamespace(
        constraint_name=constraint.name if columns_match else "pk_source_documents",
    )
    session.commit.side_effect = IntegrityError("private SQL", {"text": CV_TEXT}, original)

    response = client.post(CV_PATH, json={"text": PASTED_TEXT})
    assert response.status_code == status
    assert response.json() == {"detail": detail}
    assert "private" not in caplog.text
    session.rollback.assert_called_once_with()
    context.__exit__.assert_called_once()


def test_real_service_stores_identical_text_for_independent_owners():
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            Base.metadata.create_all(
                connection, tables=[
                    User.__table__, Candidate.__table__, SourceDocument.__table__,
                    CVIngestionJob.__table__,
                ],
            )
        with Session(engine, expire_on_commit=False) as session:
            users = [User(auth_provider_subject=f"cv-test-{index}") for index in range(3)]
            session.add_all(users)
            session.flush()
            candidates = [Candidate(user_id=user.id) for user in users[:2]]
            session.add_all(candidates)
            session.commit()
            document_owners = {
                store_pasted_cv(session, user.id, CVSubmission(text=PASTED_TEXT)).id: candidate.id
                for user, candidate in zip(users[:2], candidates, strict=True)
            }
            with pytest.raises(CandidateNotFound):
                store_pasted_cv(session, users[2].id, CVSubmission(text=PASTED_TEXT))

        with Session(engine) as session:
            documents = session.scalars(select(SourceDocument)).all()
            assert {document.id: document.candidate_id for document in documents} == document_owners
            assert len(documents) == 2
            jobs = session.scalars(select(CVIngestionJob)).all()
            assert {job.document_id for job in jobs} == set(document_owners)
            for document in documents:
                assert document.extracted_text == CV_TEXT
                assert document.content_hash == sha256(CV_TEXT.encode("utf-8")).hexdigest()
                assert document.document_type is DocumentType.CV
                assert document.status is ProcessingStatus.PENDING
    finally:
        engine.dispose()
