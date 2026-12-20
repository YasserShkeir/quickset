"""Django settings of the test project. The database comes from the environment
(see compose.yaml)."""

import os

SECRET_KEY = "quickset-tests-only"
DEBUG = False
USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django_bolt",
    "quickset",
    "tests.project",
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": os.environ.get("QUICKSET_DB_HOST", "localhost"),
        "PORT": os.environ.get("QUICKSET_DB_PORT", "5432"),
        "NAME": os.environ.get("QUICKSET_DB_NAME", "quickset"),
        "USER": os.environ.get("QUICKSET_DB_USER", "quickset"),
        "PASSWORD": os.environ.get("QUICKSET_DB_PASSWORD", "quickset"),
        # The CI run through a PgBouncer that keeps no prepared statements sets
        # this, as Django's documentation asks. The native executor then sends
        # unnamed statements.
        "DISABLE_SERVER_SIDE_CURSORS": os.environ.get("QUICKSET_TEST_POOLER") == "1",
    }
}

# `make test-released-loop` runs the tests with Django-Bolt reading on its event
# loop. The plan tier then uses the event loop too.
BOLT_ASYNC_ORM_ON_LOOP = os.environ.get("QUICKSET_TEST_ON_LOOP") == "1"
