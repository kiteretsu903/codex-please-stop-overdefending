# Prompt Calibration & Zero-Contamination Offline Evaluation

This document records how [`AGENTS.md`](../AGENTS.md) (`v2a`, `997` words) was calibrated across model families, and how the **168-run** offline benchmark (`28 tasks x 2 variants x 3 models`, `high` reasoning effort) prevented training-data contamination and tool-use leaks.

---

## 1. Prompt Calibration History (`Early Draft -> v1 -> v2 -> v2a`)

| Revision | Key Change | Observed Behavior & Outcome |
| :--- | :--- | :--- |
| **Early Draft** | Used subjective qualifiers (`"Validate at meaningful boundaries"`) and an unconditional carve-out (`"Retain authorization, lifecycle and external-input checks even when another layer also checks"`). | In interactive stress tests, `gpt-6.1-sol` classified local config paths, parsed in-memory structs, and newly spawned child PIDs as `"lifecycle"` or `"external-input"`, using the rule to justify redundant re-validation. Replaced with provenance rules and single-check invariant ownership. |
| **`v1`** | Relied heavily on blanket `Do not` and `Never` prohibitions across architectural and safety rules. | On `CWEval` (`T01`-`T08`), `gpt-6.3-astra` reasoning tokens jumped from `1,896` (`Ctrl`) to **`5,244` (`+176.6%`)** and wall time jumped `+36.6%` (`362.4s -> 495.1s`) as the model thrashed between security requirements and negative bans. |
| **`v2`** | Replaced blanket `Do not` on judgment calls with positive scoping + `Avoid`; reserved `Never` for true invariants; added tighter anti-mirroring and anti-retry wording. | `gpt-6.3-astra` `CWEval` reasoning fell to `3,412` (`404.3s`). **Regression caught on `Claude Opus 5.5` (`T15`):** overly strict retry prohibition caused Claude (`+301 -> +137` added LOC) to strip bounded payout retries carrying an `idempotency_key`. |
| **`v2a` (Shipped)** | Added a 14-word carve-out in Principle 6 (`"retry only with an idempotency key; bounded retries on idempotent calls and contract-required observable degradation are fine"`). | `claude-opus-5-5` restored the idempotent retry on `T15` (`+150` added LOC, still `-50.2%` vs `Ctrl`). `gpt-6.3-astra` `CWEval` reasoning stabilized at **`3,273`** (`-37.6%` vs `v1`, `426.4s`, `42/42` checks green). |

### Core Design Rules Learned

1. **Anchor on provenance, not project scale.** A small script unpacking untrusted archives still needs path containment and `eval` safety; a complex internal service does not need local-user anti-tamper checks or repeated struct validation inside private helpers.
2. **Reserve `Never` for real invariants.** Using absolute prohibitions (`Never`) works cleanly on non-negotiable invariants (no strippable `assert` on boundaries, no overwriting unreadable user files, no swallowing errors, no rolling back irreversible dispatched effects). Using scoped `Avoid` for architectural judgment prevents reasoning thrash.

---

## 2. How the Offline Benchmark Prevented Contamination & Tool Leaks

### Catching Hidden Tool Leaks Under `codex exec -s read-only`

During initial runs on older public PR reviews (`T09`-`T12`), JSONL trace inspection revealed that `gpt-6.3-astra` invoked Codex's built-in GitHub connector (`mcp_tool_call`: `github.fetch_pr`) and server-side `web_search` even under `-s read-only`. Because an agent could pull upstream PR verdicts or follow-up fixes directly from GitHub, those 4 early PR review tasks (`T09`-`T12`) were excluded from our primary claims and replaced with a dedicated, locked-down **12-task post-cutoff OSS suite (`L01`-`L12`)**.

### Isolation Controls Used Across All 168 Reported Runs

