from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field

from app.domain.questions.reply import reply_from_request


class StartSessionRequest(BaseModel):
    job_description: str
    cover_letter: bool = False
    cover_letter_tone: str | None = None  # "formal" | "conversational"
    cover_letter_length: str | None = None  # "short" | "standard"
    template_id: str | None = None  # default: the profile's preferred template
    quoted_price: int | None = None  # the price the client showed; refused if it differs
    deep_tailoring: bool = False  # one more rewrite pass; returned when it is not run
    accent: str | None = Field(default=None, max_length=20)  # default: the profile's
    locale: str | None = Field(default=None, pattern="^(en|bn)$")


class HITLReplyRequest(BaseModel):
    user_qna: str | None = None
    answers: dict[str, str] | None = None
    skipped: bool = False

    def to_reply(self) -> Mapping[str, Any] | str | None:
        return reply_from_request(self.user_qna, self.answers, self.skipped)


class SwitchTemplateRequest(BaseModel):
    template_id: str = Field(min_length=1, max_length=64)
    accent: str | None = Field(default=None, max_length=20)  # as previewed
    locale: str | None = Field(default=None, pattern="^(en|bn)$")
