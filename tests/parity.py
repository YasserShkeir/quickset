"""Compare the response of one request across the tiers.

The ORM tier is the reference: it is Django-Bolt serving the function with
Django building the query. Every other tier must give the same status, the
same content type and the same bytes.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from quickset import Tier

Fingerprint = tuple[int, str | None, bytes]


def fingerprint(response: Any) -> Fingerprint:
    return response.status_code, response.headers.get("content-type"), response.content


def reference(clients: Mapping[Tier, Any], url: str, method: str = "GET") -> Fingerprint:
    return fingerprint(clients[Tier.ORM].request(method, url))


def assert_same_response(clients: Mapping[Tier, Any], url: str, method: str = "GET") -> Fingerprint:
    """Send one request to every tier. Return the response of the ORM tier."""
    expected = reference(clients, url, method)
    for tier, client in clients.items():
        if tier is Tier.ORM:
            continue
        got = fingerprint(client.request(method, url))
        assert got == expected, f"the {tier} tier differs from the ORM tier for {method} {url}"
    return expected
