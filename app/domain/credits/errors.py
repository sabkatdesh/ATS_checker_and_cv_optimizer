"""Credit errors. Adapters map database codes to these; the API maps them to responses."""


class InsufficientCredits(Exception):
    def __init__(self, required: int | None) -> None:
        super().__init__("insufficient credits")
        self.required = required


class CreditsRejected(Exception):
    """The ledger refused an operation. `code` is the stable database message code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class AlreadySettled(Exception):
    """The reservation was settled before; the first settlement wins."""


class DailyLimitReached(Exception):
    def __init__(self, limit: int, retry_after_s: int) -> None:
        super().__init__("daily generation limit reached")
        self.limit = limit
        self.retry_after_s = retry_after_s


class UnknownTemplate(Exception):
    """The requested template does not exist or is not active."""

    def __init__(self, template_id: str) -> None:
        super().__init__("unknown template")
        self.template_id = template_id


class UnknownTier(Exception):
    def __init__(self, tier: str) -> None:
        super().__init__(f"unknown pricing tier {tier!r}")
        self.tier = tier
