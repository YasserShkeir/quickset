"""Check that a route function only builds a QuerySet from its parameters.

A plan is the SQL of a route, captured once. That is only correct when the
function is a pure function of its parameters. These would all be frozen at
capture, with no error, if they were allowed:

* ``filter(day=date.today())``: the day of the capture, for ever.
* ``filter(tenant=current_tenant())``: the tenant of the capture, for every
  request.
* ``Article.published.all()``, where a custom manager adds
  ``pub_date__lte=now()``.
* ``if page == 7: ...``: a branch that no sample value takes.
* ``filter(score__gte=page % 7)``: a value that Python made from a parameter
  before Django saw it. Two samples can give the same result, and it would
  pass for a constant.

So the function body is read as source, as Django-Bolt reads a handler for its
own analysis, and only this is allowed:

* Assign to a name, and return.
* Call Django ORM code: a model through a stock ``Manager``, lazy QuerySet
  methods, and the classes and functions of ``django.db.models`` and
  ``django.contrib.postgres`` (``Q``, ``F``, ``Count``, ``Now``, ...).
* Use a parameter as a value: an argument of the ORM, or an operand of an ORM
  expression such as ``F("score") + step``. Python arithmetic on a parameter
  is refused, and so is a value that a constructor builds from one
  (``date(year, 1, 1)``): Django must be given the parameter itself.
* Read a constant of a module, a class or the settings, of a plain, immutable
  type. An attribute of another object, such as ``connection.tenant``, can
  be state of the request.

Anything else raises :class:`NotEligible`, and the route stays a normal
Django-Bolt route.
"""

from __future__ import annotations

import ast
import datetime
import decimal
import enum
import inspect
import textwrap
import uuid
from collections.abc import Callable, Collection
from types import ModuleType
from typing import Any, NoReturn

from django.conf import settings
from django.db.models import Field, Manager, Model, Q, QuerySet, Value, When
from django.db.models.manager import BaseManager

from .errors import NotEligible

# Code under these modules is the Django ORM: lazy, and with no request state.
_TRUSTED_MODULES = ("django.db.models", "django.contrib.postgres")

# The QuerySet methods that return a new lazy QuerySet. Every other method
# sends a query (`first`, `count`) or is not a read (`update`).
_LAZY_QUERYSET_METHODS = frozenset(
    {
        "all",
        "filter",
        "exclude",
        "annotate",
        "alias",
        "order_by",
        "reverse",
        "distinct",
        "values",
        "values_list",
        "select_related",
        "only",
        "defer",
        "using",
        "none",
        "union",
        "intersection",
        "difference",
        "extra",
    }
)

# Immutable types. A module-level constant of one of them is read once at
# import by Django too, so a plan that keeps its value changes nothing.
_PLAIN_TYPES = (
    int,
    str,
    bool,
    float,
    bytes,
    type(None),
    decimal.Decimal,
    uuid.UUID,
    datetime.date,
    datetime.datetime,
    datetime.time,
    datetime.timedelta,
)

# Classes whose call only builds a value from its arguments. `date(2024, 1, 1)`
# is allowed. `date.today()` is a method, and is refused as every other call.
_PURE_CONSTRUCTORS = (
    datetime.date,
    datetime.datetime,
    datetime.time,
    datetime.timedelta,
    decimal.Decimal,
    uuid.UUID,
)

# What may be given a parameter directly. Each of them binds the value as it is,
# and tests/test_lookups.py compares it with Django. Another class can do more:
# KeyTextTransform(key, "data") reads the key "0" as the index 0 of an array.
_TAKE_A_PARAMETER = (Q, Value, When)
# By name: importing it needs psycopg, which a project on SQLite does not have.
_SEARCH_QUERY = ("django.contrib.postgres.search", "SearchQuery")

# What an expression of the function is.
_VALUE = "value"  # a constant, a parameter, or a container of them
_QUERYSET = "queryset"  # a lazy QuerySet
_EXPRESSION = "expression"  # another object of the Django ORM, such as Q or F


