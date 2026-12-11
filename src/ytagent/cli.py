"""ytagent CLI — click-based entry point.

Subcommands:
  ytagent doctor                          # can this machine run ytagent?
  ytagent download <url|id> [--out-dir DIR] [--format FMT] [--proxy URL]
                            [--method NAME]... [--github-token TOKEN] [--json]
  ytagent subtitles <url|id> [--to en] [--from ko] [--out FILE]
  ytagent setup [--status|--stop]
  ytagent self-test [--mode quick|full]
  ytagent truth show | ytagent truth reset [--method NAME]
  ytagent list-methods
  ytagent agent-instructions [--format text|json|markdown]
  ytagent --version

Exit codes for `download` and `doctor`: 0 success, 1 everything failed,
2 the request could not run (unparseable target, unknown --method name, or
an output directory that cannot be written).
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from . import __version__, doctor, log, paths
from .agents.tester import Tester
from .agents.truth import TruthAgent
from .agents.verifier import Verifier
from .bootstrap import BGUTIL_PORT, bgutil_status, ensure_bgutil_ready, stop_server
from .methods import METHOD_REGISTRY, list_methods
from .methods.base import default_opts
from .orchestrator import Orchestrator

try:
    from rich.console import Console
    from rich.table import Table

    _RICH = True
except ImportError:  # pragma: no cover
    _RICH = False

_console = Console() if _RICH else None


def _state_dir(state_dir: str | None) -> Path:
    """--state-dir, else $YTAGENT_STATE_DIR, else ~/.local/state/ytagent."""
    return Path(state_dir).expanduser() if state_dir else paths.default_state_dir()


def _out_dir(out_dir: str | None) -> Path:
    """--out-dir, else $YTAGENT_OUT_DIR, else ./downloads."""
    return Path(out_dir).expanduser() if out_dir else paths.default_out_dir()


def _make_orchestrator(state_dir: Path) -> Orchestrator:
    truth = TruthAgent(state_dir=state_dir)
    verifier = Verifier()
    return Orchestrator(truth=truth, verifier=verifier, methods=METHOD_REGISTRY)


@click.group(invoke_without_command=True)
@click.option("--version", is_flag=True, help="Print version and exit.")
@click.pass_context
def cli(ctx: click.Context, version: bool) -> None:
    """ytagent — a YouTube downloader for cloud agents: a verified file, or why not."""
    if version:
        click.echo(f"ytagent {__version__}")
        return
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@cli.command(name="download")
@click.argument("target")
@click.option(
    "--out-dir",
    default=None,
    help="Directory to save the video (default: ./downloads, or $YTAGENT_OUT_DIR).",
)
@click.option("--format", "format_str", default=None, help="Override yt-dlp format string.")
@click.option(
    "--proxy",
    default=None,
    help="Proxy URL for the yt-dlp methods (e.g. WARP sidecar http://127.0.0.1:3128).",
)
@click.option("--timeout", type=int, default=180, help="Per-method timeout in seconds.")
@click.option(
    "--state-dir",
    default=None,
    help="Where truth.json and observations.jsonl live (default: ~/.local/state/ytagent).",
)
@click.option(
    "--method",
    "only_methods",
    multiple=True,
    help="Try only these methods, in this order. Repeatable. See `ytagent list-methods`.",
)
@click.option(
    "--github-token",
    default=None,
    help="Token for the github_actions_farm method (or set YTAGENT_GITHUB_TOKEN).",
)
@click.option("--json", "as_json", is_flag=True, help="Print result as JSON on stdout.")
def download_cmd(
    target: str,
    out_dir: str | None,
    format_str: str | None,
    proxy: str | None,
    timeout: int,
    state_dir: str | None,
    only_methods: tuple[str, ...],
    github_token: str | None,
    as_json: bool,
) -> None:
    """Download a YouTube video to a verified file on disk.

    Exit codes: 0 = verified file on disk, 1 = every method failed,
    2 = the request could not run (bad target, unknown --method, unwritable
    output directory).
    """
    import json

    orchestrator = _make_orchestrator(_state_dir(state_dir))
    opts = default_opts(timeout=timeout, format=format_str, proxy=proxy)
    if github_token:
        opts["github_token"] = github_token
    if only_methods:
        opts["only_methods"] = list(only_methods)

    try:
        result = orchestrator.download(target, _out_dir(out_dir), opts=opts)
    except Exception as exc:  # last line of defence: never show a traceback
        message = f"{type(exc).__name__}: {exc}"
        log.error("download crashed", error=message)
        if as_json:
            click.echo(json.dumps({"ok": False, "error": message}, indent=2))
        else:
            click.echo(f"FAIL  {message}", err=True)
            click.echo(
                "      This is a ytagent bug, not your input. "
                "Run `ytagent doctor` and open an issue with the line above.",
                err=True,
            )
        sys.exit(1)

    if as_json:
        click.echo(json.dumps(result.to_dict(), indent=2, default=str))
    elif result.ok:
        log.success(
            "download ok",
            video_id=result.video_id,
            method=result.method_used,
            path=result.final_path,
        )
        click.echo(f"\nOK  video_id={result.video_id}")
        click.echo(f"    method={result.method_used}")
        click.echo(f"    path={result.final_path}")
        click.echo(f"    total_duration_ms={result.total_duration_ms}")
        click.echo(f"    attempts={len(result.attempts)}")
    elif result.error:
        click.echo(f"\nFAIL  {result.error}", err=True)
    else:
        log.error("download failed", video_id=result.video_id, attempts=len(result.attempts))
        click.echo(f"\nFAIL  video_id={result.video_id}")
        click.echo(f"      attempts={len(result.attempts)}")
        for a in result.attempts:
            status = "ok" if a.ok else "fail"
            reason = a.reason or ""
            # Most method reasons already start with their own name.
            label = reason if reason.startswith(a.method) else f"{a.method}: {reason}"
            click.echo(f"      [{status}] {label}")
            if a.verify_reason:
                click.echo(f"             verify: {a.verify_reason}")
        click.echo("")
        for hint in _failure_hints(result):
            click.echo(f"      -> {hint}")

    sys.exit(2 if result.error else (0 if result.ok else 1))


def _failure_hints(result) -> list[str]:
    """Turn a failed attempt log into two or three things worth trying next."""
    blob = " ".join(f"{a.reason or ''} {a.verify_reason or ''}" for a in result.attempts).lower()
    hints: list[str] = []

    if "python versions" in blob or "unsupported version of python" in blob:
        hints.append(
            "yt-dlp refuses this Python: install ytagent on Python 3.11+ "
            "(run `ytagent doctor` to confirm)."
        )
    if "login_required" in blob or "sign in to confirm" in blob or "bot" in blob:
        hints.append(
            "YouTube is bot-checking this IP. Run `ytagent setup` once "
            "(BGutil POT provider), then retry."
        )
    if "ffprobe" in blob or "ffmpeg" in blob:
        hints.append(
            "Install ffmpeg and ffprobe: the Verifier cannot check a file without ffprobe."
        )
    if not hints:
        hints.append(
            "Run `ytagent doctor` for an environment check, and "
            "`ytagent truth show` to see which methods are demoted."
        )
    hints.append(
        "Re-run one tier on its own to see its exact error: "
        "`ytagent download <url> --method <name>` (`ytagent list-methods`)."
    )
    return hints[:3]


@cli.group(name="truth")
def truth_group() -> None:
    """Inspect or reset the Truth Agent's state."""


