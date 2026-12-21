"""The client address behind a proxy: a fixed number of trusted hops from the right."""

from starlette.requests import Request

from expense_compliance.auth.client_ip import client_ip

PEER = "10.0.0.9"


def request(*forwarded: str) -> Request:
    headers = [(b"x-forwarded-for", line.encode()) for line in forwarded]
    return Request({"type": "http", "headers": headers, "client": (PEER, 1)})


def test_no_trusted_hops_uses_the_peer() -> None:
    assert client_ip(request("6.6.6.6"), 0) == PEER


def test_one_hop_takes_the_entry_the_proxy_added() -> None:
    assert client_ip(request("6.6.6.6, 5.5.5.5"), 1) == "5.5.5.5"


def test_spoofed_leftmost_is_ignored() -> None:
    assert client_ip(request("1.1.1.1, 2.2.2.2, 5.5.5.5"), 1) == "5.5.5.5"


def test_short_or_missing_header_uses_the_peer() -> None:
    assert client_ip(request("5.5.5.5"), 2) == PEER
    assert client_ip(request(), 1) == PEER


def test_blank_entries_are_skipped() -> None:
    assert client_ip(request("5.5.5.5, "), 1) == "5.5.5.5"


def test_a_proxy_header_line_after_the_clients_counts() -> None:
    # The client sends its own header line; the proxy adds a second one instead of extending it.
    assert client_ip(request("6.6.6.6", "5.5.5.5"), 1) == "5.5.5.5"


def test_behind_cloudflare_and_render_two_hops_take_cloudflares_entry() -> None:
    # Client's own entry, then the address Cloudflare saw, then Cloudflare's own address,
    # appended by Render's load balancer.
    assert client_ip(request("203.0.113.7, 49.36.10.20, 172.70.1.1"), 2) == "49.36.10.20"
