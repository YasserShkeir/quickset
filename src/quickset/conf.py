"""The settings of quickset: the ``QUICKSET`` dict of the Django settings.

.. code-block:: python

    QUICKSET = {
        "TIER": "plan",  # the highest tier a route may use: "orm", "plan" or "native"
    }
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

DEFAULTS: dict[str, Any] = {
    # The highest tier that a route may use, unless the route or the Quickset
    # object says otherwise. "native" is opt-in: a native route is not in the
    # access log or the OpenAPI document of Django-Bolt.
    "TIER": "plan",
    # The most statements that one route may have. See quickset.plan.
    "MAX_CASES": 64,
    # The native executor: connections to each database, in each server process.
    "NATIVE_POOL_SIZE": 8,
    # The native executor: the threads that run its queries, in each server process.
    "NATIVE_WORKER_THREADS": 2,
    # The native executor: keep each statement prepared on its connections.
    # None follows DISABLE_SERVER_SIDE_CURSORS of the database: Django asks for
    # that setting behind a pooler in transaction mode (PgBouncer), where a
    # named statement does not survive. Then each query is an unnamed statement.
    "NATIVE_PREPARED_STATEMENTS": None,
    # Allow native routes when the project has connection_created receivers.
    # A receiver can set session state that the native connections do not get.
    "NATIVE_ALLOW_CONNECTION_RECEIVERS": False,
}


def get(name: str) -> Any:
    """Return one quickset setting, or its default."""
    configured = getattr(settings, "QUICKSET", {})
    unknown = set(configured) - set(DEFAULTS)
    if unknown:
        raise ImproperlyConfigured(
            f"Unknown key in the QUICKSET setting: {', '.join(sorted(unknown))}. "
            f"The keys are: {', '.join(sorted(DEFAULTS))}."
        )
    return configured.get(name, DEFAULTS[name])