@truth_group.command(name="show")
@click.option("--state-dir", default=None)
def truth_show(state_dir: str | None) -> None:
    """Show the current truth.json contents."""
    truth = TruthAgent(state_dir=_state_dir(state_dir))
    snap = truth.snapshot()
    if _RICH:
        table = Table(title="Truth Agent state")
        table.add_column("Rank", justify="right")
        table.add_column("Method")
        table.add_column("Failures", justify="right")
        table.add_column("Ratio", justify="right")
        table.add_column("Attempts", justify="right")
        for m in sorted(snap.get("methods", []), key=lambda x: x["rank"]):
            table.add_row(
                str(m["rank"]),
                m["name"],
                str(m["consecutive_failures"]),
                f"{m['success_ratio']:.2f}",
                str(m["attempts"]),
            )
        _console.print(table)
        _console.print(f"\nUpdated: {snap.get('updated_at')}")
    else:
        click.echo(f"Updated: {snap.get('updated_at')}")
        for m in sorted(snap.get("methods", []), key=lambda x: x["rank"]):
            click.echo(
                f"  rank={m['rank']}  {m['name']:<25}  "
                f"failures={m['consecutive_failures']}  "
                f"ratio={m['success_ratio']:.2f}  "
                f"attempts={m['attempts']}"
            )


