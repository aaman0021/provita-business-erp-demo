#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""

import os
import sys


def main():
    if os.environ.get("VERCEL"):  # set by the host during build and at run time
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.live")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
