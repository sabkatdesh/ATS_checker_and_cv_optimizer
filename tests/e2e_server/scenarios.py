"""The fake model, steered by a marker in what it is sent: [e2e:slow], [e2e:llm-fails],
[e2e:unsupported], [e2e:long]. Without one it answers with the canned replies."""

import asyncio
import json
from typing import Any

from app.adapters.llm._base import RawCompletion, WireRequest
from app.adapters.llm.fake import FakeTransport
from app.ports.llm import CancelToken
from app.ports.llm_errors import LLMBadRequest

UNSUPPORTED = "Cut infrastructure costs by 87% in one quarter."
UNBROKEN_TITLE = "Seniorplatformengineer" * 4


def _marked(wire: WireRequest, name: str) -> bool:
    marker = f"[e2e:{name}]"
    return marker in wire.system or any(marker in m.content for m in wire.messages)


class ScenarioTransport(FakeTransport):
    async def send(self, wire: WireRequest, cancel: CancelToken) -> RawCompletion:
        if _marked(wire, "slow"):
            await asyncio.sleep(2.5)
        if _marked(wire, "llm-fails"):
            raise LLMBadRequest("scripted failure", provider="fake")
        done = await super().send(wire, cancel)
        if _marked(wire, "unsupported"):
            done = _add_claim(done)
        if _marked(wire, "long"):
            done = _long_title(done)
        return done


def _long_title(done: RawCompletion) -> RawCompletion:
    """An 80-character job title with no place to break."""
    try:
        data: dict[str, Any] = json.loads(done.text)
    except ValueError:
        return done
    if not isinstance(data, dict) or "job_title" not in data:
        return done
    data["job_title"] = UNBROKEN_TITLE[:80]
    return RawCompletion(json.dumps(data), done.stop, done.raw_stop_reason, done.usage)


def _add_claim(done: RawCompletion) -> RawCompletion:
    """Put a number nobody gave into the first job of a rewrite."""
    try:
        data: dict[str, Any] = json.loads(done.text)
        jobs = data["work_experience"]
        jobs[0]["responsibilities"] = [*jobs[0].get("responsibilities", []), UNSUPPORTED]
    except (ValueError, KeyError, IndexError, TypeError):
        return done
    return RawCompletion(json.dumps(data), done.stop, done.raw_stop_reason, done.usage)
