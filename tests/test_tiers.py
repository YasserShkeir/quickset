"""Which tier quickset picks for a route, and what it reports about the choice."""

from __future__ import annotations

import msgspec
import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings
from django_bolt import BoltAPI

from quickset import Quickset, RouteDefinitionError, Tier, TierRequirementError, all_routes, conf
from tests import routes
from tests.project.models import Article


class Brief(msgspec.Struct):
    id: int
    title: str


class Nested(msgspec.Struct):
    id: int
    brief: Brief


@pytest.mark.parametrize("position", range(len(routes.ROUTES)), ids=[case.path for case in routes.ROUTES])
def test_each_route_reaches_the_tier_that_its_function_allows(
    quicksets: dict[Tier, Quickset], position: int
) -> None:
    ceiling = max(quicksets)
    case, route = routes.ROUTES[position], quicksets[ceiling].routes[position]

    assert route.tier == min(case.best, ceiling)
    if case.best < ceiling:
        # The route says what keeps it off the next tier.
        assert route.reasons[-1].code == case.blocked_by
    else:
        assert route.reasons == ()


def test_a_ceiling_of_orm_captures_nothing(quicksets: dict[Tier, Quickset]) -> None:
    assert all(route.tier is Tier.ORM and route.plan is None for route in quicksets[Tier.ORM].routes)


def test_the_decorator_returns_the_function_unchanged() -> None:
    def articles() -> list[Brief]:
        return Article.objects.order_by("id")

    assert Quickset(BoltAPI()).get("/articles")(articles) is articles


def test_the_default_ceiling_is_the_plan_tier() -> None:
    quickset = Quickset(BoltAPI())

    @quickset.get("/articles")
    def articles() -> list[Brief]:
        return Article.objects.order_by("id")

    assert (quickset.routes[0].tier, quickset.routes[0].ceiling) == (Tier.PLAN, Tier.PLAN)


@override_settings(QUICKSET={"TIER": "orm"})
def test_the_setting_lowers_the_ceiling_of_every_route() -> None:
    quickset = Quickset(BoltAPI())

    @quickset.get("/articles")
    def articles() -> list[Brief]:
        return Article.objects.order_by("id")

    assert quickset.routes[0].tier is Tier.ORM


@override_settings(QUICKSET={"TEIR": "orm"})
def test_a_misspelled_setting_is_an_error() -> None:
    with pytest.raises(ImproperlyConfigured, match="TEIR"):
        conf.get("TIER")


def test_require_stops_startup_when_the_route_falls_back() -> None:
    quickset = Quickset(BoltAPI())

    with pytest.raises(TierRequirementError, match="requires the plan tier and reached the orm tier"):

        @quickset.get("/search", require="plan")
        def search(q: str) -> list[Brief]:
            return Article.objects.filter(title__icontains=q)

    assert quickset.routes == []


def test_require_above_the_ceiling_is_a_mistake_in_the_declaration() -> None:
    def articles() -> list[Brief]:
        return Article.objects.order_by("id")

    with pytest.raises(RouteDefinitionError, match="above the highest allowed tier"):
        Quickset(BoltAPI(), tier="orm").get("/articles", require="plan")(articles)


def no_annotation():
    return Article.objects.all()


def not_a_struct() -> list[dict]:
    return Article.objects.all()


def nested_single() -> Nested:
    return Article.objects.all()


@pytest.mark.parametrize(
    ("fn", "message"),
    [
        (no_annotation, "has no return annotation"),
        (not_a_struct, "returns list\\[Struct\\] or Struct"),
        (nested_single, "single-object route needs a Struct with no nested Struct"),
    ],
)
def test_a_route_that_no_tier_can_serve_is_refused_when_declared(fn, message: str) -> None:
    with pytest.raises(RouteDefinitionError, match=message):
        Quickset(BoltAPI()).get("/x")(fn)


def test_an_unknown_tier_name_lists_the_tiers() -> None:
    with pytest.raises(ValueError, match="'orm', 'plan', 'native'"):
        Quickset(BoltAPI(), tier="fast")


def test_declared_routes_can_be_listed(quicksets: dict[Tier, Quickset]) -> None:
    listed = list(all_routes())
    assert all(route in listed for quickset in quicksets.values() for route in quickset.routes)


def test_with_reads_on_the_event_loop_the_plan_tier_reads_there_too(clients, monkeypatch) -> None:
    """`make test-released-loop`: the statement of a plan goes out on Django-Bolt's event loop."""
    if not settings.BOLT_ASYNC_ORM_ON_LOOP:
        pytest.skip("BOLT_ASYNC_ORM_ON_LOOP is off in this run")
    from django_bolt import async_orm

    ran_on_loop = []
    fetch = async_orm.fetch

    async def watched(alias, sql, args):
        rows = await fetch(alias, sql, args)
        ran_on_loop.append(rows is not None)
        return rows

    monkeypatch.setattr(async_orm, "fetch", watched)
    response = clients[Tier.PLAN].get("/articles?min_score=5")

    assert response.status_code == 200
    assert ran_on_loop == [True]
