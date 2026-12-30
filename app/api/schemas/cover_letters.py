from typing import Literal

from pydantic import BaseModel, Field


class CoverLetterOptionsRequest(BaseModel):
    tone: str  # "formal" | "conversational"
    length: str  # "short" | "standard"


class CoverLetterEditRequest(BaseModel):
    text: str = Field(max_length=20_000)  # user-edited plain-text cover letter draft


class CoverLetterOrderRequest(BaseModel):
    tone: Literal["formal", "conversational"]
    length: Literal["short", "standard"]
    quoted_price: int


class CoverLetterConfirmRequest(BaseModel):
    ids: list[str] = Field(max_length=200)
