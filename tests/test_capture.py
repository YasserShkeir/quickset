"""What quickset captures from a route function: the statements, and where
each parameter is bound."""

from __future__ import annotations

import typing
from collections.abc import Iterator

import pytest
from django.contrib.postgres.search import SearchQuery, SearchVector
from django.db import connections
from django.db.models import CharField, Lookup
from django.test.utils import register_lookup

from quickset.capture import _MARKS, _str_samples, capture
from quickset.errors import NotEligible
from quickset.params import read_params
from quickset.plan import Plan
from quickset.shape import read_shape
from tests import routes
from tests.project.models import Article
from tests.routes import ArticleBrief

try:
    from django.contrib.postgres.search import Lexeme
except ImportError:  # Django 5.2 has no Lexeme
    Lexeme = None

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


# -- values that Django treats in a way of its own --------------------------------


def test_the_sample_strings_show_a_value_that_is_derived_from_them() -> None:
    for position in range(3):
        first, second = _str_samples(position)
        # The characters that an escape or a normaliser changes are in both.
        assert all(mark in first and mark in second for mark in _MARKS)
        assert first != first.strip() and second != second.strip()
        # A part of the string, or its length, is never the same in the two runs.
        assert len(first) != len(second)
        assert all(a != b for a, b in zip(first, second, strict=False))
        assert all(a != b for a, b in zip(reversed(first), reversed(second), strict=False))
    assert _str_samples(0) != _str_samples(1)


@pytest.fixture
def sqlite() -> Iterator[str]:
    """A second database that is only compiled against. On SQLite, `iexact` is a LIKE."""
    databases = connections.settings
    databases["sqlite"] = {
        **databases["default"],
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
        "HOST": "",
        "PORT": "",
        "USER": "",
        "PASSWORD": "",
        "OPTIONS": {},
    }
    try:
        yield "sqlite"
    finally:
        del databases["sqlite"]
        if hasattr(connections._connections, "sqlite"):
            delattr(connections._connections, "sqlite")


def any_case_on_sqlite(title: str) -> list[ArticleBrief]:
    return Article.objects.using("sqlite").filter(title__iexact=title)


def any_case(title: str) -> list[ArticleBrief]:
    return Article.objects.filter(title__iexact=title)


def test_a_value_that_django_escapes_is_refused(sqlite: str) -> None:
    # Django escapes %, _ and \ in the value of a LIKE. A sample without them
    # comes out unchanged, and the placeholder would pass for the parameter.
    with pytest.raises(NotEligible) as refused:
        plan_of(any_case_on_sqlite)
    assert refused.value.reason.code == "derived-value"


def test_a_value_that_django_binds_as_it_is_is_captured() -> None:
    # On PostgreSQL the same lookup compares with UPPER(), and nothing is escaped.
    (statement,) = plan_of(any_case).cases
    assert "UPPER(%s)" in statement.sql and bound(statement) == ["title"]
    assert statement.bind({"title": "50%_off\\"}) == ["50%_off\\"]


class SameOrNull(Lookup):
    """A lookup that reads the empty string as NULL, as Django does on Oracle."""

    lookup_name = "same_or_null"

    def as_sql(self, compiler: typing.Any, connection: typing.Any) -> tuple[str, list[typing.Any]]:
        lhs, lhs_params = self.process_lhs(compiler, connection)
        if self.rhs == "":
            return f"{lhs} IS NULL", list(lhs_params)
        rhs, rhs_params = self.process_rhs(compiler, connection)
        return f"{lhs} = {rhs}", [*lhs_params, *rhs_params]


def empty_is_null(title: str) -> list[ArticleBrief]:
    return Article.objects.filter(title__same_or_null=title)


def test_a_statement_that_changes_for_the_empty_string_is_refused() -> None:
    with register_lookup(CharField, SameOrNull), pytest.raises(NotEligible) as refused:
        plan_of(empty_is_null)
    assert refused.value.reason.code == "value-dependent-sql"


# -- PostgreSQL full-text search ---------------------------------------------------


def plain_search(term: str) -> list[ArticleBrief]:
    return Article.objects.annotate(search=SearchVector("title")).filter(search=SearchQuery(term))


def test_a_plain_search_query_binds_the_term_as_it_is() -> None:
    (statement,) = plan_of(plain_search).cases
    assert "plainto_tsquery(%s)" in statement.sql and bound(statement) == ["term"]
    assert statement.bind({"term": "it's 50% off"}) == ["", "it's 50% off"]


needs_lexeme = pytest.mark.skipif(Lexeme is None, reason="Lexeme is in Django 6.0 and later")


def lexeme_search(term: str) -> list[ArticleBrief]:
    return Article.objects.annotate(search=SearchVector("title")).filter(search=SearchQuery(Lexeme(term)))


@needs_lexeme
def test_django_binds_a_string_that_it_builds_from_lexemes() -> None:
    # One placeholder holds a string that Lexeme.as_sql() made in Python: each
    # term quoted, its special characters turned into spaces.
    queryset = Article.objects.annotate(search=SearchVector("title")).filter(
        search=SearchQuery(Lexeme("cat") | Lexeme("it's"))
    )
    _, params = queryset.values("id").query.sql_with_params()
    assert params[-1] == "('cat' | 'it s')"


@needs_lexeme
def test_a_lexeme_is_refused() -> None:
    # The bound value is never the term itself, and Lexeme("") raises. So the
    # route stays with Django, whichever of the two is seen first.
    with pytest.raises(NotEligible) as refused:
        plan_of(lexeme_search)
    assert refused.value.reason.code in {"capture-failed", "derived-value"}
