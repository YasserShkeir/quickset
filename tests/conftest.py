"""Shared fixtures: the rows, and one Django-Bolt test client for each tier."""

from __future__ import annotations

import contextlib
import inspect
import os
from collections.abc import Iterator
from typing import Any

import pytest
from django.db import connection, connections
from django.test.utils import setup_databases, teardown_databases
from django_bolt import BoltAPI
from django_bolt.testing import TestClient

from quickset import Quickset, Tier, native
from quickset.bolt_compat import has_native_routes
from quickset.errors import NotEligible
from tests import routes
from tests.dataset import seed


def native_available() -> bool:
    """Return whether this environment can serve a native route."""
    try:
        native.load()
    except NotEligible:
        return False
    return has_native_routes(BoltAPI())


def available_tiers() -> list[Tier]:
    return [tier for tier in Tier if tier is not Tier.NATIVE or native_available()]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if native_available():
        return
    skip = pytest.mark.skip(reason="needs the quickset_native module and a django-bolt with native routes")
    for item in items:
        if "native" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def django_db_setup(django_test_environment: None, django_db_blocker: Any) -> Iterator[None]:
    """Create the test database for the session.

    pytest-django creates it only for tests that carry the `django_db` marker.
    These tests do not: the marker wraps each test in a transaction, and the
    native executor could not see rows inside it.
    """
    # Through a pooler, the database cannot be dropped at the end: the pooler
    # keeps server connections to it. Those runs keep it (QUICKSET_TEST_KEEPDB).
    keep = os.environ.get("QUICKSET_TEST_KEEPDB") == "1"
    with django_db_blocker.unblock():
        created = setup_databases(verbosity=0, interactive=False, keepdb=keep)
    yield
    with django_db_blocker.unblock():
        _disconnect_other_sessions()
        teardown_databases(created, verbosity=0, keepdb=keep)


def _disconnect_other_sessions() -> None:
    """Close the connections that Bolt's handler threads and the native executor keep open.

    PostgreSQL refuses to drop a database that another session uses.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = current_database() AND pid <> pg_backend_pid()"
        )


@pytest.fixture(scope="session", autouse=True)
def dataset(django_db_setup: None, django_db_blocker: Any) -> Iterator[None]:
    """Write the rows once, committed, and allow database access for the session.

    The tests only read. The native executor reads on its own connections, so
    the rows cannot live in a transaction of a test.
    """
    with django_db_blocker.unblock():
        seed()
        yield


def open_client(api: BoltAPI) -> TestClient:
    """Return a test client that gives a 500 response instead of raising."""
    options = {"raise_server_exceptions": False}
    # Handlers must read on their own connections, as they do under runbolt.
    if "share_db_connection" in inspect.signature(TestClient.__init__).parameters:
        options["share_db_connection"] = False
    return TestClient(api, **options)


@pytest.fixture(scope="session")
def quicksets(dataset: None) -> dict[Tier, Quickset]:
    """One API for each tier, with every route of `tests.routes` allowed up to that tier."""
    declared = {}
    for tier in available_tiers():
        quickset = Quickset(BoltAPI(), tier=tier)
        routes.declare_all(quickset)
        declared[tier] = quickset
    return declared


@pytest.fixture(scope="session")
def clients(quicksets: dict[Tier, Quickset]) -> Iterator[dict[Tier, TestClient]]:
    with contextlib.ExitStack() as stack:
        yield {tier: stack.enter_context(open_client(quickset.api)) for tier, quickset in quicksets.items()}


@pytest.fixture(scope="session")
def bolt_reads_renamed_structs() -> bool:
    """Whether this django-bolt returns the rows of a QuerySet for a Struct that renames a field.

    Release 0.13.0 does not. From 0.14.0 it does, and that release also has native routes.
    """
    return has_native_routes(BoltAPI())


@pytest.fixture
def sqlite() -> Iterator[str]:
    """A second database that is only compiled against. On SQLite, `iexact` is a LIKE."""
    databases = connections.settings
    databases["sqlite"] = {
        **databases["default"],
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
        "HOST": "",
        "PORT": "",
        "USER": "",
        "PASSWORD": "",
        "OPTIONS": {},
    }
    try:
        yield "sqlite"
    finally:
        del databases["sqlite"]
        if hasattr(connections._connections, "sqlite"):
            delattr(connections._connections, "sqlite")
