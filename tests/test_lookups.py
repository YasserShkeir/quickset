"""Every lookup of each field in ``EveryField``, against Django itself.

quickset accepts a lookup because it is in ``CHECKED_LOOKUPS``, and a lookup is
there because of this file. Each lookup of each field is captured with one
parameter. When a plan comes out, it must bind what Django writes for the same
value, for many values that the capture never saw.
"""

from __future__ import annotations

import random
import typing
from collections.abc import Callable, Iterator
from typing import Any

import msgspec
import pytest
from django.contrib.postgres.search import SearchQuery, SearchVector
from django.core.exceptions import EmptyResultSet
from django.db import connections
from django.db.models import Case, F, Field, Q, Transform, Value, When

from quickset import capture as capture_module
from quickset.capture import capture
from quickset.errors import NotEligible
from quickset.params import read_params
from quickset.plan import INT_CUTS
from quickset.querysets import select_columns
from quickset.shape import read_shape
from quickset.watch import CHECKED_LOOKUPS, _django_name
from tests.project.models import EveryField


class Out(msgspec.Struct):
    id: int


# A constant that stands beside the parameter, where a lookup takes two values.
BESIDE = {int: 7, str: "7"}
V = object()

_random = random.Random(20261227)
_ALPHABET = "aZ09 %_\\'\"[]{}()*+?.^$|:;/-#@,\t\n\u00e9e\u0301\u0130\u00df\u4e2d\U0001f600"
VALUES: dict[type, list[Any]] = {
    bool: [True, False],
    int: sorted(
        {cut + step for cut in INT_CUTS for step in (-1, 0, 1)}
        | {2, 12, 13, 31, 32, 100, 1000, 1970, 2024, 9999, 10000, -(10**25), 10**25}
        | {_random.randint(-(2**64), 2**64) for _ in range(20)}
        | {_random.randint(-40000, 40000) for _ in range(20)}
    ),
    str: [
        *("", " ", "0", "1", "-1", "1.0", "1e3", "NaN", "True", "true", "False", "None", "null", "[]", "{}"),
        *("2024-01-02", "2024-01-02T03:04:05Z", "03:04", "1 day", "::1", "::FFFF:1.2.3.4", "1.2.3.4"),
        *("a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11", "A0EEBC999C0B4EF8BB6D6BB9BD380A11", "a" * 5000),
        *("".join(_random.choices(_ALPHABET, k=_random.randint(1, 30))) for _ in range(40)),
    ],
}


@pytest.fixture(params=["default", "sqlite"])
def alias(request: pytest.FixtureRequest) -> Iterator[str]:
    if request.param == "sqlite":
        request.getfixturevalue("sqlite")
    yield request.param


def lookups_of(field: Field) -> Iterator[tuple[str, type]]:
    """Yield each lookup of a field, and of each transform of it, with its path."""
    roots: list[tuple[str, Any]] = [(field.name, field)]
    if field.name == "json":
        from django.db.models.fields.json import KeyTransform

        roots.append(("json__key", KeyTransform))
    for path, root in roots:
        for name, lookup in root.get_lookups().items():
            if not issubclass(lookup, Transform):
                yield f"{path}__{name}", lookup
                continue
            output = getattr(lookup, "output_field", None)
            inner = {**(output.get_lookups() if isinstance(output, Field) else {}), **lookup.get_lookups()}
            for inner_name, inner_lookup in inner.items():
                if not issubclass(inner_lookup, Transform):
                    yield f"{path}__{name}__{inner_name}", inner_lookup


def shapes_of(path: str, kind: type) -> Iterator[tuple[Any, ...] | None]:
    """Yield what to compare with: None for the value itself, or a list where V is the value."""
    if path.endswith(("__in", "__range", "__has_keys", "__has_any_keys")):
        if kind in BESIDE:
            yield (V, BESIDE[kind])
            yield (BESIDE[kind], V)
        yield (V,)
    else:
        yield None


def compiled(queryset: Any, alias: str) -> tuple[str, list[Any]] | None:
    try:
        sql, args = queryset.query.get_compiler(connection=connections[alias]).as_sql()
    except EmptyResultSet:
        return None
    return sql, [(type(arg), arg) for arg in args]


