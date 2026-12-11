# Contributing to ytagent

First, read these files in order:

1. **`CLAUDE.md`** — master orientation, constraints, the 10 commandments.
2. **`agents.md`** — the role prompt for the agent you're touching.
3. **`techstack.md`** — if you're adding a dependency.
4. **`phases.md`** — to know which phase the work belongs to.
5. **`skills.md`** — to know which skill you're implementing or extending.

## Development setup

```bash
git clone https://github.com/Bilal140202/ytagent.git
cd ytagent
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

# Check the machine (Python, yt-dlp, ffmpeg, writable directories, YouTube reachability)
ytagent doctor

# Optional: the BGutil POT provider, needed only when YouTube bot-checks your IP.
# It installs into ~/.local/share/ytagent/bgutil (override with YTAGENT_BGUTIL_HOME).
ytagent setup

# Generate test fixtures (needs ffmpeg)
python scripts/make_fixtures.py

# Run the offline test suite
pytest tests/ -x

# Run the end-to-end self-test against public videos (hits the network)
ytagent self-test --mode quick
```

## Before opening a PR

1. `ruff check src/` is clean.
2. `ruff format --check src/` is clean.
3. `pytest tests/ -x` passes.
4. `ytagent self-test --mode quick` exits 0.
5. `ytagent doctor` passes on a clean machine (or you documented why a check is optional).
6. You've documented any new dependency in `techstack.md`.
7. You've updated `agents.md` if you changed an agent's interface.
8. You've updated `skills.md` if you added a new skill.

## The 10 commandments (read before every PR)

1. Thou shalt not add cookies.
2. Thou shalt not call an LLM at runtime.
3. Thou shalt not skip the Verifier.
4. Thou shalt not stop at the first failure.
5. Thou shalt not hard-code a path that only exists on one machine. Defaults come from `src/ytagent/paths.py` and are overridable by environment variable.
6. Thou shalt not `print()`. Use the logger.
7. Thou shalt not hard-code video IDs in production code.
8. Thou shalt not trust a method's self-report.
9. Thou shalt pin `yt-dlp` to a known-good version.
10. Thou shalt append to `observations.jsonl`, never overwrite.
