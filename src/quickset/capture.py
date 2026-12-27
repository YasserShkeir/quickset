"""Capture the SQL of a route: run its function with sample values and record
what Django writes.

Nothing here parses SQL or guesses what a lookup does. The function runs
with different sample values, Django compiles each QuerySet, and the compiled
statements are compared:

* A placeholder that holds the sample of one parameter in every run is where
  that parameter is bound.
* A placeholder that holds the same value in every run is a constant.
* Any other difference means the statement depends on the values in a way
  quickset cannot reproduce. The route is then not eligible, and stays a
  normal Django-Bolt route.

A run can only show what Django does with the values of that run. So the
samples are chosen to be the values that Django treats in a way of its own:
both ends of every range of an ``int`` (see :mod:`quickset.plan`), strings
with the characters that an escape changes, and the empty string.

Samples find where a value goes. They cannot vouch for code that nobody has
read, so every run is watched, and a route whose query runs code from outside
Django is refused (see :mod:`quickset.watch`).

See :mod:`quickset.plan` for why one route can have several statements.
"""

from __future__ import annotations

import datetime
import inspect
import itertools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.exceptions import EmptyResultSet
from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.models import QuerySet
from django.db.models.expressions import Col
from django.utils import timezone

from .errors import NotEligible
from .params import ParamKind, ParamSpec
from .plan import (
    INT_CONVERSION,
    INT_CUTS,
    NO_CONVERSION,
    PYTHON_CONVERSION,
    Axis,
    Column,
    Plan,
    Slot,
    Statement,
)
from .purity import check_pure
from .querysets import NotAQuerySet, call_route_function, select_columns
from .shape import Shape
from .watch import Watcher

# An int far outside every column type, for a range with no limit.
_FAR = 10**30

# The active time zone of each of the two runs of a statement. The names are
# not real zones: Django only writes the name into the statement.
_ZONES = (
    datetime.timezone(datetime.timedelta(hours=-11), "quickset_zone_a"),
    datetime.timezone(datetime.timedelta(hours=13), "quickset_zone_b"),
)

# What every sample string contains. Django sometimes binds a value that it
# derived from a string, and for some strings only: `iexact` is a LIKE on
# SQLite, and Django escapes the wildcards and the backslash in the value. A
# sample without those characters comes out unchanged, and the placeholder
# would pass for the parameter itself. So a sample has the characters that an
# escape or a normaliser changes: the LIKE wildcards and the backslash, both
# quotes, both cases of a letter, and an accented letter in its composed and
# its decomposed form. White space at both ends is added in _str_samples.
_MARKS = "%_\\'\"Qq\u00e9e\u0301"

# The range of a candidate axis that holds small positive numbers. Other
# parameters keep a value from it while one parameter is examined.
_BASE_RANGE = Axis("", ParamKind.INT, INT_CUTS).index(1)

Values = Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class _Trace:
    """What Django compiled for one run. ``sql`` is None for an empty result."""

    sql: str | None
    args: tuple[Any, ...]


