"""Django settings of the benchmark: the test project, on its own database."""

import os

from tests.project.settings import *  # noqa: F403
from tests.project.settings import DATABASES

DATABASES["default"]["NAME"] = os.environ.get("QUICKSET_BENCH_DB", "quickset_bench")
if os.environ.get("BENCH_PG_PREPARE") == "1":
    # Django binds values on the client and prepares nothing, by default. These
    # two options make psycopg prepare each statement in PostgreSQL the first
    # time a connection runs it (`make bench-prepared`).
    DATABASES["default"].setdefault("OPTIONS", {}).update(server_side_binding=True, prepare_threshold=0)

ROOT_URLCONF = "bench.urls"
BOLT_API = ["bench.api:api"]
ALLOWED_HOSTS = ["*"]

# Django-Bolt's own way to keep a thread out of the wait for the database. It
# is on its master branch only. The benchmark measures plain Django-Bolt and
# the plan tier of quickset with it off and with it on.
BOLT_ASYNC_ORM_ON_LOOP = os.environ.get("BENCH_ASYNC_ORM_ON_LOOP") == "1"

# No access log: a native route writes none, so the Python routes do not pay
# for one either.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {"django.server": {"handlers": ["console"], "level": "WARNING", "propagate": False}},
}
