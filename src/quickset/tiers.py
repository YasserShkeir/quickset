"""The tiers of a route, and the Bolt handler of each Python tier.

A route is served by the highest tier that it is eligible for:

``ORM``
    Django builds the SQL on each request. For a list route this is the
    function itself, registered as a normal Django-Bolt handler, so it is
    exactly what the project had before quickset.

``PLAN``
    The SQL was captured once (:mod:`quickset.capture`). A request picks its
    statement and runs it on Django's own connection. The rows then go
    through the same Bolt code as on the ORM tier: validation against the
    response type, and JSON encoding.

``NATIVE``
    The same plan, run by the Rust executor through a Django-Bolt native
    route. No Python runs for the request.
"""

from __future__ import annotations

import enum
import functools
import inspect
import typing
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from django.db import connections

from .params import ParamSpec
from .plan import Column, Plan, Statement
from .querysets import call_route_function, select_columns
from .shape import Shape


class Tier(enum.IntEnum):
    """How a route is served. A higher tier does less work for a request."""

    ORM = 0
    PLAN = 1
    NATIVE = 2

    @classmethod
    def parse(cls, value: Tier | str) -> Tier:
        if isinstance(value, Tier):
            return value
        try:
            return cls[str(value).upper()]
        except KeyError:
            names = ", ".join(repr(tier.name.lower()) for tier in cls)
            raise ValueError(f"Unknown tier {value!r}. The tiers are {names}.") from None

    def __str__(self) -> str:
        return self.name.lower()


Rows = Sequence[tuple[Any, ...]]

# How the plan tier reads on the event loop of Django-Bolt: a function that
# runs one statement there, or gives None when it cannot, and a function that
# runs a callable on a thread instead. See `bolt_compat.loop_reader`.
LoopReader = tuple[
    Callable[[str, str, Any], Awaitable[Rows | None]],
    Callable[..., Awaitable[Any]],
]


def row_finisher(shape: Shape, not_found: type[Exception]) -> Callable[[Rows], Any]:
    """Return the function that turns rows into the value a handler returns.

    The value is keyed by the wire names of the Struct, as Bolt keys the rows
    of a QuerySet that a handler returns. Bolt then validates and encodes it
    as it does for its own rows. A single-object route with no row raises
    ``not_found``.
    """
    wire_names = shape.wire_names

    if shape.many:

        def finish_many(rows: Rows) -> list[dict[str, Any]]:
            return [dict(zip(wire_names, row, strict=True)) for row in rows]

        return finish_many

    def finish_one(rows: Rows) -> dict[str, Any]:
        if not rows:
            raise not_found()
        return dict(zip(wire_names, rows[0], strict=True))

    return finish_one


def convert_rows(rows: Rows, converted: Sequence[tuple[int, Column]], connection: Any) -> Rows:
    """Apply the converters of Django to the rows of a cursor, as its SQL compiler does.

    The ORM does this for each QuerySet. A plan reads the cursor directly, so
    it must do the same, for example to decode a JSONField.
    """
    result = []
    for row in rows:
        values = list(row)
        for position, column in converted:
            value = values[position]
            for converter in column.converters:
                value = converter(value, column.expression, connection)
            values[position] = value
        result.append(tuple(values))
    return result


def orm_handler(fn: Callable[..., Any], shape: Shape, finish: Callable[[Rows], Any]) -> Callable[..., Any]:
    """Return the ORM-tier handler of a single-object route.

    A list route needs none: its function is already a Bolt handler. Bolt has
    no rule for a QuerySet with a single-object response type, so this
    handler reads the first row.
    """

    # `wraps` sets __wrapped__, so Bolt reads the parameters and the source of
    # the function itself, and runs this handler on its ORM thread pool as it
    # would run the function.
    @functools.wraps(fn)
    def handler(*args: Any, **kwargs: Any) -> Any:
        return finish(list(select_columns(call_route_function(fn, args, kwargs), shape)))

    return handler


def plan_handler(
    fn: Callable[..., Any],
    params: Sequence[ParamSpec],
    shape: Shape,
    plan: Plan,
    finish: Callable[[Rows], Any],
    loop_reader: LoopReader | None = None,
) -> Callable[..., Any]:
    """Return the PLAN-tier handler: run the captured statement on a connection of Django.

    With ``loop_reader``, the handler is ``async`` and the statement runs on
    the event loop of Django-Bolt, where no thread waits for the database.
    Without it, the handler is a ``def`` that Bolt runs on its ORM thread pool.
    """
    alias = plan.alias
    names = tuple(spec.name for spec in params)
    # Bolt leaves out an optional parameter that the request does not have.
    defaults = {spec.name: spec.default for spec in params if not spec.required}
    statement_for = plan.statement_for
    converted = plan.converted_columns

    def finish_rows(rows: Rows) -> Any:
        if converted:
            rows = convert_rows(rows, converted, connections[alias])
        return finish(rows)

    if loop_reader is None:
        # Bolt reads the source of a handler to see if it blocks, and looks for
        # a cursor of `connection`. Keep that call in this function, so that
        # Bolt runs the handler on its ORM thread pool and not on the event loop.
        def handler(*args: Any, **kwargs: Any) -> Any:
            values = {**defaults, **dict(zip(names, args, strict=False)), **kwargs}
            statement = statement_for(values)
            if statement is None:
                return finish(())
            connection = connections[alias]
            with connection.cursor() as cursor:
                rows = _execute(cursor, statement, values)
            return finish_rows(rows)

    else:
        read_on_loop, run_on_thread = loop_reader

        async def handler(*args: Any, **kwargs: Any) -> Any:  # type: ignore[misc]
            values = {**defaults, **dict(zip(names, args, strict=False)), **kwargs}
            statement = statement_for(values)
            if statement is None:
                return finish(())
            rows = await read_on_loop(alias, statement.sql, statement.bind(values))
            if rows is None:
                # The loop cannot run this read now. Django-Bolt gives the same
                # answer for its own QuerySets, and uses a thread.
                rows = await run_on_thread(read_on_thread, alias, statement, values)
            return finish_rows(rows)

    _present_as(handler, fn, shape)
    return handler


def _execute(cursor: Any, statement: Statement, values: Mapping[str, Any]) -> Rows:
    cursor.execute(statement.sql, statement.bind(values))
    rows: Rows = cursor.fetchall()
    return rows


def read_on_thread(alias: str, statement: Statement, values: Mapping[str, Any]) -> Rows:
    """Run a statement on the Django connection of the current thread."""
    with connections[alias].cursor() as cursor:
        return _execute(cursor, statement, values)


def _present_as(handler: Callable[..., Any], fn: Callable[..., Any], shape: Shape) -> None:
    """Give ``handler`` the name, the parameters and the response type of ``fn``.

    Bolt reads these to bind the request and to write the OpenAPI document.
    The annotations are resolved here, because Bolt would resolve a string
    annotation in the globals of this module, not in those of ``fn``.
    """
    hints = typing.get_type_hints(fn, include_extras=True)
    signature = inspect.signature(fn)
    parameters = [
        parameter.replace(annotation=hints.get(name, parameter.annotation))
        for name, parameter in signature.parameters.items()
    ]
    response_type = shape.response_type
    handler.__signature__ = signature.replace(  # type: ignore[attr-defined]
        parameters=parameters, return_annotation=response_type
    )
    handler.__annotations__ = {
        **{name: hints[name] for name in signature.parameters if name in hints},
        "return": response_type,
    }
    handler.__name__ = fn.__name__
    handler.__qualname__ = fn.__qualname__
    handler.__module__ = fn.__module__
    handler.__doc__ = fn.__doc__
