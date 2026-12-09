"""The routes that the tests declare, once for each tier.

Each function is an ordinary Django-Bolt handler that returns a QuerySet.
``ROUTES`` lists them with the highest tier that each one is expected to
reach, so a test can check that quickset decides as documented.
"""

from __future__ import annotations

import datetime
import decimal
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import msgspec
from django.contrib.postgres.search import SearchQuery, SearchVector
from django.db.models import Case, Count, F, IntegerField, Q, Value, When
from django.db.models.functions import Coalesce

from quickset import Quickset, Tier
from tests.project.models import Article, Note

MIN_PUBLIC_SCORE = 0


class ArticleOut(msgspec.Struct):
    """One field for each kind of column that the native executor reads."""

    id: int
    title: str
    slug: str
    body: str
    score: int
    views: int
    rank: int | None
    published: bool
    created_at: datetime.datetime
    published_on: datetime.date | None
    token: uuid.UUID


class ArticleBrief(msgspec.Struct):
    """A few columns, with a foreign key read as its id."""

    id: int
    title: str
    author_id: int | None


class ArticleRenamed(msgspec.Struct, rename="camel"):
    """A Struct that renames its fields: `author_id` is `authorId` in the JSON."""

    id: int
    author_id: int | None
    published_on: datetime.date | None


class ArticleMoney(msgspec.Struct):
    """Columns that the plan tier reads and the native executor does not."""

    id: int
    price: decimal.Decimal
    rating: float | None


class ArticleExtra(msgspec.Struct):
    """A JSON column, which Django converts in Python."""

    id: int
    extra: dict[str, Any]


class ArticleCounted(msgspec.Struct):
    """An annotation of the QuerySet."""

    id: int
    doubled: int | None
    author_count: int | None


class ArticleBand(msgspec.Struct):
    """Annotations that hold a request value inside CASE and COALESCE."""

    id: int
    band: int | None
    effective_rank: int | None


class ArticleLabel(msgspec.Struct):
    """An annotation that is text, from a CASE with request values."""

    id: int
    label: str | None


class NoteOut(msgspec.Struct):
    id: int
    text: str


# ---------------------------------------------------------------------------
# Routes that reach the native tier


async def list_articles(min_score: int = 0) -> list[ArticleOut]:
    return Article.objects.filter(published=True, score__gte=min_score).order_by("id")


async def get_article(article_id: int) -> ArticleOut:
    return Article.objects.filter(id=article_id)


async def get_by_slug(slug: str) -> ArticleOut:
    return Article.objects.filter(slug=slug)


async def by_title(title: str, published: bool = True) -> list[ArticleOut]:
    return Article.objects.filter(title=title, published=published).order_by("id")


async def by_title_any_case(title: str) -> list[ArticleOut]:
    """On PostgreSQL, `iexact` compares with UPPER() and Django binds the value as it is."""
    return Article.objects.filter(title__iexact=title).order_by("id")


async def not_ranked_from(rank: int) -> list[ArticleOut]:
    """A negated condition on a nullable column. Django adds an IS NOT NULL of its own to it."""
    return Article.objects.exclude(rank__gte=rank).order_by("id")


async def in_two(first: int, second: int) -> list[ArticleBrief]:
    """Two values in one IN list. Django writes one placeholder when they are equal."""
    return Article.objects.filter(id__in=[first, second]).order_by("id")


async def banded(score: int, fallback: int = 0) -> list[ArticleBand]:
    """Request values inside CASE and COALESCE, where PostgreSQL has to infer their types."""
    return Article.objects.annotate(
        band=Case(When(score__gte=score, then=Value(1)), default=Value(0)),
        effective_rank=Coalesce("rank", Value(fallback), output_field=IntegerField()),
    ).order_by("id")


async def labelled(title: str, other: str = "other") -> list[ArticleLabel]:
    """Text values inside CASE: one in the condition, one as a result."""
    return Article.objects.annotate(
        label=Case(When(title=title, then=Value("match")), default=Value(other))
    ).order_by("id")


async def title_search(term: str) -> list[ArticleBrief]:
    """PostgreSQL full-text search with a plain query. Django binds the term as it is."""
    return (
        Article.objects.annotate(search=SearchVector("title")).filter(search=SearchQuery(term)).order_by("id")
    )


async def by_rank(low: int, high: int = 100) -> list[ArticleOut]:
    return Article.objects.filter(rank__gte=low, rank__lte=high).order_by("rank", "id")


async def fewer_views(views: int) -> list[ArticleOut]:
    return Article.objects.filter(views__lt=views).order_by("id")


async def brief() -> list[ArticleBrief]:
    return Article.objects.order_by("id")[:20]


