"""The native tier: when a route may use it, and that the Rust executor
writes JSON as msgspec does."""

from __future__ import annotations

import datetime
import json
from typing import Any

import msgspec
import pytest
from django.db.backends.signals import connection_created
from django.test import override_settings
from django_bolt import BoltAPI
from hypothesis import given, settings
from hypothesis import strategies as st

from quickset import Quickset, Tier, native
from tests.project.models import Article

pytestmark = pytest.mark.native

EPOCH_2000 = datetime.datetime(2000, 1, 1, tzinfo=datetime.UTC)


class Brief(msgspec.Struct):
    id: int
    title: str


def declare(api: BoltAPI | None = None, response_model: Any = list[Brief], **options: Any):
    """Declare one route with the native tier allowed, and return how it is served."""
    quickset = Quickset(api or BoltAPI(), tier="native")

    def articles(min_id: int = 0):
        return Article.objects.filter(id__gte=min_id).order_by("id")

    quickset.get("/articles", response_model=response_model, **options)(articles)
    return quickset.routes[0]


def blocker(route) -> str:
    assert route.tier is Tier.PLAN, "the route must fall back to the plan tier, not lower"
    return route.reasons[-1].code


# -- when a route may be native ------------------------------------------------


def test_a_public_route_with_readable_columns_is_native() -> None:
    route = declare()
    assert (route.tier, route.reasons) == (Tier.NATIVE, ())


def test_authentication_keeps_a_route_in_python() -> None:
    from django_bolt.auth import IsAuthenticated, JWTAuthentication

    assert blocker(declare(auth=[JWTAuthentication()], guards=[IsAuthenticated()])) == "auth-or-guards"
    assert blocker(declare(guards=[IsAuthenticated()])) == "auth-or-guards"


def test_default_guards_of_the_project_keep_a_route_in_python() -> None:
    from django_bolt.auth import IsAuthenticated

    with override_settings(BOLT_DEFAULT_PERMISSION_CLASSES=[IsAuthenticated()]):
        assert blocker(declare()) == "auth-or-guards"


def test_an_error_formatter_keeps_a_route_in_python() -> None:
    from django_bolt.error_handlers import problem_details

    assert blocker(declare(BoltAPI(error_formatter=problem_details))) == "error-formatter"


def test_another_status_code_keeps_a_route_in_python() -> None:
    assert blocker(declare(status_code=203)) == "status-code"


class Omits(msgspec.Struct, omit_defaults=True):
    id: int
    title: str = ""


class NotOptional(msgspec.Struct):
    id: int
    rank: int


class WrongType(msgspec.Struct):
    id: int
    title: int


class Constrained(msgspec.Struct):
    id: int
    title: str | int


@pytest.mark.parametrize(
    ("struct", "code"),
    [
        # msgspec leaves out a field that has its default value.
        (Omits, "struct-config"),
        # `rank` can be NULL. Bolt answers 500 for such a row, which the executor does not reproduce.
        (NotOptional, "column-annotation"),
        (WrongType, "column-annotation"),
        (Constrained, "column-annotation"),
    ],
)
def test_a_struct_that_the_executor_would_write_differently_keeps_a_route_in_python(
    struct, code: str
) -> None:
    assert blocker(declare(response_model=list[struct])) == code


def test_a_project_receiver_on_new_connections_keeps_a_route_in_python() -> None:
    def set_search_path(sender, connection, **kwargs):  # what django-tenants does
        pass

    connection_created.connect(set_search_path)
    try:
        assert blocker(declare()) == "db-receivers"
        with override_settings(QUICKSET={"NATIVE_ALLOW_CONNECTION_RECEIVERS": True}):
            assert declare().tier is Tier.NATIVE
    finally:
        connection_created.disconnect(set_search_path)


@override_settings(DATABASE_ROUTERS=["tests.project.routers.Nothing"])
def test_a_database_router_keeps_a_route_on_the_orm_tier() -> None:
    route = declare()
    assert (route.tier, route.reasons[-1].code) == (Tier.ORM, "db-router")


def test_require_native_stops_startup_when_the_route_cannot_be_native() -> None:
    from quickset import TierRequirementError

    with pytest.raises(TierRequirementError, match="requires the native tier and reached the plan tier"):
        declare(response_model=list[Omits], require="native")


# -- the executor, called without a server -------------------------------------


def test_a_handler_can_be_called_without_a_server(
    clients: dict[Tier, Any], quicksets: dict[Tier, Quickset]
) -> None:
    route = next(route for route in quicksets[Tier.NATIVE].routes if route.path == "/articles/{article_id}")
    executor = native.load()
    capsule = native.build_handler(route.name, route.params, route.shape, route.plan)

    status, headers, body = executor.call(capsule, "/articles/2", path_params=[("article_id", "2")])
    over_http = clients[Tier.NATIVE].get("/articles/2")
    assert (status, dict(headers), body) == (200, {"content-type": "application/json"}, over_http.content)

    status, _, body = executor.call(capsule, "/articles/x", path_params=[("article_id", "x")])
    assert status == 422 and json.loads(body)["detail"].startswith(
        "Path parameter 'article_id': Invalid integer 'x'"
    )


def test_requests_work_again_after_the_connections_are_closed(clients: dict[Tier, Any]) -> None:
    before = clients[Tier.NATIVE].get("/brief").content
    native.load().shutdown()
    assert clients[Tier.NATIVE].get("/brief").content == before


def test_many_requests_at_once_get_their_own_answers(clients: dict[Tier, Any]) -> None:
    from concurrent.futures import ThreadPoolExecutor

    client = clients[Tier.NATIVE]
    expected = {number: client.get(f"/articles/{number}").content for number in range(1, 41)}

    def fetch(number: int) -> tuple[int, bytes]:
        return number, client.get(f"/articles/{number}").content

    with ThreadPoolExecutor(max_workers=16) as pool:
        answers = list(pool.map(fetch, list(range(1, 41)) * 5))
    assert all(body == expected[number] for number, body in answers)


# -- the JSON writers against msgspec ------------------------------------------

# PostgreSQL text has no NUL, and no lone surrogate.
texts = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"), max_size=60
)


@settings(max_examples=400, deadline=None)
@given(text=texts)
def test_text_is_escaped_as_msgspec_escapes_it(text: str) -> None:
    assert native.load().encode_string(text) == msgspec.json.encode(text)


@settings(max_examples=400, deadline=None)
@given(moment=st.datetimes(timezones=st.just(datetime.UTC)))
def test_a_datetime_is_written_as_msgspec_writes_it(moment: datetime.datetime) -> None:
    micros = (moment - EPOCH_2000) // datetime.timedelta(microseconds=1)
    assert native.load().encode_timestamptz(micros) == msgspec.json.encode(moment)


@settings(max_examples=400, deadline=None)
@given(day=st.dates())
def test_a_date_is_written_as_msgspec_writes_it(day: datetime.date) -> None:
    days = (day - EPOCH_2000.date()).days
    assert native.load().encode_date(days) == msgspec.json.encode(day)


def test_a_date_that_python_does_not_have_is_refused() -> None:
    executor = native.load()
    first_day = (datetime.date.min - EPOCH_2000.date()).days
    last_day = (datetime.date.max - EPOCH_2000.date()).days
    assert executor.encode_date(first_day - 1) is None and executor.encode_date(last_day + 1) is None
    # PostgreSQL stores `infinity` as the largest value.
    assert executor.encode_timestamptz(2**63 - 1) is None and executor.encode_date(2**31 - 1) is None
