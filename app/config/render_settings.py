"""Preview and template-switch rendering (env prefix RENDER__)."""

from pydantic import BaseModel


class RenderSettings(BaseModel):
    api_pool_size: int = 1  # warm render processes inside the API; 0 renders in the request
    max_waiting: int = 4  # renders queued behind the pool before a request gets 503
    timeout_s: int = 30
