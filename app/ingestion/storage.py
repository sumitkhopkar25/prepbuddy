"""Private original-file storage and bounded orphan cleanup."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from time import monotonic
from typing import BinaryIO, Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import SourceDocument
from app.ingestion import CVFailureCode, CVProcessingError
from app.ingestion.parsers import MAX_UPLOAD_BYTES, CVFormat

OBJECT_PREFIX = "cv/originals/"
ORPHAN_MINIMUM_AGE = timedelta(hours=1)
ORPHAN_PAGE_SIZE = 100


def original_key(document_id: UUID) -> str:
    return OBJECT_PREFIX + document_id.hex


@dataclass(frozen=True)
class StoredOriginal:
    key: str
    modified_at: datetime


class CVStorage(Protocol):
    def put(self, key: str, file: BinaryIO, size: int, file_format: CVFormat) -> None: ...

    def download(self, key: str, target: BinaryIO) -> None: ...

    def delete(self, key: str) -> None: ...

    def list_page(self, cursor: str | None) -> tuple[list[StoredOriginal], str | None]: ...


class S3CVStorage:
    def __init__(self, client, bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    def put(self, key: str, file: BinaryIO, size: int, file_format: CVFormat) -> None:
        file.seek(0)
        self.client.put_object(
            Bucket=self.bucket, Key=key, Body=file, ContentLength=size,
            ContentType=file_format.value, IfNoneMatch="*",
        )

    def download(self, key: str, target: BinaryIO) -> None:
        from botocore.exceptions import ClientError

        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in {"NoSuchKey", "NotFound", "404"}:
                raise CVProcessingError(CVFailureCode.SOURCE_MISSING) from None
            raise

        body = response["Body"]
        try:
            if response["ContentLength"] > MAX_UPLOAD_BYTES:
                raise CVProcessingError(CVFailureCode.DOCUMENT_LIMIT_EXCEEDED)
            deadline = monotonic() + 30
            size = 0
            for chunk in body.iter_chunks(chunk_size=64 * 1024):
                if monotonic() > deadline:
                    raise CVProcessingError(CVFailureCode.STORAGE_UNAVAILABLE)
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise CVProcessingError(CVFailureCode.DOCUMENT_LIMIT_EXCEEDED)
                target.write(chunk)
        finally:
            body.close()
        target.seek(0)

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def list_page(self, cursor: str | None) -> tuple[list[StoredOriginal], str | None]:
        options = {"ContinuationToken": cursor} if cursor else {}
        response = self.client.list_objects_v2(
            Bucket=self.bucket, Prefix=OBJECT_PREFIX, MaxKeys=ORPHAN_PAGE_SIZE, **options,
        )
        return (
            [StoredOriginal(item["Key"], item["LastModified"]) for item in response.get("Contents", [])],
            response.get("NextContinuationToken"),
        )


@lru_cache(maxsize=1)
def get_cv_storage() -> CVStorage:
    import boto3
    from botocore.config import Config

    from app.ingestion.settings import get_storage_settings

    settings = get_storage_settings()
    options = {}
    if settings.access_key_id is not None and settings.secret_access_key is not None:
        options = {
            "aws_access_key_id": settings.access_key_id.get_secret_value(),
            "aws_secret_access_key": settings.secret_access_key.get_secret_value(),
        }
    client = boto3.session.Session().client(
        "s3", endpoint_url=settings.endpoint_url, region_name=settings.region,
        config=Config(
            connect_timeout=3, read_timeout=8,
            retries={"mode": "standard", "total_max_attempts": 2},
            s3={"addressing_style": "path"} if settings.endpoint_url else None,
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
        **options,
    )
    return S3CVStorage(client, settings.bucket)


def lock_original(session: Session, document_id: UUID, *, wait: bool) -> bool:
    """Serialize object creation and orphan deletion for the lifetime of the transaction."""
    if session.get_bind().dialect.name != "postgresql":
        return True
    lock_id = int.from_bytes(document_id.bytes[:8], byteorder="big", signed=True)
    if wait:
        session.execute(select(func.pg_advisory_xact_lock(lock_id)))
        return True
    return bool(session.scalar(select(func.pg_try_advisory_xact_lock(lock_id))))


def delete_unreferenced(session: Session, storage: CVStorage, key: str) -> bool:
    token = key.removeprefix(OBJECT_PREFIX)
    try:
        document_id = UUID(hex=token)
    except ValueError:
        return False
    if key != original_key(document_id) or not lock_original(session, document_id, wait=False):
        return False
    referenced = session.scalar(
        select(SourceDocument.id).where(SourceDocument.storage_key == key).limit(1),
    )
    if referenced is not None:
        return False
    storage.delete(key)
    return True


def reconcile_orphans(
    sessions: Callable[[], Session], storage: CVStorage, cursor: str | None,
) -> tuple[int, str | None]:
    originals, next_cursor = storage.list_page(cursor)
    cutoff = datetime.now(UTC) - ORPHAN_MINIMUM_AGE
    deleted = 0
    for original in originals:
        if original.modified_at <= cutoff:
            with sessions() as session:
                deleted += delete_unreferenced(session, storage, original.key)
    return deleted, next_cursor
