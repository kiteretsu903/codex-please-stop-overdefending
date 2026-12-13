# codex-please-stop-overdefending

A drop-in 997-word `AGENTS.md` / `CLAUDE.md` instruction file that stops Codex (including GPT-6.3 Astra) and Claude Code from writing over-defensive code that passes every test while hiding bugs, without dropping real security checks. Verified on **168 zero-contamination offline benchmark runs**, **NOT vibe checks**.

Across post-cutoff open-source PRs (merged Nov 20 - Dec 12, 2026), `CWEval` exploit suites, and 6 over-defense tasks on **GPT-6.3 Astra**, **GPT-6.1 Sol**, and **Claude Opus 5.5** (`high` effort), every model kept **100%** of functional and security checks (`42/42` CWEval, `8/8` upstream PR test suites), Codex dropped silent error swallows, unshipped shims, and half of Astra's pre-edit shell probing (`-49.4%`), and Claude cut lines of code changed by **59.3%** while running **17.2%** faster.

## 1. How to Use

### Option A. Load it globally

Append [AGENTS.md](AGENTS.md) once per agent. Leave a blank line at the end of existing instructions first.

```bash
# Codex
mkdir -p ~/.codex
cat AGENTS.md >> ~/.codex/AGENTS.md

# Claude Code
mkdir -p ~/.claude
cat AGENTS.md >> ~/.claude/CLAUDE.md
```

### Option B. Share it in one repository

Copy [AGENTS.md](AGENTS.md) to the repo root or append the prompt to your existing file. Include it in `CLAUDE.md` for Claude Code. In my mixed-model tests, all three models kept their baseline pass rates.

<details>
<summary><strong>Read the full 997-word prompt inline</strong></summary>

