"""Settings used by pytest. Uses the same PostgreSQL server as development;
pytest-django creates and drops a separate test_<name> database automatically."""

from .base import *  # noqa: F401,F403

DEBUG = False

# A fast hasher keeps the test suite quick. Never use this outside tests.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
