"""The purity check: what a route function may do and still be captured.

Each refused function here would give a wrong answer with no error if its
SQL were captured once.
"""

from __future__ import annotations

import datetime
import functools
import threading
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.db import connection, models
from django.db.models import Count, F, Q, Value
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce, Lower, Now
from django.utils import timezone
from django.utils.functional import lazy

from quickset.errors import NotEligible
from quickset.purity import check_pure
from tests.project.models import Article, Note

PAGE_SIZE = 10
STATUSES = ("draft", "live")
SINCE = datetime.date(2024, 1, 1)
MUTABLE = ["draft"]
ONLY_LIVE = Q(published=True)
BASE = Article.objects.filter(published=True)


def current_tenant() -> int:
    return 1


# -- accepted -----------------------------------------------------------------


def chain(min_score: int = 0):
    return Article.objects.filter(published=True, score__gte=min_score).order_by("-id")


async def async_chain(slug: str):
    return Article.objects.filter(slug=slug)


def expressions(score: int):
    return Article.objects.annotate(n=Count("author"), lower=Lower("title")).filter(
        Q(score=score) | ~Q(rank=F("score") + 1), created_at__lte=Now()
    )


def constants():
    return Article.objects.filter(title__in=STATUSES, published_on__gte=SINCE, score__lt=settings.DEBUG)[
        :PAGE_SIZE
    ]


def local_names(score: int):
    base = Article.objects.filter(published=True)
    wanted = Q(score=score) & ONLY_LIVE
    return base.filter(wanted).order_by("id")[5:10]


def through_modules(score: int):
    return Article.objects.filter(models.Q(score=score)).annotate(one=Value(1))


def pure_constructors():
    return Article.objects.filter(
        created_at__gte=Now() - datetime.timedelta(days=7), published_on=datetime.date(2024, 1, 1)
    )


def module_level_queryset(score: int):
    return BASE.filter(score=score)


def stock_named_manager():
    return Note.objects.all()


def expression_with_a_parameter(step: int):
    # Django gets `step` itself, as an operand of an ORM expression.
    return Article.objects.filter(rank__gte=F("score") + step).annotate(more=Value(step))


def arithmetic_on_constants():
    return Article.objects.all()[: PAGE_SIZE * 2]


class Level(models.IntegerChoices):
    LOW = 1


class Limits:
    TOP = 9


FROZEN = Q(id__in=(1, 2)) & ~Q(title=Lower("slug")) | Q(rank=F("score") + 1)


def constants_of_classes():
    return Article.objects.filter(FROZEN, score=Limits.TOP, rank=Level.LOW).exclude(rank=Level.LOW.value)


@pytest.mark.parametrize(
    ("fn", "params"),
    [
        (constants_of_classes, []),
        (chain, ["min_score"]),
        (async_chain, ["slug"]),
        (expressions, ["score"]),
        (constants, []),
        (local_names, ["score"]),
        (through_modules, ["score"]),
        (pure_constructors, []),
        (module_level_queryset, ["score"]),
        (stock_named_manager, []),
        (expression_with_a_parameter, ["step"]),
        (arithmetic_on_constants, []),
    ],
)
def test_a_function_that_only_builds_a_queryset_is_accepted(fn, params: list[str]) -> None:
    check_pure(fn, params)


# -- refused ------------------------------------------------------------------


def reads_the_clock():
    return Article.objects.filter(published_on=datetime.date.today())


def reads_django_clock():
    return Article.objects.filter(created_at__lte=timezone.now())


def reads_request_state():
    return Article.objects.filter(author_id=current_tenant())


def custom_manager():
    return Note.recent.all()


def branches(score: int):
    if score > 10:
        return Article.objects.filter(score=score)
    return Article.objects.all()


def conditional_expression(score: int):
    return Article.objects.filter(score=score if score else 0)


def compares(score: int):
    return Article.objects.filter(published=score == 7)


def boolean_operator(title: str):
    return Article.objects.filter(title=title or "plain")


def formats(title: str):
    return Article.objects.filter(title=f"{title}!")


def method_on_a_parameter(title: str):
    return Article.objects.filter(title=title.lower())


def sends_a_query(article_id: int):
    return Article.objects.filter(id=article_id).first()


def indexes_a_queryset():
    return Article.objects.order_by("id")[0]


def comprehension():
    return Article.objects.filter(id__in=[n for n in range(3)])  # noqa: C416


def mutable_global():
    return Article.objects.filter(title__in=MUTABLE)


async def awaits(article_id: int):
    return await Article.objects.aget(id=article_id)


def loops():
    queryset = Article.objects.all()
    for status in STATUSES:
        queryset = queryset.exclude(title=status)
    return queryset


def calls_a_builtin(score: int):
    return Article.objects.filter(score=abs(score))


def arithmetic_on_a_parameter(score: int):
    # 0 % 7 and 32767 % 7 are both 0: two samples can hide that the value changes.
    return Article.objects.filter(score__gte=score % 7)


