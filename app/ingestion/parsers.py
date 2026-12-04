"""Provider-neutral contract and isolated execution for CV parsing."""

import json
import re
import signal
import subprocess
import sys
import unicodedata
from enum import StrEnum
from tempfile import TemporaryFile
from typing import BinaryIO, Protocol

from app.ingestion import CVFailureCode, CVProcessingError

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_EXTRACTED_CHARACTERS = 200_000
MAX_PDF_PAGES = 100
MAX_DOCX_MEMBERS = 512
MAX_DOCX_EXPANDED_BYTES = 32 * 1024 * 1024
MAX_DOCX_XML_BYTES = 8 * 1024 * 1024
PARSER_TIMEOUT_SECONDS = 12
MAX_PARSER_RESPONSE = 2 * 1024 * 1024


class CVFormat(StrEnum):
    PDF = "application/pdf"
    DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def detect_format(file: BinaryIO, media_type: str) -> CVFormat:
    file.seek(0)
    signature = file.read(8)
    file.seek(0)
    if signature.startswith(b"%PDF-"):
        detected = CVFormat.PDF
    elif signature.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        detected = CVFormat.DOCX
    else:
        raise CVProcessingError(CVFailureCode.UNSUPPORTED_FORMAT)
    if media_type not in {"", "application/octet-stream", detected.value}:
        raise CVProcessingError(CVFailureCode.UNSUPPORTED_FORMAT)
    return detected


def display_filename(filename: str, file_format: CVFormat) -> str:
    name = unicodedata.normalize("NFKC", filename).replace("\\", "/").rsplit("/", 1)[-1]
    stem, dot, _ = name.rpartition(".")
    safe = re.sub(r"[^\w .()-]", "_", stem if dot else name).strip(" ._")
    extension = "pdf" if file_format is CVFormat.PDF else "docx"
    return f"{safe[:180].rstrip(' ._') or 'cv'}.{extension}"


class CVParser(Protocol):
    def validate(self, file: BinaryIO, file_format: CVFormat) -> None: ...

    def extract(self, file: BinaryIO, file_format: CVFormat) -> str: ...


class IsolatedCVParser:
    def validate(self, file: BinaryIO, file_format: CVFormat) -> None:
        self._run(file, file_format, "validate")

    def extract(self, file: BinaryIO, file_format: CVFormat) -> str:
        return self._run(file, file_format, "extract")

    def _run(self, file: BinaryIO, file_format: CVFormat, operation: str) -> str:
        file.seek(0)
        file.flush()
        try:
            with TemporaryFile() as output:
                result = subprocess.run(
                    [sys.executable, "-I", "-m", "app.ingestion.parser_process",
                     operation, file_format.name],
                    stdin=file, stdout=output, stderr=subprocess.DEVNULL,
                    env={}, timeout=PARSER_TIMEOUT_SECONDS, check=False,
                )
                output.seek(0)
                response = output.read(MAX_PARSER_RESPONSE + 1)
        except subprocess.TimeoutExpired:
            raise CVProcessingError(CVFailureCode.DOCUMENT_LIMIT_EXCEEDED) from None
        except OSError:
            raise CVProcessingError(CVFailureCode.PROCESSING_UNAVAILABLE) from None
        finally:
            file.seek(0)

        if result.returncode in {-signal.SIGALRM, -signal.SIGXCPU, -signal.SIGXFSZ, -signal.SIGKILL}:
            raise CVProcessingError(CVFailureCode.DOCUMENT_LIMIT_EXCEEDED)
        if result.returncode or len(response) > MAX_PARSER_RESPONSE:
            raise CVProcessingError(CVFailureCode.PROCESSING_UNAVAILABLE)
        try:
            success, value = json.loads(response)
            if success is False:
                raise CVProcessingError(CVFailureCode(value))
            if success is True and isinstance(value, str) and len(value) <= MAX_EXTRACTED_CHARACTERS:
                return value
        except (ValueError, TypeError):
            pass
        raise CVProcessingError(CVFailureCode.PROCESSING_UNAVAILABLE)
