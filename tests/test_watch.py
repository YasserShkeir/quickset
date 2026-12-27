"""Code from outside Django that a query runs, and that the source of the
route function does not show. No sample run can vouch for it, so it must keep
the route on the ORM tier."""

from __future__ import annotations

import contextlib
import functools
import gc
import importlib
import sys
import typing
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import msgspec
import pytest
from django.db import connection, models
from django.db.backends.signals import connection_created
from django.db.models import CharField, Field, Func, IntegerField, Q, Value
from django.db.models.functions import Concat
from django.test.utils import register_lookup
from django.utils.translation import gettext_lazy

from quickset.capture import capture
from quickset.errors import NotEligible
from quickset.params import read_params
from quickset.plan import Plan
from quickset.shape import read_shape
from quickset.watch import Watcher, _is_stdlib
from tests.project.models import Article
from tests.routes import ArticleBrief

tenant: ContextVar[str] = ContextVar("tenant", default="acme")


class PhoneField(models.CharField):
    """As django-phonenumber-field: a valid number is normalised, other text is kept as it is."""

    def get_prep_value(self, value: Any) -> Any:
        digits = "".join(char for char in str(value) if char.isdigit())
        return f"+1{digits}" if len(digits) == 10 else value


class CachedField(models.CharField):
    """The second call with a value runs no Python that a profiler sees."""

    @functools.lru_cache  # noqa: B019
    def get_prep_value(self, value: Any) -> Any:
        return value


class StampedField(models.CharField):
    """Its own code runs when a row is saved, and never when one is read."""

    def pre_save(self, model_instance: Any, add: bool) -> Any:
        return "stamped"


class Contact(models.Model):
    phone = PhoneField(max_length=30)
    cached = CachedField(max_length=30)
    stamped = StampedField(max_length=30)
    # A relation is compared with the value that the field of its target prepares.
    key = PhoneField(max_length=30, unique=True)
    friend = models.ForeignKey("self", to_field="key", on_delete=models.CASCADE)

    class Meta:
        app_label = "project"
        managed = False


class Shouted(Func):
    function = "UPPER"

    def as_sql(self, compiler: Any, connection: Any, **extra: Any) -> Any:
        return super().as_sql(compiler, connection, **extra)


class Ordered(models.Model):
    """The code is in the default ordering, which no function names."""

    name = models.CharField(max_length=30)

    class Meta:
        app_label = "project"
        managed = False
        ordering = (Shouted("name"),)


class InLanguage(models.Model):
    name = models.CharField(max_length=30)

    class Meta:
        app_label = "project"
        managed = False
        ordering = (Concat("name", Value(gettext_lazy("Yes"))),)


class ConvertedField(models.CharField):
    """Makes its converters once, from the tenant of that moment."""

    def get_db_converters(self, connection: Any) -> Any:
        current = tenant.get()
        return [lambda value, expression, connection: f"{current}:{value}"]


class Converted(models.Model):
    name = ConvertedField(max_length=30)

    class Meta:
        app_label = "project"
        managed = False


class OfTenant(models.Lookup):
    """Compares with the current tenant. In a plan, every request would get the tenant of the capture."""

    lookup_name = "of_tenant"
    prepare_rhs = False

    def as_sql(self, compiler: Any, connection: Any) -> Any:
        lhs, params = self.process_lhs(compiler, connection)
        return f"{lhs} = %s", [*params, tenant.get()]


class AtLeast(models.Lookup):
    """Treats one number, inside a range, in a way of its own."""

    lookup_name = "at_least"

    def as_sql(self, compiler: Any, connection: Any) -> Any:
        lhs, params = self.process_lhs(compiler, connection)
        return (f"{lhs} IS NOT NULL", params) if self.rhs == 100 else (f"{lhs} >= %s", [*params, self.rhs])


class SameText(models.lookups.Exact):
    """Only data: every line that runs is Django's."""

    lookup_name = "exact"


class Bare(models.Lookup):
    """No code of its own, and not a lookup of Django that is checked."""

    lookup_name = "bare"


class Row(msgspec.Struct):
    id: int


class Named(msgspec.Struct):
    name: str


def plan_of(fn: Callable[..., Any]) -> Plan:
    shape = read_shape(typing.get_type_hints(fn)["return"])
    return capture(fn, read_params(fn, "/x"), shape, max_cases=64)


def refusal(fn: Callable[..., Any]) -> tuple[str, str]:
    with pytest.raises(NotEligible) as refused:
        plan_of(fn)
    return refused.value.reason.code, refused.value.reason.message


@pytest.fixture(autouse=True)
def lookups() -> Iterator[None]:
    with (
        register_lookup(CharField, OfTenant),
        register_lookup(StampedField, SameText),
        register_lookup(CharField, Bare),
        register_lookup(IntegerField, AtLeast),
    ):
        yield


