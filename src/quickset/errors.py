"""Exceptions and the reasons that quickset reports."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Reason:
    """Why a route did not reach a tier.

    ``code`` is a stable identifier for tests and tools. ``message`` is the
    sentence shown to a person, for example by ``manage.py quickset check``.
    """

    code: str
    message: str

    def __str__(self) -> str:
        return self.message


class QuicksetError(Exception):
    """Base class of every error that quickset raises."""


class RouteDefinitionError(QuicksetError):
    """The route cannot be registered at all, on any tier.

    Raised when the route is declared, so the mistake stops startup instead
    of producing a route that fails on each request.
    """


class NotEligible(QuicksetError):
    """The route cannot use a tier. It stays on a lower tier.

    This is the normal way down: quickset catches it, records ``reason`` and
    registers the route on the next tier.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.reason = Reason(code, message)


class TierRequirementError(QuicksetError):
    """A route asked for a minimum tier with ``require=`` and did not reach it."""