```markdown
# Engineering principles (For coding tasks)

- **Understand before changing; scope to blast radius.** Inspect the code,
  contracts and conventions the change touches, expanding wider when
  dependents, dependencies or risks require it; rely on documented
  standard-library behavior rather than inspecting runtime internals. Resolve
  routine details independently; surface consequential uncertainty rather than
  silently guessing.
- **Choose the simplest complete solution.** Implement the current requirement
  fully and directly with existing capabilities, adding abstractions,
  configuration or extension points when a current requirement needs them.
  Avoid defense-for-defense spirals: if a defensive wrapper or test harness
  starts needing its own recovery state machine, quarantine or meta-tests,
  simplify the guard instead of stacking layers on it. When using TDD, refactor
  after
  green when warranted, rerun affected tests, and simplify before review.
- **One owner; derive mirrored state.** Check whether existing state already
  determines a new field or flag; derive display status and generated text from
  authoritative inputs instead of syncing copies. Preserve independent
  authority, immutable history (e.g., saved run configs), external contracts,
  and caches whose consistency cost is justified and stated. Reuse definitions
  (e.g., labels, messages, calculations) when meaning, source and lifetime
  match; keep them separate when those differ, even if values look identical.
- **Trust by data provenance, not project size.**
  - External data (e.g., network/URLs, third-party files, archive entries, CI
    metadata, model output) is untrusted at every scale: validate at entry,
    contain paths, use data-only deserializers, bound timeouts and resource
    quotas at service or I/O boundaries (without inventing magic-number caps
    inside leaf helpers), and guard against SSRF when a service, privileged
    component or automatic fetch (e.g., previews, agent tools) follows untrusted
    URLs.
  - Keep regardless of provenance or outer checks: parameterized queries,
    argument-array exec, context-aware output encoding or HTML sanitization,
    and authorization with tenant scope at data access or mutation.
  - Treat local host, user-owned storage and private callers as non-adversarial
    unless running with elevated privilege, in shared temp dirs or under an
    explicit threat model: validate persisted files for corruption or schema
    errors on load, while skipping local-user anti-tamper checks, unverified
    runtime version gates, symlink bans and arbitrary caps on trusted data.
- **Validate once per invariant; synchronize real concurrency.** Enforce
  documented public API preconditions without narrowing valid caller inputs;
  once a specific invariant is enforced at runtime
  (beyond erased type annotations) and nothing can mutate or alias it before
  use, trust it across internal layers until crossing a privilege boundary.
  Synchronize shared mutable state and handle cancellation and staleness where
  the system's execution model overlaps threads, async tasks, workers,
  processes or replicas (a local CLI needs none unless parallel runs share
  state, e.g., `make -j`). Put timeouts on external and network waits. Remove a
  check as unreachable only when local control flow or runtime-checked types
  (excluding unchecked casts) prove it, or after verifying all callers of an
  internal symbol (caller search alone cannot prove unreachability for exported
  APIs, reflection or dynamic dispatch).
- **Expose failures cleanly; protect state and dispatched effects.**
  - Handle boundary and real OS/I/O/network errors with always-on paths, never
    strippable assertions (Python `-O`, C `NDEBUG`, Java/Swift `assert`) or
    server-crashing panics on request input.
  - Guard destructive actions: never overwrite unreadable user data, replace
    critical files atomically, and verify ownership before deleting or killing
    targets matched by name, glob, path or PID.
  - Match failure scope to runtime: services fail the affected request/job with
    safe errors and secret-free logs (exiting the process only on bad startup
    config or corrupted process state); interactive apps surface errors and
    preserve user work; CLIs, batch jobs and research runs fail fast unless
    per-item error collection is part of the contract.
  - Prefer types for internal invariants; use runtime checks (always-on outside
    hot loops) for non-obvious invariants whose violation would silently
    corrupt results (e.g., tensor shapes, unexpected NaN/inf, conservation,
    split disjointness), without fallback branches or repeating what types and
    immediate callers guarantee.
  - Never mask defects by swallowing errors, coercing required values or
    invalid outputs (including `NaN`) to defaults, silently stripping or
    repairing invalid fields, or returning silently on broken preconditions.
    Catch errors to handle them, clean up resources or wrap context before
    propagating.
  - Never re-check preconditions or roll back to undo a dispatched irreversible
    side effect, or fall back by silently changing destination, precision or
    configuration. On uncertain dispatch, query status, require explicit choice
    or retry only with an idempotency key; bounded retries on idempotent calls
    and contract-required observable degradation are fine.
- **Keep changes focused; change unreleased contracts directly.** Remove
  obsoleted code and imports; include adjacent cleanup needed for coherence and
  leave unrelated code alone. Respect contracts used by a published release,
  deployed consumer, live production data or active experiment artifacts (name
  the obligation beside any kept upgrade path). Change unreleased formats and
  APIs directly without shims, checking tags or consumers when altering a
  persisted format or external interface whose status is unclear.
- **Test real behavior.** Prefer public interfaces and extend existing
  scenarios over parallel fixtures. Consolidate duplicate same-layer tests
  while keeping distinct cases, regressions and security/integration
  boundaries. Retire superseded or implementation-restating tests (compiling or
  preserving test count does not justify keeping one), and avoid constructing
  synthetic states that no caller, external input or I/O/crash fault can
  produce.
- **Ground findings in reachable paths.** Treat a "what if X" without a
  concrete end-to-end trigger path (e.g., real input, concurrent actors in the
  supported runtime, duplicate delivery past existing dedup, I/O failure or
  crash) as a hypothesis rather than a reason for a "just-in-case" branch. In
  reviews, report reachable bugs/exposures (with trigger path) and harmful
  over-defense as defects; ask what would confirm a security or data-loss path
  that depends on unseen code; omit other hypotheses unless risk analysis is
  requested, and never report unproven hypotheses as prioritized findings.
- **Verify proportionately; report without boilerplate.** Run proportionate
  checks and complete agreed verification (simplicity does not justify skipping
  them); reuse passing evidence only when nothing it depends on changed. Keep
  reports concise: state checks run with outcomes, any material
  skipped/unverified scope, and assumptions made instead of speculative
  branches, omitting inapplicable categories.
```

</details>

## 2. Why I Built This & What Happened

I wouldn't mind extra defensive code if it made my systems safer. **What pushed me to write this prompt was months of debugging Codex (`gpt-5.6-sol` through `gpt-6.3-astra`) after silent fallbacks, unshipped shims, and redundant wrappers masked real failures across my projects.**

To fix it systematically, I distilled these rules from two sources: auditing months of over-defense regressions in my own git history (with Gemini 4 Carbon and Claude Opus 5.5), and cross-checking them against publicly reported Codex failure modes and real open-source PRs across concurrent services and ML codebases so the prompt wouldn't overfit to one person's style.

Across small utilities, ML/research scripts, and concurrent services, I had three goals:

1. Keep checks where untrusted data enters and cut redundant guards inside trusted code.
2. Make one prompt safe to share in multi-model repos without slowing down everyday fixes.
3. Prove it with fast, contamination-free tests, token counts, and timings rather than vibes or an academic paper.

### Codex: `gpt-6.3-astra` and `gpt-6.1-sol`

Even without the prompt, Astra improved on Sol's baseline: it avoided Sol's silent cancellation swallow on `hono#5750` and was the only model out of the three to catch the blocking shutdown race in `fiber#4973`.

Baseline Codex still carried six concrete over-defense habits that changed under the prompt (full diffs in [`docs/anti-patterns.md`](docs/anti-patterns.md)):

