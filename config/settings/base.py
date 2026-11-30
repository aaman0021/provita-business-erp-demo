"""Base settings shared by every environment (dev, test, demo)."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _load_env_file(path: Path) -> None:
    """Load KEY=VALUE lines from a .env file into os.environ (existing values win)."""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file(BASE_DIR / ".env")


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def env_bool(name: str, default: bool = False) -> bool:
    return env(name, str(default)).lower() in {"1", "true", "yes", "on"}


SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = [h.strip() for h in env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "rest_framework",
    "rest_framework.authtoken",
    # Project apps
    "apps.core",
    "apps.accounts",
    "apps.audit",
    "apps.suppliers",
    "apps.catalog",
    "apps.masterdata",
    "apps.accounting",
    "apps.inventory",
    "apps.purchasing",
    "apps.sales",
    "apps.transport",
    "apps.distribution",
    "apps.support",
    "apps.requisitions",
    "apps.reports",
    "apps.api",
]

# --- REST API (Phase 3, plan §5.6) ------------------------------------------------
# Token login for API clients (Postman); the browser session also works. JSON only. Every endpoint
# checks the same permission actions as the web pages (apps/api/permissions.py).
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PAGINATION_CLASS": "apps.api.pagination.Pagination",
    "EXCEPTION_HANDLER": "apps.api.exceptions.handler",
    "DATE_FORMAT": "%Y-%m-%d",
    "COERCE_DECIMAL_TO_STRING": True,
}

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.ForcePasswordChangeMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.site",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "provita_erp"),
        "USER": env("POSTGRES_USER", "provita"),
        "PASSWORD": env("POSTGRES_PASSWORD"),
        "HOST": env("POSTGRES_HOST", "127.0.0.1"),
        "PORT": env("POSTGRES_PORT", "5432"),
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Authentication -------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "core:dashboard"
LOGOUT_REDIRECT_URL = "accounts:login"

# Password policy — simplified on the project owner's request (2026-11-11) so a simple
# default password is accepted. Passwords are still stored as one-way hashes.
# Before any real deployment, raise PASSWORD_MIN_LENGTH and restore the common/numeric checks
# (see docs/06 SEC-05 and docs/10-development-log.md).
PASSWORD_MIN_LENGTH = int(env("PASSWORD_MIN_LENGTH", "8"))
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": PASSWORD_MIN_LENGTH},
    },
]

# Password given to new employees (and on admin reset) when the admin leaves the password boxes empty.
# The value comes only from the environment (.env), never from the published code.
DEFAULT_EMPLOYEE_PASSWORD = env("DEFAULT_EMPLOYEE_PASSWORD")
# When True, employees must choose a new password after first login or an admin reset.
FORCE_PASSWORD_CHANGE_ON_FIRST_LOGIN = env_bool("FORCE_PASSWORD_CHANGE_ON_FIRST_LOGIN", False)

# Login throttling (FR-AUTH-03)
LOGIN_MAX_FAILED_ATTEMPTS = 5
LOGIN_LOCKOUT_MINUTES = 15

# Prefix used when suggesting the next Employee ID on the "new employee" form.
EMPLOYEE_ID_PREFIX = env("EMPLOYEE_ID_PREFIX", "PG-")

# --- Sessions & cookies (FR-AUTH-04, SEC-07) -------------------------------
SESSION_COOKIE_AGE = 30 * 60  # 30 minutes ...
SESSION_SAVE_EVERY_REQUEST = True  # ... of inactivity
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"

# --- Internationalisation -------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Dhaka"
USE_I18N = True
USE_TZ = True

# --- Static files ---------------------------------------------------------
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

MESSAGE_TAGS = {40: "danger"}  # Bootstrap uses "danger" for errors

SITE_NAME = "Provita Business ERP"
# One company and one project (owner's structure, 2026-11-15).
COMPANY_NAME = env("COMPANY_NAME", "Provita Feed Limited")
PROJECT_NAME = env("PROJECT_NAME", "Provita Feed & Chicks")

LOG_DIR = BASE_DIR / "logs"
LOG_TO_FILE = env_bool("LOG_TO_FILE", True)  # off on the live site: hosts keep the console output
if LOG_TO_FILE:
    LOG_DIR.mkdir(exist_ok=True)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "simple"},
        "file": {
            "class": "logging.FileHandler",
            "filename": LOG_DIR / "errors.log",
            "level": "ERROR",
            "formatter": "simple",
            "encoding": "utf-8",
        },
    },
    "loggers": {"django": {"handlers": ["console", "file"], "level": "INFO"}},
}
if not LOG_TO_FILE:
    del LOGGING["handlers"]["file"]
    LOGGING["loggers"]["django"]["handlers"] = ["console"]
