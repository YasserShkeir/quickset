"""Every tier must answer a request exactly as the ORM tier does.

The ORM tier is plain Django-Bolt: Django builds the query for each request.
These tests send the same request to each tier and compare the status, the
content type and the bytes of the body.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from quickset import Tier
from tests.dataset import ARTICLE_COUNT
from tests.parity import assert_same_response

INT_EDGES = [-(2**63) - 1, -(2**63), -(2**31) - 1, -(2**31), -(2**15) - 1, -(2**15), -1, 0, 1]
INT_EDGES += [2**15 - 1, 2**15, 2**31 - 1, 2**31, 2**63 - 1, 2**63, 10**30, -(10**30)]

# How a client can write an int, and text that is not one.
INT_TEXTS = [
    "5",
    "+5",
    "-5",
    "007",
    "-0",
    "5.0",
    "1e3",
    "1_000",
    "abc",
    "",
    "%205",
    "5%20",
    "٣",
    "0x10",
    "--5",
]

URLS = [
    # A list route with an optional int.
    "/articles",
    *[f"/articles?min_score={value}" for value in INT_EDGES],
    *[f"/articles?min_score={text}" for text in INT_TEXTS],
    "/articles?min_score=1&min_score=50",
    "/articles?min_score=50&min_score=abc",
    "/articles?unknown=1",
    "/articles?min_score",
    "/articles?=5",
    "/articles?&&min_score=7&&",
    "/articles?min_score=%35",
    "/articles?MIN_SCORE=5",
    "/articles/",
    # A single-object route with an int in the path.
    *[f"/articles/{value}" for value in [1, ARTICLE_COUNT, ARTICLE_COUNT + 1, *INT_EDGES]],
    *[f"/articles/{text}" for text in ["abc", "+7", "007", "1.0", "%31", "1%20"]],
    # A single-object route with text in the path.
    "/by-slug/article-1",
    "/by-slug/ARTICLE-1",
    "/by-slug/missing",
    "/by-slug/article%2D1",
    "/by-slug/a%20b",
    "/by-slug/a+b",
    "/by-slug/%E6%97%A5%E6%9C%AC",
    "/by-slug/%FF",
    "/by-slug/%00",
    "/by-slug/" + "x" * 9000,
    # Text and a bool in the query.
    "/by-title",
    "/by-title?title=plain",
    "/by-title?title=",
    "/by-title?title=plain&published=false",
    *[
        f"/by-title?title=plain&published={token}"
        for token in ["true", "TRUE", "1", "0", "yes", "no", "on", "off"]
    ],
    *[f"/by-title?title=plain&published={token}" for token in ["maybe", "", "2", "t", "yess"]],
    "/by-title?title=" + quote('double "quotes" and \\ backslash'),
    "/by-title?title=" + quote("tab\tnewline\ncarriage\rreturn"),
    "/by-title?title=" + quote("non-ASCII: é ü ñ ж 日本語"),
    "/by-title?title=" + quote("astral: 😀 𝄞"),
    "/by-title?title=percent+%25+and+underscore+_+signs",
    "/by-title?title=a%2Bb",
    "/by-title?title=%FF%FE",
    "/by-title?title=%00",
    "/by-title?title=100%",
    "/by-title?title=" + "x" * 9000,
    "/by-title?title=plain&ignored=" + "x" * 9000,
    # A negated condition on a nullable column, at the ends of the column's range.
    "/not-ranked-from",
    *[
        f"/not-ranked-from?rank={rank}"
        for rank in [-40000, -32769, -32768, -1, 0, 5, 49, 32767, 32768, 40000, 10**25, "abc"]
    ],
    # Two values in one IN list: different, equal, and one that no bigint can hold.
    "/in-two?first=1&second=2",
    "/in-two?first=5&second=5",
    "/in-two?first=-1&second=0",
    f"/in-two?first=3&second={10**25}",
    "/in-two?first=3",
    # Request values inside CASE and COALESCE.
    "/banded?score=10",
    "/banded?score=10&fallback=7",
    "/banded?score=99&fallback=-1",
    "/banded?score=-3000000000",
    "/banded?score=3000000000&fallback=40000",
    "/banded?score=0&fallback=3000000000",
    "/labelled?title=plain",
    "/labelled?title=plain&other=x",
    "/labelled?title=&other=",
    "/labelled?title=" + quote("percent % and underscore _ signs") + "&other=" + quote('it\'s \\ "quoted"'),
    "/labelled",
    # Full-text search with a plain query.
    "/title-search?term=plain",
    "/title-search?term=percent",
    "/title-search?term=" + quote("quotes and backslash"),
    "/title-search?term=" + quote("a:* | b & !c 'd' \\"),
    "/title-search?term=" + quote("日本語"),
    "/title-search?term=",
    "/title-search",
    # iexact: on PostgreSQL the value is bound as it is, with its LIKE characters.
    "/by-title-any-case",
    "/by-title-any-case?title=",
    "/by-title-any-case?title=PLAIN",
    "/by-title-any-case?title=" + quote("PERCENT % AND UNDERSCORE _ SIGNS"),
    "/by-title-any-case?title=" + quote("percent x and underscore y signs"),
    "/by-title-any-case?title=" + quote("percent %"),
    "/by-title-any-case?title=" + quote("TRAILING BACKSLASH \\"),
    "/by-title-any-case?title=" + quote("NON-ASCII: É Ü Ñ Ж 日本語"),
    # Two ints, on a column with a small range.
    "/by-rank",
    *[
        f"/by-rank?low={low}&high={high}"
        for low in [-40000, -32768, 0, 32767, 40000]
        for high in [-40000, 0, 40000]
    ],
    "/by-rank?low=0",
    "/by-rank?high=5",
    "/by-rank?low=x&high=5",
    # A column that cannot be negative.
    *[f"/fewer-views?views={value}" for value in [-1, 0, 1, 100, 2**31 - 1, 2**31, 2**63]],
    # No parameter, a constant, an OR.
    "/brief",
    *[f"/sync-scores?score={value}" for value in [7, -999, 2**31, -(2**40)]],
    # Two bools: four statements.
    *[f"/flags?published={p}&featured={f}" for p in ["true", "false"] for f in ["true", "false"]],
    "/flags?published=true",
    "/flags",
    # Annotations, and columns that only the Python tiers read.
    "/counted",
    "/money",
    "/money?min_id=40",
    "/extra",
    # Routes that stay on the ORM tier are served by every API.
    "/search?q=tab",
    "/paged?limit=3",
    "/custom-manager",
    "/branching?min_score=50",
    "/optional?author_id=1",
    # No such route.
    "/nothing-here",
]


@pytest.mark.parametrize("url", URLS)
def test_every_tier_gives_the_same_response(clients: dict[Tier, Any], url: str) -> None:
    assert_same_response(clients, url)


@pytest.mark.parametrize("url", ["/articles", "/articles/1", "/articles/abc", "/by-title"])
def test_every_tier_answers_head_the_same_way(clients: dict[Tier, Any], url: str) -> None:
    assert_same_response(clients, url, method="HEAD")


# -- the comparison is only worth something if the reference is right ----------


def test_the_reference_returns_the_rows(clients: dict[Tier, Any]) -> None:
    status, content_type, body = assert_same_response(clients, "/articles?min_score=100")
    rows = json.loads(body)

    assert (status, content_type) == (200, "application/json")
    assert rows and all(row["published"] and row["score"] >= 100 for row in rows)
    assert [row["id"] for row in rows] == sorted(row["id"] for row in rows)


def test_the_reference_returns_one_object_or_404(clients: dict[Tier, Any]) -> None:
    status, _, body = assert_same_response(clients, "/articles/2")
    assert status == 200 and json.loads(body)["slug"] == "article-2"

    assert assert_same_response(clients, f"/articles/{ARTICLE_COUNT + 1}") == (
        404,
        "application/json",
        b'{"detail":"Not Found"}',
    )


def test_the_reference_refuses_bad_values(clients: dict[Tier, Any]) -> None:
    status, _, body = assert_same_response(clients, "/articles/abc")
    # The rest of the message depends on the django-bolt version.
    assert status == 422 and b"Path parameter 'article_id': Invalid integer 'abc'" in body

    assert assert_same_response(clients, "/by-title") == (
        422,
        "application/json",
        b'{"detail":"Missing required query parameter: title"}',
    )


def test_a_renamed_struct_uses_its_wire_names(
    clients: dict[Tier, Any], bolt_reads_renamed_structs: bool
) -> None:
    if not bolt_reads_renamed_structs:
        # django-bolt 0.13.0 answers 500 for a QuerySet with a Struct that
        # renames a field. Its master branch reads the rows. The plan tier
        # keys the rows by the wire names, as master does.
        assert clients[Tier.ORM].get("/renamed").status_code == 500
        assert set(json.loads(clients[Tier.PLAN].get("/renamed").content)[0]) == {
            "id",
            "authorId",
            "publishedOn",
        }
        return
    _, _, body = assert_same_response(clients, "/renamed")
    assert set(json.loads(body)[0]) == {"id", "authorId", "publishedOn"}


# -- requests that nobody thought of -------------------------------------------

ints = st.one_of(
    st.sampled_from(INT_EDGES),
    st.integers(min_value=-(2**70), max_value=2**70),
    st.integers(min_value=-200, max_value=200),
)
# Ints that every django-bolt version accepts.
small_ints = st.one_of(
    st.sampled_from([-40000, -32769, -32768, -1, 0, 1, 32767, 32768, 40000]), st.integers(-100, 100)
)
int_texts = st.one_of(ints.map(str), st.sampled_from(INT_TEXTS), st.text(max_size=6).map(quote))
bool_texts = st.sampled_from(["true", "false", "1", "0", "yes", "no", "on", "off", "TRUE", "x", ""])
texts = st.one_of(st.text(max_size=30), st.sampled_from(["plain", "", "a b", "100%", "\x00"])).map(
    lambda text: quote(text, safe="")
)
# A raw query string, to try the parser itself: escapes, separators, repeats.
raw_queries = st.text(alphabet="abminscore_=&%+0123456789.-", max_size=40)

fuzz = settings(max_examples=120, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


@fuzz
@given(value=int_texts)
def test_fuzz_an_int_in_the_query(clients: dict[Tier, Any], value: str) -> None:
    assert_same_response(clients, f"/articles?min_score={value}")


@fuzz
@given(value=int_texts)
def test_fuzz_an_int_in_the_path(clients: dict[Tier, Any], value: str) -> None:
    assert_same_response(clients, f"/articles/{value}")


# With two bad values, django-bolt reports one of them, and which one changes
# from one process to the next. So only one of the two values can be bad.
@fuzz
@given(low=int_texts, high=small_ints)
def test_fuzz_two_ints_where_the_first_can_be_bad(clients: dict[Tier, Any], low: str, high: int) -> None:
    assert_same_response(clients, f"/by-rank?low={low}&high={high}")


@fuzz
@given(low=small_ints, high=int_texts)
def test_fuzz_two_ints_where_the_second_can_be_bad(clients: dict[Tier, Any], low: int, high: str) -> None:
    assert_same_response(clients, f"/by-rank?low={low}&high={high}")


@fuzz
@given(title=texts, published=bool_texts)
def test_fuzz_text_and_a_bool(clients: dict[Tier, Any], title: str, published: str) -> None:
    assert_same_response(clients, f"/by-title?title={title}&published={published}")


@fuzz
@given(slug=texts)
def test_fuzz_text_in_the_path(clients: dict[Tier, Any], slug: str) -> None:
    assert_same_response(clients, f"/by-slug/{slug}")


@fuzz
@given(query=raw_queries)
def test_fuzz_the_query_string(clients: dict[Tier, Any], query: str) -> None:
    assert_same_response(clients, f"/articles?{query}")
