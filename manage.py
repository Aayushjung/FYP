#!/usr/bin/env python
import os
import sys


def main() -> None:
    desired_settings = "guide_for_nepal.settings"
    if os.environ.get("DJANGO_SETTINGS_MODULE") not in (None, desired_settings):
        os.environ["DJANGO_SETTINGS_MODULE"] = desired_settings
    else:
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", desired_settings)
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and available on your PYTHONPATH environment variable?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
