"""Upload streaming, document structure, private storage, and cleanup."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from unittest.mock import Mock
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.db.enums import ProcessingStatus
from app.db.models import Candidate, CVIngestionJob, SourceDocument
from app.ingestion.parsers import MAX_DOCX_EXPANDED_BYTES, MAX_PDF_PAGES, MAX_UPLOAD_BYTES, CVFormat
from app.ingestion.service import store_file_cv
from app.ingestion.storage import original_key, reconcile_orphans
from app.ingestion.upload import CVUpload

UPLOAD_PATH = "/candidates/me/cv/files"


@pytest.mark.parametrize("file_format", [CVFormat.PDF, CVFormat.DOCX])
def test_upload_stores_unmodified_bytes_and_committed_pending_job(
    cv_client, cv_storage, cv_sessions, cv_users, make_pdf, make_docx, file_format,
):
    file_bytes = make_pdf() if file_format is CVFormat.PDF else make_docx()
    extension = "pdf" if file_format is CVFormat.PDF else "docx"
    response = cv_client.post(UPLOAD_PATH, files={
        "file": (f"../../Résumé<>.{extension}", file_bytes, file_format.value),
    })
    assert response.status_code == 202, response.json()
    receipt = response.json()
    assert receipt == {"id": receipt["id"], "document_type": "CV", "status": "PENDING"}
    document_id = UUID(receipt["id"])
    with cv_sessions() as session:
        document = session.get(SourceDocument, document_id)
        job = session.get(CVIngestionJob, document_id)
        assert session.get(Candidate, document.candidate_id).user_id == cv_users[0]
        assert document.status is ProcessingStatus.PENDING
        assert document.mime_type == file_format.value
        assert document.original_filename == f"Résumé.{extension}"
        assert document.content_hash == sha256(file_bytes).hexdigest()
        assert document.storage_key == original_key(document.id)
        assert cv_storage.content == {document.storage_key: file_bytes}
        assert document.extracted_text is None
        assert job.attempts == 0 and job.completed_at is None


def test_upload_accepts_generic_media_type_based_on_bytes(cv_client, cv_storage, make_pdf):
    response = cv_client.post(UPLOAD_PATH, files={
        "file": ("sample.bin", make_pdf(), "application/octet-stream"),
    })
    assert response.status_code == 202
    detail = cv_client.get(f'/candidates/me/cv/documents/{response.json()["id"]}').json()
    assert detail["original_filename"] == "sample.pdf"
    assert detail["mime_type"] == CVFormat.PDF.value


@pytest.mark.parametrize(("sample", "status", "code"), [
    ("unsupported", 415, "UNSUPPORTED_FORMAT"),
    ("spoofed_mime", 415, "UNSUPPORTED_FORMAT"),
    ("generic_zip", 415, "UNSUPPORTED_FORMAT"),
    ("empty", 422, "INVALID_DOCUMENT"),
    ("corrupt_pdf", 422, "INVALID_DOCUMENT"),
    ("corrupt_zip", 422, "INVALID_DOCUMENT"),
    ("unsafe_xml", 422, "INVALID_DOCUMENT"),
    ("encrypted", 422, "ENCRYPTED_DOCUMENT"),
    ("too_many_pages", 422, "DOCUMENT_LIMIT_EXCEEDED"),
    ("compressed_bomb", 422, "DOCUMENT_LIMIT_EXCEEDED"),
])
def test_file_validation_is_private(
    cv_client, cv_storage, make_pdf, make_docx, caplog, sample, status, code,
):
    secret = "Synthetic document content to redact"
    pdf, docx = CVFormat.PDF.value, CVFormat.DOCX.value
    plain_zip = BytesIO()
    with ZipFile(plain_zip, "w") as archive:
        archive.writestr("synthetic.txt", secret)
    samples = {
        "unsupported": lambda: (secret.encode(), pdf),
        "spoofed_mime": lambda: (make_pdf(secret), docx),
        "generic_zip": lambda: (plain_zip.getvalue(), docx),
        "empty": lambda: (b"", pdf),
        "corrupt_pdf": lambda: (b"%PDF-1.6\n" + secret.encode(), pdf),
        "corrupt_zip": lambda: (b"PK\x03\x04" + secret.encode(), docx),
        "unsafe_xml": lambda: (make_docx(document_xml=(
            '<!DOCTYPE document SYSTEM "https://example.invalid/synthetic.xml">'
            f"<document>{secret}</document>"
        )), docx),
        "encrypted": lambda: (make_pdf(secret, encrypted=True), pdf),
        "too_many_pages": lambda: (make_pdf(secret, pages=MAX_PDF_PAGES + 1), pdf),
        "compressed_bomb": lambda: (make_docx(
            secret, expanded_attachment=MAX_DOCX_EXPANDED_BYTES + 1,
        ), docx),
    }
    data, media_type = samples[sample]()
    response = cv_client.post(UPLOAD_PATH, files={"file": (secret, data, media_type)})
    assert response.status_code == status, response.json()
    assert response.json() == {"detail": code}
    assert secret not in caplog.text
    assert not cv_storage.content


def test_streaming_limit_does_not_depend_on_content_length(cv_client, cv_storage):
    def parts():
        yield b'--cv\r\nContent-Disposition: form-data; name="file"; filename="sample.pdf"\r\n\r\n'
        block = b"x" * (1024 * 1024)
        for _ in range(MAX_UPLOAD_BYTES // len(block)):
            yield block
        yield b"y\r\n--cv--\r\n"

    response = cv_client.post(
        UPLOAD_PATH, content=parts(), headers={"Content-Type": "multipart/form-data; boundary=cv"},
    )
    assert response.status_code == 413
    assert not cv_storage.content


def test_malformed_multipart_and_candidate_errors(cv_client, cv_storage, make_pdf, caplog):
    private = b"Synthetic private form payload"
    response = cv_client.post(
        UPLOAD_PATH, content=private, headers={"Content-Type": "multipart/form-data; boundary=cv"},
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid CV upload"}
    assert private.decode() not in caplog.text
    parts = [("file", ("cv.pdf", make_pdf(), CVFormat.PDF.value))]
    assert cv_client.post(UPLOAD_PATH, files=parts * 2).status_code == 422
    assert cv_client.post(UPLOAD_PATH, files=parts, headers={"x-test-owner": "2"}).status_code == 404
    assert not cv_storage.content


def test_storage_outage_rolls_back_document_and_job(
    cv_client, cv_sessions, cv_storage, make_pdf, monkeypatch, caplog,
):
    private = "secret storage credentials and synthetic content"
    monkeypatch.setattr(cv_storage, "put", Mock(side_effect=RuntimeError(private)))
    response = cv_client.post(UPLOAD_PATH, files={
        "file": ("cv.pdf", make_pdf(), CVFormat.PDF.value),
    })
    assert response.status_code == 503
    assert response.json() == {"detail": "CV ingestion service unavailable"}
    assert private not in caplog.text
    with cv_sessions() as session:
        assert session.scalars(select(SourceDocument)).all() == []
        assert session.scalars(select(CVIngestionJob)).all() == []


@pytest.mark.parametrize("committed", [False, True])
def test_commit_error_only_deletes_unreferenced_object(
    cv_sessions, cv_users, cv_storage, make_pdf, committed, monkeypatch,
):
    raw = make_pdf()
    upload = CVUpload(BytesIO(raw), len(raw), sha256(raw).hexdigest(), "cv.pdf", CVFormat.PDF.value)
    with cv_sessions() as session:
        original_commit = session.commit

        def lose_commit():
            if committed:
                original_commit()
            raise OperationalError("private query", {"contents": "synthetic"}, Exception())

        monkeypatch.setattr(session, "commit", lose_commit)
        with pytest.raises(OperationalError):
            store_file_cv(session, cv_users[0], upload, CVFormat.PDF, lambda: cv_storage)
    with cv_sessions() as session:
        assert bool(session.scalars(select(SourceDocument)).all()) is committed
        assert bool(session.scalars(select(CVIngestionJob)).all()) is committed
        assert bool(cv_storage.content) is committed


def test_reconciler_removes_only_old_unreferenced_originals(cv_client, cv_sessions, cv_storage, make_pdf):
    raw = make_pdf()
    response = cv_client.post(UPLOAD_PATH, files={"file": ("cv.pdf", raw, CVFormat.PDF.value)})
    assert response.status_code == 202
    retained = original_key(UUID(response.json()["id"]))
    abandoned, young = [original_key(uuid4()) for _ in range(2)]
    unmanaged = "cv/unmanaged"
    old = datetime.now(UTC) - timedelta(hours=2)
    for key in (abandoned, young, unmanaged):
        cv_storage.put(key, BytesIO(raw), len(raw), CVFormat.PDF)
    for key in (retained, abandoned, unmanaged):
        cv_storage.modified[key] = old
    assert reconcile_orphans(cv_sessions, cv_storage, None) == (1, None)
    assert set(cv_storage.content) == {retained, young, unmanaged}
