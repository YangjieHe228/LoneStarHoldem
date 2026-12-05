# LoneStarHoldem

[![CI](https://github.com/YangjieHe228/LoneStarHoldem/actions/workflows/ci.yml/badge.svg)](https://github.com/YangjieHe228/LoneStarHoldem/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-%3E%3D3.11-blue)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

English | [简体中文](README_ZH.md)

A local solo **Short-Deck (6+ Hold'em)** poker trainer and rule-strict game engine: play 1v1 or 1v2 against local rule-based AI opponents in a terminal CLI.

Built with **rules rigor and verifiability** as top priorities, with **zero third-party runtime dependencies** (Python ≥ 3.11 standard library only; `pytest` for development).

---

## Key Features

- **Rule-Strict Short-Deck Engine**: 36-card deck (`6`–`A`, 2–5 removed), full 9 hand categories (`Straight Flush > Four of a Kind > Flush > Full House > Straight > Three of a Kind > Two Pair > One Pair > High Card`, including `A-6-7-8-9` straight), antes, button blind, multi-way side pots, uncalled bet returns, and continuous integer chip-conservation assertions.
- **Deterministic & Replayable**: Externally injected RNG seed ensures identical seeds + action sequences reproduce identical hands. Every session writes structured `meta.json` and `hands.jsonl` logs that can be replayed and verified via `poker_core.log.replay_hand`.
- **Local Rule-Based AI**: Supports `easy`, `normal`, and `hard` difficulty levels using Monte Carlo equity estimation and position/pot heuristics—completely offline, no LLM required.
- **Focused CLI Experience**:
  - Post-flop turns display a consolidated table summary (newly dealt street card, full board, and your hole cards) right above the prompt.
  - **Compact uncontested preflop hands**: Hands that end preflop with no voluntary bet/raise/all-in and an AI fold are collapsed into a single summary line to keep practice snappy (full logs are still recorded).
- **Post-Hand Commentary**: Offline template-based feedback after each hand covering position mistakes, pot-odds mistakes, over-folding, and sizing anomalies (currently output in Chinese).
- **Thoroughly Tested & Calibrated**: 109 automated tests plus a 12,000+ hand self-play stability and bustout benchmark with `0` chip-conservation failures.

---

## Quick Start

### Installation

```bash
git clone https://github.com/YangjieHe228/LoneStarHoldem.git
cd LoneStarHoldem
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

### Run

```bash
# Default: 3 players, ante 10, button blind 10, starting stack 2000, seed 0
.venv/bin/poker

# Heads-up, fixed seed, single hand
.venv/bin/poker --players 2 --seed 42 --hands 1

# Equivalent module invocation
.venv/bin/python -m poker_core.cli --players 2 --seed 42 --hands 1
```

Effective configuration and RNG seed are printed on startup.

### macOS One-Click Launcher

[`launch.command`](launch.command) is included in the repository root. After setting up `.venv`, you can double-click it (or create a Desktop shortcut to it) to launch the game in a new Terminal window on macOS.

---

## CLI Commands

| Command | Action |
|---|---|
| `f` | Fold |
| `k` | Check |
| `c` | Call |
| `b <amount>` | Bet a positive integer amount, e.g. `b 40` |
| `r <amount>` | Raise to a target total for the current street, e.g. `r 120` |
| `a` | All-in |
| `q` | Quit (current hand is folded) |
| `h` / `?` | Show help |

Invalid inputs (empty lines, decimals, negative values, missing amounts, or unknown commands) produce clear error prompts without crashing.

---

## Configuration

| Option | Default | CLI Flag | Config File Key |
|---|---:|---|---|
| Players | 3 | `--players 2\|3` | `players` |
| Ante | 10 | `--ante` | `ante` |
| Button Blind | 10 | `--blind` | `blind` |
| Starting Stack | 2000 | `--stack` | `stack` |
| AI Difficulty | `normal` (`easy` / `normal` / `hard`) | `--difficulty` | `difficulty` |
| Seed | 0 | `--seed` | `seed` |
| Hand Limit | Unlimited | `--hands` | `hands` |
| Log Directory | `logs` | `--log-dir` | — |
| Post-Hand Commentary | Enabled | — | `show_comment` |

- Precedence: **CLI flags > config file (`--config`, flat `key: value` format) > built-in defaults**.
- `--color` is reserved for future releases and currently has no effect.

---

## Logging & Replay

Each session writes to `logs/session_<YYYYMMDD_HHMMSS>_seed<seed>/` (ignored by Git):

- `meta.json`: configuration, participants, seed, session summary, timestamps, and abort marker (`SESSION_ABORTED`).
- `hands.jsonl`: one UTF-8 JSON object per hand (`schema_version`, `hand_id`, `session_id`, `seed`, `deck_order`, `players`, `board`, `streets`, `pots`, `results`, `events`).

Any logged hand can be deterministically replayed from `deck_order` and its action sequence using `poker_core.log.replay_hand` to assert identical final stacks. Disk write errors emit a `WARNING` without interrupting gameplay.

---

## Testing & Self-Play Calibration

### Running Tests

```bash
# Full test suite (109 tests: exhaustive evaluator, fuzz/stability, AI, log replay, CLI E2E)
.venv/bin/python -m pytest

# 1-hand smoke test
echo a | .venv/bin/poker --players 2 --seed 42 --hands 1 --log-dir /tmp/poker_smoke
```

> Note: `pyproject.toml` sets `--basetemp=.pytest_tmp` to avoid temporary directory quirks in restricted environments.

### Self-Play Stability & Strength Calibration

```bash
# Full benchmark: 10,000+ stability hands + >=200 bustouts + 2,000 calibration hands (~30 min)
.venv/bin/python scripts/selfplay.py

# Lightweight smoke run (~2 min)
.venv/bin/python scripts/selfplay.py --smoke --out /tmp/selfplay_smoke.md
```

Latest benchmark results are recorded in [`reports/selfplay_report.md`](reports/selfplay_report.md):
- **Stability**: 12,048 3-handed AI self-play hands with **0** chip-conservation failures and **0** negative stacks.
- **Bustout-to-Heads-Up Stress Test**: 200 short-stack AI eliminations verified cleanly.
- **AI Calibration**: 3-handed vs. `AlwaysCallBot` (2,000 hands) — `RuleAI (normal)` achieved **59.9%** VPIP win rate (target band: 55%–70%).
- **Latency**: 15.0ms average steady-state decision time (max 93.1ms with GC disabled in re-benchmark).

Documented rule clarifications (heads-up button blind, Full House > Straight, VPIP calibration definition) are recorded in [`OPEN_QUESTIONS.md`](OPEN_QUESTIONS.md).

---

## Roadmap

Planned areas of ongoing development:

- [ ] **Smarter AI & Deeper Coaching**: Draw recognition, implied-odds evaluation, and more distinct AI playing styles.
- [ ] **Graphical Interface (GUI)**: A visual poker table (Web UI or Tauri desktop app) built on top of the standalone `poker_core` engine.
- [ ] **Analytics & Hand Replay Viewer**: Long-term statistics (VPIP, PFR, positional win rate) and step-by-step visual hand replay powered by `hands.jsonl`.

---

## Known Limitations

- Current release (`v0.1.0`) is a local CLI application with no networking, accounts, or database.
- CLI prompts and post-hand commentary are currently in Chinese.
- Pot-odds commentary uses conservative actual pot-odds templates and does not yet evaluate draw types or implied odds.
- The first post-flop AI decision per process incurs ~1–1.5s warm-up latency while populating the evaluator cache; steady-state decisions are fast.
- Exiting via `q` folds the current hand and marks the session summary; `Ctrl+C` / `Ctrl+D` logs `SESSION_ABORTED` and exits cleanly without losing completed hands.
- Heads-up retains the button blind, making the starting pot 30 (see [`OPEN_QUESTIONS.md`](OPEN_QUESTIONS.md)).

---

## License

Released under the [MIT License](LICENSE).