async def renamed() -> list[ArticleRenamed]:
    return Article.objects.order_by("id")


def sync_scores(score: int) -> list[ArticleBrief]:
    """A plain `def`, with a constant of the module and an OR of two conditions."""
    return Article.objects.filter(Q(score=score) | Q(score__lt=MIN_PUBLIC_SCORE)).order_by("id")


async def flags(published: bool, featured: bool = False) -> list[ArticleBrief]:
    """Two bool parameters. `featured` selects on a nullable column."""
    return Article.objects.filter(published=published, rank__isnull=featured).order_by("id")


async def counted() -> list[ArticleCounted]:
    """Annotations. A plan cannot know that one is never NULL, so the Struct says `| None`."""
    return Article.objects.annotate(doubled=F("score") * 2, author_count=Count("author")).order_by("id")


# ---------------------------------------------------------------------------
# Routes that reach the plan tier only


async def money(min_id: int = 0) -> list[ArticleMoney]:
    return Article.objects.filter(id__gte=min_id).order_by("id")


async def extra() -> list[ArticleExtra]:
    """A JSON column. The plan tier decodes it with Django's own converter."""
    return Article.objects.order_by("id")


# ---------------------------------------------------------------------------
# Routes that stay on the ORM tier


async def search(q: str) -> list[ArticleBrief]:
    """`icontains` wraps the value in percent signs, which a fixed statement cannot do."""
    return Article.objects.filter(title__icontains=q).order_by("id")


async def paged(limit: int = 5) -> list[ArticleBrief]:
    """Django writes a slice into the SQL text, so the text changes with `limit`."""
    return Article.objects.order_by("id")[:limit]


async def custom_manager() -> list[NoteOut]:
    return Note.recent.order_by("id")


async def branching(min_score: int = 0) -> list[ArticleBrief]:
    if min_score > 10:
        return Article.objects.filter(score__gte=min_score).order_by("id")
    return Article.objects.order_by("id")


async def optional(author_id: int | None = None) -> list[ArticleBrief]:
    return Article.objects.filter(author_id=author_id).order_by("id")


@dataclass(frozen=True)
class RouteCase:
    path: str
    fn: Callable[..., Any]
    # The highest tier the route reaches when every tier is allowed.
    best: Tier
    # The code of the reason that keeps it off the next tier, if any.
    blocked_by: str | None = None
    options: dict[str, Any] = field(default_factory=dict)


ROUTES: tuple[RouteCase, ...] = (
    RouteCase("/articles", list_articles, Tier.NATIVE),
    RouteCase("/articles/{article_id}", get_article, Tier.NATIVE),
    RouteCase("/by-slug/{slug}", get_by_slug, Tier.NATIVE),
    RouteCase("/by-title", by_title, Tier.NATIVE),
    RouteCase("/by-title-any-case", by_title_any_case, Tier.NATIVE),
    RouteCase("/not-ranked-from", not_ranked_from, Tier.NATIVE),
    RouteCase("/labelled", labelled, Tier.NATIVE),
    RouteCase("/title-search", title_search, Tier.NATIVE),
    RouteCase("/by-rank", by_rank, Tier.NATIVE),
    RouteCase("/fewer-views", fewer_views, Tier.NATIVE),
    RouteCase("/brief", brief, Tier.NATIVE),
    RouteCase("/renamed", renamed, Tier.NATIVE),
    RouteCase("/sync-scores", sync_scores, Tier.NATIVE),
    RouteCase("/flags", flags, Tier.NATIVE),
    RouteCase("/counted", counted, Tier.NATIVE),
    RouteCase("/money", money, Tier.PLAN, "column-type"),
    # PostgreSQL reads each value of the IN list as a bigint, and Django sends any int.
    RouteCase("/in-two", in_two, Tier.PLAN, "bind-range"),
    # Inside COALESCE, PostgreSQL gives the value the type of the column beside it: a smallint.
    RouteCase("/banded", banded, Tier.PLAN, "bind-range"),
    RouteCase("/extra", extra, Tier.PLAN, "column-conversion"),
    RouteCase("/search", search, Tier.ORM, "derived-value"),
    # Django refuses a negative slice, so a sample run raises.
    RouteCase("/paged", paged, Tier.ORM, "capture-failed"),
    RouteCase("/custom-manager", custom_manager, Tier.ORM, "not-pure"),
    RouteCase("/branching", branching, Tier.ORM, "not-pure"),
    RouteCase("/optional", optional, Tier.ORM, "param-type"),
)


def declare_all(quickset: Quickset) -> None:
    """Declare every route of ``ROUTES`` on one Quickset."""
    for case in ROUTES:
        quickset.get(case.path, **case.options)(case.fn)
