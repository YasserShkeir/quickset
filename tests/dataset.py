"""The rows that the tests read.

The rows are written once for the test session and committed, because the
native executor reads the database on its own connections and cannot see a
transaction of a test. The tests only read.

The values are the difficult ones on purpose: the ends of each integer
range, NULLs, text that JSON must escape, the first and the last year, and
microseconds that end in zeros.
"""

from __future__ import annotations

import datetime
import decimal
import uuid

from tests.project.models import Article, Author, Note

UTC = datetime.UTC

# Text that a JSON encoder must handle with care.
TRICKY_TEXT = [
    "plain",
    "",
    'double "quotes" and \\ backslash',
    "tab\tnewline\ncarriage\rreturn",
    "control \x01\x02\x1f and delete \x7f",
    "backspace \b formfeed \f",
    "non-ASCII: é ü ñ ж 日本語",
    "astral: 😀 𝄞",
    "line separators \u2028 \u2029",
    "</script> & <tags>",
    "percent % and underscore _ signs",
    "trailing backslash \\",
]

TIMESTAMPS = [
    datetime.datetime(2026, 12, 2, 10, 30, 0, 0, tzinfo=UTC),
    datetime.datetime(2026, 12, 2, 10, 30, 0, 1, tzinfo=UTC),
    datetime.datetime(2026, 12, 2, 10, 30, 0, 500000, tzinfo=UTC),
    datetime.datetime(2026, 12, 2, 10, 30, 0, 999999, tzinfo=UTC),
    datetime.datetime(2026, 12, 2, 10, 30, 0, 120000, tzinfo=UTC),
    datetime.datetime(1, 1, 1, 0, 0, 0, tzinfo=UTC),
    datetime.datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC),
    datetime.datetime(1970, 1, 1, 0, 0, 0, tzinfo=UTC),
    datetime.datetime(1999, 12, 31, 23, 59, 59, tzinfo=UTC),
    datetime.datetime(2000, 2, 29, 12, 0, 0, tzinfo=UTC),
    datetime.datetime(1900, 3, 1, 0, 0, 0, tzinfo=UTC),
    datetime.datetime(2100, 2, 28, 23, 59, 59, tzinfo=UTC),
]

DATES = [
    datetime.date(2026, 12, 2),
    None,
    datetime.date(1, 1, 1),
    datetime.date(9999, 12, 31),
    datetime.date(2000, 2, 29),
    datetime.date(1970, 1, 1),
    datetime.date(1999, 12, 31),
    datetime.date(2024, 2, 29),
]

SCORES = [0, 1, -1, 50, 100, -(2**31), 2**31 - 1, 7, 12345, -999]
VIEWS = [0, 1, 2**31 - 1, 10, 1000, 99]
RANKS = [None, 0, 1, -1, 2**15 - 1, -(2**15), 50, 100]
TOKENS = [
    uuid.UUID(int=0),
    uuid.UUID(int=2**128 - 1),
    uuid.UUID("12345678-1234-5678-1234-567812345678"),
    uuid.UUID("ABCDEFAB-CDEF-ABCD-EFAB-CDEFABCDEFAB"),
]
PRICES = [decimal.Decimal("0.00"), decimal.Decimal("9.99"), decimal.Decimal("12345678.90")]
RATINGS = [None, 0.0, 4.5, 1e-7, 123456789.125]

ARTICLE_COUNT = 48


def seed() -> None:
    """Write the rows. The primary keys are fixed, so a test can name a row."""
    authors = [Author(id=index + 1, name=name) for index, name in enumerate(["Ada", "Grace", "Linus"])]
    Author.objects.bulk_create(authors)

    articles = []
    for index in range(ARTICLE_COUNT):
        articles.append(
            Article(
                id=index + 1,
                title=TRICKY_TEXT[index % len(TRICKY_TEXT)],
                slug=f"article-{index + 1}",
                body=f"Body of article {index + 1}. " + TRICKY_TEXT[(index * 5) % len(TRICKY_TEXT)],
                score=SCORES[index % len(SCORES)],
                views=VIEWS[index % len(VIEWS)],
                rank=RANKS[index % len(RANKS)],
                published=index % 3 != 0,
                created_at=TIMESTAMPS[index % len(TIMESTAMPS)],
                published_on=DATES[index % len(DATES)],
                token=TOKENS[index % len(TOKENS)],
                author=authors[index % 3] if index % 4 else None,
                price=PRICES[index % len(PRICES)],
                rating=RATINGS[index % len(RATINGS)],
                extra={"index": index, "tags": ["a", "b"]},
            )
        )
    Article.objects.bulk_create(articles)

    Note.objects.bulk_create(
        [Note(id=index + 1, text=f"note {index}", score=index - 2) for index in range(6)]
    )
