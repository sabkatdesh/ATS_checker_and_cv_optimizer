"""What a generation run needs from a session row, and what a paused run's state means.

The run itself is the worker's (`app.pipeline.runner.JobRunner`)."""

from app.container import Container
from app.pipeline.state import RunOptions
from app.ports.pipeline import JsonDict
from app.services.evidence import jd_fields

AWAIT_ANSWERS = "await_answers"
AWAIT_COVER_LETTER = "cover_letter_options"
# cv_sessions.awaiting_kind values (E5)
QUESTIONS = "questions"
COVER_LETTER_OPTIONS = "cover_letter_options"
_TONES = ("formal", "conversational")
_LENGTHS = ("short", "standard")


DEEP_PASSES = 3  # deep tailoring: one rewrite pass beyond the usual limit


def _options(
    c: Container, cover_letter: bool, tone: str | None, length: str | None, deep: bool
) -> RunOptions:
    """Unknown tone/length values become None, so the run pauses to ask for them."""
    return RunOptions.model_validate(
        {
            "cover_letter": bool(cover_letter),
            "cover_letter_tone": tone if tone in _TONES else None,
            "cover_letter_length": length if length in _LENGTHS else None,
            "max_passes": DEEP_PASSES if deep else c.settings.pipeline.max_passes,
        }
    )


def pause_of(state: JsonDict) -> tuple[str, JsonDict] | None:
    """The awaiting kind and session fields of a paused run's state; None when it finished."""
    next_nodes = state.get("next", [])
    values = state.get("values", {})
    if AWAIT_ANSWERS in next_nodes:
        eligibility = values.get("eligibility")
        return QUESTIONS, {
            **jd_fields(values),
            "jd_domain": values.get("domain"),
            "score_breakdown": {
                "eligibility_score": eligibility.score if eligibility else None,
                "gaps": [q.text for q in values.get("questions", [])],
            },
        }
    if AWAIT_COVER_LETTER in next_nodes:
        return COVER_LETTER_OPTIONS, jd_fields(values)
    return None


def run_options(c: Container, options: JsonDict) -> RunOptions:
    """RunOptions from a session row's `options`."""
    return _options(
        c,
        bool(options.get("cover_letter")),
        options.get("cover_letter_tone"),
        options.get("cover_letter_length"),
        bool(options.get("deep_tailoring")),
    )
