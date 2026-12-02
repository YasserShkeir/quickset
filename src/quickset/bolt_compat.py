"""Everything that depends on how Django-Bolt works inside.

quickset is an add-on, so some checks read attributes that Django-Bolt does
not document. They are all here, and each one fails closed: when a name is
missing in a version of Django-Bolt, the route does not become native.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from django.conf import settings
from django_bolt.exceptions import NotFound

from .errors import NotEligible

__all__ = ["NotFound", "check_native_route_allowed", "has_native_routes", "load_project_apis", "loop_reader"]

# Route options that only change the OpenAPI document or the reverse name.
# A native route has neither, so they do not change its responses.
_DOCUMENTATION_OPTIONS = frozenset(
    {"name", "tags", "summary", "description", "include_in_schema", "deprecated"}
)

_MISSING = object()


def has_native_routes(api: Any) -> bool:
    """Return whether this Django-Bolt can serve a native route."""
    return callable(getattr(api, "native_route", None))


def check_native_route_allowed(
    api: Any, fn: Callable[..., Any], path: str, options: Mapping[str, Any]
) -> None:
    """Raise :class:`NotEligible` unless a native route would answer as the Python route does.

    Django-Bolt gives a native route no authentication, guards, rate limits,
    Python middleware or error formatter. A route that has one of them must
    stay in Python.
    """
    if not has_native_routes(api):
        raise NotEligible(
            "bolt-no-native-routes",
            "this django-bolt has no native routes; they are on its master branch, after release 0.13.0",
        )

    if options.get("status_code") not in (None, 200):
        raise NotEligible("status-code", "the route sets a status code other than 200")
    if options.get("response_class") is not None:
        raise NotEligible("response-class", "the route sets a response class")
    unknown = (
        set(options)
        - _DOCUMENTATION_OPTIONS
        - {"status_code", "response_class", "auth", "guards", "validate_response"}
    )
    if unknown:
        raise NotEligible("route-option", f"the route option {sorted(unknown)[0]!r} is not known to quickset")

    if _internal(api, "_middleware") or _internal(api, "_has_django_wrapper_middleware"):
        raise NotEligible("middleware", "the API has middleware, which does not run for a native route")
    if _internal(api, "_error_formatter") is not None:
        raise NotEligible(
            "error-formatter", "the API has an error formatter, which a native route does not use"
        )
    if getattr(fn, "__bolt_middleware__", None) or getattr(fn, "__bolt_skip_middleware__", None):
        raise NotEligible("route-middleware", "the function has a middleware decorator")

    try:
        from django_bolt.middleware.compiler import compile_middleware_meta
    except ImportError as exc:
        raise NotEligible(
            "bolt-internals", f"cannot read the route settings of this django-bolt: {exc}"
        ) from exc
    # Bolt compiles what its Rust layer does before a handler: authentication,
    # guards, and the CORS and rate limit of the route.
    compiled = compile_middleware_meta(
        fn, "GET", path, [], guards=options.get("guards"), auth=options.get("auth")
    )
    if not _lets_every_request_through(compiled):
        raise NotEligible(
            "auth-or-guards",
            "the route has authentication or guards (its own, or from the Django-Bolt settings); "
            "Django-Bolt does not run them for a native route",
        )


def _lets_every_request_through(compiled: Any) -> bool:
    """Return whether the compiled settings of a route check nothing.

    That is no settings at all, or only the `AllowAny` guard, which is the
    default of Django-Bolt. Any other key is refused, also one that a later
    version of Django-Bolt adds.
    """
    if compiled is None:
        return True
    if not isinstance(compiled, dict) or set(compiled) - {"method", "path", "guards"}:
        return False
    return all(guard == {"type": "allow_any"} for guard in compiled.get("guards", ()))


def _internal(api: Any, name: str) -> Any:
    value = getattr(api, name, _MISSING)
    if value is _MISSING:
        raise NotEligible("bolt-internals", f"this django-bolt has no BoltAPI.{name}, which quickset reads")
    return value


def load_project_apis() -> None:
    """Import the API modules of the project, as `runbolt` does before it serves.

    Importing them declares the routes. `runbolt` finds the modules from the
    ``BOLT_API`` setting, the project package and the installed apps.
    """
    from django_bolt.management.commands.runbolt import Command

    Command().autodiscover_apis()


def loop_reader() -> Any:
    """Return how to read on the event loop of Django-Bolt, or None.

    With the setting ``BOLT_ASYNC_ORM_ON_LOOP``, Django-Bolt sends a read from
    Rust on a connection of its event loop, and no thread waits for the
    database. It runs its own fixed statements this way (the user of a
    request), through ``async_orm.fetch``. The plan tier uses the same
    function. The setting and the function are on the master branch of
    Django-Bolt only.
    """
    if not getattr(settings, "BOLT_ASYNC_ORM_ON_LOOP", False):
        return None
    try:
        from django_bolt import async_orm
        from django_bolt.concurrency import sync_to_thread
    except ImportError:
        return None
    if not callable(getattr(async_orm, "fetch", None)):
        return None

    async def read_on_loop(alias: str, sql: str, args: Any) -> Any:
        # Django-Bolt turns the setting on when a server starts, so the flag is
        # read for each request, as Django-Bolt reads it.
        return await async_orm.fetch(alias, sql, args) if async_orm.enabled else None

    return read_on_loop, sync_to_thread
