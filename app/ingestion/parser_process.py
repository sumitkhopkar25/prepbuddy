"""Validate or extract a single local CV with process-level resource limits."""

import json
import logging
import resource
import signal
import sys
from collections.abc import Iterable
from typing import BinaryIO
from urllib.parse import unquote, urlsplit
from xml.etree.ElementTree import Element
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from defusedxml.ElementTree import fromstring
from pypdf import PdfReader, overwrite_configuration
from pypdf.errors import LimitReachedError

from app.ingestion import CVFailureCode, CVProcessingError
from app.ingestion.parsers import (
    MAX_DOCX_EXPANDED_BYTES,
    MAX_DOCX_MEMBERS,
    MAX_DOCX_XML_BYTES,
    MAX_EXTRACTED_CHARACTERS,
    MAX_PARSER_RESPONSE,
    MAX_PDF_PAGES,
    PARSER_TIMEOUT_SECONDS,
    CVFormat,
)
from app.ingestion.schemas import normalize_text

WORD_NAMESPACES = (
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "http://purl.oclc.org/ooxml/wordprocessingml/main",
)
PACKAGE_RELATIONSHIPS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CONTENT_TYPES = "{http://schemas.openxmlformats.org/package/2006/content-types}"
OFFICE_DOCUMENT_RELATIONSHIPS = {
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
    "http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument",
}
WORD_MAIN_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"


def bounded_text(pieces: Iterable[str]) -> str:
    parts = []
    length = 0
    for piece in pieces:
        length += len(piece)
        if length > MAX_EXTRACTED_CHARACTERS:
            raise CVProcessingError(CVFailureCode.DOCUMENT_LIMIT_EXCEEDED)
        parts.append(piece)
    text = normalize_text("".join(parts))
    if "\x00" in text:
        raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT)
    if not any(character.isprintable() and not character.isspace() for character in text):
        raise CVProcessingError(CVFailureCode.NO_TEXT)
    return text


def parse_pdf(file: BinaryIO, extract: bool) -> str:
    with PdfReader(file, strict=True, xref_stream_maximum_entries=200_000) as reader:
        if reader.is_encrypted:
            raise CVProcessingError(CVFailureCode.ENCRYPTED_DOCUMENT)
        if len(reader.pages) > MAX_PDF_PAGES:
            raise CVProcessingError(CVFailureCode.DOCUMENT_LIMIT_EXCEEDED)
        if not extract:
            return ""
        return bounded_text(page.extract_text() + "\n" for page in reader.pages)


def read_xml(archive: ZipFile, path: str) -> Element:
    if archive.getinfo(path).file_size > MAX_DOCX_XML_BYTES:
        raise CVProcessingError(CVFailureCode.DOCUMENT_LIMIT_EXCEEDED)
    return fromstring(
        archive.read(path), forbid_dtd=True, forbid_entities=True, forbid_external=True,
    )


def word_body(archive: ZipFile) -> tuple[Element, str]:
    members = archive.infolist()
    if (
        len(members) > MAX_DOCX_MEMBERS
        or sum(member.file_size for member in members) > MAX_DOCX_EXPANDED_BYTES
    ):
        raise CVProcessingError(CVFailureCode.DOCUMENT_LIMIT_EXCEEDED)
    if any(member.flag_bits & 1 for member in members):
        raise CVProcessingError(CVFailureCode.ENCRYPTED_DOCUMENT)
    if any(member.compress_type not in {ZIP_STORED, ZIP_DEFLATED} for member in members):
        raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT)

    names = {member.filename for member in members}
    if len(names) != len(members):
        raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT)
    if not {"[Content_Types].xml", "_rels/.rels"} <= names:
        code = CVFailureCode.INVALID_DOCUMENT if "word/document.xml" in names else (
            CVFailureCode.UNSUPPORTED_FORMAT
        )
        raise CVProcessingError(code)

    relationships = read_xml(archive, "_rels/.rels")
    main = [
        item for item in relationships.findall(PACKAGE_RELATIONSHIPS + "Relationship")
        if item.get("Type") in OFFICE_DOCUMENT_RELATIONSHIPS
    ]
    if relationships.tag != PACKAGE_RELATIONSHIPS + "Relationships" or len(main) != 1:
        raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT)
    if main[0].get("TargetMode", "Internal") != "Internal":
        raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT)
    target = urlsplit(main[0].attrib["Target"])
    path = unquote(target.path.removeprefix("/"), errors="strict")
    if (
        target.scheme or target.netloc or target.query or target.fragment or "\\" in path
        or any(part in {"", ".", ".."} for part in path.split("/"))
    ):
        raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT)

    types = read_xml(archive, "[Content_Types].xml")
    if types.tag != CONTENT_TYPES + "Types":
        raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT)
    content_types = {
        item.attrib["ContentType"] for item in types.findall(CONTENT_TYPES + "Override")
        if unquote(item.attrib["PartName"], errors="strict") == "/" + path
    }
    if not content_types:
        raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT)
    if content_types != {WORD_MAIN_TYPE}:
        raise CVProcessingError(CVFailureCode.UNSUPPORTED_FORMAT)

    document = read_xml(archive, path)
    for uri in WORD_NAMESPACES:
        namespace = f"{{{uri}}}"
        if document.tag == namespace + "document":
            body = document.find(namespace + "body")
            if body is not None:
                return body, namespace
    raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT)


def word_text(body: Element, namespace: str) -> Iterable[str]:
    text_tag = namespace + "t"
    separators = {
        namespace + "p": "\n",
        namespace + "br": "\n",
        namespace + "cr": "\n",
        namespace + "tab": "\t",
    }
    for element in body.iter():
        if element.tag == text_tag:
            yield element.text or ""
        elif element.tag in separators:
            yield separators[element.tag]


def parse_docx(file: BinaryIO, extract: bool) -> str:
    with ZipFile(file) as archive:
        body, namespace = word_body(archive)
        return bounded_text(word_text(body, namespace)) if extract else ""


def main() -> None:
    logging.disable(logging.CRITICAL)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_PARSER_RESPONSE, MAX_PARSER_RESPONSE))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 11))
    signal.alarm(PARSER_TIMEOUT_SECONDS)
    overwrite_configuration(
        jbig2dec_binary=None,
        page_tree_maximum_page_entries=MAX_PDF_PAGES + 1,
        zlib_maximum_output_length=32 * 1024 * 1024,
        maximum_declared_stream_length=32 * 1024 * 1024,
    )

    operation, format_name = sys.argv[1:]
    parse = parse_pdf if CVFormat[format_name] is CVFormat.PDF else parse_docx
    try:
        result = (True, parse(sys.stdin.buffer, operation == "extract"))
    except CVProcessingError as error:
        result = (False, error.code.value)
    except (MemoryError, LimitReachedError, RecursionError):
        result = (False, CVFailureCode.DOCUMENT_LIMIT_EXCEEDED.value)
    except Exception:  # noqa: BLE001 - malformed documents may raise library-specific exceptions
        result = (False, CVFailureCode.INVALID_DOCUMENT.value)
    json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
