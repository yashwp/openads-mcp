"""Write a single KEY=value into a .env file without disturbing anything else in it.

Used by setup commands so a freshly issued secret goes straight to disk
and is never printed to the terminal.
"""

from pathlib import Path


def set_env_value(path: Path, key: str, value: str) -> None:
    """Replace KEY's line if present (commented-out lines are left alone), else append it."""
    if "\n" in value or "\r" in value:
        raise ValueError(f"{key} value must be a single line.")

    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    new_line = f"{key}={value}"
    for i, line in enumerate(lines):
        if line.split("=", 1)[0].strip() == key:
            lines[i] = new_line
            break
    else:  # for-else: runs only when the loop finished without `break`
        lines.append(new_line)

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