def _signature(kind: type) -> Callable[..., Any]:
    def fn(v: Any) -> list[Out]: ...

    fn.__annotations__ = {"v": kind, "return": list[Out]}
    return fn


FIELDS = [field for field in EveryField._meta.concrete_fields if not field.primary_key]


@pytest.mark.parametrize("field", FIELDS, ids=lambda field: field.name)
def test_a_plan_binds_what_django_writes(field: Field, alias: str, monkeypatch: pytest.MonkeyPatch) -> None:
    # The functions here are made in a loop, so there is no source to read.
    monkeypatch.setattr(capture_module, "check_pure", lambda fn, names: None)
    shape = read_shape(list[Out])
    for path, lookup in lookups_of(field):
        for kind, values in VALUES.items():
            for given in shapes_of(path, kind):

                def fn(v: Any, path: str = path, given: tuple[Any, ...] | None = given) -> Any:
                    against = v if given is None else [v if item is V else item for item in given]
                    return EveryField.objects.using(alias).filter(**{path: against}).order_by()

                try:
                    plan = capture(fn, read_params(_signature(kind), "/x"), shape, max_cases=64)
                except NotEligible as refused:
                    # Every lookup of Django that is listed is Django's own code.
                    assert refused.reason.code != "unchecked-code", (path, refused.reason)
                    continue
                assert _django_name(lookup) in CHECKED_LOOKUPS
                for value in values:
                    if given is not None and value == BESIDE.get(kind):
                        continue  # Django writes one placeholder for two equal values of an IN list.
                    expected = compiled(select_columns(fn(value), shape), alias)
                    statement = plan.statement_for({"v": value})
                    got = statement and (
                        statement.sql,
                        [(type(arg), arg) for arg in statement.bind({"v": value})],
                    )
                    assert got == expected, (path, kind.__name__, value)


def in_value(v: str) -> list[Out]:
    return EveryField.objects.filter(char=Value(v))


def in_q(v: str) -> list[Out]:
    return EveryField.objects.filter(Q(char=v) | ~Q(text=v))


def in_when(v: str) -> list[Out]:
    return EveryField.objects.filter(integer=Case(When(char=v, then=Value(1)), default=Value(0)))


def in_search_query(v: str) -> list[Out]:
    return EveryField.objects.annotate(vector=SearchVector("text")).filter(vector=SearchQuery(v))


def int_in_value(v: int) -> list[Out]:
    return EveryField.objects.filter(integer=Value(v) + F("small"))


def int_beside_f(v: int) -> list[Out]:
    return EveryField.objects.filter(integer=F("small") + v)


def int_in_when(v: int) -> list[Out]:
    return EveryField.objects.filter(integer=Case(When(small=v, then=v), default=Value(0)))


@pytest.mark.parametrize(
    "fn",
    [in_value, in_q, in_when, in_search_query, int_in_value, int_beside_f, int_in_when],
    ids=lambda fn: fn.__name__,
)
def test_what_may_be_given_a_parameter_binds_what_django_writes(fn: Callable[..., Any]) -> None:
    """The classes in ``purity._TAKE_A_PARAMETER``, and an operand of an expression."""
    shape = read_shape(list[Out])
    kind = typing.get_type_hints(fn)["v"]
    plan = capture(fn, read_params(fn, "/x"), shape, max_cases=64)
    for value in VALUES[kind]:
        expected = compiled(select_columns(fn(value), shape), "default")
        statement = plan.statement_for({"v": value})
        got = statement and (statement.sql, [(type(arg), arg) for arg in statement.bind({"v": value})])
        assert got == expected, value


def test_every_listed_lookup_is_one_that_these_tests_try() -> None:
    tried = {_django_name(lookup) for field in FIELDS for _, lookup in lookups_of(field)}
    # Full-text search has its own tests, in test_capture.py.
    assert CHECKED_LOOKUPS - tried == {"django.contrib.postgres.search.SearchVectorExact"}
