"""The live (hosted) settings must be strict: HTTPS, encrypted database, secrets only from the environment."""

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GOOD = {
    "DJANGO_SETTINGS_MODULE": "config.settings.live",
    "DJANGO_SECRET_KEY": "Qw7-zX2_mK9vB4nL6pR8sT1yH3jD5gF0cA-eU7iO2kM9xZ4bN6vW8",
    "DATABASE_URL": "postgresql://u%40x:p%2Fw@db.example.test:6543/erp",
    "DEFAULT_EMPLOYEE_PASSWORD": "only-for-this-test",
    "RENDER_EXTERNAL_HOSTNAME": "erp.example.test",
    "DJANGO_ALLOWED_HOSTS": "localhost",
    "LOG_TO_FILE": "False",
}
SHOW = """
import json, django; from django.conf import settings as s
db = s.DATABASES["default"]
print(json.dumps({"debug": s.DEBUG, "db": [db["USER"], db["PASSWORD"], db["HOST"], db["PORT"], db["NAME"]],
  "ssl": db["OPTIONS"]["sslmode"], "hosts": s.ALLOWED_HOSTS, "csrf": s.CSRF_TRUSTED_ORIGINS,
  "cookies": [s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE], "redirect": s.SECURE_SSL_REDIRECT,
  "handlers": sorted(s.LOGGING["handlers"]), "admin": s.ADMIN_SITE_ENABLED,
  "whitenoise": s.MIDDLEWARE[1], "min_length": s.PASSWORD_MIN_LENGTH, "age": db["CONN_MAX_AGE"],
  "static": s.STORAGES["staticfiles"]["BACKEND"].rsplit(".", 1)[-1]}))
"""


def run(args, **changes):
    env = {**os.environ, **GOOD, **changes}
    return subprocess.run([sys.executable, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)


def test_live_settings_are_strict():
    result = run(["-c", SHOW])
    assert result.returncode == 0, result.stderr
    got = json.loads(result.stdout)
    assert got["debug"] is False and got["admin"] is False and got["redirect"] is True
    assert got["cookies"] == [True, True]
    assert got["db"] == ["u@x", "p/w", "db.example.test", "6543", "erp"]
    assert got["ssl"] == "require"
    assert got["hosts"] == ["localhost", "erp.example.test"] and got["csrf"] == ["https://erp.example.test"]
    assert got["handlers"] == ["console"]
    assert got["whitenoise"] == "whitenoise.middleware.WhiteNoiseMiddleware"
    assert got["min_length"] == 8  # the owner's password rule is the same as in development


def test_vercel_settings():
    env = {**os.environ, **GOOD, "VERCEL": "1", "VERCEL_PROJECT_PRODUCTION_URL": "erp.vercel.example"}
    env.pop("DJANGO_SETTINGS_MODULE")
    code = "import config.wsgi, os; print(os.environ['DJANGO_SETTINGS_MODULE'])" + SHOW
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    module, values = result.stdout.strip().splitlines()[-2:]
    got = json.loads(values)
    assert module == "config.settings.live" and got["debug"] is False
    assert "erp.vercel.example" in got["hosts"] and "https://erp.vercel.example" in got["csrf"]
    assert got["age"] == 0 and got["static"] == "StaticFilesStorage"


def test_local_wsgi_still_uses_the_development_settings():
    env = {k: v for k, v in os.environ.items() if k not in {"DJANGO_SETTINGS_MODULE", "VERCEL"}}
    code = "import config.wsgi, os; print(os.environ['DJANGO_SETTINGS_MODULE'])"
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120
    )
    assert result.stdout.strip() == "config.settings.dev", result.stderr


def test_dependencies_are_the_same_in_both_files():
    """Hosts read either requirements.txt or pyproject.toml."""
    pinned = [x.strip() for x in (ROOT / "requirements.txt").read_text("utf-8").splitlines()]
    listed = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["dependencies"]
    assert [x for x in pinned if x and not x.startswith("#")] == listed


def test_key_generated_by_the_host_is_accepted():
    """Hosts generate 256-bit keys, 44 characters in base64; a limit of 50 stopped the first deploy (DEF-017)."""
    result = run(["-c", SHOW], DJANGO_SECRET_KEY="mJ3v8QzT1xYp5LwK9sRb2NcF7hGd4VaE6uZo0XiCqPk=")
    assert result.returncode == 0, result.stderr


def test_deploy_check_has_only_the_two_accepted_hsts_notes():
    """W005/W021 (HSTS for subdomains, preload) do not apply to a host's shared domain."""
    result = run(["manage.py", "check", "--deploy"])
    assert result.returncode == 0, result.stderr
    codes = {w.strip("(") for w in result.stderr.replace(")", " ").split() if w.startswith("(security.")}
    assert codes == {"security.W005", "security.W021"}


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"DJANGO_SECRET_KEY": "change-me-to-a-long-random-string-" + "x" * 40}, "DJANGO_SECRET_KEY"),
        ({"DJANGO_SECRET_KEY": "short"}, "DJANGO_SECRET_KEY"),
        ({"DATABASE_URL": "mysql://u:p@h/db"}, "DATABASE_URL"),
        ({"DATABASE_URL": "postgresql://u:p@h/"}, "DATABASE_URL"),
    ],
)
def test_bad_configuration_stops_the_site(changes, message):
    result = run(["-c", SHOW], **changes)
    assert result.returncode != 0
    assert message in result.stderr


def test_missing_database_url_stops_the_site():
    env = {k: v for k, v in {**os.environ, **GOOD}.items() if k != "DATABASE_URL"}
    result = subprocess.run(
        [sys.executable, "-c", SHOW], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode != 0 and "DATABASE_URL" in result.stderr