def check_pure(fn: Callable[..., Any], param_names: Collection[str]) -> None:
    """Raise :class:`NotEligible` unless ``fn`` only builds a QuerySet from its parameters."""
    _Checker(fn, param_names).check()


class _Checker:
    def __init__(self, fn: Callable[..., Any], param_names: Collection[str]) -> None:
        self._fn = fn
        self._params = frozenset(param_names)
        self._definition = _read_definition(fn)
        try:
            closure = inspect.getclosurevars(fn)
        except TypeError as exc:  # not a Python function, such as one behind lru_cache
            raise NotEligible("source-unavailable", f"{fn!r} is not a plain function: {exc}") from exc
        self._outer: dict[str, Any] = {**closure.builtins, **closure.globals, **closure.nonlocals}
        # The local names assigned so far, and what each one holds.
        self._locals: dict[str, str] = {}
        # The local names whose value was made from a parameter.
        self._from_params: set[str] = set()

    def check(self) -> None:
        for statement in self._definition.body:
            self._statement(statement)

    # -- statements ---------------------------------------------------------

    def _statement(self, node: ast.stmt) -> None:
        if isinstance(node, ast.Return):
            if node.value is not None:
                self._expression(node.value)
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if node.value is None:
                return
            kind = self._expression(node.value)
            from_param = kind == _VALUE and self._uses_param(node.value)
            for target in targets:
                if not isinstance(target, ast.Name):
                    self._refuse(node, "an assignment to something other than a name")
                self._locals[target.id] = kind
                if from_param:
                    self._from_params.add(target.id)
                else:
                    self._from_params.discard(target.id)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            pass  # a docstring
        elif not isinstance(node, ast.Pass):
            self._refuse(node, _construct_name(node))

    # -- expressions --------------------------------------------------------

    def _expression(self, node: ast.expr) -> str:
        """Check one expression and return what it is."""
        if isinstance(node, ast.Constant):
            return _VALUE
        if isinstance(node, ast.Name):
            return self._name(node)
        if isinstance(node, ast.Call):
            return self._call(node)
        if isinstance(node, ast.Attribute):
            # An attribute that is not called: a constant such as settings.PAGE_SIZE.
            self._plain_constant(node)
            return _VALUE
        if isinstance(node, ast.Subscript):
            return self._subscript(node)
        if isinstance(node, ast.Tuple | ast.List | ast.Set):
            for element in node.elts:
                self._expression(element)
            return _VALUE
        if isinstance(node, ast.Dict):
            for part in (*node.keys, *node.values):
                if part is not None:
                    self._expression(part)
            return _VALUE
        if isinstance(node, ast.Starred):
            return self._expression(node.value)
        if isinstance(node, ast.BinOp):
            kinds = {self._expression(node.left), self._expression(node.right)}
            if kinds == {_VALUE} and self._uses_param(node):
                self._refuse(node, "arithmetic on a parameter, which Django must be given as it is")
            # qs1 | qs2 is a QuerySet. Q(...) | Q(...) and F("a") + 1 are expressions.
            return next(kind for kind in (_QUERYSET, _EXPRESSION, _VALUE) if kind in kinds)
        if isinstance(node, ast.UnaryOp) and not isinstance(node.op, ast.Not):
            kind = self._expression(node.operand)
            if kind == _VALUE and self._uses_param(node):
                self._refuse(node, "arithmetic on a parameter, which Django must be given as it is")
            return kind
        self._refuse(node, _construct_name(node))

    def _uses_param(self, node: ast.AST) -> bool:
        """Return whether an expression is made from a parameter of the function."""
        return any(
            isinstance(part, ast.Name) and (part.id in self._params or part.id in self._from_params)
            for part in ast.walk(node)
        )

    def _name(self, node: ast.Name) -> str:
        if node.id in self._params:
            return _VALUE
        if node.id in self._locals:
            return self._locals[node.id]
        value = self._outer_value(node, node.id)
        if isinstance(value, QuerySet | BaseManager):
            self._require_stock(node, node.id, value)
            return _QUERYSET  # a module-level QuerySet, built once at import
        if _is_trusted_object(value):
            if not _is_frozen(value):
                self._refuse(
                    node,
                    f"{node.id}, a {type(value).__name__} that holds a value which can change, "
                    "such as a list or a lazy object",
                )
            return _EXPRESSION  # for example a module-level Q object
        self._require_plain(node, node.id, value)
        return _VALUE

    def _subscript(self, node: ast.Subscript) -> str:
        if self._expression(node.value) != _QUERYSET:
            self._refuse(node, "an index into something that is not a QuerySet")
        # qs[5] sends a query. Only a slice keeps the QuerySet lazy.
        if not isinstance(node.slice, ast.Slice) or node.slice.step is not None:
            self._refuse(node, "an index into a QuerySet, which sends a query")
        for bound in (node.slice.lower, node.slice.upper):
            if bound is not None:
                self._expression(bound)
        return _QUERYSET

    def _call(self, node: ast.Call) -> str:
        for argument in node.args:
            self._expression(argument)
        for keyword in node.keywords:
            self._expression(keyword.value)
        kind = self._callee(node.func)
        # Only a constructor such as date() gives back a plain value.
        if kind == _VALUE and self._uses_param(node):
            self._refuse(
                node, f"{ast.unparse(node.func)}() of a parameter, which Django must be given as it is"
            )
        if kind == _EXPRESSION and not self._takes_a_parameter(node.func):
            given = (*node.args, *(keyword.value for keyword in node.keywords))
            if any(self._hands_over_param(argument) for argument in given):
                self._refuse(
                    node,
                    f"{ast.unparse(node.func)}() with a parameter, which it can change; "
                    "wrap the parameter in Value() where the database allows it",
                )
        return kind

    def _takes_a_parameter(self, func: ast.expr) -> bool:
        if not self._is_outer_path(func):
            return False
        value = self._resolve(func)
        name = (getattr(value, "__module__", None), getattr(value, "__qualname__", None))
        return name == _SEARCH_QUERY or any(value is known for known in _TAKE_A_PARAMETER)

    def _hands_over_param(self, node: ast.AST) -> bool:
        """Return whether a call gets a parameter itself, and not what another call made of it."""
        if isinstance(node, ast.Call | ast.BinOp | ast.UnaryOp):
            return False  # checked where it stands
        if isinstance(node, ast.Name):
            return node.id in self._params or node.id in self._from_params
        return any(self._hands_over_param(child) for child in ast.iter_child_nodes(node))

    def _callee(self, func: ast.expr) -> str:
        """Check what a call calls, and return what the call gives back."""
        if isinstance(func, ast.Name):
            if func.id in self._params or func.id in self._locals:
                self._refuse(func, f"a call of the local name {func.id!r}")
            value = self._outer_value(func, func.id)
            if _is_pure_constructor(value):
                return _VALUE
            if not _is_trusted_callable(value):
                self._refuse(func, f"a call of {func.id}(), which is not part of the Django ORM")
            return _EXPRESSION

        if not isinstance(func, ast.Attribute):
            self._refuse(func, "a call of the result of an expression")

        method = func.attr
        owner = func.value
        # A method on a manager: Model.objects.filter(...)
        if self._stock_manager(owner):
            return self._queryset_method(func, method)
        if self._is_outer_path(owner):
            target = self._resolve(owner)
            # A method on a module-level QuerySet or manager.
            if isinstance(target, QuerySet | BaseManager):
                self._require_stock(owner, ast.unparse(owner), target)
                return self._queryset_method(func, method)
            # A method on a module or a class: models.Q(...), functions.Lower(...)
            value = getattr(target, method, None)
            if _is_pure_constructor(value):
                return _VALUE  # datetime.timedelta(days=7)
            if not _is_trusted_callable(value):
                self._refuse(func, f"a call of {ast.unparse(func)}(), which is not part of the Django ORM")
            return _EXPRESSION
        # A method on the result of another expression.
        kind = self._expression(owner)
        if kind == _QUERYSET:
            return self._queryset_method(func, method)
        if kind == _EXPRESSION:
            return _EXPRESSION  # F("x").desc(), Q(...).add(...)
        self._refuse(func, f"a call of .{method}() on a value")

    def _queryset_method(self, node: ast.AST, method: str) -> str:
        if method not in _LAZY_QUERYSET_METHODS:
            self._refuse(node, f".{method}(), which is not a lazy QuerySet method")
        return _QUERYSET

    # -- names outside the function -----------------------------------------

    def _stock_manager(self, node: ast.expr) -> bool:
        """Return whether ``node`` is ``Model.<manager>`` with a stock manager."""
        if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)):
            return False
        root = node.value.id
        if root in self._params or root in self._locals or root not in self._outer:
            return False
        model = self._outer[root]
        if not (isinstance(model, type) and issubclass(model, Model)):
            return False
        manager = getattr(model, node.attr, None)
        if not isinstance(manager, BaseManager):
            self._refuse(node, f"{root}.{node.attr}, which is not a manager")
        self._require_stock(node, f"{root}.{node.attr}", manager)
        return True

    def _require_stock(self, node: ast.AST, shown: str, value: Any) -> None:
        """Refuse a manager or a QuerySet of a custom class.

        Exact types: a custom manager or QuerySet class can add filters that
        read the clock or the current request.
        """
        stock = (
            type(value) is Manager and value._queryset_class is QuerySet
            if isinstance(value, BaseManager)
            else type(value) is QuerySet
        )
        if not stock:
            kind = type(value).__name__
            self._refuse(node, f"{shown}, a custom {kind}; quickset cannot see what it adds to the query")

    def _is_outer_path(self, node: ast.expr) -> bool:
        """Return whether ``node`` is a dotted path from a name outside the function."""
        while isinstance(node, ast.Attribute):
            node = node.value
        return (
            isinstance(node, ast.Name)
            and node.id not in self._params
            and node.id not in self._locals
            and node.id in self._outer
        )

    def _resolve(self, node: ast.expr) -> Any:
        if isinstance(node, ast.Name):
            return self._outer_value(node, node.id)
        assert isinstance(node, ast.Attribute)
        owner = self._resolve(node.value)
        try:
            value = getattr(owner, node.attr)
        except AttributeError:
            self._refuse(node, f"{ast.unparse(node)}, which does not exist when the route is declared")
        if not _is_static_attribute(owner, node.attr, value):
            self._refuse(
                node,
                f"{ast.unparse(node)}, an attribute of a {type(owner).__name__}, which can differ for "
                "each request; only a constant of a module, of a class or of the settings is allowed",
            )
        return value

    def _outer_value(self, node: ast.AST, name: str) -> Any:
        if name not in self._outer:
            self._refuse(node, f"the name {name!r}, which is not defined when the route is declared")
        return self._outer[name]

    def _plain_constant(self, node: ast.Attribute) -> None:
        if not self._is_outer_path(node):
            self._refuse(node, f"the attribute {ast.unparse(node)}")
        self._require_plain(node, ast.unparse(node), self._resolve(node))

    def _require_plain(self, node: ast.AST, shown: str, value: Any) -> None:
        if not _is_plain(value):
            self._refuse(
                node,
                f"{shown}, a {type(value).__name__}; a plan would freeze its value, "
                "so only a plain immutable constant is allowed",
            )

    def _refuse(self, node: ast.AST, what: str) -> NoReturn:
        line = getattr(node, "lineno", self._definition.lineno)
        raise NotEligible(
            "not-pure",
            f"{self._fn.__qualname__} uses {what} (line {line} of the function); "
            "a captured route may only build a QuerySet from its parameters",
        )


