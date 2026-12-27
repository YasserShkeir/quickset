"""Hand a plan to the Rust executor, as a Django-Bolt native route handler.

The executor (the ``quickset_native`` extension module) sends each statement
to PostgreSQL itself and writes the JSON. It cannot ask Python anything while
it serves a request, so everything is checked here first, when the route is
declared. PostgreSQL is asked to describe each statement: it says which type
each parameter and each column has. A route becomes native only when the
executor knows how to send and to read every one of them, and would write the
same bytes as Django-Bolt.
"""

from __future__ import annotations

import datetime
import json
import os
import sys
import uuid
from collections.abc import Sequence
from typing import Any

import msgspec
from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.backends.signals import connection_created

from . import conf
from .errors import NotEligible
from .params import ParamKind, ParamSpec
from .plan import PYTHON_CONVERSION, Column, Plan, Statement
from .shape import Shape

# The format of the route specification. It is SPEC_VERSION in
# native/src/spec.rs too: change both together.
_SPEC_VERSION = 1

# PostgreSQL type OIDs.
_INT2, _INT4, _INT8 = 21, 23, 20
_TEXT, _VARCHAR = 25, 1043
_BOOL, _DATE, _TIMESTAMPTZ, _UUID = 16, 1082, 1184, 2950

_INT_RANGE = {
    _INT2: (-(2**15), 2**15 - 1),
    _INT4: (-(2**31), 2**31 - 1),
    _INT8: (-(2**63), 2**63 - 1),
}

# For each Django field that the executor can read: the Python type that the
# Struct field must have, and the PostgreSQL types the column may have.
_INT_COLUMN = (int, frozenset({_INT2, _INT4, _INT8}))
_TEXT_COLUMN = (str, frozenset({_TEXT, _VARCHAR}))
_COLUMN_TYPES: dict[str, tuple[type, frozenset[int]]] = {
    "SmallAutoField": _INT_COLUMN,
    "AutoField": _INT_COLUMN,
    "BigAutoField": _INT_COLUMN,
    "SmallIntegerField": _INT_COLUMN,
    "IntegerField": _INT_COLUMN,
    "BigIntegerField": _INT_COLUMN,
    "PositiveSmallIntegerField": _INT_COLUMN,
    "PositiveIntegerField": _INT_COLUMN,
    "PositiveBigIntegerField": _INT_COLUMN,
    "CharField": _TEXT_COLUMN,
    "TextField": _TEXT_COLUMN,
    "SlugField": _TEXT_COLUMN,
    "BooleanField": (bool, frozenset({_BOOL})),
    "DateTimeField": (datetime.datetime, frozenset({_TIMESTAMPTZ})),
    "DateField": (datetime.date, frozenset({_DATE})),
    "UUIDField": (uuid.UUID, frozenset({_UUID})),
}

# The names of the column types in the specification that the executor reads.
_COLUMN_KIND = {
    _INT2: "int2",
    _INT4: "int4",
    _INT8: "int8",
    _TEXT: "text",
    _VARCHAR: "text",
    _BOOL: "bool",
    _DATE: "date",
    _TIMESTAMPTZ: "timestamptz",
    _UUID: "uuid",
}

# The connection parameters that Django always sets, and that the executor
# has no use for. Any other parameter that is not in _PASSED_DB_PARAMS, such as
# sslmode, makes the route ineligible: the executor could not honour it.
_IGNORED_DB_PARAMS = frozenset({"client_encoding", "context", "prepare_threshold", "cursor_factory"})
_PASSED_DB_PARAMS = frozenset({"dbname", "user", "password", "host", "port", "options", "application_name"})

# Packages whose connection_created receivers are known to set no session state.
_TRUSTED_RECEIVER_PACKAGES = frozenset({"django", "django_bolt"})

# Bolt's default for DJANGO_BOLT_MAX_PARAM_LENGTH, and its bound on the digits of an int.
_DEFAULT_MAX_PARAM_LENGTH = 8192
_MAX_INT_DIGITS = 4300