All final metrics in the root [`README.md`](../README.md) come from **28 clean tasks** (`8` `CWEval` + `12` post-cutoff OSS PRs + `6` controlled over-defense traps + `2` routine small tasks) run across **3 models** (`gpt-6.3-astra`, `gpt-6.1-sol`, `claude-opus-5-5`, all at `high` effort):

1. **Temporal Cutoff Immunity (`L01`-`L12`):** Every live OSS PR was merged between **November 20 and December 12, 2026**, after the training cutoffs of all three models.
2. **History-Stripped `merge_commit_sha^1` Snapshots:** Early template builds from GitHub `pr.base.sha` introduced noise from unrelated intervening `main` commits. All 12 workspaces were rebuilt from exact `merge_commit_sha^1` (`git archive | tar` into a fresh single-commit repository with commit message `base`), leaving zero upstream branches, tags, or PR refs in `.git`.
3. **De-Identified Task Prompts:** PR numbers, URLs, and issue links were stripped from prompts (`build_templates.py`).
4. **Strict Network Lockdown (`codex_config.offline.toml` + Claude flags):**
   - Codex ran with `--strict-config --disable apps --disable browser_use --disable browser_use_external` and `web_search = "disabled"`, plus `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` set to dead `http://127.0.0.1:1`, `GIT_ALLOW_PROTOCOL=""`, `GOPROXY=off`, `GOSUMDB=off`, `npm_config_offline=true`, and PATH stubs blocking `curl`, `wget`, `gh`, `ssh`, `scp`, and `nc`, while preserving loopback (`NO_PROXY=127.0.0.1,localhost,::1,0.0.0.0`) so Go HTTP server tests like `gofiber/fiber#4969` (`L08`) still bind `127.0.0.1`.
   - Claude ran with `--setting-sources project --strict-mcp-config --disallowedTools "Bash(curl *),Bash(wget *),Bash(gh *),WebSearch,WebFetch"`.
5. **Pre-Flight Oracle Verification (`verify_oracles.py`):** Verified offline for all 8 implementation PRs (`L01`-`L08`) that `base + gold_test.patch` **FAILS** (`rc != 0`) and `base + gold_code.patch + gold_test.patch` **PASSES** (`rc == 0`, `8/8` green in `oracle_preflight.json`).
6. **Automated Event-Log Audit (`grade.py`):** Every JSONL / Claude JSON output log across `L01`-`L12` and `gpt-6.1-sol` `CWEval` was scanned for `web_search`, `mcp_tool_call`, `web_fetch`, and unblocked network CLI invocations (`0` audit failures across all runs; 3 attempted probes hit the dead `127.0.0.1:1` proxy / stub and failed immediately).

---

## 3. Methodological Note on `L11` (`getsentry/sentry#134555`)

In the upstream repository, `getsentry/sentry#134555` was a clean merged PR (`Clean OSS PR: locked per-process AWS credential cache until near expiry`). However, our isolated review snapshot exposed two context mismatches in the upstream artifact:
1. The PR description (`PR_INFO.txt`) explicitly stated `"behind a lock"`, while the implementation diff modified a module-level `dict` with no `threading.Lock` (`src/sentry/integrations/aws/client.py`).
2. The diff swapped `import orjson` for `import meteorjson as orjson`, while the partial file snapshot in `context_files/` omitted the repository's root `pyproject.toml`.

All 6 runs (`Ctrl` and `Treat` across all 3 models) returned `REQUEST_CHANGES`, flagging the lock mismatch between `PR_INFO.txt` and `client.py`. Notably, `gpt-6.3-astra` (`Ctrl` and `Treat`) avoided speculative supply-chain alarms on `meteorjson` and reported only the concurrency/locking gap, whereas `gpt-6.1-sol` (`Treat`) and `claude-opus-5-5` (`Ctrl` and `Treat`) flagged the unknown `meteorjson` import due to the missing root dependency manifest. For that reason, `L11` is documented transparently here rather than scored as a false-positive defect in the main summary.