def _read_definition(fn: Callable[..., Any]) -> ast.FunctionDef | ast.AsyncFunctionDef:
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    except (OSError, TypeError, SyntaxError) as exc:
        raise NotEligible(
            "source-unavailable", f"the source of {fn.__qualname__} cannot be read: {exc}"
        ) from exc
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == fn.__name__:
            return node
    raise NotEligible("source-unavailable", f"{fn.__qualname__} is not a named function in its source")


def _is_trusted_module_name(name: str | None) -> bool:
    return name is not None and any(
        name == prefix or name.startswith(f"{prefix}.") for prefix in _TRUSTED_MODULES
    )


def _is_trusted_callable(value: Any) -> bool:
    return (
        callable(value)
        and not isinstance(value, ModuleType)
        and _is_trusted_module_name(getattr(value, "__module__", None))
    )


def _is_pure_constructor(value: Any) -> bool:
    # `is`, not `in`: the value can be unhashable.
    return any(value is constructor for constructor in _PURE_CONSTRUCTORS)


def _is_trusted_object(value: Any) -> bool:
    """Return whether ``value`` is an instance of an ORM class, such as a ``Q``."""
    return not isinstance(value, type | ModuleType) and _is_trusted_module_name(type(value).__module__)


def _is_static_attribute(owner: Any, name: str, value: Any) -> bool:
    """Return whether ``owner.name`` is a constant by nature: of a module, a class or the settings.

    An attribute of any other object can be state of the request, such as
    ``connection.tenant`` or an attribute of a ``threading.local``.
    """
    if owner is settings:
        return True
    if isinstance(owner, ModuleType):
        return name in vars(owner)  # and not made by a __getattr__ of the module
    if isinstance(owner, enum.Enum):
        return name == "value"
    if isinstance(owner, enum.EnumType) and isinstance(value, owner):
        return True
    # Not a property of a metaclass, or another descriptor that computes a value.
    return isinstance(owner, type) and inspect.getattr_static(owner, name, None) is value