def load() -> Any:
    """Return the executor module.

    Raises :class:`NotEligible` when it is not installed, or when it reads
    another format of the route specification than this quickset writes.
    """
    try:
        import quickset_native
    except ImportError as exc:
        raise NotEligible(
            "native-missing",
            f"the quickset_native module is not installed ({exc})",
        ) from exc
    if getattr(quickset_native, "SPEC_VERSION", None) != _SPEC_VERSION:
        from . import __version__

        installed = getattr(quickset_native, "__version__", "unknown")
        raise NotEligible(
            "native-version",
            f"quickset-native {installed} does not match django-quickset {__version__}; "
            "install the same version of both",
        )
    return quickset_native


def build_handler(name: str, params: Sequence[ParamSpec], shape: Shape, plan: Plan) -> Any:
    """Return the capsule to give ``BoltAPI.native_route``. Raises :class:`NotEligible`."""
    executor = load()
    _check_struct(shape)
    annotations = {field.name: field.type for field in msgspec.structs.fields(shape.struct)}
    accepted = [_column_oids(column, annotations[column.name]) for column in plan.columns]
    connection = connections.create_connection(plan.alias)
    try:
        database = _database_spec(connection)
        try:
            connection.ensure_connection()
        except Exception as exc:
            raise NotEligible(
                "db-unreachable", f"cannot connect to the database to check the statements: {exc}"
            ) from exc
        _check_encoding(connection)
        cases, column_oids = _describe_cases(connection, params, plan, accepted)
    finally:
        connection.close()

    spec = {
        "name": name,
        "many": shape.many,
        "database": database,
        "pool_size": conf.get("NATIVE_POOL_SIZE"),
        "worker_threads": conf.get("NATIVE_WORKER_THREADS"),
        "prepared_statements": _prepared_statements(connection),
        "max_param_length": _max_param_length(),
        "max_int_digits": _max_int_digits(),
        "params": [_param_spec(spec) for spec in params],
        "axes": [
            {
                "param": _param_index(params, axis.param),
                "kind": axis.kind.value,
                # As text: 2**63 does not fit a 64-bit JSON reader.
                "cuts": [str(cut) for cut in axis.cuts],
            }
            for axis in plan.axes
        ],
        "cases": cases,
        "columns": [
            {
                # The key as it is in the JSON, quoted and escaped by msgspec itself.
                "key": msgspec.json.encode(column.wire_name).decode(),
                "kind": _COLUMN_KIND[oid],
                "nullable": column.nullable,
            }
            for column, oid in zip(plan.columns, column_oids, strict=True)
        ],
    }
    return executor.make_handler(json.dumps(spec))


# ---------------------------------------------------------------------------
# Checks that need no database


def _check_struct(shape: Shape) -> None:
    """Refuse a Struct whose JSON the executor would not write as msgspec does."""
    config = shape.struct.__struct_config__
    for option in ("omit_defaults", "array_like"):
        if getattr(config, option):
            raise NotEligible("struct-config", f"{shape.struct.__name__} sets {option}=True")
    if config.tag is not None:
        raise NotEligible("struct-config", f"{shape.struct.__name__} is a tagged Struct")


def _column_oids(column: Column, annotation: Any) -> frozenset[int]:
    """Return the PostgreSQL types that a column may have. Raises :class:`NotEligible`."""
    if column.conversion == PYTHON_CONVERSION:
        raise NotEligible(
            "column-conversion",
            f"Django converts the column {column.name!r} in Python, which the native executor cannot do",
        )
    known = _COLUMN_TYPES.get(column.internal_type)
    if known is None:
        raise NotEligible(
            "column-type",
            f"the column {column.name!r} is a {column.internal_type}, which the native executor does not read yet",
        )
    python_type, oids = known
    accepted: tuple[Any, ...] = (
        (python_type | None,) if column.nullable else (python_type, python_type | None)
    )
    # Exact types. Bolt validates each row against the Struct. With another
    # type, or a constraint, a row could fail there, and the executor does not
    # reproduce that error.
    if not any(annotation == candidate for candidate in accepted):
        wanted = f"{python_type.__name__} | None" if column.nullable else python_type.__name__
        raise NotEligible(
            "column-annotation",
            f"the Struct field {column.name!r} is typed {annotation!r}, and its column needs {wanted}",
        )
    return oids