def scoped(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        return fn(*args, **kwargs) & Article.objects.filter(title=tenant.get())

    return wrapper


@scoped
def scoped_articles() -> list[ArticleBrief]:
    return Article.objects.order_by("id")


def by_phone(q: str) -> list[Row]:
    return Contact.objects.filter(phone=q)


def by_phone_in_q(q: str) -> list[Row]:
    return Contact.objects.filter(Q(phone=q) | Q(stamped=q))


def by_phone_of_friend(q: str) -> list[Row]:
    return Contact.objects.filter(friend=q)


def by_cached(q: str) -> list[Row]:
    return Contact.objects.filter(cached=q)


def by_stamped(q: str) -> list[Row]:
    return Contact.objects.filter(stamped=q)


def of_tenant() -> list[ArticleBrief]:
    return Article.objects.filter(title__of_tenant=True)


def not_of_tenant() -> list[ArticleBrief]:
    return Article.objects.exclude(author__name__of_tenant=True)


def at_least(score: int) -> list[ArticleBrief]:
    return Article.objects.filter(score__at_least=score)


def in_default_order() -> list[Row]:
    return Ordered.objects.all()


def selects_converted() -> list[Named]:
    return Converted.objects.order_by("id")


def bare(title: str) -> list[ArticleBrief]:
    return Article.objects.filter(title__bare=title)


def in_a_lazy_order() -> list[Row]:
    return InLanguage.objects.all()


@pytest.mark.parametrize(
    ("fn", "code"),
    [
        (by_phone, "PhoneField.get_prep_value"),
        (by_phone_in_q, "PhoneField.get_prep_value"),
        (by_phone_of_friend, "PhoneField.get_prep_value"),
        (by_cached, "CachedField.get_prep_value"),
        (of_tenant, "OfTenant"),
        (not_of_tenant, "OfTenant"),
        (at_least, "AtLeast"),
        (in_default_order, "Shouted.as_sql"),
        (bare, "Bare"),
    ],
    ids=lambda value: getattr(value, "__name__", None),
)
def test_code_that_is_not_djangos_keeps_the_route_on_the_orm(fn: Callable[..., Any], code: str) -> None:
    reason, message = refusal(fn)
    assert reason in ("unchecked-code", "unchecked-lookup")
    assert code in message


def test_a_method_behind_a_cache_is_refused_every_time() -> None:
    # The first capture fills the cache. The second one would see nothing run.
    assert [refusal(by_cached)[0] for _ in range(2)] == ["unchecked-code"] * 2


def test_a_class_that_runs_no_code_of_its_own_is_accepted() -> None:
    # Neither the field, StampedField, nor its lookup, SameText, is Django's.
    assert StampedField.get_lookups()["exact"] is SameText
    (statement,) = plan_of(by_stamped).cases
    assert statement.bind({"q": "x"}) == ["x"]


def test_a_query_that_evaluates_a_lazy_value_is_refused() -> None:
    assert refusal(in_a_lazy_order)[0] == "lazy-value"


def test_the_converters_that_a_field_makes_are_watched() -> None:
    assert "ConvertedField.get_db_converters" in refusal(selects_converted)[1]


def test_an_app_with_the_name_of_a_standard_module_is_not_the_standard_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "profile.py").write_text("def prepare(self, value):\n    return value\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "profile", raising=False)
    _is_stdlib.cache_clear()
    try:
        monkeypatch.setattr(StampedField, "get_prep_value", importlib.import_module("profile").prepare)
        assert "profile.prepare" in refusal(by_stamped)[1]
    finally:
        sys.modules.pop("profile", None)
        _is_stdlib.cache_clear()


def test_an_import_while_django_compiles_is_not_part_of_the_query(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tools that trace a process hook into imports, and Django imports some modules late."""
    looked_for: list[str] = []

    class Hook:
        def find_spec(self, name: str, path: Any = None, target: Any = None) -> None:
            looked_for.append(name)

    monkeypatch.setattr(sys, "meta_path", [Hook(), *sys.meta_path])
    monkeypatch.delitem(sys.modules, "this", raising=False)
    with contextlib.redirect_stdout(None), Watcher(None).watching():
        import this  # noqa: F401
    assert "this" in looked_for


def test_the_garbage_collector_does_not_run_code_in_a_watched_block() -> None:
    ran: list[str] = []

    def hook(phase: str, info: dict[str, int]) -> None:
        ran.append(phase)

    threshold = gc.get_threshold()
    gc.callbacks.append(hook)
    gc.set_threshold(1)
    try:
        assert plan_of(by_stamped).cases
        assert gc.isenabled() and ran
    finally:
        gc.set_threshold(*threshold)
        gc.callbacks.remove(hook)


def test_a_decorator_around_the_function_is_not_part_of_what_was_read() -> None:
    code, message = refusal(scoped_articles)
    assert code == "unchecked-code" and "wrapper" in message


def test_a_patched_method_of_django_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    original = Field.get_prep_value
    monkeypatch.setattr(Field, "get_prep_value", lambda self, value: original(self, value))
    assert refusal(by_stamped)[0] == "unchecked-code"


def test_the_profiler_of_the_process_is_given_back() -> None:
    def mine(frame: Any, event: str, arg: Any) -> None: ...

    before = sys.getprofile()
    sys.setprofile(mine)
    try:
        plan_of(by_stamped)
        assert sys.getprofile() is mine
    finally:
        sys.setprofile(before)


def test_what_a_receiver_does_to_a_new_connection_is_not_part_of_the_query() -> None:
    """Some backends connect while they compile, to read the version of the server.

    django-tenants, and tools that trace queries, run code of their own then.
    """
    ran: list[Any] = []

    def receiver(**kwargs: Any) -> None:
        ran.append(kwargs["connection"])

    private = connection.copy()
    connection_created.connect(receiver)
    try:
        with Watcher(None).watching():
            private.ensure_connection()
    finally:
        connection_created.disconnect(receiver)
        private.close()
    assert ran == [private]
