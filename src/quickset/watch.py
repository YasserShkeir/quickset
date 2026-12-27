"""See which code runs while Django builds and compiles a QuerySet.

:mod:`quickset.purity` reads the source of a route function. That is not
enough: ``filter(phone=q)`` is pure to read, and it runs ``get_prep_value`` of
the field and ``as_sql`` of the lookup. When those belong to Django, quickset
knows what they do with a value. When they belong to the project or to a
third-party package, they can read the clock or the current tenant, or treat
one value in a way of its own, and no number of sample runs would show it.

So the sample runs are watched. A route is refused when:

* a Python function runs that is not part of Django, its database driver or
  the standard library;
* a field or a lookup has a method that cannot be watched, such as one behind
  ``lru_cache`` or one written in C;
* a lazy value is evaluated, or Django reads the active language;
* a lookup is not in :data:`CHECKED_LOOKUPS`.

What counts is the code that runs, not the class. A field that only changes
``pre_save`` or a form widget runs none of its own code here, and is accepted.
"""

from __future__ import annotations

import gc
import sys
import sysconfig
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import cache, cached_property
from pathlib import Path
from types import CodeType, FrameType, FunctionType
from typing import Any

from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.models import Field, Lookup
from django.db.models.expressions import BaseExpression
from django.utils.functional import Promise
from django.utils.functional import cached_property as django_cached_property

from .errors import NotEligible

# Code of these packages may run. `django.contrib` is not here as a whole:
# GeoDjango, for one, has lookups that nobody has checked.
_KNOWN_PACKAGES = (
    "django.apps",
    "django.conf",
    "django.contrib.contenttypes",
    "django.contrib.postgres",
    "django.core",
    "django.db",
    "django.dispatch",
    "django.utils",
    "asgiref",
    "psycopg",
    "psycopg2",
    "MySQLdb",
    "pymysql",
    "oracledb",
    "quickset",
)
_LANGUAGE = "django.utils.translation"

# The lookups whose treatment of a value is checked, for every field of Django
# that has them, by tests/test_lookups.py: what a plan binds is compared with
# what Django writes for the same value. A lookup that is not here is refused.
_LOOKUPS = "django.db.models.lookups"
_RELATED = "django.db.models.fields.related_lookups"
_JSON = "django.db.models.fields.json"
_POSTGRES = "django.contrib.postgres"
CHECKED_LOOKUPS = frozenset(
    {
        f"{_LOOKUPS}.{name}"
        for name in (
            "Exact",
            "IExact",
            "GreaterThan",
            "GreaterThanOrEqual",
            "LessThan",
            "LessThanOrEqual",
            "In",
            "Contains",
            "IContains",
            "StartsWith",
            "IStartsWith",
            "EndsWith",
            "IEndsWith",
            "Range",
            "IsNull",
            "Regex",
            "IRegex",
            "IntegerFieldExact",
            "IntegerGreaterThan",
            "IntegerGreaterThanOrEqual",
            "IntegerLessThan",
            "IntegerLessThanOrEqual",
            "UUIDIExact",
            "UUIDContains",
            "UUIDIContains",
            "UUIDStartsWith",
            "UUIDIStartsWith",
            "UUIDEndsWith",
            "UUIDIEndsWith",
            "YearExact",
            "YearGt",
            "YearGte",
            "YearLt",
            "YearLte",
        )
    }
    | {
        f"{_RELATED}.{name}"
        for name in (
            "RelatedExact",
            "RelatedIn",
            "RelatedIsNull",
            "RelatedGreaterThan",
            "RelatedGreaterThanOrEqual",
            "RelatedLessThan",
            "RelatedLessThanOrEqual",
        )
    }
    | {
        f"{_JSON}.{name}"
        for name in (
            "DataContains",
            "ContainedBy",
            "HasKey",
            "HasKeys",
            "HasAnyKeys",
            "JSONExact",
            "JSONIContains",
            "KeyTransformIsNull",
            "KeyTransformIn",
            "KeyTransformExact",
            "KeyTransformIExact",
            "KeyTransformIContains",
            "KeyTransformStartsWith",
            "KeyTransformIStartsWith",
            "KeyTransformEndsWith",
            "KeyTransformIEndsWith",
            "KeyTransformRegex",
            "KeyTransformIRegex",
            "KeyTransformLt",
            "KeyTransformLte",
            "KeyTransformGt",
            "KeyTransformGte",
        )
    }
    | {f"{_POSTGRES}.search.SearchVectorExact"}
)

_Method = FunctionType | property | cached_property | django_cached_property | type