def _prepared_statements(connection: BaseDatabaseWrapper) -> bool:
    """Whether the executor keeps a prepared statement on each connection.

    Behind a pooler in transaction mode, a named statement can be missing on
    the next server connection, or another client's statement can have its
    name. Django's documentation asks for DISABLE_SERVER_SIDE_CURSORS behind
    such a pooler, so that setting turns prepared statements off too, unless
    NATIVE_PREPARED_STATEMENTS says otherwise.
    """
    configured = conf.get("NATIVE_PREPARED_STATEMENTS")
    if configured is not None:
        return bool(configured)
    return not connection.settings_dict.get("DISABLE_SERVER_SIDE_CURSORS", False)


def _database_spec(connection: BaseDatabaseWrapper) -> dict[str, Any]:
    """Return how the executor connects, or raise for a setup it cannot honour."""
    if connection.vendor != "postgresql":
        raise NotEligible(
            "db-vendor", f"the database is {connection.vendor}; the native executor needs PostgreSQL"
        )
    options = connection.settings_dict.get("OPTIONS", {})
    for key in ("assume_role", "isolation_level"):
        if options.get(key) is not None:
            raise NotEligible(
                "db-option", f"the database sets {key}, which the native executor does not apply"
            )
    if connection.timezone_name != "UTC":
        raise NotEligible(
            "db-timezone",
            f"the connection time zone is {connection.timezone_name}; the native executor writes datetimes in UTC",
        )
    _check_connection_receivers()

    params = connection.get_connection_params()
    unsupported = sorted(set(params) - _IGNORED_DB_PARAMS - _PASSED_DB_PARAMS)
    if unsupported:
        raise NotEligible(
            "db-option",
            f"the connection option {unsupported[0]!r} is set, which the native executor does not apply",
        )
    host = params.get("host") or ""
    if not host or host.startswith("/"):
        raise NotEligible(
            "db-host", "the database is reached through a Unix socket; the native executor needs a host name"
        )
    return {
        "host": host,
        "port": int(params.get("port") or 5432),
        "user": params.get("user") or "",
        "password": params.get("password"),
        "dbname": params["dbname"],
        # The session settings of Django: its time zone, then the options of the project.
        "options": " ".join(filter(None, [f"-c TimeZone={connection.timezone_name}", params.get("options")])),
        "application_name": params.get("application_name") or "quickset",
    }


def _check_connection_receivers() -> None:
    """Refuse a project that changes each new database connection.

    A ``connection_created`` receiver can set session state, such as a search
    path or a role. The connections of the executor would not get it. The
    receivers of Django and of Django-Bolt set no session state: they register
    type adapters in psycopg, and count the connections.
    """
    if conf.get("NATIVE_ALLOW_CONNECTION_RECEIVERS"):
        return
    try:
        live = connection_created._live_receivers(None)
        receivers = (
            [receiver for group in live for receiver in group]
            if live and isinstance(live[0], list)
            else list(live)
        )
    except Exception as exc:
        raise NotEligible("db-receivers", f"cannot read the connection_created receivers: {exc}") from exc
    for receiver in receivers:
        module = getattr(receiver, "__module__", "") or ""
        if module.partition(".")[0] not in _TRUSTED_RECEIVER_PACKAGES:
            raise NotEligible(
                "db-receivers",
                f"the connection_created receiver {module}.{getattr(receiver, '__qualname__', receiver)} can change "
                "each connection; set QUICKSET['NATIVE_ALLOW_CONNECTION_RECEIVERS'] if it sets no session state",
            )


