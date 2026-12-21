from starlette.requests import HTTPConnection


def client_ip(request: HTTPConnection, hops: int, header: str | None) -> str:
    """The configured edge header, else the Nth X-Forwarded-For entry from the right, else
    the socket peer. Entries further left than the trusted hops can be forged by the client."""
    peer = request.client.host if request.client else "unknown"
    if header:
        value = request.headers.get(header, "").split(",")[0].strip()
        if value:
            return value
    if hops > 0:
        parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",")]
        parts = [p for p in parts if p]
        if len(parts) >= hops:
            return parts[-hops]
    return peer
