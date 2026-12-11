# Configuration

Everything below has a default that works on a clean machine. There is no config file: settings come from CLI flags and environment variables, so a command you see in a log is the whole configuration.

## Where files go

| What | Flag | Environment variable | Default |
|---|---|---|---|
| Downloaded videos | `--out-dir` | `YTAGENT_OUT_DIR` | `./downloads` (current directory) |
| `truth.json` and `observations.jsonl` | `--state-dir` | `YTAGENT_STATE_DIR` | `~/.local/state/ytagent` |
| Self-test output and reports | `--out-dir` on `self-test` | - | `<state-dir>/self-test` |
| BGutil POT provider checkout | - | `YTAGENT_BGUTIL_HOME` | `~/.local/share/ytagent/bgutil` |

`XDG_STATE_HOME` is used when `YTAGENT_STATE_DIR` is unset, and `XDG_DATA_HOME` when `YTAGENT_BGUTIL_HOME` is unset. Relative paths are resolved against the current directory.

The state directory is the tool's memory: `truth.json` holds the method ranking learned on this machine, `observations.jsonl` is the append-only audit log of every method attempt. Both are safe to delete; ytagent rebuilds them.

## `ytagent download`

| Flag | Default | Meaning |
|---|---|---|
| `TARGET` | required | Any YouTube URL shape (`watch?v=`, `youtu.be/`, `/shorts/`, `/embed/`, `/live/`) or a bare 11-character ID |
| `--out-dir DIR` | `./downloads` | Where the verified file lands, named `<video_id>.<ext>` |
| `--format FMT` | method-specific | yt-dlp format string override, e.g. `"bestvideo[height<=720]+bestaudio/best"` |
| `--proxy URL` | none | Proxy for the yt-dlp tiers, e.g. a WARP sidecar at `http://127.0.0.1:3128` |
| `--timeout N` | `180` | Per-method wall-clock cap in seconds |
| `--state-dir DIR` | `~/.local/state/ytagent` | Where the learned ranking lives |
| `--method NAME` | whole chain | Try only this method. Repeatable; methods run in the order given |
| `--github-token TOKEN` | unset | Token for the `github_actions_farm` tier (needs `actions` and `contents` on the repo) |
| `--json` | off | Print one JSON object on stdout; logs stay on stderr |

Exit codes: `0` verified file on disk, `1` every method failed, `2` the request could not run (bad target, unknown `--method`, unwritable output directory).

## `ytagent doctor`

| Flag | Default | Meaning |
|---|---|---|
| `--no-network` | off | Skip the YouTube reachability probe (useful in air-gapped CI) |
| `--state-dir DIR` | default | Check this directory instead of the default |
| `--out-dir DIR` | default | Check this directory instead of the default |
| `--json` | off | Print the checks as a JSON array |

Exit code `1` when a required check fails. `warn` rows are optional: `node`, `npm`, `git` (BGutil only), `bgutil-pot` (optional), and `youtube` (a bot-walled IP is normal on cloud hosts).

## `ytagent setup`

| Flag | Meaning |
|---|---|
| (none) | Clone BGutil if missing, `npm install`, compile TypeScript, start the HTTP server on `127.0.0.1:4416` |
| `--status` | Print the BGutil status table; exit `1` if not ready |
| `--stop` | Stop the auto-started server (PID file in `/tmp/ytagent-bgutil.pid`) |
| `--no-install` | Never clone or install; only start what is already there |
| `--no-start` | Install and compile, but do not start the server |

## `ytagent self-test`

| Flag | Default | Meaning |
|---|---|---|
| `--mode quick\|full` | `quick` | One video, or five with pauses between them |
| `--out-dir DIR` | `<state-dir>/self-test` | Where the report and temporary files go |
| `--keep-files` | off | Keep the downloaded videos instead of deleting them |

## `ytagent truth`

| Command | Meaning |
|---|---|
| `ytagent truth show` | Print the learned ranking, failure counts and success ratios |
| `ytagent truth reset` | Restore the built-in order |
| `ytagent truth reset --method NAME` | Reset one method only |

## `ytagent subtitles`

| Flag | Default | Meaning |
|---|---|---|
| `--to LANG` | `en` | Target language |
| `--from LANG` | first available track | Source caption language |
| `--out FILE` | `<video_id>.<lang>.srt` | Output path |
| `--subs-file FILE` | none | JSON map of source to canonical names, applied before translation |
| `--json` | off | Print a JSON summary |

## Logging

| Variable | Values | Default |
|---|---|---|
| `YTAGENT_LOG` | `text`, `json` | `text` when stderr is a terminal, `json` (JSONL) when piped |
| `YTAGENT_DEBUG` | `1` | off |

stdout carries only the command's result. Every log line goes to stderr, which is why `ytagent download … --json 2>/dev/null | jq` works.

## Python API

The CLI is the supported interface. If you are embedding ytagent, the same chain is available as a library:

```python
from pathlib import Path

from ytagent.agents.truth import TruthAgent
from ytagent.agents.verifier import Verifier
from ytagent.methods import METHOD_REGISTRY
from ytagent.methods.base import default_opts
from ytagent.orchestrator import Orchestrator

orchestrator = Orchestrator(truth=TruthAgent(state_dir=Path("./state")), verifier=Verifier(), methods=METHOD_REGISTRY)
result = orchestrator.download(
    "https://youtu.be/VIDEO_ID",
    Path("./downloads"),
    opts=default_opts(timeout=120, only_methods=["ytdlp_default"]),
)
print(result.ok, result.final_path, result.error)
```

`opts` keys understood by the methods: `timeout`, `format`, `proxy`, `only_methods`, `github_token`, `github_owner`, `github_repo`, `github_workflow`, `github_wait_timeout`, `cobalt_url`, `cobalt_timeout`, `piped_instances`, `invidious_instances`, `api_timeout`, `videoQuality`.
