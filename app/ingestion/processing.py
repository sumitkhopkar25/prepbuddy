"""Run extraction between a committed database claim and a fenced completion."""

from collections.abc import Callable
from hashlib import file_digest
from tempfile import TemporaryFile

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.ingestion import CVFailureCode, CVProcessingError
from app.ingestion.jobs import ClaimedCV, DispatchTicket, claim_cv, finish_cv
from app.ingestion.parsers import CVFormat, CVParser
from app.ingestion.schemas import CVSubmission
from app.ingestion.storage import CVStorage


def extract_cv(
    claim: ClaimedCV, parser: CVParser, storage_factory: Callable[[], CVStorage],
) -> str:
    if claim.storage_key is None:
        try:
            return CVSubmission(text=claim.pasted_text).text
        except ValidationError:
            raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT) from None
    try:
        file_format = CVFormat(claim.mime_type)
    except ValueError:
        raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT) from None

    with TemporaryFile(mode="w+b", buffering=0) as original:
        try:
            storage_factory().download(claim.storage_key, original)
        except CVProcessingError:
            raise
        except Exception:  # noqa: BLE001 - prevent provider diagnostics from escaping
            raise CVProcessingError(CVFailureCode.STORAGE_UNAVAILABLE) from None
        original.seek(0)
        if file_digest(original, "sha256").hexdigest() != claim.content_hash:
            raise CVProcessingError(CVFailureCode.INVALID_DOCUMENT)
        return parser.extract(original, file_format)


def process_cv(
    sessions: Callable[[], Session],
    ticket: DispatchTicket,
    parser: CVParser,
    storage_factory: Callable[[], CVStorage],
    lease_seconds: int,
) -> bool:
    with sessions() as session:
        claim = claim_cv(session, ticket, lease_seconds)
    if claim is None:
        return False
    try:
        result = extract_cv(claim, parser, storage_factory)
    except CVProcessingError as error:
        result = error.code
    except Exception:  # noqa: BLE001 - unexpected extraction failures are safe to retry
        result = CVFailureCode.PROCESSING_UNAVAILABLE
    with sessions() as session:
        return finish_cv(session, ticket, result)