def _max_param_length() -> int:
    raw = os.environ.get("DJANGO_BOLT_MAX_PARAM_LENGTH", "")
    return int(raw) if raw.strip() else _DEFAULT_MAX_PARAM_LENGTH


def _max_int_digits() -> int:
    limit = sys.get_int_max_str_digits()
    return _MAX_INT_DIGITS if limit == 0 else min(limit, _MAX_INT_DIGITS)


def _param_index(params: Sequence[ParamSpec], name: str) -> int:
    return next(index for index, spec in enumerate(params) if spec.name == name)


def _param_spec(spec: ParamSpec) -> dict[str, Any]:
    default = spec.default
    if spec.kind is ParamKind.INT and not spec.required and not -(2**63) <= default < 2**63:
        raise NotEligible("param-default", f"the default of {spec.name!r} does not fit 64 bits")
    return {
        "name": spec.name,
        "kind": spec.kind.value,
        "source": spec.source.value,
        "required": spec.required,
        "default": None if spec.required else default,
    }


# ---------------------------------------------------------------------------
# Checks that ask PostgreSQL


def _check_encoding(connection: BaseDatabaseWrapper) -> None:
    """Refuse a database whose text is not UTF-8.

    The executor copies the bytes of a text column into the JSON. Only UTF-8
    text is valid there. psycopg would decode any other encoding first.
    """
    with connection.cursor() as cursor:
        cursor.execute("SHOW server_encoding")
        (encoding,) = cursor.fetchone()
    if encoding != "UTF8":
        raise NotEligible(
            "db-encoding", f"the database encoding is {encoding}; the native executor needs UTF8"
        )


def _describe_cases(
    connection: BaseDatabaseWrapper,
    params: Sequence[ParamSpec],
    plan: Plan,
    accepted: Sequence[frozenset[int]],
) -> tuple[list[dict[str, Any] | None], list[int]]:
    """Describe each statement. Return the cases for the executor, and the type of each column."""
    raw = connection.connection
    if not hasattr(raw, "pgconn"):
        raise NotEligible("db-driver", "the native tier needs psycopg 3 to check the statements")
    by_name = {spec.name: spec for spec in params}

    cases: list[dict[str, Any] | None] = []
    column_oids: list[int] | None = None
    for case_index, statement in enumerate(plan.cases):
        if statement is None:
            cases.append(None)
            continue
        text, bound = _numbered_sql(statement, raw)
        param_oids, oids = _describe(raw.pgconn, text)
        ranges = _int_ranges(plan, case_index)
        for name, oid in zip(bound, param_oids, strict=True):
            _check_bind(by_name[name], oid, ranges.get(name, (None, None)))
        _check_columns(plan.columns, oids, accepted)
        if column_oids is None:
            column_oids = oids
        elif oids != column_oids:
            raise NotEligible(
                "column-types-vary", "the column types differ between the statements of the route"
            )
        cases.append(
            {
                "sql": text,
                "binds": [
                    {"param": _param_index(params, name), "oid": oid}
                    for name, oid in zip(bound, param_oids, strict=True)
                ],
            }
        )
    assert column_oids is not None  # a plan has at least one statement
    return cases, column_oids


def _numbered_sql(statement: Statement, raw_connection: Any) -> tuple[str, list[str]]:
    """Rewrite a statement for the executor.

    A constant becomes a literal, written by psycopg as Django's own cursor
    writes it. A request parameter becomes ``$1``, ``$2`` and so on. Return
    the text, and the parameter name of each ``$n``.
    """
    from psycopg import sql as pg_sql

    parts = _split_placeholders(statement.sql)
    text = [parts[0]]
    bound: list[str] = []
    for slot, tail in zip(statement.slots, parts[1:], strict=True):
        if slot.param is None:
            try:
                text.append(pg_sql.Literal(slot.value).as_string(raw_connection))
            except Exception as exc:
                raise NotEligible(
                    "constant", f"cannot write the constant {slot.value!r} as SQL: {exc}"
                ) from exc
        else:
            bound.append(slot.param)
            text.append(f"${len(bound)}")
        text.append(tail)
    return "".join(text), bound


