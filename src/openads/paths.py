"""Where OpenAds keeps its files, and which .env file it reads.

Two ways to run:

| Mode       | How                                 | Files live in                  | Settings read from        |
|------------|-------------------------------------|--------------------------------|---------------------------|
| installed  | OPENADS_HOME is set (plugin, Mac)   | OPENADS_HOME (e.g. ~/.openads) | OPENADS_HOME/.env + env   |
| developer  | OPENADS_HOME unset, run in the repo | the current folder             | ./.env + env              |

Installed mode never reads a .env from the current folder: Claude starts the
server inside whatever project the user has open, and that project's .env
(say, its own DATABASE_URL) must never be picked up by us.
"""

import os
import re
import stat
from pathlib import Path

HOME_VAR = "OPENADS_HOME"

#: Values Claude leaves behind when an optional plugin setting is blank.
_PLACEHOLDER = re.compile(r"^\$\{[^}]*\}$")

#: Settings that belong to us. A blank value for one of these means "not set".
_OUR_PREFIXES = ("OPENADS_", "AMAZON_ADS_", "GOOGLE_ADS_", "META_ADS_")


def home() -> Path | None:
    """OPENADS_HOME with ~ expanded, or None in developer mode."""
    raw = os.environ.get(HOME_VAR, "").strip()
    if not raw or _PLACEHOLDER.match(raw):
        return None
    return Path(raw).expanduser()


def base_dir() -> Path:
    """Folder for the SQLite database and saved reports."""
    return home() or Path(".")


def env_file() -> Path:
    """The one .env file settings are read from, and where logins save their tokens."""
    h = home()
    return h / ".env" if h else Path(".env")


def ensure_home() -> None:
    """Create OPENADS_HOME if needed, readable only by its owner on macOS and Linux."""
    h = home()
    if h is not None:
        h.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            h.chmod(stat.S_IRWXU)


def restrict(path: Path) -> None:
    """Make a secrets file owner-only (0600) on macOS and Linux. Windows keeps per-user ACLs."""
    if os.name == "posix" and path.exists():
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)


def drop_blank_settings(setting_names: set[str]) -> None:
    """Remove unset-looking values so they read as missing, not as invalid.

    Claude passes a plugin setting the user left empty as "" or as the literal
    "${user_config.x}". Either one would otherwise fail validation (or worse,
    be used as a value). Only our own variables are touched.
    """
    for key in list(os.environ):
        if not (key.startswith(_OUR_PREFIXES) or key.lower() in setting_names):
            continue
        value = os.environ[key].strip()
        if not value or _PLACEHOLDER.match(value):
            del os.environ[key]
