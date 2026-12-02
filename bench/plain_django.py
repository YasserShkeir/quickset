"""The routes of the benchmark on plain Django: no Django-Bolt, no quickset.

The same three queries as bench/api.py, as views that any Django project could
have, at ``/django/...``. They are written to be as fast as plain Django gets:

* the QuerySet is read with ``.values()``, which is how Django-Bolt reads one,
  so no model instance is built;
* the rows are encoded with msgspec, which Django-Bolt uses too, and not with
  Django's ``JsonResponse``. The bytes are then the same as for every other
  variant, and bench/run.py checks that.

``wsgi`` serves the sync views (gunicorn) and ``asgi`` the async ones
(uvicorn, with ``BENCH_DJANGO_ASYNC=1``).
"""

from __future__ import annotations

import os
from typing import Any

import msgspec
from django.core.asgi import get_asgi_application
from django.core.wsgi import get_wsgi_application
from django.http import Http404, HttpRequest, HttpResponse
from django.urls import path

wsgi = get_wsgi_application()
asgi = get_asgi_application()

# The models can be imported only after Django is set up, which the two lines above do.
from tests.project.models import Article  # noqa: E402
from tests.routes import ArticleOut  # noqa: E402

FIELDS = ArticleOut.__struct_fields__
encode = msgspec.json.Encoder().encode


def articles(request: HttpRequest, limit: int) -> Any:
    """Return the QuerySet of a list route: the rows as dicts, in the order of the response."""
    min_score = int(request.GET.get("min_score", "0"))
    return Article.objects.filter(published=True, score__gte=min_score).order_by("id").values(*FIELDS)[:limit]


def json(payload: Any) -> HttpResponse:
    return HttpResponse(encode(payload), content_type="application/json")


# -- sync views, for a WSGI server ----------------------------------------------


def list_view(request: HttpRequest) -> HttpResponse:
    return json(list(articles(request, 10)))


def page_view(request: HttpRequest) -> HttpResponse:
    return json(list(articles(request, 100)))


def detail_view(request: HttpRequest, article_id: int) -> HttpResponse:
    try:
        return json(Article.objects.values(*FIELDS).get(id=article_id))
    except Article.DoesNotExist:
        raise Http404 from None


# -- async views, for an ASGI server --------------------------------------------


async def list_view_async(request: HttpRequest) -> HttpResponse:
    return json([row async for row in articles(request, 10)])


async def page_view_async(request: HttpRequest) -> HttpResponse:
    return json([row async for row in articles(request, 100)])


async def detail_view_async(request: HttpRequest, article_id: int) -> HttpResponse:
    try:
        return json(await Article.objects.values(*FIELDS).aget(id=article_id))
    except Article.DoesNotExist:
        raise Http404 from None


if os.environ.get("BENCH_DJANGO_ASYNC") == "1":
    urlpatterns = [
        path("django/list", list_view_async),
        path("django/page", page_view_async),
        path("django/detail/<int:article_id>", detail_view_async),
    ]
else:
    urlpatterns = [
        path("django/list", list_view),
        path("django/page", page_view),
        path("django/detail/<int:article_id>", detail_view),
    ]
