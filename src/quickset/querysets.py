"""How quickset calls a route function and reads the QuerySet that it returns.

Every tier uses these two functions, so the tiers cannot disagree about which
rows and which columns a route asks for.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from typing import Any

from django.db.models import QuerySet

from .errors import QuicksetError
from .shape import Shape


class NotAQuerySet(QuicksetError):
    """The function of a route did not return a lazy QuerySet."""


def call_route_function(fn: Callable[..., Any], args: tuple[Any, ...], kwargs: Mapping[str, Any]) -> QuerySet:
    """Call ``fn`` and return its QuerySet, which must not be evaluated yet.

    Bolt handlers are usually ``async def``. A route function only builds a
    QuerySet, so its coroutine ends without a suspension, and one ``send``
    runs it to the end.
    """
    result = fn(*args, **kwargs)
    if inspect.iscoroutine(result):
        result = _run_to_end(result, fn)
    if not isinstance(result, QuerySet):
        raise NotAQuerySet(
            f"{fn.__qualname__} must return a QuerySet, and returned {type(result).__name__}. "
            "A quickset route builds the query and does not evaluate it."
        )
    if result._result_cache is not None:
        raise NotAQuerySet(f"{fn.__qualname__} returned a QuerySet that is already evaluated.")
    return result


def _run_to_end(coroutine: Any, fn: Callable[..., Any]) -> Any:
    try:
        coroutine.send(None)
    except StopIteration as stop:
        return stop.value
    coroutine.close()
    raise NotAQuerySet(f"{fn.__qualname__} awaits. A quickset route only builds a QuerySet.")


def select_columns(queryset: QuerySet, shape: Shape) -> QuerySet:
    """Return the QuerySet that reads the columns of ``shape`` as tuples.

    A single-object route reads the first row only.
    """
    rows = queryset.values_list(*shape.names)
    return rows if shape.many else rows[:1]
