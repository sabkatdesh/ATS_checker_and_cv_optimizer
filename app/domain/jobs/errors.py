"""Job-start refusals. Adapters raise them inside the start transaction; the API maps them."""


class ConcurrencyLimited(Exception):  # noqa: N818 - the name is part of the start contract
    """The user already has `limit` queued, running or cancelling generations."""

    def __init__(self, limit: int, retry_after_s: int) -> None:
        super().__init__("concurrency limit reached")
        self.limit = limit
        self.retry_after_s = retry_after_s


class CreationRateLimited(Exception):  # noqa: N818 - the name is part of the start contract
    """The user created `limit` jobs in the last hour; the oldest leaves the window then."""

    def __init__(self, limit: int, retry_after_s: int) -> None:
        super().__init__("job creation rate limit reached")
        self.limit = limit
        self.retry_after_s = retry_after_s
