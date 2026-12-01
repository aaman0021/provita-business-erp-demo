import os

from django.core.wsgi import get_wsgi_application

if os.environ.get("VERCEL"):  # set by the host during build and at run time
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.live")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
application = get_wsgi_application()
