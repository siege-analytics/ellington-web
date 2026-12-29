"""Reading settings from environment variables."""

import os

from django.core.exceptions import ImproperlyConfigured

_TRUE = {"1", "true", "yes", "on"}


def env_flag(name: str) -> bool:
    """True only for an explicit yes. Unset, empty, "0" and "false" are off."""
    return os.environ.get(name, "").strip().lower() in _TRUE


def secret_key(debug: bool) -> str:
    """``SECRET_KEY`` from the environment. A fallback exists for DEBUG only."""
    value = os.environ.get("SECRET_KEY", "").strip()
    if value:
        return value
    if debug:
        return "debug-only-not-secret"
    raise ImproperlyConfigured("SECRET_KEY must be set when DEBUG is off.")