@truth_group.command(name="reset")
@click.option("--method", default=None, help="Reset only this method (default: all).")
@click.option("--state-dir", default=None)
def truth_reset(method: str | None, state_dir: str | None) -> None:
    """Reset truth.json to defaults."""
    truth = TruthAgent(state_dir=_state_dir(state_dir))
    truth.reset(method=method)
    click.echo(f"Reset truth.json (method={method or 'all'})")


@cli.command(name="self-test")
@click.option("--mode", type=click.Choice(["quick", "full"]), default="quick")
@click.option("--out-dir", default=None, help="Where to write the report and test files.")
@click.option("--keep-files", is_flag=True, help="Keep downloaded files after testing.")
@click.option("--state-dir", default=None)
def self_test_cmd(mode: str, out_dir: str | None, keep_files: bool, state_dir: str | None) -> None:
    """Run end-to-end smoke test against known-stable public videos."""
    state = _state_dir(state_dir)
    orchestrator = _make_orchestrator(state)
    verifier = Verifier()
    tester = Tester(orchestrator=orchestrator, verifier=verifier)
    report = tester.run(
        mode=mode,
        out_dir=_out_dir(out_dir) if out_dir else state / "self-test",
        keep_files=keep_files,
    )

    if _RICH:
        _console.print("\n" + report.to_markdown())
    else:
        click.echo(report.to_markdown())

    sys.exit(report.exit_code)


@cli.command(name="list-methods")
def list_methods_cmd() -> None:
    """List all registered download methods."""
    for name in list_methods():
        click.echo(name)


@cli.command(name="doctor")
@click.option("--no-network", is_flag=True, help="Skip the YouTube reachability probe.")
@click.option("--state-dir", default=None)
@click.option("--out-dir", default=None)
@click.option("--json", "as_json", is_flag=True, help="Print the checks as JSON.")
def doctor_cmd(no_network: bool, state_dir: str | None, out_dir: str | None, as_json: bool) -> None:
    """Check that this machine can actually run ytagent.

    Runs every environment check and prints one row per check with the fix
    for anything that failed. Exits 1 if a required check fails.
    """
    import json

    checks = doctor.run_checks(
        network=not no_network,
        state_dir=_state_dir(state_dir),
        out_dir=_out_dir(out_dir),
    )

    if as_json:
        click.echo(
            json.dumps(
                [
                    {
                        "name": c.name,
                        "ok": c.ok,
                        "required": c.required,
                        "detail": c.detail,
                        "hint": c.hint,
                    }
                    for c in checks
                ],
                indent=2,
            )
        )
    elif _RICH:
        table = Table(title="ytagent doctor")
        table.add_column("Check")
        table.add_column("Status")
        table.add_column("Detail")
        for c in checks:
            status = (
                "[green]ok[/green]"
                if c.ok
                else ("[red]FAIL[/red]" if c.required else "[yellow]warn[/yellow]")
            )
            table.add_row(c.name, status, c.detail)
        _console.print(table)
        for c in checks:
            if not c.ok and c.hint:
                _console.print(f"  [yellow]{c.name}[/yellow]: {c.hint}")
        _console.print(f"\n{doctor.summary_line(checks)}")
    else:
        for c in checks:
            status = "ok" if c.ok else ("FAIL" if c.required else "warn")
            click.echo(f"  [{status}] {c.name}: {c.detail}")
            if not c.ok and c.hint:
                click.echo(f"         fix: {c.hint}")
        click.echo(f"\n{doctor.summary_line(checks)}")

    sys.exit(1 if doctor.failed_required(checks) else 0)


