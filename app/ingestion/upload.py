"""Read a single bounded multipart file without buffering the request body."""

import logging
import re
from dataclasses import dataclass
from hashlib import sha256
from typing import BinaryIO

from fastapi import Request
from python_multipart import MultipartParser
from python_multipart.exceptions import FormParserError
from python_multipart.multipart import parse_options_header
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from app.ingestion import CVFailureCode, CVProcessingError, CVUploadTooLarge, InvalidCVUpload
from app.ingestion.parsers import MAX_UPLOAD_BYTES

MAX_MULTIPART_BYTES = MAX_UPLOAD_BYTES + 64 * 1024
multipart_logger = logging.getLogger(__name__ + ".multipart")
multipart_logger.disabled = True


@dataclass(frozen=True)
class CVUpload:
    file: BinaryIO
    size: int
    content_hash: str
    filename: str
    media_type: str


class SingleFileForm:
    def __init__(self, file: BinaryIO) -> None:
        self.file = file
        self.size = 0
        self.digest = sha256()
        self.filename: str | None = None
        self.media_type = ""
        self.finished = False
        self.headers: dict[bytes, bytes] = {}
        self.header_name = bytearray()
        self.header_value = bytearray()
        self.parts = 0

    def start_part(self) -> None:
        self.parts += 1
        if self.parts > 1:
            raise InvalidCVUpload()

    def read_header_name(self, data: bytes, start: int, end: int) -> None:
        self.header_name.extend(data[start:end])

    def read_header_value(self, data: bytes, start: int, end: int) -> None:
        self.header_value.extend(data[start:end])

    def finish_header(self) -> None:
        name = bytes(self.header_name).lower()
        if name in self.headers:
            raise InvalidCVUpload()
        self.headers[name] = bytes(self.header_value)
        self.header_name.clear()
        self.header_value.clear()

    def finish_headers(self) -> None:
        disposition, options = parse_options_header(self.headers.get(b"content-disposition"))
        if disposition != b"form-data" or options.get(b"name") != b"file":
            raise InvalidCVUpload()
        if not options.get(b"filename") or b"content-transfer-encoding" in self.headers:
            raise InvalidCVUpload()
        self.filename = options[b"filename"].decode("utf-8", errors="replace")
        media_type, _ = parse_options_header(self.headers.get(b"content-type"))
        self.media_type = media_type.decode("latin-1")

    def write_data(self, data: bytes, start: int, end: int) -> None:
        self.size += end - start
        if self.size > MAX_UPLOAD_BYTES:
            raise CVUploadTooLarge()
        piece = memoryview(data)[start:end]
        self.file.write(piece)
        self.digest.update(piece)

    def finish(self) -> None:
        self.finished = True


async def read_cv_upload(request: Request, file: BinaryIO) -> CVUpload:
    media_type, options = parse_options_header(request.headers.get("content-type"))
    if media_type != b"multipart/form-data":
        raise CVProcessingError(CVFailureCode.UNSUPPORTED_FORMAT)
    boundary = options.get(b"boundary", b"")
    if not re.fullmatch(rb"[A-Za-z0-9'()+_,./:=? -]{1,70}", boundary):
        raise InvalidCVUpload()
    length = request.headers.get("content-length", "")
    if length.isascii() and length.isdecimal() and (
        len(length) > 12 or int(length) > MAX_MULTIPART_BYTES
    ):
        raise CVUploadTooLarge()

    form = SingleFileForm(file)
    parser = MultipartParser(
        boundary,
        {
            "on_part_begin": form.start_part,
            "on_header_field": form.read_header_name,
            "on_header_value": form.read_header_value,
            "on_header_end": form.finish_header,
            "on_headers_finished": form.finish_headers,
            "on_part_data": form.write_data,
            "on_end": form.finish,
        },
        max_header_count=8,
        max_header_size=8192,
    )
    # Multipart diagnostics may quote bytes at the error offset.
    parser.logger = multipart_logger
    read = 0
    try:
        async for chunk in request.stream():
            read += len(chunk)
            if read > MAX_MULTIPART_BYTES:
                raise CVUploadTooLarge()
            if chunk:
                await run_in_threadpool(parser.write, chunk)
        parser.finalize()
    except (FormParserError, ClientDisconnect):
        raise InvalidCVUpload() from None
    if not form.finished or not form.filename:
        raise InvalidCVUpload()
    return CVUpload(file, form.size, form.digest.hexdigest(), form.filename, form.media_type)
