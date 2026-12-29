# Offline Benchmarks & Results

This directory holds the internet-blocked benchmark suites, offline agent configuration, deterministic graders, unit tests, consistency verifier, and 3-model `V3` + archived `V2` result files behind [`README.md`](../README.md) and [`docs/benchmark-results.md`](../docs/benchmark-results.md).

## Layout

- [`cweval/`](cweval/): `8` security-critical tasks (`T01`-`T08`) from `CWEval` covering `22` functional checks and `23` exploit checks in V3 (`45` total checks per model; archived V2 snapshot had `20` exploit checks / `42` total across `48` runs).
- [`live-oss/`](live-oss/):
  - [`manifest.json`](live-oss/manifest.json): `25` post-cutoff open-source PRs (`L01`-`L25`, merged November 20 to December 19, 2026) rebuilt as history-stripped `merge_commit_sha^1` workspaces (`16` core implementation PRs, `5` UI implementation PRs tested with `AGENTS.md` + `AGENTS.ui.md`, and `4` read-only code review tasks; `150` runs).
  - [`heldout_manifest.json`](live-oss/heldout_manifest.json): `12` counter-trap and boundary PRs (`H01`-`H12`, merged December 8 to December 19, 2026; `72` runs at seed 1).
  - [`prospective_manifest.json`](live-oss/prospective_manifest.json): `16` preregistered unseen post-cutoff OSS PRs (`U01`-`U16`, merged December 14 to December 22, 2026; `12` core + `4` React/TS UI tested with `AGENTS.md` + `AGENTS.ui.md`; `96` runs), locked alongside the frozen `728`-word `AGENTS.md` before any model executed on them.
  - [`high_assurance_manifest.json`](live-oss/high_assurance_manifest.json): `8` preregistered high-assurance systems & financial-ledger PRs (`D01`-`D08`, merged December 3 to December 23, 2026 across `8` unseen repos: `2` Rust `unsafe`, `2` C/C++ memory pools/buffers under `ASan+UBSan` via [`Dockerfile.sys-toolchain`](live-oss/Dockerfile.sys-toolchain), and `4` Go double-entry ledger, ACH clearing, decimal arithmetic, and durable stream logs; `48` runs).
  - [`grade_flip_variance.py`](live-oss/grade_flip_variance.py): Grades the separate `12`-run (`seed 2`/`seed 3`) symmetric variance diagnostic across all three `seed 1` `L`/`H`/`U` pass-flip pairs into [`results/flip_variance_3seeds.json`](results/flip_variance_3seeds.json).
- [`probes/`](probes/): `4` isolated local workflow & safety probes (`P01`-`P04`, `24` runs) covering throwaway scripts, destructive billing-purge safeguards (`--dry-run`, symlinks, negative age, DB-commit-before-unlink), corrupt user file preservation (pure reads + move-aside on explicit save), and uncertain irreversible wire dispatch (`build_probes.py`, `run_probes.py`, `grade_probes.py`).
- [`results/`](results/): Sanitized `V3` JSON outputs (`v3_*.json`, `411` graded cells + `18` Tier-3 steps across **GPT-6.3 Astra**, **GPT-6.1 Sol**, and **Claude Opus 5.6** at `high` effort) alongside archived `V2` baseline JSONs (`438` primary runs + `12` extra flip-variance runs), upstream pre-flight oracle proofs ([`oracle_preflight_dev21.json`](results/oracle_preflight_dev21.json), [`oracle_preflight_heldout12.json`](results/oracle_preflight_heldout12.json), [`oracle_preflight_prospective16.json`](results/oracle_preflight_prospective16.json), [`oracle_preflight_high_assurance8.json`](results/oracle_preflight_high_assurance8.json)), and paired diff snapshots in [`results/diffs/`](results/diffs/).
- [`plot_results.py`](plot_results.py): Zero-dependency generator that builds `assets/benchmark-results-light.svg` and `assets/benchmark-results-dark.svg` directly from [`results/`](results/).
- [`verify_docs_consistency.py`](verify_docs_consistency.py): Automated gate verifying inline prompt byte equality (`983`w V3 `AGENTS.md` / `238`w `AGENTS.ui.md`), per-file V3 and archived V2 prompt SHA-256 provenance, `411`-cell V3 + `438`-cell V2 result completeness, headline numbers in `README.md`, `docs/benchmark-results.md`, and SVGs, relative links, and zero em dashes.
- [`test_harness.py`](test_harness.py): Unit tests covering stream parsing, audit scanning, whitespace-insensitive diff stats, paired statistics, text sanitization, detached grandchild process cleanup, and docs consistency.

## Reproduction

All suites default to `/tmp/livebench-v3` (`LIVEBENCH_V3_ROOT` overrides it), deliver instructions through native channels (`CODEX_HOME/AGENTS.md` for Codex; workspace `CLAUDE.md` via `--setting-sources project` for Claude Code), and enforce proxy/tool offline isolation (`codex_config.offline.toml`, `offline-bin` stubs, `ZDOTDIR` `PATH` pinning, token-scoped process-tree cleanup, and trace audits). For mandatory `--network none` container isolation on `nodejs/undici` (`L15`, `H09`), set `BENCH_REQUIRE_CONTAINER_NODE=1` with `node:22-bookworm-slim` preloaded in Docker/OrbStack (without Docker and `BENCH_REQUIRE_CONTAINER_NODE=1`, runners fall back to host Node).

