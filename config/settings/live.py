"""Settings for the live (hosted) site: DEBUG off, HTTPS only, hosted PostgreSQL.

Selected with DJANGO_SETTINGS_MODULE=config.settings.live. Every secret comes from the host's environment
variables (docs/13-deployment-guide.md). Local development keeps using config.settings.dev.
"""

import os
from urllib.parse import parse_qsl, unquote, urlsplit

# The hosted site uses DATABASE_URL and logs to the console (the disk of most hosts is temporary or read-only).
os.environ.setdefault("POSTGRES_PASSWORD", "")
os.environ.setdefault("LOG_TO_FILE", "False")

from .base import *  # noqa: E402,F403
from .base import ALLOWED_HOSTS, MIDDLEWARE, SECRET_KEY, env  # noqa: E402

DEBUG = False
ADMIN_SITE_ENABLED = False  # Django's own admin site is for developers only; the ERP does not need it

# 40 characters still allows a 256-bit key in base64 (44 characters), which is what hosts generate.
if len(SECRET_KEY) < 40 or SECRET_KEY.startswith("change-me"):
    raise RuntimeError("DJANGO_SECRET_KEY must be a new random text of at least 40 characters on the live site.")


def database_from_url(url: str) -> dict:
    """Turn postgresql://user:password@host:port/name?sslmode=... into Django's DATABASES entry."""
    parts = urlsplit(url)
    if parts.scheme not in {"postgres", "postgresql"} or not parts.hostname or len(parts.path) < 2:
        raise RuntimeError("DATABASE_URL must look like postgresql://user:password@host/database")
    options = dict(parse_qsl(parts.query))
    options.setdefault("sslmode", "require")  # never send data to a hosted database unencrypted
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parts.path[1:]),
        "USER": unquote(parts.username or ""),
        "PASSWORD": unquote(parts.password or ""),
        "HOST": parts.hostname,
        "PORT": str(parts.port or 5432),
        "OPTIONS": options,
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "DISABLE_SERVER_SIDE_CURSORS": True,  # needed behind a transaction pooler (Neon, Supabase)
    }


DATABASES = {"default": database_from_url(env("DATABASE_URL"))}

ON_VERCEL = bool(os.environ.get("VERCEL"))
if ON_VERCEL:
    DATABASES["default"]["CONN_MAX_AGE"] = 0  # short-lived functions: never hold database connections open

# Host names the platforms tell us about; DJANGO_ALLOWED_HOSTS works anywhere.
for _name in ("RENDER_EXTERNAL_HOSTNAME", "VERCEL_PROJECT_PRODUCTION_URL", "VERCEL_URL", "VERCEL_BRANCH_URL"):
    if os.environ.get(_name) and os.environ[_name] not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(os.environ[_name])
CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in ALLOWED_HOSTS if h not in {"localhost", "127.0.0.1"}]

# HTTPS: the host ends TLS and tells Django through X-Forwarded-Proto.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 3600
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

# Static files are collected, compressed and served by WhiteNoise.
MIDDLEWARE.insert(
    MIDDLEWARE.index("django.middleware.security.SecurityMiddleware") + 1, "whitenoise.middleware.WhiteNoiseMiddleware"
)
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        # Vercel runs collectstatic and serves the files from its own network.
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if ON_VERCEL
        else "whitenoise.storage.CompressedStaticFilesStorage"
    },
}
