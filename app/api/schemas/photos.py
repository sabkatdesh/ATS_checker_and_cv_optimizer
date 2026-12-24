from pydantic import BaseModel


class PhotoResponse(BaseModel):
    photo_id: str
    width: int
    height: int
    url: str
