from pydantic import BaseModel, Field


class JdCheckRequest(BaseModel):
    text: str = Field(max_length=100_000)


class JdCheckResponse(BaseModel):
    valid: bool
    reason: str | None
    message: str | None
    chars: int
    unusual_instructions: bool


class JdExtractResponse(BaseModel):
    text: str
    source: str
    chars: int
