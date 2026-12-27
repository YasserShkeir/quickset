"""The routes that the benchmark compares.

Each workload has the same query and the same response on every variant:

``/bolt/...``
    Plain Django-Bolt, as its documentation writes a read handler.
``/plan/...``
    The same function on the plan tier of quickset.
``/native/...``
    The same function on the native tier of quickset. Only where Django-Bolt
    has native routes, which is from 0.14.0, and the executor is installed.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from typing import Any

from django_bolt import BoltAPI
from django_bolt.exceptions import NotFound

from quickset import Quickset
from quickset.bolt_compat import has_native_routes
from tests.project.models import Article
from tests.routes import ArticleOut

api = BoltAPI()
plan = Quickset(api, tier="plan")
# The executor is a package of its own, so a Django-Bolt with native routes can be
# installed without it. The native routes are declared only where both are.
native = (
    Quickset(api, tier="native")
    if has_native_routes(api) and importlib.util.find_spec("quickset_native")
    else None
)


def serve(path: str, fn: Callable[..., Any]) -> None:
    """Declare one function on the plan tier, and on the native tier where there is one."""
    plan.get(f"/plan{path}", require="plan")(fn)
    if native is not None:
        native.get(f"/native{path}", require="native")(fn)


# -- ten rows, filtered and ordered ---------------------------------------------


@api.get("/bolt/list")
async def bolt_list(min_score: int = 0) -> list[ArticleOut]:
    return Article.objects.filter(published=True, score__gte=min_score).order_by("id")[:10]


async def list_articles(min_score: int = 0) -> list[ArticleOut]:
    return Article.objects.filter(published=True, score__gte=min_score).order_by("id")[:10]


serve("/list", list_articles)


# -- one hundred rows -------------------------------------------------------------


@api.get("/bolt/page")
async def bolt_page(min_score: int = 0) -> list[ArticleOut]:
    return Article.objects.filter(published=True, score__gte=min_score).order_by("id")[:100]


async def page_of_articles(min_score: int = 0) -> list[ArticleOut]:
    return Article.objects.filter(published=True, score__gte=min_score).order_by("id")[:100]


serve("/page", page_of_articles)


# -- one row by its primary key ---------------------------------------------------


@api.get("/bolt/detail/{article_id}")
async def bolt_detail(article_id: int) -> ArticleOut:
    try:
        return await Article.objects.aget(id=article_id)
    except Article.DoesNotExist:
        raise NotFound() from None


async def get_article(article_id: int) -> ArticleOut:
    return Article.objects.filter(id=article_id)


serve("/detail/{article_id}", get_article)
