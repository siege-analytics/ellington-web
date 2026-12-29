"""Reading settings from environment variables."""

import os

_TRUE = {"1", "true", "yes", "on"}


def env_flag(name: str) -> bool:
    """True only for an explicit yes. Unset, empty, "0" and "false" are off."""
    return os.environ.get(name, "").strip().lower() in _TRUE
