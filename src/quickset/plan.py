"""The plan of a route: the SQL that Django would write, captured once.

Django does not always write the same statement for one QuerySet. The value
of a parameter can change the text:

* ``filter(active=True)`` compiles to ``WHERE active`` and ``False`` to
  ``WHERE NOT active``.
* An ``int`` outside the range of its column makes Django drop the condition,
  or return no rows with no query at all.

A plan therefore holds one statement for each *case*: one combination of
parameter ranges within which the statement text is fixed. An :class:`Axis`
splits the values of one parameter into those ranges.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .params import ParamKind

# Where the behaviour of Django can change for an ``int``: the lowest value of
# each integer column type, and one above the highest value of each.
# A range of an axis starts at one of these and ends before the next.
INT_CUTS: tuple[int, ...] = (-(2**63), -(2**31), -(2**15), 0, 2**15, 2**31, 2**63)


@dataclass(frozen=True, slots=True)
class Slot:
    """One ``%s`` placeholder of a statement.

    It holds the name of the request parameter to bind there, or a constant
    that the function of the route wrote into the QuerySet.

    Django can wrap a value before it binds it. With psycopg 3, an ``int`` for
    an integer column becomes ``Int4(value)``, which tells PostgreSQL its
    type. ``adapt`` is that wrapper, so a plan binds what Django would bind.
    """

    param: str | None = None
    value: Any = None
    adapt: Callable[[Any], Any] | None = None

    def resolve(self, values: Mapping[str, Any]) -> Any:
        if self.param is None:
            return self.value
        value = values[self.param]
        return value if self.adapt is None else self.adapt(value)


@dataclass(frozen=True, slots=True)
class Statement:
    """A SQL statement as Django wrote it, with ``%s`` placeholders."""

    sql: str
    slots: tuple[Slot, ...]

    def bind(self, values: Mapping[str, Any]) -> list[Any]:
        """Return the arguments of the statement for one request."""
        return [slot.resolve(values) for slot in self.slots]


@dataclass(frozen=True, slots=True)
class Axis:
    """How the values of one parameter split into ranges.

    An ``int`` axis has the ranges ``(-inf, cuts[0])``, ``[cuts[0], cuts[1])``
    and so on, up to ``[cuts[-1], +inf)``. A ``bool`` axis has two ranges,
    ``False`` then ``True``.
    """

    param: str
    kind: ParamKind
    cuts: tuple[int, ...] = ()

    @property
    def size(self) -> int:
        return 2 if self.kind is ParamKind.BOOL else len(self.cuts) + 1

    def index(self, value: Any) -> int:
        """Return the range that ``value`` is in."""
        if self.kind is ParamKind.BOOL:
            return int(value)
        return bisect_right(self.cuts, value)

    def bounds(self, index: int) -> tuple[int | None, int | None]:
        """Return the lowest and the highest ``int`` of a range. ``None`` is no limit."""
        low = self.cuts[index - 1] if index > 0 else None
        high = self.cuts[index] - 1 if index < len(self.cuts) else None
        return low, high


# What Django does to a column value in Python after it reads it.
NO_CONVERSION = ""
# `int(value)`, which Django applies to an integer expression such as Count().
INT_CONVERSION = "int"
# Anything else, for example the `from_db_value` of a JSONField.
PYTHON_CONVERSION = "python"


@dataclass(frozen=True, slots=True)
class Column:
    """One column of the result, which is one field of the response Struct."""

    name: str
    wire_name: str
    # `get_internal_type()` of the Django field that the column reads.
    internal_type: str
    nullable: bool
    # True for a model field. False for an annotation of the QuerySet.
    from_field: bool
    # One of the *_CONVERSION constants above.
    conversion: str = NO_CONVERSION
    # The converters, and the expression that Django passes to each of them.
    converters: tuple[Callable[..., Any], ...] = ()
    expression: Any = None


@dataclass(frozen=True, slots=True)
class Plan:
    """Every statement of a route, and how to pick one for a request.

    ``cases`` is in row-major order over ``axes``. A case is ``None`` when
    Django knows the result is empty and sends no query.
    """

    alias: str
    axes: tuple[Axis, ...]
    cases: tuple[Statement | None, ...]
    columns: tuple[Column, ...]

    @property
    def converted_columns(self) -> tuple[tuple[int, Column], ...]:
        """The position and the column of each value that Django converts in Python."""
        return tuple((position, column) for position, column in enumerate(self.columns) if column.converters)

    def case_index(self, values: Mapping[str, Any]) -> int:
        index = 0
        for axis in self.axes:
            index = index * axis.size + axis.index(values[axis.param])
        return index

    def statement_for(self, values: Mapping[str, Any]) -> Statement | None:
        """Return the statement for one request, or ``None`` for an empty result."""
        return self.cases[self.case_index(values)]
