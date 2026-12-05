"""Helpers for showing that a secret exists without showing the secret."""

from pydantic import SecretStr


def mask(value: str | SecretStr | None, visible: int = 4) -> str:
    """Return '****' plus the last few characters, enough to tell two tokens apart.

    Short values are fully masked: revealing 4 characters of an 8-character
    secret gives away half of it.
    """
    if value is None:
        return "<not set>"
    raw = value.get_secret_value() if isinstance(value, SecretStr) else value
    if len(raw) < visible * 4:
        return "****"
    return "****" + raw[-visible:]