@cli.command(name="setup")
@click.option("--status", "show_status", is_flag=True, help="Print BGutil status and exit.")
@click.option("--stop", is_flag=True, help="Stop the auto-started BGutil server.")
@click.option("--no-install", is_flag=True, help="Skip cloning/installing if missing.")
@click.option("--no-start", is_flag=True, help="Skip starting the HTTP server.")
def setup_cmd(show_status: bool, stop: bool, no_install: bool, no_start: bool) -> None:
    """One-command setup: clone, compile, and start the BGutil POT provider.

    This is what makes `ytagent download <url>` Just Work on a fresh machine.
    Safe to re-run; skips steps that are already done.
    """
    if show_status:
        s = bgutil_status()
        if _RICH:
            table = Table(title="BGutil POT provider status")
            table.add_column("Check")
            table.add_column("Value")
            for k, v in s.items():
                table.add_row(k, str(v))
            _console.print(table)
        else:
            for k, v in s.items():
                click.echo(f"  {k}: {v}")
        sys.exit(0 if s["ready"] else 1)

    if stop:
        ok = stop_server()
        click.echo("stopped" if ok else "no auto-started server found")
        return

    click.echo("Setting up BGutil POT provider...")
    ok = ensure_bgutil_ready(
        auto_install=not no_install,
        auto_start=not no_start,
    )
    if ok:
        click.echo("\nBGutil POT provider is ready.")
        click.echo(f"   HTTP server running on http://127.0.0.1:{BGUTIL_PORT}")
        click.echo("\nYou can now download videos:")
        click.echo('  ytagent download "https://www.youtube.com/watch?v=..."')
        sys.exit(0)
    else:
        click.echo("\nSetup incomplete. Run `ytagent setup --status` to diagnose.")
        sys.exit(1)


@cli.command(name="agent-instructions")
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["text", "json", "markdown"]),
    default="text",
    help="Output format.",
)
def agent_instructions_cmd(fmt: str) -> None:
    """Step-by-step instructions for AI agents using ytagent.

    Prints a complete guide that an AI agent can follow to use ytagent
    from install to verified download — with zero manual human steps.

    The instructions cover:
      1. Install (pip install ytagent)
      2. Setup (ytagent setup — auto-installs BGutil POT provider)
      3. Download (ytagent download <url>)
      4. Verify the result (parse JSON output)
      5. Troubleshoot (what to do if download fails)
      6. Advanced (bypass methods, proxy, batch, self-test)

    An AI agent reading ONLY this output should be able to download any
    public YouTube video without asking a human a single question.
    """
    instructions = _build_agent_instructions()
    if fmt == "json":
        import json

        click.echo(json.dumps({"instructions": instructions, "version": __version__}, indent=2))
    elif fmt == "markdown":
        click.echo("# ytagent — AI Agent Instructions\n")
        for step in instructions:
            click.echo(f"## Step {step['step']}: {step['title']}\n")
            click.echo(f"{step['description']}\n")
            if step.get("command"):
                click.echo(f"```bash\n{step['command']}\n```\n")
            if step.get("expected_output"):
                click.echo(f"**Expected output:**\n```\n{step['expected_output']}\n```\n")
    else:
        click.echo(f"\n{'=' * 70}")
        click.echo(f"  ytagent v{__version__} — AI Agent Instructions")
        click.echo("  Complete step-by-step guide. Follow these steps in order.")
        click.echo(f"{'=' * 70}\n")
        for step in instructions:
            click.echo(
                f"── Step {step['step']}: {step['title']} " + "─" * (50 - len(step["title"]))
            )
            click.echo(f"\n{step['description']}\n")
            if step.get("command"):
                click.echo("  Command:")
                click.echo(f"    {step['command']}\n")
            if step.get("expected_output"):
                click.echo("  Expected output (look for):")
                for line in step["expected_output"].split("\n"):
                    click.echo(f"    {line}")
                click.echo("")
            if step.get("on_failure"):
                click.echo("  If this step fails:")
                for line in step["on_failure"].split("\n"):
                    click.echo(f"    {line}")
                click.echo("")
        click.echo("─" * 70)
        click.echo("  After completing all steps, the video is at the path shown in Step 4.")
        click.echo("  No human intervention is needed at any point.")
        click.echo("─" * 70 + "\n")


