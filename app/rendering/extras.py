"""CV content that is not part of the AI-written CV: shown on the page, never sent to the LLM."""

from pydantic import BaseModel, ConfigDict, Field

_SHORT = 120


class PersonalDetails(BaseModel):
    """The fields BD employers expect. Religion, NID, blood group and gender are not accepted."""

    model_config = ConfigDict(extra="forbid")

    dob: str | None = Field(default=None, max_length=_SHORT)
    nationality: str | None = Field(default=None, max_length=_SHORT)
    father: str | None = Field(default=None, max_length=_SHORT)
    mother: str | None = Field(default=None, max_length=_SHORT)
    marital: str | None = Field(default=None, max_length=_SHORT)
    address: str | None = Field(default=None, max_length=240)


class GrantEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(max_length=200)
    funder: str | None = Field(default=None, max_length=_SHORT)
    amount: str | None = Field(default=None, max_length=60)
    year: str | None = Field(default=None, max_length=40)


class TeachingEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course: str = Field(max_length=200)
    institution: str | None = Field(default=None, max_length=_SHORT)
    term: str | None = Field(default=None, max_length=60)


class RenderExtras(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name_bn: str | None = Field(default=None, max_length=_SHORT)
    headline: str | None = Field(default=None, max_length=_SHORT)
    personal_details: PersonalDetails | None = None
    grants: list[GrantEntry] = Field(default_factory=list, max_length=20)
    teaching: list[TeachingEntry] = Field(default_factory=list, max_length=30)


def extras_from_profile(profile: dict[str, object] | None) -> RenderExtras | None:
    """The saved render extras of a profile, or None when absent or no longer valid."""
    raw = (profile or {}).get("render_extras")
    if not isinstance(raw, dict):
        return None
    try:
        return RenderExtras.model_validate(raw)
    except ValueError:
        return None
