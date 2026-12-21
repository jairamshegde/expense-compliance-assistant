"""The client's address, for the per-address login limits.

Behind a proxy, every request comes from the proxy, and the client's address is in
X-Forwarded-For. A client can write its own entries at the left of that header, so only the
entries the trusted proxies appended count: the address `trusted_hops` places from the right.
"""

from starlette.requests import Request


def client_ip(request: Request, trusted_hops: int) -> str:
    """The client's address. With no trusted proxy, or a header shorter than the proxy chain,
    the connecting peer's address."""
    peer = request.client.host if request.client else "unknown"
    if trusted_hops <= 0:
        return peer
    # A proxy may add its own header line instead of extending the client's: read every line.
    header = ",".join(request.headers.getlist("x-forwarded-for"))
    entries = [entry.strip() for entry in header.split(",") if entry.strip()]
    if len(entries) < trusted_hops:
        return peer
    return entries[-trusted_hops]
