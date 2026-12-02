"""`manage.py quickset check` reports each route as the server would serve it."""

from __future__ import annotations

import io

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings

from tests.conftest import native_available


def check(*arguments: str) -> str:
    """Run the command on the small API of `tests/project/api.py`."""
    out = io.StringIO()
    with override_settings(BOLT_API=["tests.project.api:api"]):
        call_command("quickset", "check", *arguments, stdout=out)
    return out.getvalue()


def test_check_lists_each_route_with_its_tier_and_the_reason() -> None:
    report = check()

    assert "GET /check/search" in report and "orm" in report
    assert "not plan: the query uses a value that is computed from a parameter" in report
    assert "tests.routes.list_articles" in report
    if native_available():
        assert "not native: the column 'price' is a DecimalField" in report
        assert "Note: a native route is not in the access log" in report


def test_check_can_fail_a_build_when_a_route_falls_back() -> None:
    with pytest.raises(CommandError, match="1 route\\(s\\) below the plan tier: GET /check/search"):
        check("--fail-under", "plan")
