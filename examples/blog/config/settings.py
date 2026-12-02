"""Settings of the example. Not for production: the secret key is public."""

import os

SECRET_KEY = "example-only"
DEBUG = False
ALLOWED_HOSTS = ["*"]
USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
ROOT_URLCONF = "config.urls"

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django_bolt",
    # For `python manage.py quickset check`.
    "quickset",
    "blog",
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": os.environ.get("BLOG_DB_HOST", "db"),
        "PORT": "5432",
        "NAME": "blog",
        "USER": "blog",
        "PASSWORD": "blog",
    }
}

# Where Django-Bolt finds the API.
BOLT_API = ["blog.api:api"]
