"""Where ytagent keeps state, downloads, and the BGutil checkout.

Every default here is overridable by an environment variable, and none of
them point at a directory that only exists on the author's machine. A fresh
clone runs correctly with no configuration.

    YTAGENT_STATE_DIR     truth.json + observations.jsonl
    YTAGENT_OUT_DIR       default download directory
    YTAGENT_BGUTIL_HOME   where the BGutil POT provider source lives
    XDG_STATE_HOME        honoured when YTAGENT_STATE_DIR is unset
    XDG_DATA_HOME         honoured when YTAGENT_BGUTIL_HOME is unset
"""

from __future__ import annotations

import os
from pathlib import Path


def _from_env(name: str) -> Path | None:
    raw = os.environ.get(name, "").strip()
    return Path(raw).expanduser() if raw else None


def default_state_dir() -> Path:
    """Directory for truth.json and observations.jsonl."""
    explicit = _from_env("YTAGENT_STATE_DIR")
    if explicit is not None:
        return explicit
    xdg = _from_env("XDG_STATE_HOME")
    if xdg is not None:
        return xdg / "ytagent"
    return Path.home() / ".local" / "state" / "ytagent"


def default_out_dir() -> Path:
    """Default download directory: ./downloads in the current directory."""
    explicit = _from_env("YTAGENT_OUT_DIR")
    if explicit is not None:
        return explicit
    return Path.cwd() / "downloads"


def bgutil_home() -> Path:
    """Where `ytagent setup` clones the BGutil POT provider."""
    explicit = _from_env("YTAGENT_BGUTIL_HOME")
    if explicit is not None:
        return explicit
    xdg = _from_env("XDG_DATA_HOME")
    if xdg is not None:
        return xdg / "ytagent" / "bgutil"
    return Path.home() / ".local" / "share" / "ytagent" / "bgutil"


def check_writable(path: Path) -> tuple[bool, str]:
    """Create `path` and write a probe file. Returns (ok, detail). Never raises."""
    probe = path / ".ytagent-write-probe"
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True, str(path)
    except OSError as exc:
        return False, f"{path}: {exc.strerror or exc}"
