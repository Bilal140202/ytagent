"""Structured logger — one line per event, always on stderr.

Format follows the consumer, not the author:

  * stderr is a terminal  -> human-readable lines ("WARN  method failed  ...")
  * stderr is piped/file  -> JSONL, one object per line, for agents and tools

Force either with YTAGENT_LOG=text or YTAGENT_LOG=json. stdout stays empty
except for the command's own result, so `ytagent download ... --json` can be
piped straight into a JSON parser.

Every log line carries: ts, level, trace_id, msg, plus any extra fields.
The trace_id ties all log lines for a single download() call together.

This module never raises. Logging failures are silently swallowed — the
system must not crash because the logger is broken.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from rich.console import Console
    from rich.panel import Panel

    _RICH_AVAILABLE = True
except ImportError:  # pragma: no cover
    _RICH_AVAILABLE = False

_console = Console() if _RICH_AVAILABLE else None
_lock = threading.Lock()


def new_trace_id() -> str:
    """Return a short unique trace ID for tying log lines together."""
    return uuid.uuid4().hex[:12]


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def use_jsonl() -> bool:
    """JSONL when stderr is not a terminal (agents, CI, files); text otherwise."""
    mode = os.environ.get("YTAGENT_LOG", "").strip().lower()
    if mode == "json":
        return True
    if mode == "text":
        return False
    try:
        return not sys.stderr.isatty()
    except Exception:  # pragma: no cover - stderr without isatty
        return True


def _emit(level: str, msg: str, trace_id: str | None, fields: dict[str, Any]) -> None:
    """Emit exactly one line for this event, to stderr."""
    record = {
        "ts": _now_iso(),
        "level": level,
        "trace_id": trace_id or "-",
        "msg": msg,
        **fields,
    }
    with _lock:
        try:
            if use_jsonl():
                sys.stderr.write(json.dumps(record, default=str) + "\n")
            else:
                bits = " ".join(f"{k}={v}" for k, v in fields.items())
                sys.stderr.write(f"{level:<7} {msg}" + (f"  {bits}" if bits else "") + "\n")
            sys.stderr.flush()
        except Exception:
            pass  # never raise from logging


def info(msg: str, *, trace_id: str | None = None, **fields: Any) -> None:
    _emit("INFO", msg, trace_id, fields)


def warn(msg: str, *, trace_id: str | None = None, **fields: Any) -> None:
    _emit("WARN", msg, trace_id, fields)


def error(msg: str, *, trace_id: str | None = None, **fields: Any) -> None:
    _emit("ERROR", msg, trace_id, fields)


def success(msg: str, *, trace_id: str | None = None, **fields: Any) -> None:
    _emit("SUCCESS", msg, trace_id, fields)


def debug(msg: str, *, trace_id: str | None = None, **fields: Any) -> None:
    """Debug lines are only written when YTAGENT_DEBUG=1."""
    if os.environ.get("YTAGENT_DEBUG", "") not in {"1", "true", "yes"}:
        return
    record = {
        "ts": _now_iso(),
        "level": "DEBUG",
        "trace_id": trace_id or "-",
        "msg": msg,
        **fields,
    }
    with _lock:
        try:
            sys.stderr.write(json.dumps(record, default=str) + "\n")
            sys.stderr.flush()
        except Exception:
            pass


def panel(text: str, *, title: str = "", style: str = "cyan") -> None:
    """Print a rich panel to stderr (human-facing summary; stdout reserved for JSON)."""
    if _console is None:
        sys.stderr.write(f"--- {title} ---\n{text}\n--- end ---\n")
        return
    _console.print(Panel(text, title=title, border_style=style), file=sys.stderr)


def write_jsonl(path: Path, record: dict[str, Any]) -> None:
    """Append a record as a JSONL line. Creates parent dirs. Never raises."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")
    except Exception:
        pass