def _build_agent_instructions() -> list[dict]:
    """Build the step-by-step instruction list for AI agents."""
    return [
        {
            "step": 1,
            "title": "Install ytagent",
            "description": (
                "Install from source. The PyPI package `ytagent-cli` is older "
                "(0.3.0) than this repository, so install from git until a "
                "newer release is published.\n\n"
                "Requirements: Python 3.11+, ffmpeg, ffprobe. Node.js, npm and "
                "git are optional (only for the BGutil POT provider)."
            ),
            "command": (
                "git clone https://github.com/Bilal140202/ytagent.git\n"
                "cd ytagent\n"
                "python3 -m venv .venv && . .venv/bin/activate\n"
                "pip install -e ."
            ),
            "expected_output": f"Successfully installed ytagent-cli-{__version__}",
            "on_failure": (
                "If pip says 'requires-python' or 'No matching distribution', "
                "you are on Python older than 3.11: install 3.11+ and recreate the venv.\n"
                "If ffmpeg/ffprobe are missing: apt install ffmpeg (Debian/Ubuntu) "
                "or brew install ffmpeg (macOS)."
            ),
        },
        {
            "step": 2,
            "title": "Check the environment",
            "description": (
                "Run the preflight. It checks Python, yt-dlp, ffmpeg/ffprobe, "
                "whether the state and output directories are writable, and "
                "whether this IP can reach YouTube's player API at all.\n\n"
                "Every row is one of: ok, warn (optional), FAIL (required). "
                "Exit code 0 means every required check passed."
            ),
            "command": "ytagent doctor",
            "expected_output": ("A table of checks ending in:\nready: required checks pass"),
            "on_failure": (
                "Fix each FAIL row using the 'fix:' line under it, then re-run "
                "`ytagent doctor`.\n"
                "A warn on `youtube` means YouTube is bot-checking this IP; "
                "downloads may still work through the bypass tiers."
            ),
        },
        {
            "step": 3,
            "title": "Optional: set up the BGutil POT provider",
            "description": (
                "Only needed when step 2 reports the `youtube` row as "
                "bot-walled, or when a download fails with LOGIN_REQUIRED.\n\n"
                "`ytagent setup` clones BGutil, installs its Node dependencies, "
                "compiles it, and starts its HTTP server on port 4416. It takes "
                "about 15-60 seconds and only needs to run once per machine. "
                "Needs node, npm and git on PATH."
            ),
            "command": "ytagent setup",
            "expected_output": ("Setting up BGutil POT provider...\nBGutil POT provider is ready."),
            "on_failure": (
                "Check node --version (18+), npm --version, git --version.\n"
                "Check port 4416 is free.\n"
                "Downloads still work without it: the fallback chain skips the "
                "tiers that need it."
            ),
        },
        {
            "step": 4,
            "title": "Download a video",
            "description": (
                "Give ytagent any YouTube URL or 11-character video ID. It "
                "walks the method chain in order, verifies every file it gets, "
                "and only reports success for a file that passed verification.\n\n"
                "Exit codes: 0 = verified file on disk, 1 = every method failed, "
                "2 = the request could not run (bad target, unknown --method, "
                "unwritable output directory)."
            ),
            "command": (
                'ytagent download "https://www.youtube.com/watch?v=VIDEO_ID" \\\n'
                "  --out-dir ./downloads --json"
            ),
            "expected_output": (
                '{"ok": true, "video_id": "VIDEO_ID", "final_path": "./downloads/VIDEO_ID.mp4",\n'
                ' "method_used": "ytdlp_default", "total_duration_ms": 5432, "error": null, ...}'
            ),
            "on_failure": (
                "Read the `attempts` array: it names every method tried and why it failed.\n"
                "Then run `ytagent doctor` if the reason looks environmental "
                "(Python version, ffprobe, DNS)."
            ),
        },
        {
            "step": 5,
            "title": "Parse the JSON result",
            "description": (
                "With --json, stdout is exactly one JSON object and every log "
                "line goes to stderr. Fields:\n"
                "  ok              true only for a verified file\n"
                "  final_path      path to the verified file, or null\n"
                "  method_used     which method produced it, or null\n"
                "  attempts[]      method, ok, reason, verify_reason, bytes, duration_ms\n"
                "  error           non-null when the request never ran "
                "(bad target, unwritable directory, unknown method)\n"
                "  trace_id        correlates with the stderr log lines\n"
                "  total_duration_ms  wall-clock time"
            ),
            "command": (
                'result=$(ytagent download "$URL" --json 2>/dev/null)\n'
                'echo "$result" | python3 -c "import sys,json; d=json.load(sys.stdin); '
                "print(d['final_path'] or d['error'])\""
            ),
            "expected_output": "./downloads/VIDEO_ID.mp4",
            "on_failure": (
                "If stdout is empty, the CLI itself failed: check stderr.\n"
                "Check the exit code (0/1/2) before trusting the JSON."
            ),
        },
        {
            "step": 6,
            "title": "Understand a failed download",
            "description": (
                "ok=false with a non-empty attempts[] means every method was "
                "tried and all failed. The reasons are the honest, per-method "
                "errors, for example:\n"
                "  transcript_probe: video unreachable ('LOGIN_REQUIRED')\n"
                "  ytdlp_default error: ... bot check ...\n"
                "  invidious/xxx: local=true proxy produced 0 bytes\n\n"
                "ok=false with error set means the request never ran: fix the "
                "target, the output directory, or the method name."
            ),
            "command": 'ytagent download "$URL" --json 2>/dev/null | python3 -m json.tool',
            "expected_output": "Readable JSON with the full attempts[] audit trail.",
            "on_failure": (
                "If the video is private, deleted, members-only or "
                "age-restricted, every method will fail by design: ytagent does "
                "not use cookies or accounts."
            ),
        },
        {
            "step": 7,
            "title": "Force one method to debug",
            "description": (
                "When you need the exact error from one tier, run it alone. "
                "--method is repeatable and runs in the order you give.\n\n"
                "Valid names come from `ytagent list-methods`."
            ),
            "command": (
                'ytagent list-methods\nytagent download "$URL" --method ytdlp_default --json'
            ),
            "expected_output": "One attempt in attempts[], with that method's real error.",
            "on_failure": "An unknown name exits 2 and lists every valid method.",
        },
        {
            "step": 8,
            "title": "The bypass tiers (datacenter IPs)",
            "description": (
                "On cloud/datacenter IPs YouTube answers with 'Sign in to "
                "confirm you're not a bot'. ytagent then tries, in order: "
                "cobalt_community (public relays), invidious (local=true proxy), "
                "socks5_farm (free proxy discovery), github_actions_farm "
                "(a GitHub Actions runner downloads it for you; needs a token).\n\n"
                "These are best-effort community services: they rate-limit, "
                "they go down, and they change without notice. A failure here is "
                "normal, not a bug."
            ),
            "command": ('YTAGENT_GITHUB_TOKEN=ghp_... ytagent download "$URL" --json'),
            "expected_output": "method_used is one of cobalt_community, invidious, socks5_farm, github_actions_farm.",
            "on_failure": (
                "Retry later: relays recover.\n"
                "For sustained use, self-host Cobalt or WARP and pass --proxy."
            ),
        },
        {
            "step": 9,
            "title": "Self-test and inspect what the tool has learned",
            "description": (
                "`ytagent self-test --mode quick` downloads one known public "
                "video end to end and prints a report; exit 0 means it worked.\n\n"
                "`ytagent truth show` prints the method ranking ytagent has "
                "learned for this machine and IP. Three consecutive failures "
                "demote a method; a success can promote it. `ytagent truth reset` "
                "puts the ranking back to the built-in order."
            ),
            "command": "ytagent self-test --mode quick\n ytagent truth show",
            "expected_output": "A markdown report with exit code 0, then a ranked method table.",
            "on_failure": (
                "If self-test fails but a specific video downloads, the test "
                "video may be region-blocked: pass your own with --method/--out-dir "
                "runs instead."
            ),
        },
        {
            "step": 10,
            "title": "Batch downloads",
            "description": (
                "One video per invocation. For a batch, loop and pause between "
                "videos so you do not trip YouTube's rate limits. Every line of "
                "stdout is one JSON object, so you can append them to a file."
            ),
            "command": (
                "for url in 'URL1' 'URL2' 'URL3'; do\n"
                '  ytagent download "$url" --out-dir ./downloads --json 2>/dev/null >> results.jsonl\n'
                "  sleep 3\n"
                "done"
            ),
            "expected_output": "results.jsonl with one JSON object per video.",
            "on_failure": (
                "Failed videos stay failed until the environment changes; "
                "retry them after a few minutes rather than in a tight loop."
            ),
        },
    ]


