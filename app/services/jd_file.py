"""Read an uploaded job post, parsing PDFs outside the API process. Nothing is stored."""

import json

from app.container import Container
from app.domain.jd.file_text import JdFileError, Source, extract_text
from app.rendering.pdf_text import pdf_text_job
from app.rendering.process_pool import RenderFailed, RenderTimeout


def read_jd_file(c: Container, data: bytes) -> tuple[str, Source]:
    """Raises JdFileError."""

    def read_pdf(raw: bytes) -> str:
        try:
            reply = json.loads(c.run_isolated(pdf_text_job, raw))
        except (RenderFailed, RenderTimeout):  # it broke or stalled the child
            raise JdFileError("JD_FILE_TYPE") from None
        if "error" in reply:
            raise JdFileError(reply["error"])
        return str(reply["text"])

    return extract_text(data, read_pdf)
