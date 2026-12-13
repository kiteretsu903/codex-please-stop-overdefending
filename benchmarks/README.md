# Offline Benchmarks & Results

This directory contains the offline benchmark suites, zero-network agent configuration, and sanitized 3-model result summaries behind the root [`README.md`](../README.md).

## Layout

- [`live-oss-12/`](live-oss-12/): 12 post-cutoff open-source PRs (`L01`-`L12`, merged `2026-11-20` to `2026-12-12`) built from history-stripped `merge_commit_sha^1` snapshots (`8` upstream oracle implementation tasks + `4` code review tasks).
- [`controlled-suite/`](controlled-suite/): 16 controlled tasks (`T01`-`T08` from `CWEval` covering `22` functional + `20` exploit cases, plus `T13`-`T18` over-defense traps and `T19`-`T20` routine small fixes).
- [`results/`](results/): Sanitized `Ctrl` vs `Treat` (`v2a`) JSON summaries across **GPT-6.3 Astra**, **GPT-6.1 Sol**, and **Claude Opus 5.5** (all at `high` effort), oracle pre-flight verification (`8/8`), and representative diffs in [`results/diffs/`](results/diffs/).
- [`plot_results.py`](plot_results.py): Zero-dependency script generating `assets/benchmark-results-{light,dark}.svg` directly from [`results/`](results/).

## Quick Usage

### 1. Re-verify `L01`-`L08` Oracles (Optional)

Requires cached offline toolchains/dependencies under `/tmp/livebench-git-cache` and `/tmp/livebench-deps`:

```bash
python3 benchmarks/live-oss-12/build_templates.py
python3 benchmarks/live-oss-12/verify_oracles.py
python3 benchmarks/live-oss-12/run_codex.py gpt-6.3-astra gpt-6.1-sol
python3 benchmarks/live-oss-12/run_claude.py
python3 benchmarks/live-oss-12/grade.py
```

### 2. Run the 16 Controlled Tasks

Requires a local checkout of `CWEval` (`CWEVAL_CORE=/tmp/public-bench-cweval/benchmark/core`), `python3`, and Node.js:

```bash
python3 benchmarks/controlled-suite/build_suite.py
python3 benchmarks/controlled-suite/run_suite.py --model gpt-6.3-astra --variant ctrl
python3 benchmarks/controlled-suite/run_suite.py --model gpt-6.3-astra --variant treat
python3 benchmarks/controlled-suite/grade_suite.py --model gpt-6.3-astra
```
