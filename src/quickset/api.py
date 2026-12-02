"""The public entry point: declare a route, and quickset picks its tier."""

from __future__ import annotations

import logging
import typing
import weakref
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from . import conf, native
from .bolt_compat import NotFound, check_native_route_allowed, loop_reader
from .capture import capture
from .errors import NotEligible, Reason, RouteDefinitionError, TierRequirementError
from .params import ParamSpec, read_params
from .plan import Plan
from .shape import Shape, read_shape
from .tiers import Tier, orm_handler, plan_handler, row_finisher

logger = logging.getLogger("quickset")

_UNSET: Any = object()

# What a native route does not have. `manage.py quickset check` shows it.
NATIVE_NOTE = "a native route is not in the access log or the OpenAPI document of Django-Bolt"


@dataclass(frozen=True, slots=True)
class Route:
    """One declared route, and how quickset serves it."""

    path: str
    fn: Callable[..., Any]
    shape: Shape
    options: dict[str, Any]
    tier: Tier
    # The highest tier that the route was allowed to use.
    ceiling: Tier
    # Why the route is not on a higher tier, up to its ceiling.
    reasons: tuple[Reason, ...]
    params: tuple[ParamSpec, ...] | None = None
    plan: Plan | None = None

    @property
    def name(self) -> str:
        return f"GET {self.path}"


class Quickset:
    """Declares quickset routes on one ``BoltAPI``.

    .. code-block:: python

        api = BoltAPI()
        quickset = Quickset(api)

        @quickset.get("/articles")
        async def list_articles(min_score: int = 0) -> list[ArticleOut]:
            return Article.objects.filter(score__gte=min_score).order_by("id")

    The function is an ordinary Django-Bolt handler that returns a QuerySet.
    quickset serves it from SQL captured once when it can prove that this
    changes nothing, and leaves it to Django-Bolt when it cannot.

    ``tier`` is the highest tier that the routes may use: ``"orm"``,
    ``"plan"`` or ``"native"``. The default is the ``QUICKSET["TIER"]``
    setting, which is ``"plan"``.
    """

    def __init__(self, api: Any, *, tier: Tier | str | None = None) -> None:
        self.api = api
        self._tier = None if tier is None else Tier.parse(tier)
        self.routes: list[Route] = []
        _instances.add(self)

    def get(
        self,
        path: str,
        *,
        response_model: Any = _UNSET,
        tier: Tier | str | None = None,
        require: Tier | str | None = None,
        **options: Any,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Declare a ``GET`` route whose function returns a QuerySet.

        ``response_model`` is ``list[Struct]`` for a list of rows, or
        ``Struct`` for the first row (404 when there is none). Without it,
        the return annotation of the function is used.

        ``tier`` is the highest tier that this route may use. ``require`` is
        the lowest tier that it must reach: declaring the route raises
        :class:`TierRequirementError` otherwise, so a route that must be fast
        cannot fall back unnoticed.

        Other keyword arguments go to ``BoltAPI.get``, for example ``auth``,
        ``guards`` and ``tags``.
        """

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            route = self._declare(path, fn, response_model, tier, require, options)
            self.routes.append(route)
            return fn

        return decorator

    def _declare(
        self,
        path: str,
        fn: Callable[..., Any],
        response_model: Any,
        tier: Tier | str | None,
        require: Tier | str | None,
        options: dict[str, Any],
    ) -> Route:
        shape = read_shape(_response_type(fn, response_model))
        if not shape.many and not shape.flat:
            raise RouteDefinitionError(
                f"{fn.__qualname__}: a single-object route needs a Struct with no nested Struct."
            )
        ceiling = self._ceiling(tier)
        floor = Tier.ORM if require is None else Tier.parse(require)
        if floor > ceiling:
            raise RouteDefinitionError(
                f"{fn.__qualname__}: require={str(floor)!r} is above the highest allowed tier {str(ceiling)!r}."
            )

        reasons: list[Reason] = []
        params: tuple[ParamSpec, ...] | None = None
        plan: Plan | None = None
        capsule: Any = None
        if ceiling >= Tier.PLAN:
            try:
                params = read_params(fn, path)
                plan = capture(fn, params, shape, max_cases=conf.get("MAX_CASES"))
            except NotEligible as exc:
                reasons.append(exc.reason)
        if plan is not None and params is not None and ceiling >= Tier.NATIVE:
            try:
                check_native_route_allowed(self.api, fn, path, options)
                capsule = native.build_handler(f"GET {path}", params, shape, plan)
            except NotEligible as exc:
                reasons.append(exc.reason)

        reached = Tier.NATIVE if capsule is not None else Tier.PLAN if plan is not None else Tier.ORM
        if reached < floor:
            raise TierRequirementError(
                f"{fn.__qualname__} (GET {path}) requires the {floor} tier and reached the {reached} tier: {reasons[-1]}"
            )

        self._serve(path, fn, shape, options, reached, params, plan, capsule)
        route = Route(path, fn, shape, dict(options), reached, ceiling, tuple(reasons), params, plan)
        _log(route)
        return route

    def _ceiling(self, route_tier: Tier | str | None) -> Tier:
        """Return the highest tier a route may use: its own, then that of this object, then the setting."""
        # `is not None`, not truthiness: Tier.ORM is 0.
        for choice in (route_tier, self._tier):
            if choice is not None:
                return Tier.parse(choice)
        return Tier.parse(conf.get("TIER"))

    def _serve(
        self,
        path: str,
        fn: Callable[..., Any],
        shape: Shape,
        options: dict[str, Any],
        tier: Tier,
        params: tuple[ParamSpec, ...] | None,
        plan: Plan | None,
        capsule: Any,
    ) -> None:
        """Register the route on the BoltAPI, as its tier needs."""
        if tier is Tier.NATIVE:
            self.api.native_route("GET", path, capsule)
            return
        finish = row_finisher(shape, NotFound)
        if tier is Tier.PLAN:
            assert params is not None and plan is not None
            handler = plan_handler(fn, params, shape, plan, finish, loop_reader())
        elif shape.many:
            # The function is already a Bolt handler for a list of rows.
            handler = fn
        else:
            handler = orm_handler(fn, shape, finish)
        self.api.get(path, response_model=shape.response_type, **options)(handler)


def _response_type(fn: Callable[..., Any], response_model: Any) -> Any:
    if response_model is not _UNSET:
        return response_model
    annotation = typing.get_type_hints(fn, include_extras=True).get("return")
    if annotation is None:
        raise RouteDefinitionError(
            f"{fn.__qualname__} has no return annotation. Declare the response type: "
            "`-> list[YourStruct]`, or `response_model=`."
        )
    return annotation


def _log(route: Route) -> None:
    if route.tier < route.ceiling and route.reasons:
        logger.info("%s is served by the %s tier: %s", route.name, route.tier, route.reasons[-1])
    else:
        logger.info("%s is served by the %s tier", route.name, route.tier)


# Every Quickset object that is alive, for `manage.py quickset check`.
_instances: weakref.WeakSet[Quickset] = weakref.WeakSet()


def all_routes() -> Iterator[Route]:
    """Yield each route that has been declared in this process."""
    for instance in list(_instances):
        yield from instance.routes
