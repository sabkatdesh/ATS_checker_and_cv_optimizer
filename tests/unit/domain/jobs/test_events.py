import pytest
from pydantic import ValidationError

from app.domain.jobs.events import (
    EVENT_MODELS,
    EVENT_TYPES,
    CancelData,
    DoneData,
    ErrorData,
    ProgressData,
    QuestionData,
    RefundData,
    StageData,
    WarningData,
)


def test_event_types_match_models() -> None:
    assert EVENT_TYPES == {
        "stage", "progress", "question", "warning", "cancelling", "cancelled", "done", "error"
    }  # fmt: skip
    assert set(EVENT_MODELS) == EVENT_TYPES


@pytest.mark.parametrize(
    ("model", "kwargs"),
    [
        (StageData, {"stage": "a", "label_key": "k"}),
        (ProgressData, {"stage": "a", "pct": 5, "message_key": "k"}),
        (QuestionData, {"questions": [{"id": "q1", "text": "t"}], "expires_at": "x"}),
        (WarningData, {"code": "c", "message_key": "k"}),
        (RefundData, {"captured": 1, "released": 2}),
        (CancelData, {}),
        (DoneData, {"job_id": "j"}),
        (ErrorData, {"code": "c", "message_key": "k"}),
    ],
)
def test_models_forbid_extra_fields(model: type, kwargs: dict) -> None:
    model(**kwargs)
    with pytest.raises(ValidationError):
        model(**kwargs, surprise="x")


def test_error_data_has_no_free_text_field() -> None:
    assert set(ErrorData.model_fields) == {"code", "message_key", "refund"}


@pytest.mark.parametrize("pct", [-1, 101])
def test_progress_pct_bounds(pct: int) -> None:
    with pytest.raises(ValidationError):
        ProgressData(stage="a", pct=pct, message_key="k")
