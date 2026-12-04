"""Durable CV delivery, bounded extraction, retries, and stale-worker fencing."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest

from app.db.enums import ProcessingStatus
from app.db.models import CVIngestionJob, SourceDocument
from app.ingestion import CVFailureCode, CVProcessingError
from app.ingestion.jobs import DispatchTicket, claim_cv, finish_cv
from app.ingestion.parsers import MAX_EXTRACTED_CHARACTERS, CVFormat, IsolatedCVParser
from app.ingestion.processing import process_cv
from app.ingestion.queue import dispatch_once
from app.ingestion.schemas import CVSubmission
from app.ingestion.service import retry_failed_cv, store_pasted_cv


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(now=datetime.now(UTC) + timedelta(minutes=1))
    monkeypatch.setattr("app.ingestion.jobs.job_time", lambda _session: clock.now)
    monkeypatch.setattr("app.ingestion.service.job_time", lambda _session: clock.now)
    return clock


@pytest.fixture
def paste(cv_sessions, cv_users):
    def submit():
        with cv_sessions() as session:
            return store_pasted_cv(
                session, cv_users[0], CVSubmission(text="  Synthetic CV\r\nExperience  "),
            ).id
    return submit


def published_ticket(sessions):
    queue = Mock()
    assert dispatch_once(sessions, queue, redelivery_seconds=15) == 1
    tickets = queue.publish.call_args.args[0]
    assert len(tickets) == 1
    return tickets[0]


def test_redis_outage_and_missing_delivery_recover_from_database(cv_sessions, paste, clock):
    document_id = paste()
    queue = Mock()
    queue.publish.side_effect = RuntimeError("private connection configuration")
    with pytest.raises(RuntimeError):
        dispatch_once(cv_sessions, queue, redelivery_seconds=15)
    with cv_sessions() as session:
        assert session.get(SourceDocument, document_id).status == ProcessingStatus.PENDING
        assert session.get(CVIngestionJob, document_id).attempts == 0
    assert dispatch_once(cv_sessions, Mock(), redelivery_seconds=15) == 0

    clock.now += timedelta(seconds=16)
    ticket = published_ticket(cv_sessions)
    assert ticket == DispatchTicket(document_id, 1, 1)
    # Redis delivery may be lost before the database claim.
    clock.now += timedelta(seconds=16)
    assert published_ticket(cv_sessions) == ticket
    storage_factory = Mock(side_effect=AssertionError("Pasted text requires no object storage"))
    assert process_cv(cv_sessions, ticket, Mock(), storage_factory, lease_seconds=90)
    assert not process_cv(cv_sessions, ticket, Mock(), storage_factory, lease_seconds=90)
    storage_factory.assert_not_called()
    with cv_sessions() as session:
        document = session.get(SourceDocument, document_id)
        assert document.status == ProcessingStatus.SUCCEEDED
        assert document.extracted_text == "Synthetic CV\nExperience"
        assert session.get(CVIngestionJob, document_id).completed_at is not None
    assert dispatch_once(cv_sessions, Mock(), redelivery_seconds=15) == 0


def test_abandoned_claim_is_recovered_and_fenced(cv_sessions, paste, clock):
    document_id = paste()
    first = published_ticket(cv_sessions)
    with cv_sessions() as session:
        assert claim_cv(session, first, lease_seconds=5) is not None
    with cv_sessions() as session:
        assert session.get(SourceDocument, document_id).status == ProcessingStatus.PROCESSING
        assert claim_cv(session, first, lease_seconds=5) is None

    clock.now += timedelta(seconds=6)
    with cv_sessions() as session:
        assert not finish_cv(session, first, "stale text")
    assert dispatch_once(cv_sessions, Mock(), redelivery_seconds=15) == 0
    with cv_sessions() as session:
        assert session.get(SourceDocument, document_id).status == ProcessingStatus.PENDING
        assert claim_cv(session, DispatchTicket(document_id, 1, 2), lease_seconds=5) is None

    clock.now += timedelta(seconds=5)
    second = published_ticket(cv_sessions)
    assert second == DispatchTicket(document_id, 1, 2)
    with cv_sessions() as session:
        assert claim_cv(session, first, lease_seconds=5) is None
        assert claim_cv(session, second, lease_seconds=5) is not None
        assert not finish_cv(session, first, "stale text")
        assert finish_cv(session, second, "Synthetic CV\nExperience")
    with cv_sessions() as session:
        assert session.get(SourceDocument, document_id).extracted_text == "Synthetic CV\nExperience"


def test_automatic_retries_exhaust_then_explicit_retry_starts_new_generation(
    cv_sessions, cv_users, cv_client, cv_storage, make_pdf, clock, caplog,
):
    accepted = cv_client.post("/candidates/me/cv/files", files={
        "file": ("sample.pdf", make_pdf(), CVFormat.PDF.value),
    })
    assert accepted.status_code == 202
    document_id = UUID(accepted.json()["id"])
    unavailable = Mock(side_effect=RuntimeError("private storage credentials"))
    parser = IsolatedCVParser()
    for attempt in range(1, 4):
        ticket = published_ticket(cv_sessions)
        assert ticket == DispatchTicket(document_id, 1, attempt)
        assert process_cv(cv_sessions, ticket, parser, unavailable, lease_seconds=90)
        assert dispatch_once(cv_sessions, Mock(), redelivery_seconds=15) == 0
        clock.now += timedelta(seconds=10)
    with cv_sessions() as session:
        assert session.get(SourceDocument, document_id).status is ProcessingStatus.FAILED
        job = session.get(CVIngestionJob, document_id)
        assert job.failure_code == CVFailureCode.STORAGE_UNAVAILABLE
        assert job.completed_at is not None
        retry_failed_cv(session, cv_users[0], document_id)
    assert "private storage credentials" not in caplog.text

    new_ticket = published_ticket(cv_sessions)
    assert new_ticket == DispatchTicket(document_id, 2, 1)
    with cv_sessions() as session:
        assert not finish_cv(session, ticket, "stale text")
        assert claim_cv(session, ticket, lease_seconds=90) is None
    assert process_cv(cv_sessions, new_ticket, parser, lambda: cv_storage, lease_seconds=90)
    with cv_sessions() as session:
        assert session.get(SourceDocument, document_id).extracted_text == "Synthetic PDF CV"
        assert session.get(CVIngestionJob, document_id).failure_code is None


@pytest.mark.parametrize(("file_format", "has_text"), [
    (CVFormat.PDF, True),
    (CVFormat.DOCX, True),
    (CVFormat.PDF, False),
    (CVFormat.DOCX, False),
])
def test_extract_text_or_fail_with_no_text(
    cv_sessions, cv_client, cv_storage, make_pdf, make_docx, file_format, has_text,
):
    text = "Synthetic CV experience" if has_text else ""
    data = make_pdf(text) if file_format is CVFormat.PDF else make_docx(text)
    accepted = cv_client.post("/candidates/me/cv/files", files={
        "file": ("sample", data, file_format.value),
    })
    assert accepted.status_code == 202, accepted.json()
    ticket = published_ticket(cv_sessions)
    assert process_cv(
        cv_sessions, ticket, IsolatedCVParser(), lambda: cv_storage, lease_seconds=90,
    )
    with cv_sessions() as session:
        document = session.get(SourceDocument, ticket.document_id)
        job = session.get(CVIngestionJob, ticket.document_id)
        if has_text:
            assert document.status == ProcessingStatus.SUCCEEDED
            assert document.extracted_text == text and job.failure_code is None
        else:
            assert document.status == ProcessingStatus.FAILED
            assert document.extracted_text is None and job.failure_code == CVFailureCode.NO_TEXT
        assert job.completed_at is not None and job.attempts == 1


def test_extraction_rejects_replaced_storage_bytes(
    cv_sessions, cv_client, cv_storage, make_pdf, clock,
):
    accepted = cv_client.post("/candidates/me/cv/files", files={
        "file": ("cv.pdf", make_pdf(), CVFormat.PDF.value),
    })
    assert accepted.status_code == 202
    key = next(iter(cv_storage.content))
    cv_storage.content[key] = make_pdf("Different synthetic document")
    cv_parser = Mock()
    ticket = published_ticket(cv_sessions)
    assert process_cv(cv_sessions, ticket, cv_parser, lambda: cv_storage, lease_seconds=90)
    cv_parser.extract.assert_not_called()
    with cv_sessions() as session:
        assert session.get(CVIngestionJob, ticket.document_id).failure_code == "INVALID_DOCUMENT"


def test_extraction_output_is_bounded(cv_sessions, cv_client, cv_storage, make_docx):
    accepted = cv_client.post("/candidates/me/cv/files", files={
        "file": ("sample.docx", make_docx("x" * (MAX_EXTRACTED_CHARACTERS + 1)), CVFormat.DOCX.value),
    })
    assert accepted.status_code == 202
    ticket = published_ticket(cv_sessions)
    assert process_cv(cv_sessions, ticket, IsolatedCVParser(), lambda: cv_storage, lease_seconds=90)
    with cv_sessions() as session:
        assert session.get(CVIngestionJob, ticket.document_id).failure_code == "DOCUMENT_LIMIT_EXCEEDED"
        assert session.get(SourceDocument, ticket.document_id).extracted_text is None


def test_parser_timeout_becomes_safe_limit_error(monkeypatch, tmp_path):
    def timeout(*_args, **_kwargs):
        from subprocess import TimeoutExpired

        raise TimeoutExpired("private parser diagnostics", 12)

    monkeypatch.setattr("app.ingestion.parsers.subprocess.run", timeout)
    with (tmp_path / "synthetic.pdf").open("w+b") as original, pytest.raises(CVProcessingError) as error:
        IsolatedCVParser().validate(original, CVFormat.PDF)
    assert str(error.value) == "DOCUMENT_LIMIT_EXCEEDED"
