"""The request parameters of a route, read from the signature of its function.

quickset handles the parameters whose value it can prove safe to bind into a
fixed SQL statement: a plain ``int``, ``str`` or ``bool``, from the path or
the query string. Every other parameter makes the route ineligible for the
plan tiers, so it stays a normal Django-Bolt route.
"""

from __future__ import annotations

import inspect
import re
import typing
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from .errors import NotEligible

# `{name}` in a Bolt path. A converter, as in `{name:path}`, is captured too so
# that it can be refused.
_PATH_PARAM = re.compile(r"\{([^{}:]+)(?::([^{}]+))?\}")

# Bolt gives a parameter with one of these names the request object.
_REQUEST_NAMES = frozenset({"request", "req"})


class ParamKind(Enum):
    """The type of a request parameter."""

    INT = "int"
    STR = "str"
    BOOL = "bool"


_KIND_OF_TYPE: dict[type, ParamKind] = {int: ParamKind.INT, str: ParamKind.STR, bool: ParamKind.BOOL}


class ParamSource(Enum):
    """Where Bolt reads a request parameter from."""

    PATH = "path"
    QUERY = "query"


@dataclass(frozen=True, slots=True)
class ParamSpec:
    """One request parameter of a route."""

    name: str
    kind: ParamKind
    source: ParamSource
    required: bool
    default: Any = None


def path_param_names(path: str) -> tuple[str, ...]:
    """Return the names of the ``{name}`` parameters of a Bolt path, in order."""
    names = []
    for match in _PATH_PARAM.finditer(path):
        name, converter = match.group(1), match.group(2)
        if converter is not None:
            raise NotEligible(
                "path-converter",
                f"the path parameter {{{name}:{converter}}} has a converter; only a plain {{{name}}} is supported",
            )
        names.append(name)
    return tuple(names)


def read_params(fn: Callable[..., Any], path: str) -> tuple[ParamSpec, ...]:
    """Read the request parameters of ``fn``, a route function for ``path``.

    Raises :class:`NotEligible` for a signature that the plan tiers cannot
    serve. The function is still a valid Bolt handler in that case.
    """
    in_path = path_param_names(path)
    signature = inspect.signature(fn)
    hints = typing.get_type_hints(fn, include_extras=True)

    specs = []
    for parameter in signature.parameters.values():
        specs.append(_read_param(parameter, hints, in_path))

    declared = {spec.name for spec in specs}
    for name in in_path:
        if name not in declared:
            raise NotEligible(
                "path-param-unused",
                f"the path parameter {{{name}}} is not a parameter of the function",
            )
    return tuple(specs)


def _read_param(parameter: inspect.Parameter, hints: dict[str, Any], in_path: tuple[str, ...]) -> ParamSpec:
    name = parameter.name
    if parameter.kind not in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY):
        raise NotEligible("param-kind", f"the parameter {name!r} is {parameter.kind.description}")
    if name in _REQUEST_NAMES:
        raise NotEligible("request-param", f"the function takes the request object ({name!r})")

    annotation = hints.get(name, inspect.Parameter.empty)
    kind = _KIND_OF_TYPE.get(annotation) if isinstance(annotation, type) else None
    if kind is None:
        shown = "no type" if annotation is inspect.Parameter.empty else repr(annotation)
        raise NotEligible(
            "param-type",
            f"the parameter {name!r} has {shown}; only a plain int, str or bool is supported",
        )

    has_default = parameter.default is not inspect.Parameter.empty
    if name in in_path:
        if has_default:
            raise NotEligible("path-param-default", f"the path parameter {name!r} has a default")
        return ParamSpec(name, kind, ParamSource.PATH, required=True)

    if not has_default:
        return ParamSpec(name, kind, ParamSource.QUERY, required=True)
    # `type(...) is` and not isinstance: True is an int, and a marker such as
    # Query(1) is not a plain value.
    if type(parameter.default) is not annotation:
        raise NotEligible(
            "param-default",
            f"the default of {name!r} is {parameter.default!r}; a default must be a plain {annotation.__name__}",
        )
    return ParamSpec(name, kind, ParamSource.QUERY, required=False, default=parameter.default)
