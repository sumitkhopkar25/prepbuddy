"""Real HTTP, JWT verification, and committed PostgreSQL; only JWKS transport is replaced."""

import io
import json
import os
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Barrier, Thread
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
import uvicorn
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema

from app.db.base import Base
from app.db.enums import DocumentType, ProcessingStatus
from app.db.models import Candidate, CVIngestionJob, SourceDocument, User
from app.identity.auth0 import get_auth0_configuration
from app.ingestion import CVFailureCode
from app.ingestion.jobs import DispatchTicket, claim_cv, finish_cv
from app.ingestion.parsers import CVFormat
from app.main import create_app


@pytest.fixture
def api(monkeypatch):
    url = os.environ.get("PREPBUDDY_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set PREPBUDDY_TEST_DATABASE_URL to an isolated migrated PostgreSQL database")
    engine = create_engine(url, hide_parameters=True)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setitem(sys.modules, "app.db.session", SimpleNamespace(SessionLocal=sessions))
    domain = "test-tenant.eu.auth0.com"
    audience = "https://api.prepbuddy.test"
    monkeypatch.setenv("AUTH0_DOMAIN", domain)
    monkeypatch.setenv("AUTH0_AUDIENCE", audience)
    get_auth0_configuration.cache_clear()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update(kid="api-test-key", use="sig", alg="RS256")

    def fetch(request, **kwargs):
        assert request.full_url == f"https://{domain}/.well-known/jwks.json"
        return io.BytesIO(json.dumps({"keys": [jwk]}).encode())

    monkeypatch.setattr("jwt.jwks_client.urllib.request.build_opener",
                        lambda *args: SimpleNamespace(open=fetch))
    subjects = [f"auth0|api-test-{uuid4()}" for _ in range(2)]

    def headers(index, *, expired=False):
        now = int(time.time())
        encoded = jwt.encode(
            {"sub": subjects[index], "iss": f"https://{domain}/", "aud": audience,
             "iat": now - 60, "exp": now - 1 if expired else now + 300},
            key, algorithm="RS256", headers={"kid": "api-test-key"},
        )
        return {"Authorization": "Bearer " + encoded}

    server = uvicorn.Server(uvicorn.Config(
        create_app(), log_config=None, log_level="critical", access_log=False,
    ))
    thread = None
    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", 0))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started, "Test HTTP server failed to start"
        with httpx.Client(
            base_url=f"http://127.0.0.1:{listener.getsockname()[1]}",
            timeout=10, trust_env=False,
        ) as client:
            yield client, headers, sessions
    finally:
        server.should_exit = True
        if thread is not None:
            thread.join(timeout=10)
        listener.close()
        try:
            with engine.begin() as connection:
                # Delete only these generated test users; candidate rows cascade.
                connection.execute(delete(User).where(User.auth_provider_subject.in_(subjects)))
        finally:
            engine.dispose()
            get_auth0_configuration.cache_clear()
        assert thread is None or not thread.is_alive(), "Test HTTP server failed to stop"


def test_candidate_onboarding_over_http_with_postgresql(api):
    client, headers, sessions = api
    assert client.get("/health").json() == {"status": "ok"}
    for path in ("/me", "/candidates/me"):
        response = client.get(path)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
    assert client.post("/candidates", json={}).status_code == 401
    assert client.get("/candidates/me", headers=headers(0, expired=True)).status_code == 401

    identities = []
    candidates = []
    for index in range(2):
        auth = headers(index)
        response = client.get("/me", headers=auth)
        assert response.status_code == 200
        identity = response.json()
        identities.append(identity)
        assert client.get("/me", headers=auth).json() == identity
        response = client.get("/candidates/me", headers=auth)
        assert response.status_code == 404
        assert response.json() == {"detail": "Candidate not found"}
        assert client.post("/candidates", headers=auth, json={
            "user_id": str(uuid4()),
        }).status_code == 422
        response = client.post("/candidates", headers=auth, json={
            "name": f"Test Candidate {index}", "experience_years": "6.5",
        })
        assert response.status_code == 201
        candidate = response.json()
        candidates.append(candidate)
        assert candidate["user_id"] == identity["id"]
        assert candidate["experience_years"] == "6.5"
        response = client.get("/candidates/me", headers=auth)
        assert response.status_code == 200
        assert response.json() == candidate
        response = client.post("/candidates", headers=auth, json={})
        assert response.status_code == 409
        assert response.json() == {"detail": "Candidate already exists"}

    assert identities[0]["id"] != identities[1]["id"]
    assert candidates[0]["id"] != candidates[1]["id"]
    response = client.get("/candidates/me", headers=headers(0), params={
        "user_id": identities[1]["id"], "id": candidates[1]["id"],
    })
    assert response.json() == candidates[0]
    # Independent connections see the committed records, beyond the HTTP session lifetimes.
    with sessions() as session:
        for candidate in candidates:
            stored = session.scalar(select(Candidate).where(Candidate.id == UUID(candidate["id"])))
            assert str(stored.user_id) == candidate["user_id"]
            assert stored.name == candidate["name"]