def negates_a_parameter(score: int):
    return Article.objects.filter(score__gte=-score)


def arithmetic_on_a_local_name(score: int):
    wanted = score
    return Article.objects.filter(score__gte=wanted * 2)


def builds_a_value_from_a_parameter(year: int):
    return Article.objects.filter(published_on__gte=datetime.date(year, 1, 1))


def json_key(key: str):
    # Django reads the key "0" as an index, and binds a number for it.
    return Article.objects.annotate(v=KeyTextTransform(key, "extra")).filter(v__isnull=False)


def json_key_through_a_local_name(key: str):
    wanted = [key]
    return Article.objects.annotate(v=Lower(Coalesce(*wanted, "title")))


def method_of_an_expression(score: int):
    return Article.objects.annotate(v=F("score").bitand(score))


THREAD = threading.local()
THREAD.tenant = "acme"
REQUEST = SimpleNamespace(tenant="acme", articles=Article.objects.filter(title="acme"))


def thread_local():
    return Article.objects.filter(title=THREAD.tenant)


def on_the_connection():
    return Article.objects.filter(title=connection.alias)


def on_an_object():
    return Article.objects.filter(title=REQUEST.tenant)


def queryset_on_an_object():
    return REQUEST.articles.order_by("id")


class Computed(type):
    @property
    def tenant(cls) -> str:
        return "acme"


class Config(metaclass=Computed):
    pass


def computed_by_a_class():
    return Article.objects.filter(title=Config.tenant)


TODAY = Q(published_on=lazy(datetime.date.today, datetime.date)())
IN_MUTABLE = Q(title__in=MUTABLE)
NESTED = Q(rank=1) | Q(title=Lower(Value(lazy(str, str)())))


def lazy_in_q():
    return Article.objects.filter(TODAY)


def list_in_q():
    return Article.objects.filter(IN_MUTABLE)


def lazy_deep_in_q():
    return Article.objects.filter(NESTED)


@pytest.mark.parametrize(
    ("fn", "params", "mentions"),
    [
        (json_key, ["key"], "KeyTextTransform() with a parameter"),
        (json_key_through_a_local_name, ["key"], "Coalesce() with a parameter"),
        (method_of_an_expression, ["score"], "bitand() with a parameter"),
        (thread_local, [], "THREAD.tenant"),
        (on_the_connection, [], "connection.alias"),
        (on_an_object, [], "REQUEST.tenant"),
        (queryset_on_an_object, [], "REQUEST.articles"),
        (computed_by_a_class, [], "Config.tenant"),
        (lazy_in_q, [], "TODAY"),
        (list_in_q, [], "IN_MUTABLE"),
        (lazy_deep_in_q, [], "NESTED"),
        (reads_the_clock, [], "datetime.date.today()"),
        (reads_django_clock, [], "timezone.now()"),
        (reads_request_state, [], "current_tenant()"),
        (custom_manager, [], "custom RecentManager"),
        (branches, ["score"], "an if statement"),
        (conditional_expression, ["score"], "a conditional expression"),
        (compares, ["score"], "a comparison"),
        (boolean_operator, ["title"], "and/or"),
        (formats, ["title"], "an f-string"),
        (method_on_a_parameter, ["title"], ".lower()"),
        (sends_a_query, ["article_id"], ".first()"),
        (indexes_a_queryset, [], "an index into a QuerySet"),
        (comprehension, [], "a comprehension"),
        (mutable_global, [], "MUTABLE"),
        (awaits, ["article_id"], "await"),
        (loops, [], "a loop"),
        (calls_a_builtin, ["score"], "abs()"),
        (arithmetic_on_a_parameter, ["score"], "arithmetic on a parameter"),
        (negates_a_parameter, ["score"], "arithmetic on a parameter"),
        (arithmetic_on_a_local_name, ["score"], "arithmetic on a parameter"),
        (builds_a_value_from_a_parameter, ["year"], "datetime.date() of a parameter"),
    ],
)
def test_a_function_that_could_freeze_or_hide_a_value_is_refused(
    fn, params: list[str], mentions: str
) -> None:
    with pytest.raises(NotEligible) as refused:
        check_pure(fn, params)
    assert refused.value.reason.code == "not-pure"
    assert mentions in refused.value.reason.message


def test_a_function_behind_a_cache_is_refused() -> None:
    with pytest.raises(NotEligible) as refused:
        check_pure(functools.lru_cache(chain), ["min_score"])
    assert refused.value.reason.code == "source-unavailable"


def test_a_function_without_source_is_refused() -> None:
    namespace: dict = {"Article": Article}
    exec("def made(): return Article.objects.all()", namespace)
    with pytest.raises(NotEligible) as refused:
        check_pure(namespace["made"], [])
    assert refused.value.reason.code == "source-unavailable"
