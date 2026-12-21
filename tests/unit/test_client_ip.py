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


def test_on_render_three_hops_take_the_address_cloudflare_saw() -> None:
    # The chain seen on Render: the client's own entry, the address Cloudflare saw, then one
    # entry from each of the two proxies after Cloudflare.
    forwarded = "203.0.113.7, 49.36.10.20, 10.1.2.3, 172.70.1.1"
    assert client_ip(request(forwarded), 3) == "49.36.10.20"
    assert client_ip(request("49.36.10.20, 10.1.2.3, 172.70.1.1"), 3) == "49.36.10.20"
