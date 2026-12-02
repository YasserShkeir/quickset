"""`manage.py quickset check`: show how each route is served, and why."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from quickset.api import NATIVE_NOTE, Route, all_routes
from quickset.bolt_compat import load_project_apis
from quickset.tiers import Tier


class Command(BaseCommand):
    help = (
        "Show the tier that serves each quickset route, and what keeps a route off the next tier. "
        "With --fail-under, exit with status 1 when a route is below a tier, for use in CI."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("action", choices=["check"], help="check: list the routes and their tiers")
        parser.add_argument(
            "--fail-under",
            choices=[str(tier) for tier in Tier],
            help="exit with status 1 if a route is served by a lower tier than this one",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        load_project_apis()
        routes = sorted(all_routes(), key=lambda route: route.path)
        if not routes:
            self.stdout.write("No quickset route is declared.")
            return
        for route in routes:
            self.stdout.write(describe(route))
        if any(route.tier is Tier.NATIVE for route in routes):
            self.stdout.write(f"\nNote: {NATIVE_NOTE}.")

        floor = options["fail_under"]
        if floor is not None:
            below = [route for route in routes if route.tier < Tier.parse(floor)]
            if below:
                names = ", ".join(route.name for route in below)
                raise CommandError(f"{len(below)} route(s) below the {floor} tier: {names}")


def describe(route: Route) -> str:
    """Return the lines of one route: its tier, its function, and what holds it back."""
    function = f"{route.fn.__module__}.{route.fn.__qualname__}"
    lines = [f"{route.name:<40} {route.tier!s:<7} {function}"]
    if route.tier < route.ceiling:
        lines += [f"    not {Tier(route.tier + 1)}: {reason}" for reason in route.reasons[-1:]]
    return "\n".join(lines)