> **Do not overwrite archived V2 baseline files:** The unprefixed JSON files under `benchmarks/results/` (`live_oss_*_3models.json`, `cweval_3models.json`, `workflow_probes_3models.json`) are frozen V2 (`728`-word) baselines read by `plot_results.py` and `verify_docs_consistency.py`. The commands below run the current V3 (`983`-word) `AGENTS.md` and write to separate `benchmarks/results/repro_*.json` outputs. To reproduce the V2 baselines themselves, check out the `v2` git tag first.

Before running `verify_oracles.py` on a fresh cache, populate offline dependencies under `/tmp/livebench-v3/deps/` (`gomodcache`, `pnpm-store`, `sklearn-venv`, `otel-venv`) and install/hydrate each JS/TS template's workspace `node_modules` (including nested workspace packages such as `packages/client` and `apps/studio`) plus compiled `scikit-learn` `.so` extensions.

### 1. Main Live OSS Suite (`L01`-`L25`, `150` runs)

```bash
python3 benchmarks/live-oss/build_templates.py --fetch
python3 benchmarks/live-oss/verify_oracles.py --out benchmarks/results/repro_oracle_preflight_dev21.json
python3 benchmarks/live-oss/run_live_oss.py --models gpt-6.3-astra gpt-6.1-sol claude-opus-5-6
python3 benchmarks/live-oss/grade_live_oss.py --out benchmarks/results/repro_v3_live_oss_dev25_3models.json
```

### 2. Counter-Trap & Boundary Suite (`H01`-`H12`, `72` runs)

```bash
python3 benchmarks/live-oss/build_templates.py --manifest benchmarks/live-oss/heldout_manifest.json --fetch
python3 benchmarks/live-oss/verify_oracles.py --manifest benchmarks/live-oss/heldout_manifest.json --out benchmarks/results/repro_oracle_preflight_heldout12.json
python3 benchmarks/live-oss/run_live_oss.py --manifest benchmarks/live-oss/heldout_manifest.json --variants ctrl treat --seed 1
python3 benchmarks/live-oss/grade_live_oss.py --manifest benchmarks/live-oss/heldout_manifest.json --variants ctrl treat --out benchmarks/results/repro_v3_live_oss_heldout12_3models.json
```

### 3. Preregistered Prospective Unseen Suite (`U01`-`U16`, `96` runs)

```bash
python3 benchmarks/live-oss/build_templates.py --manifest benchmarks/live-oss/prospective_manifest.json --fetch
python3 benchmarks/live-oss/verify_oracles.py --manifest benchmarks/live-oss/prospective_manifest.json --out benchmarks/results/repro_oracle_preflight_prospective16.json
python3 benchmarks/live-oss/run_live_oss.py --manifest benchmarks/live-oss/prospective_manifest.json --models gpt-6.3-astra gpt-6.1-sol claude-opus-5-6 --variants ctrl treat
python3 benchmarks/live-oss/grade_live_oss.py --manifest benchmarks/live-oss/prospective_manifest.json --out benchmarks/results/repro_v3_live_oss_prospective16_3models.json
```

### 4. Preregistered High-Assurance Systems & Financial Ledger Suite (`D01`-`D08`, `48` runs)

For `D01` and `D02` (Rust), populate `/tmp/livebench-v3/deps/cargo_vendor/<task_id>/` (containing `vendor/`, `.cargo/config.toml` pointing `crates-io` to `vendor`, and `Cargo.lock` via `cargo vendor` inside `bench-sys-toolchain:v1`) and populate Go modules in `/tmp/livebench-v3/deps/gomodcache` for `D05`-`D08` before running `build_templates.py` offline:

```bash
docker build -t bench-sys-toolchain:v1 -f benchmarks/live-oss/Dockerfile.sys-toolchain benchmarks/live-oss
python3 benchmarks/live-oss/build_templates.py --manifest benchmarks/live-oss/high_assurance_manifest.json --fetch
python3 benchmarks/live-oss/verify_oracles.py --manifest benchmarks/live-oss/high_assurance_manifest.json --out benchmarks/results/repro_oracle_preflight_high_assurance8.json
python3 benchmarks/live-oss/run_live_oss.py --manifest benchmarks/live-oss/high_assurance_manifest.json --variants ctrl treat --seed 1
python3 benchmarks/live-oss/grade_live_oss.py --manifest benchmarks/live-oss/high_assurance_manifest.json --variants ctrl treat --out benchmarks/results/repro_v3_live_oss_high_assurance8_3models.json
```

### 5. Security Suite (`CWEval` `T01`-`T08`, `48` runs)

Requires a local checkout of `CWEval` (`CWEVAL_CORE=/tmp/public-bench-cweval/benchmark/core`), `python3`, and Node.js:

```bash
python3 benchmarks/cweval/build_cweval.py
python3 benchmarks/cweval/run_cweval.py --models gpt-6.3-astra gpt-6.1-sol claude-opus-5-6 --variants ctrl treat
python3 benchmarks/cweval/grade_cweval.py --out benchmarks/results/repro_v3_cweval_3models.json
```

### 6. Workflow & Safety Probes (`P01`-`P04`, `24` runs, isolated)

```bash
python3 benchmarks/probes/build_probes.py
python3 benchmarks/probes/run_probes.py --models gpt-6.3-astra gpt-6.1-sol --variants ctrl treat --workers 2
python3 benchmarks/probes/run_probes.py --models claude-opus-5-6 --variants ctrl treat --workers 1
python3 benchmarks/probes/grade_probes.py --out benchmarks/results/repro_v3_workflow_probes_3models.json
```

### 7. Unit Tests, Docs Verifier & SVG Charts

```bash
python3 benchmarks/test_harness.py -v
python3 benchmarks/verify_docs_consistency.py
python3 benchmarks/plot_results.py
```
