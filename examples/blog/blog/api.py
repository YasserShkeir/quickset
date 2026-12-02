"""Two routes: one that quickset serves from recorded SQL, and one that it refuses."""

from __future__ import annotations

import msgspec
from django_bolt import BoltAPI

from blog.models import Article
from quickset import Quickset


class ArticleOut(msgspec.Struct):
    id: int
    title: str
    score: int


api = BoltAPI()
quickset = Quickset(api)


@quickset.get("/articles")
async def list_articles(min_score: int = 0) -> list[ArticleOut]:
    return Article.objects.filter(published=True, score__gte=min_score).order_by("id")[:20]


@quickset.get("/search")
async def search(q: str) -> list[ArticleOut]:
    # quickset refuses this route: Django derives the value that it binds from
    # `q`. The route stays an ordinary Django-Bolt route, and
    # `python manage.py quickset check` says why.
    return Article.objects.filter(title__icontains=q).order_by("id")[:20]
