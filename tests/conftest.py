"""Synthetic CVs and isolated fixtures shared by ingestion tests."""

import sys
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.models import Candidate, CVIngestionJob, SourceDocument, User
from app.identity.dependencies import get_current_user
from app.identity.service import LocalUser
from app.ingestion import CVFailureCode, CVProcessingError
from app.ingestion.storage import StoredOriginal
from app.main import create_app


@pytest.fixture
def make_pdf():
    def build(text="Synthetic PDF CV", *, pages=1, encrypted=False):
        writer = PdfWriter()
        for _ in range(pages):
            page = writer.add_blank_page(width=200, height=200)
            if text:
                page[NameObject("/Resources")] = DictionaryObject({
                    NameObject("/Font"): DictionaryObject({
                        NameObject("/F1"): DictionaryObject({
                            NameObject("/Type"): NameObject("/Font"),
                            NameObject("/Subtype"): NameObject("/Type1"),
                            NameObject("/BaseFont"): NameObject("/Helvetica"),
                        }),
                    }),
                })
                stream = DecodedStreamObject()
                stream.set_data(f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode("ascii"))
                page.replace_contents(stream)
        if encrypted:
            writer.encrypt("synthetic-fixture-password")
        output = BytesIO()
        writer.write(output)
        return output.getvalue()

    return build


@pytest.fixture
def make_docx():
    def build(text="Synthetic DOCX CV", *, document_xml=None, expanded_attachment=0):
        if document_xml is None:
            document_xml = (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f"<w:body><w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p></w:body></w:document>"
            )
        result = BytesIO()
        with ZipFile(result, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr(
                "[Content_Types].xml",
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Override PartName="/word/document.xml" ContentType="application/vnd.'
                'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
            )
            archive.writestr(
                "_rels/.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
                '2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
            )
            archive.writestr("word/document.xml", document_xml)
            if expanded_attachment:
                with archive.open("word/media/synthetic.bin", "w") as member:
                    chunk = b"\0" * (1024 * 1024)
                    for _ in range(expanded_attachment // len(chunk)):
                        member.write(chunk)
                    member.write(chunk[:expanded_attachment % len(chunk)])
        return result.getvalue()

    return build


@pytest.fixture
def cv_sessions(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ingestion.db'}", hide_parameters=True)

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys = ON")

    try:
        Base.metadata.create_all(engine, tables=[
            User.__table__, Candidate.__table__, SourceDocument.__table__, CVIngestionJob.__table__,
        ])
        yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    finally:
        engine.dispose()


@pytest.fixture
def cv_users(cv_sessions):
    with cv_sessions() as session:
        users = [User(auth_provider_subject=f"synthetic-cv-owner-{index}") for index in range(3)]
        session.add_all(users)
        session.flush()
        session.add_all([Candidate(user_id=user.id) for user in users[:2]])
        session.commit()
        return [user.id for user in users]


@pytest.fixture
def cv_client(monkeypatch, cv_sessions, cv_users):
    monkeypatch.setitem(sys.modules, "app.db.session", SimpleNamespace(SessionLocal=cv_sessions))
    app = create_app()

    def user(request: Request) -> LocalUser:
        owner_id = cv_users[int(request.headers.get("x-test-owner", "0"))]
        return LocalUser(id=str(owner_id), subject="synthetic-cv-user")

    app.dependency_overrides[get_current_user] = user
    with TestClient(app) as client:
        yield client


class MemoryCVStorage:
    def __init__(self) -> None:
        self.content = {}
        self.modified = {}

    def put(self, key, file, size, _file_format):
        file.seek(0)
        data = file.read()
        assert len(data) == size
        self.content[key] = data
        self.modified[key] = datetime.now(UTC)

    def download(self, key, target):
        if key not in self.content:
            raise CVProcessingError(CVFailureCode.SOURCE_MISSING)
        target.write(self.content[key])

    def delete(self, key):
        self.content.pop(key, None)
        self.modified.pop(key, None)

    def list_page(self, cursor):
        assert cursor is None
        return [StoredOriginal(key, value) for key, value in self.modified.items()], None


@pytest.fixture
def cv_storage(monkeypatch):
    storage = MemoryCVStorage()
    monkeypatch.setattr("app.ingestion.storage.get_cv_storage", lambda: storage)
    return storage