@cli.command(name="subtitles")
@click.argument("target")
@click.option("--to", "target_lang", default="en", help="Target subtitle language (e.g. en).")
@click.option(
    "--from",
    "source_lang",
    default=None,
    help="Source caption language (default: first available track).",
)
@click.option(
    "--out", "out_path", default=None, help="Output .srt path (default: ./<video_id>.<lang>.srt)."
)
@click.option(
    "--subs-file",
    default=None,
    help="JSON file with source->canonical name/term substitutions applied before translation.",
)
@click.option("--json", "as_json", is_flag=True, help="Print result summary as JSON.")
def subtitles_cmd(
    target: str,
    target_lang: str,
    source_lang: str | None,
    out_path: str | None,
    subs_file: str | None,
    as_json: bool,
) -> None:
    """Build an SRT subtitle file for a video — no video download needed.

    Uses the Innertube player (iOS client first) to get caption tracks,
    fetches the source-language track as json3 (YouTube's own tlang
    translation is rate-limited from datacenter IPs, so translation is
    done locally via the gtx endpoint when --to differs from the source).
    See docs/subtitles-and-datacenter-playbook.md.
    """
    import json as _json

    from .captions import build_subtitles
    from .innertube import fetch_player
    from .utils.ids import to_video_id

    try:
        video_id = to_video_id(target)
    except ValueError as exc:
        click.echo(f"FAIL  {exc}")
        sys.exit(2)
    info = fetch_player(video_id)
    if not info.ok:
        click.echo(
            f"FAIL  player not playable: {info.playability_status} {info.playability_reason}"
        )
        sys.exit(1)
    if not info.caption_tracks:
        click.echo("FAIL  no caption tracks on this video")
        sys.exit(1)

    substitutions = None
    if subs_file:
        substitutions = _json.loads(Path(subs_file).read_text(encoding="utf-8"))

    result = build_subtitles(
        info,
        target_lang=target_lang,
        source_lang=source_lang,
        substitutions=substitutions,
    )
    dest = Path(out_path) if out_path else Path(f"{video_id}.{target_lang}.srt")
    dest.write_text(result.srt, encoding="utf-8")

    if as_json:
        click.echo(
            _json.dumps(
                {
                    "video_id": result.video_id,
                    "title": result.title,
                    "source_lang": result.source_lang,
                    "target_lang": result.target_lang,
                    "caption_kind": result.caption_kind,
                    "translated": result.translated,
                    "cues": result.cue_count,
                    "path": str(dest),
                    "notes": result.notes,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        click.echo(f"\nOK  video_id={result.video_id}")
        click.echo(f"    title={result.title}")
        click.echo(f"    {result.source_lang} -> {result.target_lang}  cues={result.cue_count}")
        click.echo(f"    path={dest}")


def main() -> None:
    """Entry point for the `ytagent` console script."""
    cli()


if __name__ == "__main__":
    main()