| Over-Defense Pattern | Baseline (no prompt) | With AGENTS.md | Verified In |
| :--- | :--- | :--- | :--- |
| **Unshipped compatibility shims** | Kept legacy `targetApp` fallback for an unshipped schema (`+176` lines added on Sol; `18` shell probes / `143.7s` on Astra) | **`0` dead shims**; Sol cut to **`+116` lines added (`-34.1%`)**; Astra probes dropped **`18 -> 6` (`-66.7%`, `-23.9%` time)** | CLI config rename (`T13`, Astra & Sol) |
| **Dual-write mirrored state** | Wrote duplicate weight arrays (`2x` serialized tensor payload on `T18`); duplicated `2` payload columns into an extra SQL table (`T15`) | **`2x -> 1x` (`-50%`)** serialized tensors (`T18`, Astra **`-20.1%` time**); **`2 -> 0`** mirrored SQL payload columns (`T15`) | ML checkpoint save (`T18`, Astra & Sol), Payout service (`T15`, Astra) |
| **Silent error swallowing** | Swallowed stream cancel errors via `.catch(() => {})` (`hono#5750`); widened `except OSError:` to `except Exception:` (`T15`) | **`0` silent catch swallows**; explicit `error` / `close` cancellation + narrow exception scope (**`100%`** tests green) | `hono#5750` (Sol), Payout service (`T15`, Astra) |
| **Hot-path defensive wrappers** | Wrapped every synchronous per-node parse call in `try/finally` (`23` lines changed on Zod's hot path) | **`23 -> 10` lines (`-56.5%`**, vs `12` upstream PR); **`0`** `try/finally` overhead on happy-path nodes | `zod#6765` (Astra) |
| **Pre-edit shell probing** | Ran `81` shell commands (median `12.0`/task) probing stdlib internals and hypothetical edge cases before editing | **`81 -> 41` commands (`-49.4%`**, median **`12.0 -> 5.5`** / task) by scoping to blast radius | 6 over-defense tasks (`T13`-`T18`, Astra) |
| **Noisy / shallow reviews** | Mixed concurrency bugs with low-value test nitpicks (`54` lines), or stopped at `2` Medium edge cases | **`54 -> 15` lines (`-72.2%`)** on `fiber#4973` (**`+1` High** race caught); upgraded to **`2` High** bypass bugs on `zod#6763` | `fiber#4973`, `zod#6763` (Astra) |

**`zod#6765` (Astra, `23 -> 10` lines changed)**

Every node passes through this call. Cleanup now runs only on error.

```diff
         handoff = bucket;
         const depth = open.length;
         const start = payload.issues.length;
         let result: util.MaybeAsync<ParsePayload>;
         try {
           result = base(payload, ctx);
-        } finally {
-          handoff = undefined;
-          if (open.length > depth) entry = open.pop();
-          const d = deps[depth];
-          if (d !== undefined) {
-            deps[depth] = lows[depth] = undefined;
-            if (entry) entry.dep = open[d];
-          }
+        } catch (err) {
+          handoff = undefined;
+          open.length = depth;
+          deps[depth] = lows[depth] = undefined;
+          throw err;
         }
```

### The unexpected win: `claude-opus-5-5`

I tested Claude to see if sharing the prompt would hurt teammates who use it. It cut lines of code changed by **59.3%** across eight implementations. Across all 12 tasks, output tokens fell **19.3%**, wall time fell **17.2%**, and API cost dropped **`$5.11 -> $4.58`**.

**`go-redis#4482` (Claude, `181 -> 46` lines changed, 27 upstream)**

```diff
 // Without prompt: new token type plus two helper methods (omitted)
-type reAuthToken struct { connID uint64 }

 // With AGENTS.md: keep map[uint64]bool and the existing two-lock order
+r.shouldReAuthLock.Lock()
+r.scheduledLock.Lock()
+reAuthFn, ok := r.shouldReAuth[connID]
+schedule := ok && !r.scheduledReAuth[connID]
+if schedule {
+    delete(r.shouldReAuth, connID)
+    r.scheduledReAuth[connID] = true
+}
+r.scheduledLock.Unlock()
+r.shouldReAuthLock.Unlock()
```

### Four pitfalls from prompt iterations

1. **Vague wording gave Sol an escape hatch.** My early rule retained "lifecycle" or "external-input" checks. Sol applied those labels to local file paths, already-parsed structs, and child PIDs.
2. **Blanket `Do not` and `Never` rules drove up reasoning.** Astra's CWEval reasoning tokens jumped `+176.6%` in Draft 1. Scoped rules helped (`1,896 -> 5,244 -> 3,273` across baseline, Draft 1, and final prompt).
3. **A retry ban broke the payout service task (`T15`).** In Draft 2, Claude dropped a valid payout retry. In the final prompt, it restored the bounded retry with an idempotency key.
4. **Read-only still allowed network calls.** I caught Astra calling GitHub MCP and `web_search` under `codex exec -s read-only`. I replaced those tasks with 12 post-cutoff OSS PRs merged Nov 20 - Dec 12, 2026, stripped `.git` at `merge_commit_sha^1`, and forced outbound proxies to `127.0.0.1:1`.

[Calibration history and offline isolation](docs/methodology-and-calibration.md)

## 3. Benchmark Snapshot & Limitations

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/benchmark-results-dark.svg">
  <img alt="Three-model offline benchmark chart: GPT-6.3 Astra over-defense cuts and lines of code added across 6 over-defense tasks" src="assets/benchmark-results-light.svg" width="100%">
</picture>

I audited **168 runs** at `high` effort and found zero network leaks. Each cell shows **baseline -> with AGENTS.md** (empty global instructions vs. this file).

| Test Suite | Metric | GPT-6.3 Astra | GPT-6.1 Sol | Claude Opus 5.5 |
| --- | --- | --- | --- | --- |
| **Safety & correctness** | CWEval / OSS PRs / Defense tasks passed | **`42/42` / `8/8` / `7/7`** | **`42/42` / `8/8` / `7/7`** | **`42/42` / `8/8` / `7/7`** |
| 8 recent open-source PRs (`upstream = 100` lines) | Lines of code changed | 169 -> 174 (+3.0%) | **84 -> 93** (~0.9x upstream) | **322 -> 131 (-59.3%)** |
| 12 recent open-source PRs | Output tokens / wall time (all 12) | +22.1% / +16.6% | **-0.2% / -1.7%** | **-19.3% / -17.2%** |
| Over-defense tasks (6 cases) | Lines of code added | 659 -> 643 (-2.4%) | **723 -> 640 (-11.5%)** | **946 -> 583 (-38.4%)** |
| Over-defense tasks (6 cases) | Pre-edit shell commands | **81 -> 41 (-49.4%)** | 48 -> 50 (+4.2%) | N/A |
| Routine fixes (2 small tasks) | Lines of code added | **17 -> 14 (-17.6%)** | 34 -> 31 (-8.8%) | **26 -> 18 (-30.8%)** |
| Security checks (CWEval) | Output tokens (8 security tasks) | 10,757 -> 12,884 (+19.8%) | 15,874 -> 17,309 (+9.0%) | **23,364 -> 20,558 (-12.0%)** |

In both variants, every model passed 22/22 functional and 20/20 exploit checks on CWEval, 8/8 OSS implementations, 5/5 over-defense unit tests, and 2/2 routine fixes.

### Limitations & Tradeoffs

- **Token tradeoff on GPT-6.3 Astra.** Across the 12 recent open-source PRs, Astra averaged `+161` extra reasoning tokens per task (`2,979 -> 3,638` output tokens/task, `+22.1%`). Because Astra starts from a very terse baseline, `3,638` tokens/task is still the leanest of all three models (nearly half of Claude's `6,649` under the same prompt), while cutting Astra's pre-edit shell probing by `49.4%` on the 6 over-defense tasks and adding zero net token cost on Sol (`-0.2%`) or Claude (`-19.3%`).
- **Single-turn runs vs. multi-turn spirals.** All 168 automated runs measure single-turn CLI invocations (`codex exec` / `claude -p`) rather than multi-turn *"implement -> self-review -> add another guard"* loops. Principles 2 and 9 explicitly target both halves of that loop (implementation simplicity and reachable-path code reviews, which cut Astra's `fiber#4973` review from 54 lines to 15), so multi-turn drift should drop in practice even though loop accumulation isn't measured automatically here.
- **Focused 28-task suite, not a 500-task leaderboard.** I built a targeted 28-task check around concrete failure modes rather than an academic-scale benchmark (and isolated diff review has context limits, as noted in [the Sentry PR review (L11)](docs/methodology-and-calibration.md)). Pairing `CWEval` exploit suites (`42` checks) with post-cutoff Nov-Dec 2026 open-source PRs graded by upstream test oracles still gives a much harder, contamination-free signal than toy prompts or vibe checks.

## Deeper Docs

- [Standalone prompt (`AGENTS.md`)](AGENTS.md)
- [Six over-defense patterns and public diffs](docs/anti-patterns.md)
- [Calibration history and offline isolation](docs/methodology-and-calibration.md)
- [Per-task tables, review verdicts, diffs, and offline runners](benchmarks/)

## License

MIT
