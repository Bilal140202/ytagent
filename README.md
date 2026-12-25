# ytagent

[![tests](https://github.com/Bilal140202/ytagent/actions/workflows/tests.yml/badge.svg)](https://github.com/Bilal140202/ytagent/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/ytagent-cli.svg)](https://pypi.org/project/ytagent-cli/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**Give it a YouTube URL. Get back a path to a verified video file, or a precise reason why it failed.**

Most downloaders assume you have a browser, cookies, or a residential IP. An agent in a container has none of those. YouTube answers with "Sign in to confirm you're not a bot" (`LOGIN_REQUIRED`) and the download never starts. ytagent exists for that case: it walks a chain of download methods, verifies every file it produces, and when everything fails it reports the real error from each method instead of a stack trace.

- No cookies, no browser, no OAuth, no account.
- No LLM at runtime. The same input takes the same path through the chain.
- One JSON object on stdout, logs on stderr, exit codes you can branch on.

`ytagent` is a Python CLI (MIT). It is not affiliated with YouTube. Use it for content you have the rights to download.

---

## Install and run

Requires **Python 3.11+** and **ffmpeg/ffprobe** on `PATH`. Node.js, npm and git are optional (only for the BGutil POT provider).

```bash
pip install ytagent-cli
```

That gives you the `ytagent` command. Installing from source instead:

```bash
git clone https://github.com/Bilal140202/ytagent.git
cd ytagent
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
```

Check the machine before downloading anything:

```bash
ytagent doctor
```

```
┏━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Check      ┃ Status ┃ Detail                                      ┃
┡━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ python     │ ok     │ 3.12.4 (/…/.venv/bin/python3)               │
│ yt-dlp     │ ok     │ 2026.11.07                                  │
│ ffprobe    │ ok     │ /usr/bin/ffprobe                            │
│ ffmpeg     │ ok     │ /usr/bin/ffmpeg                             │
│ state-dir  │ ok     │ /home/you/.local/state/ytagent              │
│ out-dir    │ ok     │ /home/you/downloads                         │
│ node       │ ok     │ /usr/bin/node                               │
│ npm        │ ok     │ /usr/bin/npm                                │
│ git        │ ok     │ /usr/bin/git                                │
│ bgutil-pot │ warn   │ not running                                 │
│ youtube    │ warn   │ bot-walled: LOGIN_REQUIRED Sign in to …     │
└────────────┴────────┴─────────────────────────────────────────────┘

ready: required checks pass
```

`warn` on `youtube` means this IP is bot-walled, which is normal on cloud hosts. Downloads may still work through the bypass tiers. A `FAIL` row is a required check: fix the `fix:` line under it and re-run.

Then download:

```bash
ytagent download "https://www.youtube.com/watch?v=VIDEO_ID" --json
```

```json
{
  "ok": true,
  "video_id": "VIDEO_ID",
  "final_path": "/home/you/downloads/VIDEO_ID.mp4",
  "method_used": "ytdlp_default",
  "attempts": [ { "method": "transcript_probe", "ok": true, "reason": "reachable" } ],
  "total_duration_ms": 5432,
  "trace_id": "a750a4d4b477",
  "error": null
}
```

If the direct methods are bot-walled, one more command is usually enough:

```bash
ytagent setup        # clones, builds and starts the BGutil POT provider (~15-60s, once per machine)
```

### Install from PyPI

```bash
pip install ytagent-cli
```

`ytagent-cli` is the package name; the command it installs is `ytagent`. Requires Python 3.11+ and `ffmpeg`/`ffprobe` on `PATH`.

To check an install without touching the network:

```bash
ytagent doctor --no-network
```

---

## What you get back

`download` always exits with one of three codes, and with `--json` it always prints exactly one JSON object:

| Exit | Meaning | `ok` | What to do |
|---|---|---|---|
| `0` | A verified file is on disk at `final_path` | `true` | Use the file |
| `1` | Every method in the chain was tried and all failed | `false` | Read `attempts[]` for the per-method reason |
| `2` | The request never ran | `false` | Read `error`: bad target, unknown `--method`, or an output directory that cannot be written |

`ok: true` is only ever set for a file that passed verification: it exists, is at least 1 MB, has a known container's magic bytes, `ffprobe` parses it, its duration is above zero, and for MP4 the `moov` atom is present. A method's own claim of success is never trusted.

Other fields: `attempts[]` is the audit trail (method, ok, reason, verify_reason, bytes, duration_ms), `trace_id` ties the JSON to the log lines on stderr, and `error` is non-null only for exit code 2.

---

## What it does not do

- **No private, members-only, or age-restricted videos.** That is the cost of "no cookies, no account", and it is deliberate.
- **No playlists, channels, or bulk scraping.** One video per invocation; loop in your own script.
- **No guarantee on live streams.** Some clients return `LIVE_STREAM_OFFLINE` and the file may be a recording of the part that existed.
- **No editing, transcoding, or clipping.** It downloads and verifies.
- **The bypass tiers are community services.** Cobalt relays, Invidious instances and free SOCKS5 proxies rate-limit, disappear, and change without notice. A failure there is normal, not a bug in ytagent.
- **Not affiliated with YouTube.** Downloading may violate YouTube's Terms of Service and the rights of the content owner. That is your call to make.

---

## How it works

```
ytagent CLI (click)
      │
      ▼
Orchestrator ── walks the method chain in the order the Truth Agent ranks it
      │
      ├──▶ Methods (13 tiers): yt-dlp client variants, raw Innertube,
      │     Cobalt, Piped, Invidious, SOCKS5 farm, GitHub Actions farm
      │
      ├──▶ Verifier: 6 checks, fail-fast, every file before it counts
      │
      └──▶ Truth Agent: state/truth.json ranking + observations.jsonl audit log
```

The chain, in built-in order. The Truth Agent moves a method down after three consecutive failures and can move it back up after successes, so the order adapts to your IP, region and the week.

| # | Method | What it does | When it helps |
|---|---|---|---|
| 0 | `transcript_probe` | Fetches the watch page, checks for block signals | Fails fast when the video itself is gone or blocked |
| 1 | `ytdlp_default` | yt-dlp, `android_vr` client + BGutil PO token | The normal path on most networks |
| 2 | `ytdlp_jsless` | yt-dlp, `visionos` + `android_vr` clients | Same, different client mix |
| 3 | `ytdlp_ios` | yt-dlp, iOS client (HLS) | Sometimes dodges a block the others hit |
| 4 | `ytdlp_single_file` | Pre-muxed MP4, no ffmpeg merge | When merging fails or speed matters |
| 5 | `ytdlp_audio_only` | Audio-only salvage | Better than nothing for speech content |
| 6 | `innertube_direct` | Hand-rolled POST to `/youtubei/v1/player` | Custom client rotation; also salvages caption tracks |
| 7 | `cobalt` | Self-hosted Cobalt sidecar on `127.0.0.1:9000` | If you run Cobalt yourself |
| 8 | `cobalt_community` | Public Cobalt relays | Bypasses datacenter blocks, ~2 calls per IP |
| 9 | `piped` | Piped API, 4 instances | Federated fallback |
| 10 | `invidious` | Invidious `local=true` proxy | Bypasses datacenter blocks, 360p muxed |
| 11 | `socks5_farm` | Discovers free SOCKS5 proxies, two-phase test | Last-resort bypass, slow |
| 12 | `github_actions_farm` | Runs the download on a GitHub Actions runner | Needs `YTAGENT_GITHUB_TOKEN` |

Force one tier when you want its exact error:

```bash
ytagent list-methods
ytagent download "https://youtu.be/VIDEO_ID" --method ytdlp_default --json
```

`--method` is repeatable and runs the methods in the order you give them.

---

## Subtitles without downloading

`ytagent subtitles` builds an SRT from a video's caption tracks through the raw Innertube player (iOS client first, which answers from datacenter IPs where yt-dlp is bot-walled). It fetches the **source-language** track as json3, translates locally in sentinel-joined batches, and can protect names and terms with a `--subs-file` substitution map applied before translation. When a method gets a playable player response but cannot fetch the media bytes, it reports the metadata and caption tracks as `extra["salvage"]` instead of a bare failure.

```bash
ytagent subtitles "https://youtu.be/VIDEO_ID" --to en --from ko --out subs.srt --json
```

Field notes: [`docs/subtitles-and-datacenter-playbook.md`](docs/subtitles-and-datacenter-playbook.md).

---

## Configuration

Everything has a default that works on a clean machine. Nothing is required.

| Setting | Flag | Environment variable | Default |
|---|---|---|---|
| Where to save the video | `--out-dir` | `YTAGENT_OUT_DIR` | `./downloads` |
| Learned method ranking and audit log | `--state-dir` | `YTAGENT_STATE_DIR` | `~/.local/state/ytagent` |
| BGutil POT provider checkout | - | `YTAGENT_BGUTIL_HOME` | `~/.local/share/ytagent/bgutil` |
| Token for the GitHub Actions tier | `--github-token` | `YTAGENT_GITHUB_TOKEN` | unset |
| Per-method timeout | `--timeout` | - | `180` seconds |
| yt-dlp format override | `--format` | - | method-specific |
| Proxy for the yt-dlp tiers | `--proxy` | - | none |
| Log format on stderr | - | `YTAGENT_LOG=text\|json` | text on a terminal, JSONL when piped |
| Debug log lines | - | `YTAGENT_DEBUG=1` | off |

`XDG_STATE_HOME` and `XDG_DATA_HOME` are honoured when the ytagent-specific variables are unset. Full reference: [`docs/configuration.md`](docs/configuration.md).

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `pip install` refuses with `requires-python` | Interpreter older than 3.11 | Install Python 3.11+ and recreate the venv |
| Every `ytdlp_*` method fails with `unsupported version of Python` | yt-dlp refuses the interpreter running ytagent | Same as above; `ytagent doctor` shows the interpreter path |
| `LOGIN_REQUIRED` / "Sign in to confirm you're not a bot" | Datacenter IP | `ytagent setup`, then retry. If it persists, the bypass tiers are rate-limited right now |
| `cannot write to output directory` | `--out-dir` not writable | Point `--out-dir` at a writable path |
| `ffprobe failed and container requires it` | ffmpeg not installed | `apt install ffmpeg` or `brew install ffmpeg` |
| A tier that used to work now fails | YouTube changed its player, or a community relay went down | `pip install -U yt-dlp`, then `ytagent truth show` to see the current ranking |
| `unknown method(s): …` | Typo in `--method` | `ytagent list-methods` prints the valid names |

Every failure prints two or three `->` hints chosen from the actual attempt log. `ytagent doctor` is the first thing to run when something is off.

---

## Status

**v0.5.0.** This is a working tool with honest edges.

- The 50 tests in `tests/` run offline and cover the caption pipeline, player parsing, the verifier, the fallback bookkeeping, the CLI contract, and the defaults. CI runs them on Python 3.11 and 3.12.
- Field notes from the author's own datacenter environment (November 2026): direct downloads worked on a widely embedded video in about five seconds; a batch of ten public videos that were all `LOGIN_REQUIRED` on every direct method ended with nine downloaded through the Invidious and SOCKS5 tiers. That is one environment on one week. YouTube changes its player constantly and community relays come and go, so treat those numbers as a starting point, not a benchmark.
- Not verified in this release: Windows. The code is POSIX-oriented (process groups, `os.replace`, `SIGTERM`).

If a tier breaks, the fix is usually: upgrade `yt-dlp`, change the `player_client`, or route through a proxy you control.

---

## Documentation for developers and agents

| File | Purpose |
|---|---|
| [`CLAUDE.md`](CLAUDE.md) | Master orientation if you are modifying ytagent |
| [`agents.md`](agents.md) | Role prompts for Orchestrator / Verifier / Truth / Tester |
| [`techstack.md`](techstack.md) | Every dependency, why it is here, upgrade policy |
| [`docs/configuration.md`](docs/configuration.md) | Every flag and environment variable |
| [`docs/research-blog.md`](docs/research-blog.md) | Long write-up on the datacenter block and the bypass work |
| [`docs/subtitles-and-datacenter-playbook.md`](docs/subtitles-and-datacenter-playbook.md) | Field notes from the subtitles pipeline |
| [`RELEASE_NOTES.md`](RELEASE_NOTES.md) | What changed in each version |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Dev setup and the rules a PR has to follow |
| [`.github/workflows/yt-download-farm.yml`](.github/workflows/yt-download-farm.yml) | The remote download worker used by tier 12 |

Agents can print their own instructions:

```bash
ytagent agent-instructions              # text
ytagent agent-instructions --format json
```

---

## Constraints (non-negotiable)

1. No cookies, no OAuth, no browser sessions. Public videos only.
2. No GUI, no interactive prompts. 100% non-interactive.
3. No LLM at runtime. Deterministic state machine.
4. Fallback is mandatory. Walk the chain on failure.
5. Verification is mandatory. No file counts until it passes the Verifier.
6. Write only to the output directory and the state directory the caller controls.

---

## License

MIT. See [`LICENSE`](LICENSE).

## Acknowledgments

- [yt-dlp](https://github.com/yt-dlp/yt-dlp) - the download engine
- [bgutil-ytdlp-pot-provider](https://github.com/Brainicism/bgutil-ytdlp-pot-provider) - PO token generation that makes datacenter-IP downloads possible
- [Cobalt](https://github.com/imputnet/cobalt) - alternative download API and community relays
- [Piped](https://github.com/TeamPiped/Piped) - federated YouTube frontend
- [Invidious](https://github.com/iv-org/invidious) - privacy-friendly frontend with the `local=true` proxy
- [TheSpeedX/PROXY-List](https://github.com/TheSpeedX/PROXY-List) - free SOCKS5 proxy lists

## Links

- **GitHub:** https://github.com/Bilal140202/ytagent
- **Issues:** https://github.com/Bilal140202/ytagent/issues
- **PyPI:** https://pypi.org/project/ytagent-cli/

---

Built and maintained with help from [Muse](https://muse.ai/join), my personal AI agent — try it via my invite (referral code `1RPZ2J`; redeem in Settings within 48 hours of joining and we both get 1 billion Muse tokens).
