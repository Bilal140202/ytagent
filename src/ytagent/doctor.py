"""Environment preflight for `ytagent doctor`.

Answers one question before a download wastes anyone's time: can this machine
actually run ytagent, and if not, which single thing should the user fix?

Every check returns a row with a pass/fail, a one-line detail, and a fix hint.
Nothing here raises: a broken environment is the thing being measured.
"""

from __future__ import annotations

import importlib
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from . import log, paths

# A long-lived, widely embedded public video used only to ask YouTube
# "will you talk to this IP at all?". Never downloaded.
PROBE_VIDEO_ID = "BaW_jenozKc"

PYTHON_MIN = (3, 11)


@dataclass(frozen=True)
class Check:
    """One environment check."""

    name: str
    ok: bool
    required: bool
    detail: str
    hint: str = ""


def _check_python() -> Check:
    version = ".".join(str(p) for p in sys.version_info[:3])
    ok = sys.version_info[:2] >= PYTHON_MIN
    return Check(
        name="python",
        ok=ok,
        required=True,
        detail=f"{version} ({sys.executable})",
        hint="" if ok else f"ytagent needs Python 3.11 or newer; this is {version}.",
    )


def _check_ytdlp() -> Check:
    try:
        module = importlib.import_module("yt_dlp")
    except Exception as exc:  # ImportError, and yt-dlp's own RuntimeError on old Pythons
        message = f"{type(exc).__name__}: {exc}"
        hint = "Install it with: pip install -U yt-dlp"
        if "python versions" in str(exc).lower():
            hint = (
                "This yt-dlp release refuses this Python. Install ytagent on "
                "Python 3.11+ (the same interpreter that runs `ytagent`)."
            )
        return Check("yt-dlp", ok=False, required=True, detail=message, hint=hint)
    version = getattr(module, "version", None)
    version = getattr(version, "__version__", "unknown")
    return Check("yt-dlp", ok=True, required=True, detail=str(version))


def _check_binary(name: str, *, required: bool, hint: str) -> Check:
    found = shutil.which(name)
    return Check(
        name=name,
        ok=found is not None,
        required=required,
        detail=found or "not found on PATH",
        hint="" if found else hint,
    )


def _check_dir(name: str, path: Path) -> Check:
    ok, detail = paths.check_writable(path)
    return Check(
        name=name,
        ok=ok,
        required=True,
        detail=detail,
        hint="" if ok else "Pass a writable --out-dir / --state-dir, or set the matching env var.",
    )


def _check_bgutil() -> Check:
    from .methods._ytdlp_base import bgutil_http_server_running

    running = bgutil_http_server_running()
    return Check(
        name="bgutil-pot",
        ok=running,
        required=False,
        detail="HTTP server answering on 127.0.0.1:4416" if running else "not running",
        hint=""
        if running
        else "Optional. Run `ytagent setup` once if direct downloads hit the bot check.",
    )


def _check_network() -> Check:
    """Ask the player API whether this IP gets a playable response."""
    from .innertube import fetch_player

    try:
        info = fetch_player(PROBE_VIDEO_ID, timeout=10)
    except Exception as exc:  # never raise out of a health check
        return Check("youtube", ok=False, required=False, detail=f"probe failed: {exc}")

    if info.ok:
        return Check(
            "youtube",
            ok=True,
            required=False,
            detail=f"playable from this IP ({info.client_used} client, playability OK)",
        )
    blocked_hint = (
        "Expected on cloud/datacenter IPs. The bypass tiers still try; "
        "`ytagent setup` gives the direct tiers a chance first."
    )
    if info.playability_status == "LOGIN_REQUIRED":
        return Check(
            "youtube",
            ok=False,
            required=False,
            detail=f"bot-walled: {info.playability_status} {info.playability_reason}".strip(),
            hint=blocked_hint,
        )
    if info.playability_status == "ERROR":
        # The probe video is long-lived and public, so ERROR here is the IP.
        return Check(
            "youtube",
            ok=False,
            required=False,
            detail="YouTube returned ERROR for a known-public test video (this IP is blocked)",
            hint=blocked_hint,
        )
    if info.playability_status in ("NO_RESPONSE", ""):
        return Check(
            "youtube",
            ok=False,
            required=False,
            detail="no player response at all",
            hint="Check outbound HTTPS access to youtube.com (proxy, DNS, firewall).",
        )
    return Check(
        "youtube",
        ok=False,
        required=False,
        detail=f"unplayable: {info.playability_status} {info.playability_reason}".strip(),
        hint="The test video itself may be unavailable; a download of your own URL is the real test.",
    )


def run_checks(
    *,
    network: bool = True,
    state_dir: Path | None = None,
    out_dir: Path | None = None,
) -> list[Check]:
    """Run every check. Returns the rows in display order."""
    checks = [
        _check_python(),
        _check_ytdlp(),
        _check_binary("ffprobe", required=True, hint="Install ffmpeg (ffprobe ships with it)."),
        _check_binary(
            "ffmpeg", required=True, hint="Install ffmpeg: apt install ffmpeg / brew install ffmpeg"
        ),
        _check_dir("state-dir", state_dir or paths.default_state_dir()),
        _check_dir("out-dir", out_dir or paths.default_out_dir()),
        _check_binary("node", required=False, hint="Only needed for the BGutil POT provider."),
        _check_binary("npm", required=False, hint="Only needed for the BGutil POT provider."),
        _check_binary("git", required=False, hint="Only needed to clone the BGutil POT provider."),
        _check_bgutil(),
    ]
    if network:
        checks.append(_check_network())
    return checks


def failed_required(checks: list[Check]) -> list[Check]:
    """Rows that must be fixed before a download can be expected to work."""
    return [c for c in checks if c.required and not c.ok]


def summary_line(checks: list[Check]) -> str:
    """One sentence a caller can log or print."""
    blocking = failed_required(checks)
    if not blocking:
        return "ready: required checks pass"
    names = ", ".join(c.name for c in blocking)
    return f"not ready: {len(blocking)} required check(s) failed ({names})"


def log_summary(checks: list[Check]) -> None:
    """Emit the summary through the structured logger."""
    if failed_required(checks):
        log.error("doctor: " + summary_line(checks))
    else:
        log.info("doctor: " + summary_line(checks))