class _Tracer:
    """Runs the function of a route with sample values and compiles the result."""

    def __init__(self, fn: Callable[..., Any], shape: Shape) -> None:
        self._fn = fn
        self._shape = shape
        self._watcher = Watcher(getattr(inspect.unwrap(fn), "__code__", None))
        self._connection: BaseDatabaseWrapper | None = None
        self.alias: str | None = None
        self.columns: tuple[Column, ...] | None = None

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()

    def trace(self, values: Values) -> _Trace:
        try:
            with self._watcher.watching():
                queryset = select_columns(call_route_function(self._fn, (), values), self._shape)
            compiler = queryset.query.get_compiler(connection=self._connection_for(queryset))
            try:
                with self._watcher.watching():
                    sql, args = compiler.as_sql()
            except EmptyResultSet:
                return _Trace(None, ())
            if self.columns is None:
                # The converters that a field gives now are kept for every request.
                with self._watcher.watching():
                    self.columns = _read_columns(compiler, queryset, self._shape)
            return _Trace(sql, tuple(args))
        except NotEligible:
            raise
        except NotAQuerySet as exc:
            raise NotEligible("not-a-queryset", str(exc)) from exc
        except Exception as exc:
            raise NotEligible(
                "capture-failed",
                f"running the function with sample values raised {type(exc).__name__}: {exc}",
            ) from exc

    def _connection_for(self, queryset: QuerySet) -> BaseDatabaseWrapper:
        """Return a private connection wrapper for the database of the QuerySet.

        The compiler needs a connection object for its SQL dialect. A private
        one keeps the connection of the current thread untouched, also when
        the backend opens it to read the server version.
        """
        if queryset.query.select_for_update:
            raise NotEligible("select-for-update", "the QuerySet uses select_for_update()")
        alias = queryset.db
        if self.alias is None:
            if settings.DATABASE_ROUTERS:
                raise NotEligible(
                    "db-router",
                    "DATABASE_ROUTERS is set, and a plan would fix the database that a router picks per request",
                )
            self.alias = alias
            self._connection = connections.create_connection(alias)
        elif alias != self.alias:
            raise NotEligible(
                "db-varies", f"the QuerySet reads {alias!r} and {self.alias!r} for different values"
            )
        assert self._connection is not None
        return self._connection


def capture(fn: Callable[..., Any], params: Sequence[ParamSpec], shape: Shape, *, max_cases: int) -> Plan:
    """Capture the plan of a route. Raises :class:`NotEligible` when it cannot."""
    if not shape.flat:
        raise NotEligible("nested-struct", f"{shape.struct.__name__} has a field that holds another Struct")
    check_pure(fn, [spec.name for spec in params])

    tracer = _Tracer(fn, shape)
    try:
        axes = tuple(_find_axis(tracer, spec, params) for spec in params)
        split = tuple(axis for axis in axes if axis.size > 1)
        case_count = 1
        for axis in split:
            case_count *= axis.size
        if case_count > max_cases:
            raise NotEligible(
                "too-many-cases",
                f"the query has {case_count} variants across its parameter ranges, above the limit of {max_cases}",
            )
        cases = tuple(
            _statement(tracer, _runs_for_case(params, axes, split, indexes))
            for indexes in itertools.product(*(range(axis.size) for axis in split))
        )
        if tracer.columns is None or tracer.alias is None:
            # Every case was empty: Django never wrote a statement.
            raise NotEligible(
                "always-empty", "the QuerySet is empty for every value, so there is no query to capture"
            )
        return Plan(alias=tracer.alias, axes=split, cases=cases, columns=tracer.columns)
    finally:
        tracer.close()


# ---------------------------------------------------------------------------
# Sample values


def _int_samples(low: int | None, high: int | None, offset: int) -> tuple[int, int]:
    """Return two different ints of a range, ``offset`` away from its ends."""
    first = low + offset if low is not None else (high if high is not None else 0) - _FAR - offset
    second = high - offset if high is not None else (low if low is not None else 0) + _FAR + offset
    return first, second


def _samples(
    spec: ParamSpec, position: int, axis: Axis, index: int, *, exact: bool = False
) -> tuple[Any, Any]:
    """Return the value of a parameter in each of the two runs of a case.

    ``position`` makes the samples of two parameters differ, so a placeholder
    can match only one of them. ``exact`` uses the ends of an int range.
    """
    if spec.kind is ParamKind.BOOL:
        value = bool(index)
        return value, value
    if spec.kind is ParamKind.STR:
        return _str_samples(position)
    return _int_samples(*axis.bounds(index), offset=0 if exact else position + 1)


def _str_samples(position: int) -> tuple[str, str]:
    """Return the two sample strings of the parameter at ``position``.

    Both contain ``_MARKS`` and have white space at both ends. They differ in
    length and at every index, counted from the start and from the end. So a
    value that Django derives from the string, from a part of it or from its
    length is not the same in the two runs, and cannot pass for a constant.
    """
    tag = chr(0x3B1 + position)  # one Greek letter for each parameter
    return f" a{_MARKS}{tag}\t", f"\t{_MARKS}{tag}bc "


