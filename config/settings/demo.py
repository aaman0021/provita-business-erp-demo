"""Settings for the defence demo: DEBUG off, stricter cookies.

Run with:  python manage.py runserver --settings=config.settings.demo --insecure
(--insecure lets runserver serve static files while DEBUG is False; local demo only.)
"""

from .base import *  # noqa: F401,F403

DEBUG = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
