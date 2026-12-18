from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StageData(_Strict):
    stage: str
    label_key: str


class ProgressData(_Strict):
    stage: str
    pct: int = Field(ge=0, le=100)
    message_key: str


class QuestionItem(_Strict):
    id: str
    text: str
    hint: str | None = None


class QuestionData(_Strict):
    questions: list[QuestionItem]
    expires_at: str


class WarningData(_Strict):
    code: str
    message_key: str


class RefundData(_Strict):
    captured: int
    released: int


class CancelData(_Strict):
    refund: RefundData | None = None


class DoneData(_Strict):
    session_id: str | None = None
    job_id: str


class ErrorData(_Strict):
    # Codes and keys only: no free-text field, so exception text can never reach a client.
    code: str
    message_key: str
    refund: RefundData | None = None


EVENT_MODELS: dict[str, type[BaseModel]] = {
    "stage": StageData,
    "progress": ProgressData,
    "question": QuestionData,
    "warning": WarningData,
    "cancelling": CancelData,
    "cancelled": CancelData,
    "done": DoneData,
    "error": ErrorData,
}

EVENT_TYPES = frozenset(EVENT_MODELS)