def _base_runs(params: Sequence[ParamSpec]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return two runs with an ordinary value for each parameter."""
    candidate = {spec.name: _candidate_axis(spec) for spec in params}
    first, second = {}, {}
    for position, spec in enumerate(params):
        index = _BASE_RANGE if spec.kind is ParamKind.INT else 0
        first[spec.name], second[spec.name] = _samples(spec, position, candidate[spec.name], index)
    return first, second


def _candidate_axis(spec: ParamSpec) -> Axis:
    """Return the finest split of a parameter: every range where Django can change."""
    return Axis(spec.name, spec.kind, INT_CUTS if spec.kind is ParamKind.INT else ())


def _runs_for_case(
    params: Sequence[ParamSpec],
    axes: Sequence[Axis],
    split: Sequence[Axis],
    indexes: Sequence[int],
) -> tuple[dict[str, Any], dict[str, Any]]:
    index_of = {axis.param: index for axis, index in zip(split, indexes, strict=True)}
    first, second = {}, {}
    for position, (spec, axis) in enumerate(zip(params, axes, strict=True)):
        first[spec.name], second[spec.name] = _samples(spec, position, axis, index_of.get(spec.name, 0))
    return first, second


# ---------------------------------------------------------------------------
# From traces to statements


def _find_axis(tracer: _Tracer, spec: ParamSpec, params: Sequence[ParamSpec]) -> Axis:
    """Find the ranges of one parameter within which the statement is fixed.

    Each candidate range is traced at its two ends, while the other
    parameters keep an ordinary value. Two neighbours with the same statement
    are one range.
    """
    candidate = _candidate_axis(spec)
    if spec.kind is not ParamKind.INT:
        return candidate
    position = [other.name for other in params].index(spec.name)
    base = _base_runs(params)
    statements = []
    for index in range(candidate.size):
        ends = _samples(spec, position, candidate, index, exact=True)
        runs = tuple({**run, spec.name: value} for run, value in zip(base, ends, strict=True))
        statements.append(_statement(tracer, runs))
    cuts = tuple(
        cut
        for cut, before, after in zip(INT_CUTS, statements, statements[1:], strict=False)
        if before != after
    )
    return Axis(spec.name, ParamKind.INT, cuts)


def _with_empty_strings(runs: Sequence[Values]) -> tuple[Values, ...]:
    """Add a run in which every string parameter is empty, when there is one.

    The empty string can have a meaning of its own: Oracle reads it as NULL,
    and Django then writes ``IS NULL``. No other sample would show that.
    """
    first = runs[0]
    if not any(isinstance(value, str) for value in first.values()):
        return tuple(runs)
    return (*runs, {name: "" if isinstance(value, str) else value for name, value in first.items()})


def _statement(tracer: _Tracer, runs: Sequence[Values]) -> Statement | None:
    """Trace each run and return their common statement, or None when empty.

    The first two runs have different active time zones, so a statement that
    depends on the time zone differs between them, as one that depends on a
    value does.
    """
    runs = _with_empty_strings(runs)
    zones = [_ZONES[index % len(_ZONES)] for index in range(len(runs))]
    traces = []
    for run, zone in zip(runs, zones, strict=True):
        with timezone.override(zone):
            traces.append(tracer.trace(run))
    first = traces[0]
    for trace in traces[1:]:
        if trace.sql != first.sql or len(trace.args) != len(first.args):
            raise NotEligible(
                "value-dependent-sql",
                "the SQL text changes with the value of a parameter in a way that is not a known range",
            )
    if first.sql is None:
        return None
    slots = tuple(
        _slot([trace.args[position] for trace in traces], runs, zones) for position in range(len(first.args))
    )
    return Statement(first.sql, slots)


def _slot(seen: Sequence[Any], runs: Sequence[Values], zones: Sequence[datetime.tzinfo]) -> Slot:
    """Decide what one placeholder holds, from its value in each run."""
    if all(_same(value, seen[0]) for value in seen):
        return Slot(value=seen[0])
    if all(_same(value, zone.tzname(None)) for value, zone in zip(seen, zones, strict=True)):
        raise NotEligible(
            "time-zone",
            "the query depends on the active time zone (for example a __date lookup on a datetime), "
            "which a fixed statement would freeze",
        )
    matches = [
        (name, adapt)
        for name in runs[0]
        for holds, adapt in [_holds_param(seen, [run[name] for run in runs])]
        if holds
    ]
    if len(matches) != 1:
        raise NotEligible(
            "derived-value",
            "the query uses a value that is computed from a parameter (for example a contains lookup), "
            "which a fixed statement cannot reproduce",
        )
    name, adapt = matches[0]
    return Slot(param=name, adapt=adapt)


def _holds_param(seen: Sequence[Any], samples: Sequence[Any]) -> tuple[bool, type | None]:
    """Return whether a placeholder holds a parameter in every run, and the wrapper if it has one.

    Django can wrap a value before it binds it: with psycopg 3, an int for an
    integer column becomes ``Int4(value)``. The wrapper is accepted when it
    is one subclass of the sample type that builds each seen value from its sample.
    """
    pairs = list(zip(seen, samples, strict=True))
    if all(_same(value, sample) for value, sample in pairs):
        return True, None
    wrapper = type(seen[0])
    if wrapper is bool or not all(
        type(value) is wrapper and isinstance(value, type(sample)) and not isinstance(sample, bool)
        for value, sample in pairs
    ):
        return False, None
    try:
        wrapped = all(_same(wrapper(sample), value) for value, sample in pairs)
    except Exception:
        return False, None
    return (True, wrapper) if wrapped else (False, None)


def _same(left: Any, right: Any) -> bool:
    # The type too: True == 1 in Python, and a bool is not an int parameter.
    return type(left) is type(right) and left == right


def _read_columns(compiler: Any, queryset: QuerySet, shape: Shape) -> tuple[Column, ...]:
    """Describe the selected columns, with what Django does to each value in Python."""
    expressions = [expression for expression, _, _ in compiler.select]
    if len(expressions) != len(shape.names):
        raise NotEligible(
            "column-count", "the QuerySet selects a different number of columns than the Struct has"
        )
    base_alias = queryset.query.get_initial_alias()
    columns = []
    for name, wire_name, expression in zip(shape.names, shape.wire_names, expressions, strict=True):
        # A converter of the database backend belongs to one connection. The
        # plan tier applies converters on the connection of each request, so
        # only the converters of the field or the expression are kept.
        if compiler.connection.ops.get_db_converters(expression):
            raise NotEligible(
                "db-converter",
                f"the database backend converts the column {name!r} in Python after it reads it",
            )
        converters = tuple(expression.get_db_converters(compiler.connection))
        internal_type = _internal_type(expression.output_field)
        from_field = isinstance(expression, Col) and expression.alias == base_alias
        columns.append(
            Column(
                name=name,
                wire_name=wire_name,
                internal_type=internal_type,
                # Only a column of the model itself is known to be NOT NULL.
                nullable=expression.target.null if from_field else True,
                from_field=from_field,
                conversion=_conversion(expression, converters, internal_type),
                converters=converters,
                expression=expression,
            )
        )
    return tuple(columns)


def _conversion(expression: Any, converters: tuple[Any, ...], internal_type: str) -> str:
    if not converters:
        return NO_CONVERSION
    # Django gives an integer expression, such as Count(), the converter int(value).
    only_coerces = len(converters) == 1 and converters[0] is getattr(expression, "convert_value", None)
    if only_coerces and internal_type.endswith("IntegerField"):
        return INT_CONVERSION
    return PYTHON_CONVERSION


def _internal_type(field: Any) -> str:
    """Return the internal type of a field. A relation gives the type of its target."""
    while getattr(field, "target_field", None) is not None and field.target_field is not field:
        field = field.target_field
    internal_type: str = field.get_internal_type()
    return internal_type
