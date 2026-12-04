"""Source-document ingestion."""

from enum import StrEnum


class CVAlreadySubmitted(Exception):
    """The candidate already has a CV with the same content hash."""


class CVNotFound(Exception):
    """The request has no owned CV at the given ID."""


class CVNotRetryable(Exception):
    """Only a failed CV can start another processing generation."""


class InvalidCVCursor(Exception):
    """The cursor does not identify a document in this candidate's list."""


class InvalidCVUpload(Exception):
    """The multipart body does not contain exactly one file field."""


class CVUploadTooLarge(Exception):
    """The upload exceeds the byte limit."""


class CVFailureCode(StrEnum):
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    INVALID_DOCUMENT = "INVALID_DOCUMENT"
    ENCRYPTED_DOCUMENT = "ENCRYPTED_DOCUMENT"
    DOCUMENT_LIMIT_EXCEEDED = "DOCUMENT_LIMIT_EXCEEDED"
    NO_TEXT = "NO_TEXT"
    SOURCE_MISSING = "SOURCE_MISSING"
    STORAGE_UNAVAILABLE = "STORAGE_UNAVAILABLE"
    PROCESSING_UNAVAILABLE = "PROCESSING_UNAVAILABLE"
    PROCESSING_INTERRUPTED = "PROCESSING_INTERRUPTED"


class CVProcessingError(Exception):
    """A validation or processing failure that can be reported by code."""

    def __init__(self, code: CVFailureCode) -> None:
        super().__init__(code.value)
        self.code = code