def test_pasted_cv_intake_over_http_with_postgresql(api):
    client, headers, sessions = api
    path = "/candidates/me/cv"
    text = "Synthetic CV sample\nBackend Engineer\nRésumé example"
    original = {"text": " \tSynthetic CV sample\r\nBackend Engineer\rRésumé example\n "}
    normalized = {"text": text}
    owner_auth, other_auth = headers(0), headers(1)
    response = client.post(path, headers=owner_auth, json=original)
    assert response.status_code == 404
    assert response.json() == {"detail": "Candidate not found"}

    candidates = []
    for auth in (owner_auth, other_auth):
        response = client.post("/candidates", headers=auth, json={})
        assert response.status_code == 201
        candidates.append(UUID(response.json()["id"]))

    accepted = client.post(
        path, headers=owner_auth, json=original, params={"candidate_id": str(candidates[1])},
    )
    duplicate = client.post(path, headers=owner_auth, json=normalized)
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "CV already submitted"}

    # Concurrent requests for the other candidate share the content uniqueness rule.
    with ThreadPoolExecutor(max_workers=2) as executor:
        attempts = [
            executor.submit(client.post, path, headers=other_auth, json=body)
            for body in (original, normalized)
        ]
        first, second = sorted(
            (attempt.result() for attempt in attempts), key=lambda response: response.status_code,
        )
    assert second.status_code == 409
    assert second.json() == {"detail": "CV already submitted"}

    document_ids = []
    for response in (accepted, first):
        assert response.status_code == 202
        receipt = response.json()
        document_ids.append(UUID(receipt["id"]))
        assert receipt == {"id": receipt["id"], "document_type": "CV", "status": "PENDING"}

    with sessions() as session:
        documents = session.scalars(
            select(SourceDocument).where(SourceDocument.candidate_id.in_(candidates))
        ).all()
        assert len(documents) == 2
        assert {document.candidate_id: document.id for document in documents} == dict(
            zip(candidates, document_ids, strict=True)
        )
        for document in documents:
            assert document.extracted_text == text
            assert document.content_hash == sha256(text.encode("utf-8")).hexdigest()
            assert document.document_type is DocumentType.CV
            assert document.status is ProcessingStatus.PENDING
            assert document.storage_key is document.original_filename is document.mime_type is None
            assert session.get(CVIngestionJob, document.id).attempts == 0


