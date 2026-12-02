"""The response shape of a route: which Struct it returns, and one row or many."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, get_args, get_origin

import msgspec

from .errors import RouteDefinitionError


@dataclass(frozen=True, slots=True)
class Shape:
    """What a route returns.

    ``names`` are the fields of the Struct, which are also the names that the
    QuerySet is read by. ``wire_names`` are the JSON keys, in the same order.
    They differ when the Struct renames a field.
    """

    struct: type[msgspec.Struct]
    many: bool
    names: tuple[str, ...]
    wire_names: tuple[str, ...]
    # False when a field holds another Struct. Bolt reads such a field across
    # a relation, which the plan tiers do not do.
    flat: bool

    @property
    def response_type(self) -> Any:
        """The type to give Bolt as ``response_model``."""
        return list[self.struct] if self.many else self.struct  # type: ignore[name-defined]


def read_shape(response_type: Any) -> Shape:
    """Read the shape of ``response_type``: ``list[Struct]`` or ``Struct``."""
    many = get_origin(response_type) is list
    struct = get_args(response_type)[0] if many and get_args(response_type) else response_type
    if not _is_plain_struct(struct):
        raise RouteDefinitionError(
            f"A quickset route returns list[Struct] or Struct, where Struct is a msgspec.Struct. Got {response_type!r}."
        )
    return Shape(
        struct=struct,
        many=many,
        names=tuple(struct.__struct_fields__),
        wire_names=tuple(struct.__struct_encode_fields__),
        flat=_is_flat(struct),
    )


def _is_plain_struct(candidate: Any) -> bool:
    return (
        isinstance(candidate, type)
        and issubclass(candidate, msgspec.Struct)
        # A Bolt Serializer is a Struct with its own loading and dumping rules.
        and not getattr(candidate, "__is_bolt_serializer__", False)
    )


def _is_flat(struct: type[msgspec.Struct]) -> bool:
    try:
        fields = msgspec.structs.fields(struct)
    except NameError:
        # A forward reference that does not resolve yet. Bolt treats such a
        # Struct as nested, so do the same.
        return False
    return not any(_holds_struct(field.type) for field in fields)


def _holds_struct(annotation: Any) -> bool:
    if isinstance(annotation, type) and issubclass(annotation, msgspec.Struct):
        return True
    return any(_holds_struct(argument) for argument in get_args(annotation))
