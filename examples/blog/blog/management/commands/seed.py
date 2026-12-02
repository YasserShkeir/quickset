"""`python manage.py seed`: fill the example with articles, once."""

from __future__ import annotations

import datetime
from typing import Any

from django.core.management.base import BaseCommand

from blog.models import Article

ARTICLES = 500


class Command(BaseCommand):
    help = "Create the articles of the example, unless they exist."

    def handle(self, *args: Any, **options: Any) -> None:
        if Article.objects.count() == ARTICLES:
            return
        Article.objects.all().delete()
        start = datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)
        Article.objects.bulk_create(
            Article(
                id=number,
                title=f"Article {number}",
                score=number % 100,
                published=number % 4 != 0,
                created_at=start + datetime.timedelta(hours=number),
            )
            for number in range(1, ARTICLES + 1)
        )
        self.stdout.write(f"created {ARTICLES} articles")