class Watcher:
    """Records the code that runs inside :meth:`watching`, and judges it."""

    def __init__(self, allowed: CodeType | None) -> None:
        # The body of the route function, which quickset.purity has read. A
        # decorator around it has not been read, and counts as unknown code.
        self._allowed = allowed
        self._unknown: str | None = None
        self._classes: set[type] = set()
        self._reads_language = False
        self._reads_lazy_value = False
        # A call whose code is not of the query, while it runs: one that opens a
        # connection (a backend or a receiver can add code of its own), or an
        # import (other tools hook into those).
        self._apart: FrameType | None = None

    @contextmanager
    def watching(self) -> Iterator[None]:
        """Watch the block, and raise :class:`NotEligible` if unknown code ran in it.

        The judgement comes first when the block raises too: an error or an
        empty result can itself be the work of unknown code.
        """
        # The garbage collector can run code of anyone, at any moment.
        collects = gc.isenabled()
        gc.disable()
        previous = sys.getprofile()
        sys.setprofile(self._see)
        try:
            yield
        finally:
            sys.setprofile(previous)
            if collects:
                gc.enable()
            self._apart = None
            self._judge()

    def _see(self, frame: FrameType, event: str, arg: Any) -> None:
        if self._apart is not None:
            if event == "return" and frame is self._apart:
                self._apart = None
            return
        if event != "call":
            return
        code = frame.f_code
        module = frame.f_globals.get("__name__") or ""
        if module == "importlib._bootstrap" and code.co_name == "_find_and_load":
            self._apart = frame
            return
        if code is not self._allowed and not _is_known(module):
            self._unknown = self._unknown or f"{module}.{code.co_qualname}"
            return
        if _is_inside(module, _LANGUAGE):
            self._reads_language = True
        if code.co_argcount and code.co_varnames[0] == "self":
            owner = frame.f_locals.get("self")
            if isinstance(owner, BaseDatabaseWrapper):
                if code.co_name in ("ensure_connection", "connect", "cursor"):
                    self._apart = frame
            elif isinstance(owner, Field | Lookup | BaseExpression):
                self._classes.add(type(owner))
            elif isinstance(owner, Promise):
                # What it calls can be written in C, as ContextVar.get is, and
                # a profiler would not show whose it is.
                self._reads_lazy_value = True

    def _judge(self) -> None:
        unknown = self._unknown or next(filter(None, map(_unwatchable, self._classes)), None)
        if unknown is not None:
            raise NotEligible(
                "unchecked-code",
                f"the query runs {unknown}(), which is not part of Django, "
                "and quickset cannot know what it does with other values",
            )
        if self._reads_lazy_value:
            raise NotEligible("lazy-value", "the query evaluates a lazy value, which a plan would freeze")
        if self._reads_language:
            raise NotEligible(
                "language", "the query depends on the active language, which a plan would freeze"
            )
        for cls in self._classes:
            if issubclass(cls, Lookup) and _django_name(cls) not in CHECKED_LOOKUPS:
                raise NotEligible(
                    "unchecked-lookup", f"the lookup {cls.__name__} is not one that quickset has checked"
                )


def _is_inside(module: str, package: str) -> bool:
    return module == package or module.startswith(f"{package}.")


def _is_known(module: str) -> bool:
    return (
        _is_stdlib(module.partition(".")[0])
        # collections.namedtuple writes the constructor of each class in a namespace of its own.
        or module.startswith("namedtuple_")
        or any(_is_inside(module, package) for package in _KNOWN_PACKAGES)
    )


@cache
def _is_stdlib(top: str) -> bool:
    """Return whether a top-level module is of the standard library.

    The name is not enough: a project can have an app called `profile`.
    """
    if top not in sys.stdlib_module_names:
        return False
    file = getattr(sys.modules.get(top), "__file__", None)
    if file is None:
        return top in sys.builtin_module_names or top in sys.modules
    path = Path(file).resolve()
    roots = {Path(sysconfig.get_path(name)).resolve() for name in ("stdlib", "platstdlib")}
    return "site-packages" not in path.parts and any(root in path.parents for root in roots)


def _django_name(cls: type) -> str:
    """Return the name of the class of Django that ``cls`` is, or that it extends."""
    base = next(base for base in cls.__mro__ if _is_known(base.__module__))
    return f"{base.__module__}.{base.__qualname__}"


def _unwatchable(cls: type) -> str | None:
    """Return a method of ``cls``, not of Django, whose calls a profiler may not see.

    ``lru_cache`` is one: a second call with the same value runs no Python.
    """
    for base in cls.__mro__:
        if _is_known(base.__module__):
            continue
        for name, value in vars(base).items():
            method: Callable[..., Any] | Any = value
            if isinstance(value, classmethod | staticmethod):
                method = value.__func__
            if callable(method) and not isinstance(method, _Method):
                return f"{base.__module__}.{base.__qualname__}.{name}"
    return None
