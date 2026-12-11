"""Tests for the v0.5.0 fixes: default paths, doctor, and CLI failure modes.

Everything here runs offline. The point of these tests is the promise a
stranger depends on: no hardcoded home directories, no tracebacks, and a
usable exit code plus message for every way a request can fail.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from ytagent import cli as cli_mod
from ytagent import doctor, log, paths
from ytagent.orchestrator import Attempt, DownloadResult

# --- default paths -------------------------------------------------------


def test_state_dir_honours_env(monkeypatch, tmp_path):
    monkeypatch.setenv("YTAGENT_STATE_DIR", str(tmp_path / "state"))
    assert paths.default_state_dir() == tmp_path / "state"


def test_state_dir_honours_xdg(monkeypatch, tmp_path):
    monkeypatch.delenv("YTAGENT_STATE_DIR", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    assert paths.default_state_dir() == tmp_path / "xdg" / "ytagent"


def test_state_dir_default_is_under_home(monkeypatch):
    monkeypatch.delenv("YTAGENT_STATE_DIR", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    assert paths.default_state_dir() == Path.home() / ".local" / "state" / "ytagent"


def test_out_dir_defaults_to_cwd_downloads(monkeypatch):
    monkeypatch.delenv("YTAGENT_OUT_DIR", raising=False)
    assert paths.default_out_dir() == Path.cwd() / "downloads"


def test_out_dir_honours_env(monkeypatch, tmp_path):
    monkeypatch.setenv("YTAGENT_OUT_DIR", str(tmp_path / "out"))
    assert paths.default_out_dir() == tmp_path / "out"


def test_bgutil_home_honours_env(monkeypatch, tmp_path):
    monkeypatch.setenv("YTAGENT_BGUTIL_HOME", str(tmp_path / "bg"))
    assert paths.bgutil_home() == tmp_path / "bg"


def test_no_hardcoded_author_paths_in_source():
    """A default path that only exists on one machine is a bug, not a default."""
    source_root = Path(__file__).resolve().parents[1] / "src"
    offenders = [
        str(p)
        for p in source_root.rglob("*.py")
        if "/home/z" in p.read_text(encoding="utf-8", errors="ignore")
    ]
    assert offenders == []


def test_check_writable_reports_failure(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("not a directory")
    ok, detail = paths.check_writable(blocked / "sub")
    assert ok is False
    assert str(blocked) in detail


# --- doctor --------------------------------------------------------------


def test_doctor_rows_have_shape():
    checks = doctor.run_checks(network=False)
    assert checks
    for check in checks:
        assert isinstance(check.name, str) and check.name
        assert isinstance(check.ok, bool)
        assert isinstance(check.detail, str)


def test_doctor_flags_failed_required(monkeypatch):
    checks = [
        doctor.Check("python", False, True, "3.9", "upgrade"),
        doctor.Check("bgutil-pot", False, False, "not running", "optional"),
    ]
    assert [c.name for c in doctor.failed_required(checks)] == ["python"]
    assert "not ready" in doctor.summary_line(checks)


def test_doctor_ready_when_required_pass():
    checks = [
        doctor.Check("python", True, True, "3.12"),
        doctor.Check("node", False, False, "missing"),
    ]
    assert doctor.failed_required(checks) == []
    assert doctor.summary_line(checks).startswith("ready")


def test_doctor_cli_exits_1_on_failure(monkeypatch):
    monkeypatch.setattr(
        doctor, "run_checks", lambda **kw: [doctor.Check("python", False, True, "3.9", "upgrade")]
    )
    result = CliRunner().invoke(cli_mod.cli, ["doctor", "--no-network"])
    assert result.exit_code == 1
    assert "not ready" in result.output


def test_doctor_cli_json(monkeypatch):
    monkeypatch.setattr(
        doctor, "run_checks", lambda **kw: [doctor.Check("python", True, True, "3.12")]
    )
    import json

    result = CliRunner().invoke(cli_mod.cli, ["doctor", "--no-network", "--json"])
    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload[0]["name"] == "python"


# --- download failure modes ---------------------------------------------


def _fake_orchestrator(result: DownloadResult):
    class Fake:
        def download(self, target, out_dir, opts=None):
            return result

    return lambda state_dir: Fake()


def test_download_bad_target_exits_2_without_traceback():
    result = CliRunner().invoke(cli_mod.cli, ["download", "not a url at all!!!"])
    assert result.exit_code == 2
    assert "could not extract video ID" in result.output
    assert "Traceback" not in result.output


def test_download_unknown_method_exits_2():
    result = CliRunner().invoke(
        cli_mod.cli, ["download", "https://youtu.be/BaW_jenozKc", "--method", "nope"]
    )
    assert result.exit_code == 2
    assert "unknown method" in result.output
    assert "ytdlp_default" in result.output  # valid names are listed


def test_download_unwritable_out_dir_is_an_error_not_a_crash(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("x")
    result = CliRunner().invoke(
        cli_mod.cli,
        ["download", "https://youtu.be/BaW_jenozKc", "--out-dir", str(blocked / "sub")],
    )
    assert result.exit_code == 2
    assert "cannot write to output directory" in result.output
    assert "Traceback" not in result.output


def test_download_json_includes_error_field(monkeypatch, tmp_path):
    import json

    failed = DownloadResult(ok=False, video_id="", error="bad target")
    monkeypatch.setattr(cli_mod, "_make_orchestrator", _fake_orchestrator(failed))
    result = CliRunner().invoke(
        cli_mod.cli,
        ["download", "https://youtu.be/BaW_jenozKc", "--json", "--out-dir", str(tmp_path)],
    )
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert payload["error"] == "bad target"
    assert payload["attempts"] == []
    assert result.exit_code == 2


def test_download_failure_prints_hints(monkeypatch, tmp_path):
    failed = DownloadResult(
        ok=False,
        video_id="BaW_jenozKc",
        attempts=[
            Attempt(
                method="ytdlp_default",
                started_at="t0",
                finished_at="t1",
                ok=False,
                reason="ytdlp_default error: LOGIN_REQUIRED",
            )
        ],
    )
    monkeypatch.setattr(cli_mod, "_make_orchestrator", _fake_orchestrator(failed))
    result = CliRunner().invoke(
        cli_mod.cli,
        ["download", "https://youtu.be/BaW_jenozKc", "--out-dir", str(tmp_path)],
    )
    assert result.exit_code == 1
    assert "ytagent setup" in result.output
    assert result.output.count("ytdlp_default") == 1  # no doubled method prefix


def test_download_success_exits_0(monkeypatch, tmp_path):
    ok = DownloadResult(
        ok=True,
        video_id="BaW_jenozKc",
        final_path=str(tmp_path / "BaW_jenozKc.mp4"),
        method_used="ytdlp_default",
        attempts=[Attempt("ytdlp_default", "t0", "t1", True, None)],
        total_duration_ms=10,
    )
    monkeypatch.setattr(cli_mod, "_make_orchestrator", _fake_orchestrator(ok))
    result = CliRunner().invoke(
        cli_mod.cli,
        ["download", "https://youtu.be/BaW_jenozKc", "--out-dir", str(tmp_path)],
    )
    assert result.exit_code == 0
    assert "OK  video_id=BaW_jenozKc" in result.output


# --- log format ----------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "expected"),
    [("json", True), ("text", False), ("JSON", True), ("TEXT", False)],
)
def test_log_format_env_override(monkeypatch, mode, expected):
    monkeypatch.setenv("YTAGENT_LOG", mode)
    assert log.use_jsonl() is expected


def test_agent_instructions_are_accurate():
    """The agent guide must not send an agent to a package that cannot work."""
    steps = cli_mod._build_agent_instructions()
    assert len(steps) == 10
    joined = " ".join(
        f"{s.get('description', '')} {s.get('command', '')} {s.get('expected_output', '')}"
        for s in steps
    )
    assert "pip install ytagent\\n" not in joined
    assert "ytagent doctor" in joined
    assert f"ytagent-cli-{cli_mod.__version__}" in joined