def test_file_ingestion_and_concurrent_claim_and_retry(api, cv_storage, make_pdf):
    client, headers, sessions = api
    upload_path = "/candidates/me/cv/files"
    documents_path = "/candidates/me/cv/documents"
    owner_auth, foreign_auth = headers(0), headers(1)
    for auth in (owner_auth, foreign_auth):
        assert client.post("/candidates", headers=auth, json={}).status_code == 201
    assert client.get(documents_path, headers=owner_auth).json()["items"] == []

    raw = make_pdf()

    def upload():
        return client.post(upload_path, headers=owner_auth, files={
            "file": ("sample.pdf", raw, CVFormat.PDF.value),
        })

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = sorted(executor.map(lambda _: upload(), range(2)), key=lambda reply: reply.status_code)
    accepted, duplicate = results
    assert accepted.status_code == 202
    assert duplicate.status_code == 409 and duplicate.json() == {"detail": "CV already submitted"}
    assert len(cv_storage.content) == 1
    document_id = UUID(accepted.json()["id"])
    with sessions() as session:
        document = session.get(SourceDocument, document_id)
        assert document.content_hash == sha256(raw).hexdigest()
        job = session.get(CVIngestionJob, document_id)
        assert job.attempts == 0 and job.generation == 1
        with pytest.raises(IntegrityError) as error, session.begin_nested():
            session.add(CVIngestionJob(document_id=uuid4()))
            session.flush()
        assert error.value.orig.diag.constraint_name == "fk_cv_ingestion_jobs_document_id_source_documents"

    ticket = DispatchTicket(document_id, 1, 1)
    ready = Barrier(2, timeout=5)

    def claim(_):
        with sessions() as session:
            ready.wait()
            return claim_cv(session, ticket, lease_seconds=90) is not None

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(claim, range(2))) == [False, True]
    with sessions() as session:
        assert finish_cv(session, ticket, CVFailureCode.INVALID_DOCUMENT)
    detail_path = f"{documents_path}/{document_id}"
    assert client.get(detail_path, headers=owner_auth).json()["failure_code"] == "INVALID_DOCUMENT"
    assert client.get(detail_path, headers=foreign_auth).status_code == 404
    assert client.post(detail_path + "/retry", headers=foreign_auth).status_code == 404
    assert client.get(documents_path, headers=foreign_auth).json() == {
        "items": [], "next_cursor": None,
    }

    def retry(_):
        return client.post(detail_path + "/retry", headers=owner_auth).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(retry, range(2))) == [202, 409]
    with sessions() as session:
        job = session.get(CVIngestionJob, document_id)
        assert job.attempts == 0 and job.generation == 2 and job.completed_at is None
        assert session.get(SourceDocument, document_id).status == ProcessingStatus.PENDING
        assert not finish_cv(session, ticket, "stale text")


def test_cv_job_migration_backfills_only_pending_pastes():
    url = os.environ.get("PREPBUDDY_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set PREPBUDDY_TEST_DATABASE_URL to an isolated migrated PostgreSQL database")
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))
    migration = scripts.get_revision("20261201_0003").module
    engine = create_engine(url, hide_parameters=True)
    schema = "ingestion_test_" + uuid4().hex
    try:
        with engine.connect() as connection, connection.begin() as transaction:
            connection.execute(CreateSchema(schema))
            connection.execute(text("SELECT set_config('search_path', :schema, true)"), {"schema": schema})
            connection.exec_driver_sql(
                "CREATE TABLE source_documents (id UUID PRIMARY KEY, candidate_id UUID NOT NULL, "
                "document_type TEXT NOT NULL, status TEXT NOT NULL, storage_key TEXT, "
                "extracted_text TEXT, content_hash TEXT NOT NULL, created_at TIMESTAMPTZ)"
            )
            samples = [
                ("CV", "PENDING", None, "Synthetic previous CV"),
                ("CV", "PENDING", None, "   \n\t"),
                ("CV", "PENDING", None, None),
                ("CV", "PENDING", "legacy/object", "Synthetic uploaded document"),
                ("CV", "SUCCEEDED", None, "Synthetic finished CV"),
                ("JOB_DESCRIPTION", "PENDING", None, "Synthetic job description"),
            ]
            rows = [
                {"id": uuid4(), "candidate": uuid4(), "type": kind, "status": state,
                 "key": key, "content": content, "hash": sha256((content or "").encode()).hexdigest()}
                for kind, state, key, content in samples
            ]
            connection.execute(text(
                "INSERT INTO source_documents VALUES "
                "(:id, :candidate, :type, :status, :key, :content, :hash, CURRENT_TIMESTAMP)"
            ), rows)
            with Operations.context(MigrationContext.configure(
                connection, opts={"target_metadata": Base.metadata},
            )):
                migration.upgrade()
                assert connection.execute(text(
                    "SELECT document_id, generation, attempts FROM cv_ingestion_jobs"
                )).all() == [(rows[0]["id"], 1, 0)]
                assert dict(connection.execute(text(
                    "SELECT id, content_hash FROM source_documents"
                )).tuples().all()) == {row["id"]: row["hash"] for row in rows}
                with pytest.raises(RuntimeError, match="forward-only"):
                    migration.downgrade()
            assert connection.scalar(text("SELECT count(*) FROM source_documents")) == len(rows)
            transaction.rollback()
    finally:
        engine.dispose()