def _split_placeholders(sql: str) -> list[str]:
    """Split Django's SQL at each ``%s``. ``%%`` is a literal percent sign."""
    parts: list[str] = []
    current: list[str] = []
    position = 0
    while position < len(sql):
        character = sql[position]
        if character != "%":
            current.append(character)
            position += 1
            continue
        following = sql[position + 1 : position + 2]
        if following == "%":
            current.append("%")
        elif following == "s":
            parts.append("".join(current))
            current = []
        else:
            raise NotEligible("sql-format", f"the SQL has a placeholder that is not %s: %{following}")
        position += 2
    parts.append("".join(current))
    return parts


def _describe(pgconn: Any, text: str) -> tuple[list[int], list[int]]:
    """Ask PostgreSQL for the parameter types and the column types of a statement.

    The statement is the unnamed one, in a transaction that is rolled back. A
    pooler in transaction mode keeps one server connection for a transaction,
    so the description comes from the connection that prepared the statement.
    And an unnamed statement needs no DEALLOCATE, which such a pooler would
    send to another connection.
    """
    from psycopg import pq

    def failed(result: Any, what: str) -> NotEligible:
        message = result.error_message.decode(errors="replace").strip()
        return NotEligible("prepare-failed", f"{what}: {message}")

    begun = pgconn.exec_(b"BEGIN")
    if begun.status != pq.ExecStatus.COMMAND_OK:
        raise failed(begun, "cannot open a transaction to describe the statement")
    try:
        prepared = pgconn.prepare(b"", text.encode(), None)
        if prepared.status != pq.ExecStatus.COMMAND_OK:
            raise failed(prepared, "PostgreSQL does not accept the statement with bound parameters")
        described = pgconn.describe_prepared(b"")
        if described.status != pq.ExecStatus.COMMAND_OK:
            raise failed(described, "PostgreSQL cannot describe the statement")
        return (
            [described.param_type(index) for index in range(described.nparams)],
            [described.ftype(index) for index in range(described.nfields)],
        )
    finally:
        pgconn.exec_(b"ROLLBACK")


def _int_ranges(plan: Plan, case_index: int) -> dict[str, tuple[int | None, int | None]]:
    """Return the range of each ``int`` parameter in one case of the plan."""
    ranges = {}
    for axis in reversed(plan.axes):
        case_index, index = divmod(case_index, axis.size)
        if axis.kind is ParamKind.INT:
            ranges[axis.param] = axis.bounds(index)
    return ranges


def _check_bind(spec: ParamSpec, oid: int, value_range: tuple[int | None, int | None]) -> None:
    """Refuse a parameter that the executor cannot send as PostgreSQL expects it."""
    if spec.kind is ParamKind.STR and oid in (_TEXT, _VARCHAR):
        return
    if spec.kind is ParamKind.INT and oid in _INT_RANGE:
        low, high = value_range
        lowest, highest = _INT_RANGE[oid]
        if low is not None and high is not None and lowest <= low and high <= highest:
            return
        raise NotEligible(
            "bind-range",
            f"the parameter {spec.name!r} can hold a value outside the {_COLUMN_KIND[oid]} that PostgreSQL expects",
        )
    raise NotEligible(
        "bind-type",
        f"PostgreSQL reads the parameter {spec.name!r} as type {oid}, which does not match {spec.kind.value}",
    )


def _check_columns(
    columns: Sequence[Column], oids: Sequence[int], accepted: Sequence[frozenset[int]]
) -> None:
    if len(oids) != len(columns):
        raise NotEligible(
            "column-count", "PostgreSQL returns a different number of columns than the Struct has"
        )
    for column, oid, allowed in zip(columns, oids, accepted, strict=True):
        if oid not in allowed:
            raise NotEligible(
                "column-type",
                f"PostgreSQL returns the column {column.name!r} as type {oid}, which the native executor does not read",
            )
