"""The job post before a start: check pasted text, or read it from a file. Both are free, make
no model call and store nothing."""

import asyncio
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, Header, Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.api.deps import get_container, require_user_id
from app.api.errors import AppError
from app.api.schemas.jd import JdCheckRequest, JdCheckResponse, JdExtractResponse
from app.container import Container
from app.domain.jd.file_text import JdFileError
from app.domain.jd.markers import find_markers
from app.domain.parsing.input_validator import validate_jd
from app.services.jd_file import read_jd_file

router = APIRouter()

MAX_FILE_BYTES = 2 * 1024 * 1024
_OVERHEAD = 16 * 1024
_REJECTIONS: dict[str, tuple[int, str, str]] = {
    "JD_FILE_TOO_LARGE": (413, "File too large", "Use a file under 2 MB."),
    "JD_FILE_TYPE": (415, "Unsupported file", "Use a PDF, DOCX or plain text file."),
    "JD_FILE_NO_TEXT": (422, "No text found", "This file has no text to read. Paste the post."),
    "JD_FILE_LOCKED": (422, "File is locked", "Remove the password or paste the post."),
    "JD_FILE_TOO_LONG": (422, "File too long", "Use up to 10 pages or 15,000 characters."),
}


def _rejected(code: str) -> AppError:
    status, title, detail = _REJECTIONS[code]
    return AppError(code, status, title, detail)


@router.post("/jd/check", response_model=JdCheckResponse)
def check_jd(
    body: JdCheckRequest,
    authorization: str = Header(None),
    c: Container = Depends(get_container),
) -> JdCheckResponse:
    require_user_id(c, authorization)
    result = validate_jd(body.text)
    return JdCheckResponse(
        valid=result.is_valid,
        reason=result.error_code,
        message=result.user_message,
        chars=len(body.text),
        unusual_instructions=bool(find_markers(body.text)),
    )


async def _capped(request: Request) -> AsyncGenerator[bytes, None]:
    seen = 0
    async for chunk in request.stream():
        seen += len(chunk)
        if seen > MAX_FILE_BYTES + _OVERHEAD:
            raise _rejected("JD_FILE_TOO_LARGE")
        yield chunk


@router.post("/jd/extract", response_model=JdExtractResponse)
async def extract_jd(
    request: Request, authorization: str = Header(None), c: Container = Depends(get_container)
) -> JdExtractResponse:
    """Multipart `file`. The text goes back to the browser to be read and edited first."""
    await asyncio.to_thread(require_user_id, c, authorization)
    try:
        form = await MultiPartParser(
            request.headers, _capped(request), max_files=1, max_fields=1
        ).parse()
    except MultiPartException:
        raise _rejected("JD_FILE_TYPE") from None
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        raise _rejected("JD_FILE_TYPE")
    data = await upload.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise _rejected("JD_FILE_TOO_LARGE")
    try:
        text, source = await asyncio.to_thread(read_jd_file, c, data)
    except JdFileError as exc:
        raise _rejected(exc.code) from None
    return JdExtractResponse(text=text, source=source, chars=len(text))
