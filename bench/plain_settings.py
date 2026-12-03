"""Django settings for the plain Django variants of the benchmark.

No Django-Bolt and no quickset: only Django, the models of the test project,
and the benchmark's database. The settings give Django its best case:

* no middleware;
* a database connection that stays open between requests, or a connection
  pool for the async views, where Django does not keep connections open.
"""

import os

from tests.project.settings import DATABASES, DEFAULT_AUTO_FIELD, SECRET_KEY, TIME_ZONE, USE_TZ

__all__ = ["DATABASES", "DEFAULT_AUTO_FIELD", "SECRET_KEY", "TIME_ZONE", "USE_TZ"]

DEBUG = False
ALLOWED_HOSTS = ["*"]
ROOT_URLCONF = "bench.plain_django"
MIDDLEWARE: list[str] = []
INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "tests.project",
]

DATABASES["default"]["NAME"] = os.environ.get("QUICKSET_BENCH_DB", "quickset_bench")
if os.environ.get("BENCH_DJANGO_POOL") == "1":
    DATABASES["default"]["OPTIONS"] = {"pool": True}
else:
    DATABASES["default"]["CONN_MAX_AGE"] = None
if os.environ.get("BENCH_PG_PREPARE") == "1":
    # Django binds values on the client and prepares nothing, by default. These
    # two options make psycopg prepare each statement in PostgreSQL the first
    # time a connection runs it (`make bench-prepared`).
    DATABASES["default"].setdefault("OPTIONS", {}).update(server_side_binding=True, prepare_threshold=0)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}
