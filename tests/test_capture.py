"""What quickset captures from a route function: the statements, and where
each parameter is bound."""

from __future__ import annotations

import typing

import pytest

from quickset.capture import capture
from quickset.errors import NotEligible
from quickset.params import read_params
from quickset.plan import Plan
from quickset.shape import read_shape
from tests import routes
from tests.project.models import Article
from tests.routes import ArticleBrief

INT4_MIN, INT4_MAX = -(2**31), 2**31 - 1


def plan_of(fn, path: str = "/x") -> Plan:
    shape = read_shape(typing.get_type_hints(fn)["return"])
    return capture(fn, read_params(fn, path), shape, max_cases=64)


def bound(statement) -> list[str]:
    """The parameter of each placeholder that is not a constant."""
    return [slot.param for slot in statement.slots if slot.param is not None]


def test_an_int_parameter_gets_one_statement_for_each_range_django_treats_differently() -> None:
    plan = plan_of(routes.list_articles)

    (axis,) = plan.axes
    assert (axis.param, axis.cuts) == ("min_score", (INT4_MIN, INT4_MAX + 1))
    below, inside, above = plan.cases
    # Below the range of the column, Django drops `score >= value`: every row passes.
    assert '"score" >=' not in below.sql and bound(below) == []
    assert '"score" >= %s' in inside.sql and bound(inside) == ["min_score"]
    # Above it, Django knows that no row passes, and sends no query.
    assert above is None


def test_the_plan_picks_the_statement_of_a_request() -> None:
    plan = plan_of(routes.list_articles)
    below, inside, above = plan.cases

    assert plan.statement_for({"min_score": INT4_MIN - 1}) is below
    assert plan.statement_for({"min_score": INT4_MIN}) is inside
    assert plan.statement_for({"min_score": 5}) is inside
    assert plan.statement_for({"min_score": INT4_MAX}) is inside
    assert plan.statement_for({"min_score": INT4_MAX + 1}) is above
    assert inside.bind({"min_score": 5}) == [5]


def test_a_single_object_route_reads_one_row() -> None:
    plan = plan_of(routes.get_article, "/articles/{article_id}")

    assert plan.axes[0].cuts == (-(2**63), 2**63)
    below, inside, above = plan.cases
    assert below is None and above is None
    assert inside.sql.endswith("LIMIT 1") and bound(inside) == ["article_id"]


def test_a_bool_parameter_gets_one_statement_for_each_value() -> None:
    plan = plan_of(routes.by_title)

    (axis,) = plan.axes
    assert axis.param == "published" and axis.size == 2
    unpublished, published = plan.cases
    assert 'NOT "project_article"."published"' in unpublished.sql
    assert 'NOT "project_article"."published"' not in published.sql
    # The bool is in the text of each statement. Only the title is bound.
    assert bound(unpublished) == bound(published) == ["title"]


def test_two_int_parameters_give_a_statement_for_each_pair_of_ranges() -> None:
    plan = plan_of(routes.by_rank)

    assert [axis.param for axis in plan.axes] == ["low", "high"]
    assert len(plan.cases) == 9
    # `rank >= low` with low below every smallint, `rank <= high` with high above: no condition is left.
    everything = plan.statement_for({"low": -40000, "high": 40000})
    assert "WHERE" not in everything.sql
    assert bound(plan.statement_for({"low": 1, "high": 5})) == ["low", "high"]
    assert bound(plan.statement_for({"low": -40000, "high": 5})) == ["high"]
    assert plan.statement_for({"low": 40000, "high": 5}) is None
    assert plan.statement_for({"low": 1, "high": -40000}) is None


def test_a_column_that_cannot_be_negative_has_its_own_ranges() -> None:
    plan = plan_of(routes.fewer_views)

    assert plan.axes[0].cuts == (0, INT4_MAX + 1)
    negative, inside, above = plan.cases
    assert negative is None
    assert bound(inside) == ["views"]
    assert "WHERE" not in above.sql


def test_constants_stay_in_the_statement() -> None:
    plan = plan_of(routes.sync_scores)

    inside = plan.statement_for({"score": 7})
    assert bound(inside) == ["score"]
    assert [slot.value for slot in inside.slots if slot.param is None] == [routes.MIN_PUBLIC_SCORE]
    # Outside the range of the column, only the constant condition is left.
    assert bound(plan.statement_for({"score": 2**40})) == []


def test_a_route_with_no_parameter_has_one_statement() -> None:
    plan = plan_of(routes.brief)

    assert plan.axes == ()
    (statement,) = plan.cases
    assert statement.sql.endswith("LIMIT 20") and statement.slots == ()


def test_columns_are_described_for_the_native_checks() -> None:
    plan = plan_of(routes.list_articles)

    described = {column.name: (column.internal_type, column.nullable) for column in plan.columns}
    assert described["id"] == ("BigAutoField", False)
    assert described["rank"] == ("SmallIntegerField", True)
    assert described["created_at"] == ("DateTimeField", False)
    assert described["published_on"] == ("DateField", True)
    assert all(column.from_field for column in plan.columns)


def test_a_foreign_key_is_read_as_the_type_of_its_target() -> None:
    plan = plan_of(routes.brief)

    author = next(column for column in plan.columns if column.name == "author_id")
    assert (author.internal_type, author.nullable) == ("BigAutoField", True)


def test_a_renamed_field_keeps_both_of_its_names() -> None:
    plan = plan_of(routes.renamed)

    assert [(column.name, column.wire_name) for column in plan.columns] == [
        ("id", "id"),
        ("author_id", "authorId"),
        ("published_on", "publishedOn"),
    ]


def test_an_annotation_counts_as_nullable() -> None:
    plan = plan_of(routes.counted)

    doubled = next(column for column in plan.columns if column.name == "doubled")
    assert (doubled.from_field, doubled.nullable) == (False, True)


@pytest.mark.parametrize(
    "case",
    [case for case in routes.ROUTES if case.best < routes.Tier.PLAN],
    ids=lambda case: case.fn.__name__,
)
def test_a_route_that_cannot_be_captured_says_why(case: routes.RouteCase) -> None:
    with pytest.raises(NotEligible) as refused:
        plan_of(case.fn, case.path)
    assert refused.value.reason.code == case.blocked_by


def on_a_date(day: int = 1) -> list[ArticleBrief]:
    return Article.objects.filter(created_at__day=day).order_by("id")


def test_a_statement_that_depends_on_the_active_time_zone_is_refused() -> None:
    """Django writes the name of the active time zone into a date lookup on a datetime."""
    with pytest.raises(NotEligible) as refused:
        plan_of(on_a_date)
    assert refused.value.reason.code == "time-zone"


def too_many(a: bool, b: bool, c: bool, d: bool, e: bool, f: bool, g: bool) -> list[ArticleBrief]:
    return Article.objects.filter(
        published=a, rank__isnull=b, author__isnull=c, published_on__isnull=d, rating__isnull=e
    ).exclude(published=f, rank__isnull=g)


def test_the_number_of_statements_of_a_route_is_limited() -> None:
    with pytest.raises(NotEligible) as refused:
        plan_of(too_many)
    assert refused.value.reason.code == "too-many-cases"