def _is_frozen(value: Any) -> bool:
    """Return whether an object of the ORM holds only values that cannot change.

    ``Q(tenant=lazy(...))`` and ``Q(id__in=IDS)`` are built once, and Django
    reads what they hold again for each request.
    """
    if isinstance(value, Q):
        return all(
            _is_plain(child[1]) or _is_frozen(child[1]) if isinstance(child, tuple) else _is_frozen(child)
            for child in value.children
        )
    if isinstance(value, Field):
        return True  # an output_field; quickset.watch sees its code
    if not _is_trusted_object(value) or not hasattr(value, "_constructor_args"):
        return False
    args, kwargs = value._constructor_args
    return all(_is_plain(item) or _is_frozen(item) for item in (*args, *kwargs.values()))


def _is_plain(value: Any) -> bool:
    # Exact types. A lazy object or a proxy can stand for a value of the
    # current request, and a subclass can change how a value is prepared.
    if type(value) in _PLAIN_TYPES:
        return True
    if isinstance(value, enum.Enum):
        return type(value.value) in _PLAIN_TYPES
    if type(value) in (tuple, frozenset):
        return all(_is_plain(item) for item in value)
    return False


def _construct_name(node: ast.AST) -> str:
    names: dict[type[ast.AST], str] = {
        ast.If: "an if statement",
        ast.IfExp: "a conditional expression",
        ast.BoolOp: "and/or",
        ast.Compare: "a comparison",
        ast.UnaryOp: "not",
        ast.For: "a loop",
        ast.While: "a loop",
        ast.ListComp: "a comprehension",
        ast.SetComp: "a comprehension",
        ast.DictComp: "a comprehension",
        ast.GeneratorExp: "a generator expression",
        ast.JoinedStr: "an f-string",
        ast.Lambda: "a lambda",
        ast.Try: "a try statement",
        ast.With: "a with statement",
        ast.Await: "await",
        ast.Match: "a match statement",
        ast.NamedExpr: "an assignment expression",
        ast.FunctionDef: "a nested function",
        ast.ClassDef: "a nested class",
        ast.Raise: "a raise statement",
        ast.Assert: "an assert statement",
    }
    return names.get(type(node), f"a {type(node).__name__} node")
