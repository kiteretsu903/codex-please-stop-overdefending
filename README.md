# codex-please-stop-overdefending

**Version: V3** | December 2026 | MIT License

At first I didn't mind Codex adding extra guards if they made code safer or more robust. Then I saw how often those guards are actively harmful: hiding real bugs behind silent fallbacks, locking out a whole app or feature over a minor local error, or burying repos under brittle tests and speculative layers. Then I tried to find SKILLs to stop it, but every "anti-over-defending" prompt I found was vibe-checked rather than benchmarked, so I built and measured my own.

[`AGENTS.md`](AGENTS.md) (plus an optional [`AGENTS.ui.md`](AGENTS.ui.md) for frontend repos) started for Codex (hence the repo name) and works for Claude Code too, since testing **Claude Opus 5.6** alongside **GPT-6.3 Astra** and **GPT-6.1 Sol** showed both families share these habits. I benchmarked it **offline (so models can't look up the solutions)** on **73 real merged GitHub PRs** across 7 languages, plus CWEval security and local safety checks:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/benchmark-results-dark.svg">
  <img alt="V3 three-model benchmark chart across 333 offline runs covering 73 real GitHub PRs, security checks, and local safety checks" src="assets/benchmark-results-light.svg" width="100%">
</picture>

Full breakdowns, V3 vs. V2 comparisons, and known trade-offs are in [Benchmark Results](#3-benchmark-results) and [`docs/benchmark-results.md`](docs/benchmark-results.md).

## 1. How to Use

### Option A. Load it globally

Paste [`AGENTS.md`](AGENTS.md) into your agent's settings UI or global rules file (keep any custom instructions you already have, and replace any older V2 copy instead of appending twice), or append it from the terminal:

```bash
# Codex (appends without deleting existing rules; replace any older V2 copy manually)
mkdir -p ~/.codex && cat AGENTS.md >> ~/.codex/AGENTS.md

# Claude Code (or place AGENTS.md in your repo root as CLAUDE.md)
mkdir -p ~/.claude && cat AGENTS.md >> ~/.claude/CLAUDE.md
```

For React, Next.js, or other frontend repositories, optionally include [`AGENTS.ui.md`](AGENTS.ui.md) right after `AGENTS.md`.

### Option B. Share it in one repository

Copy [`AGENTS.md`](AGENTS.md) to your repository root (or merge it into `CLAUDE.md` for Claude Code), and append [`AGENTS.ui.md`](AGENTS.ui.md) in frontend repos.

### When to Use / Where to Override

Works out of the box for everyday backend, CLI, library, data/ML, systems, and React/TypeScript repos (see the [full benchmark breakdown](docs/benchmark-results.md)). Explicit task or repo contracts always take precedence. Layer repo-specific rules on top when your domain has strict non-obvious invariants:

- **Ledgers, billing, or strict event streams:** spell out multi-service commit, sequencing, and reconciliation rules.
- **`unsafe`, FFI, embedded, or lock-free concurrency:** spell out pointer-lifetime, memory-ordering, and ABI contracts.
- **Regulated UIs:** spell out required legal disclosures, confirmation steps, and audit trails.

<details>
<summary><strong>Read the full AGENTS.md inline</strong></summary>

```markdown
# Coding principles

Make the smallest correct change; do not add guards, fallbacks, or wrappers for states that cannot occur.

Spend rigor on correct, safe results, not machinery around them. Explicit task, repo, and domain contracts override these defaults. Change only what the task requires.

## Calibrate first

Judge each change by entrypoints, callers, and data, not existing defensive code. Several may apply:

- **Single-user tool or script:** one process, direct calls; recovery or checkpoints only for costly or unsafe reruns.
- **Web handler, worker, or shared service:** expect concurrent writers; protect shared state.
- **Published library, API, or format, live external callers, or persisted product data:** stay compatible; elsewhere, including inherited fork tags, add no shims.
- **Numerical, data-analysis, ML, or financial code:** where your change could first produce a plausible wrong number, check inline: join row counts, broadcast shapes, unexpected non-finite values, convergence, units, conserved totals, train/test overlap. Fail with the offending values; never silently clamp, fill, drop, or approximate. Preserve existing `NaN` and missing-value handling unless asked otherwise.

If unclear, keep structure simple. Never drop input validation, security checks, real concurrency protection, or result checks.

## Every task

- **Patch in place.** In existing code, repeat small edits rather than extracting, merging, or moving helpers. Delete code and dedicated tests the task retires.
- **Earn each mechanism.** Before adding a moving part, stored state, or layer (queue, cache, lock, retry, status flag, journal, background task), name the requirement, or reachable failure and harm, that justifies it; future scale does not. Unless asked, add no forwarding-only classes or files or plan/status documents.
- **One module writes each new fact;** others read or derive it. If copies drift, drop one or fix the write before adding locks, receipts, or reconciliation.
- **Inject sparingly.** Call dependencies directly or use framework injection. Add an interface or injected parameter only for a second live production implementation, or a test in this change touching time, randomness, network, another process, or hardware. For tests, inject only the replaced value or function, never your own classes; if new code needs over two, extract and test a pure function. Never add test-only flags, exports, or methods.
- **Fix the whole fault,** not only the reported example. A parser, pattern, or validator you write or change must handle every form its consumer accepts.
- **Do not recheck values validated at entry or guaranteed by types** unless another writer can change them.
- **Keep failures visible.** Never turn a failure, missing credential, or invalid result into a plausible value (`NaN` to `0`, mock data) unless the domain defines that substitute. When rethrowing, keep the original cause.
- **Test proportionately.** Test each changed behavior and distinct failure once, through public interfaces, not per branch. Prefer existing test files and fixtures; replace tests the task supersedes, even if passing, never just for failing. Never match source text, restate formulas, mock code under test, or claim real-system verification from mocks. Run only checks covering your change and its callers; for docs, only doc checks. Throwaway scripts need no tests; non-product test tooling gets none, nor recovery logic or provenance records.

## Only when touching or adding these

- **Untrusted input, `unsafe`, or FFI:** Validate external input at entry, never with strippable `assert`. Where it reaches SQL, shells, file paths, HTML, deserializers, or outbound requests, use the sink's safe API. Use strong crypto. In `unsafe` or FFI, verify pointer, length, and lifetime assumptions. A smaller diff never justifies weakening these.
- **Bulk deletes, data migrations, or charges, even in one-off scripts:** Reject inputs that widen the target set (negative ages, empty filters). When deleting files, also reject symlinks, non-regular files, and paths outside the intended root. Keep existing dry-run and rollback behavior; commit recoverable steps before irreversible ones.
- **User files or local state:** Reads must not mutate disk. Never clobber an existing file you could not read or parse; when a user-initiated save replaces an unparseable file, move the original aside first, and surface permission or lock errors. Single-writer preferences, drafts, and caches need at most this plus atomic file replace.
- **Interactive paths:** Add no full-history scans, per-write readbacks, always-on diagnostics, optional previews, or background maintenance.
- **Authorization or irreversible effects:** Deny if authorization is unconfirmed. If an irreversible effect may have happened, report that; never blindly retry, fake a rollback, or silently reroute.
- **Compatibility, capability, or error checks:** For compatibility, test capability or supported range (`>= min_version`), not exact versions, unless an ABI or wire format requires it. If discovery omits an optional field, let the server validate, not a client allowlist; honor its denials. Prefer typed fields or error codes over message text.
- **Initialization, cleanup, locks, `inFlight` flags, timers, or listeners:** Never cache a failed init or rejected promise; let the next call try again, without retry loops or state machines. Release or unwind what you acquire, including on failure. If normal flow already does, fix only the leaking path; otherwise prefer `defer`, `with`, `finally`, or RAII. Never hide ordering bugs with sleeps.
- **Streams, batches, or partial data:** Never drop or lock out intact primary data over clock skew, jitter, out-of-order timestamps, one bad item, a failed optional request or dependency, or degraded auxiliary metadata, unless a contract (strict sequencing, exact totals, all-or-nothing) or security check requires it. Report skipped items.

## Reviews

- **Reviewing:** Block on harmful over-defense and on bugs real callers or untrusted input can trigger, stating the trigger and harm. Prefer fixes that remove code. List unconfirmed high-stakes defects (security, data loss, memory safety) separately, with what would settle them; mention other risks briefly.
- **Acting on findings:** Trace a claimed bug to such a trigger before changing code, or decline with a one-line reason; before declining a high-stakes one, check what would settle it. If a finding targets an earlier review fix, first try removing it and fixing the original defect more simply.
```

</details>

<details>
<summary><strong>Read the optional AGENTS.ui.md add-on inline</strong></summary>

```markdown
# UI principles

Task, repo, and compliance requirements override these defaults. They apply only to UI the task changes and never justify reworking other screens or adding retries.

- **Say only what helps users act.** Omit unrequested disclaimers (AI-accuracy warnings), reassurance, maturity badges, and confirmations on reversible actions. Flag possibly required legal copy instead of inventing it.
- **At most one recovery action.** If a failure needs the user, offer one action. Do not add buttons for steps the app performs itself, like polling or reconnecting. If the outcome of a costly or irreversible action is unknown, say so; do not offer a blind retry.
- **Block only for real prerequisites.** Disable primary actions only for missing required input, unsafe state, or an in-flight submit, never for optional steps, estimates, or background work. Read-only state blocks edits only: viewing, navigation, and existing explanations stay reachable. Keep primary action labels stable across draft states. Keep pointer and keyboard submit equivalent, respecting multiline fields and IME composition.
- **Local edits apply immediately, unless Save is explicit.** If a save fails, keep edits and mark them unsaved; do not lock controls or open conflict dialogs. Only user edits mark state dirty, not initial load or programmatic resets.
- **Show complete, readable information.** Keep stack traces, raw digests, internal IDs, and pipeline enums out of default messages. Read prices and limits from source data; never truncate lists without access to the rest.
```

</details>

## 2. Key Patterns It Solves

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/key-patterns-dark.svg">
  <img alt="Key over-defending patterns solved by AGENTS.md across structure, defensive bloat, tests, code reviews, and safety" src="assets/key-patterns-light.svg" width="100%">
</picture>

### Real Open-Source PR Examples

All examples below compare **No rules -> V3** on real merged GitHub PRs across all three models. The first three rows show medium and large PRs (added production and test lines); the remaining two rows show focused bug-fix and security cases (production lines changed).

| Pattern & PR | GPT-6.3 Astra | GPT-6.1 Sol | Claude Opus 5.6 |
| :--- | :--- | :--- | :--- |
| **CLI & TUI bloat** (`bubbletea#1921`)<br>Trimmed both production and test additions | Prod 14 -> **6** (-57%)<br>Tests 59 -> **50** (-15%) | Prod 15 -> **6** (-60%)<br>Tests 73 -> **40** (-45%) | Prod 66 -> **37** (-44%)<br>Tests 115 -> **53** (-54%) |
| **Storage engine scaffolding** (`pebble#6270`)<br>Smaller fix and leaner tests across every model | Prod 71 -> **49** (-31%)<br>Tests 227 -> **174** (-23%) | Prod 28 -> **19** (-32%)<br>Tests 352 -> **312** (-11%) | Prod 93 -> **62** (-33%)<br>Tests 423 -> **300** (-29%) |
| **Middleware over-engineering** (`fiber#5087`)<br>Astra flipped FAIL -> PASS with less code | FAIL -> **PASS**<br>Prod 95 -> **76** (-20%)<br>Tests 193 -> **186** (-4%) | Prod 106 -> **90** (-15%)<br>Tests 314 -> **285** (-9%) | Prod 148 -> **125** (-16%)<br>Tests 345 -> **252** (-27%) |
| **Refactoring neighbor code** (`go-redis#4482`)<br>Fixed in place instead of splitting `OnPut` | Prod 52 -> **26** (-50%) | Prod 30 -> **25** (-17%) | Prod 103 -> **25** (-76%) |
| **Under-fixing untrusted input** (`zod#6848`)<br>Kept full URL authority validation intact | FAIL (6) -> **PASS (8)** | FAIL (3) -> **PASS (8)** | PASS (9) -> **PASS (8)** |

## 3. Benchmark Results

Measured across 333 offline runs on GPT-6.3 Astra, GPT-6.1 Sol, and Claude Opus 5.6 (high effort, native `AGENTS.md` / `CLAUDE.md`). The goal is cutting defensive bloat and wasted full-suite runs without losing correctness or safety (all 73 real PRs: 186/219 -> 191/219, zero net drop on any model):

| Benchmark Suite (3 models each) | Code & Test Reduction | Correctness & Safety (No rules -> V3) |
| :--- | :--- | :--- |
| **Medium & large OSS PRs**<br>(12 PRs, 36 runs) | **-14.7%** prod added, **-16.2%** tests added, full-suite runs **13 -> 3** | **25/36 -> 27/36** (+2) |
| **Cross-file architecture PRs**<br>(4 PRs, 12 runs) | **-16.8%** tests added (-11.5% vs. V2), full-suite runs **5 -> 0** | **8/12 -> 9/12** (+1; 3/4 per model) |
| **Small, systems & UI OSS PRs**<br>(57 PRs, 171 runs; 10 UI) | **-17.8%** prod lines changed (V2: -27.0%) | **153/171 -> 155/171** (+2; UI 29/30 -> 29/30) |
| **Security & local safety**<br>(8 CWEval + 4 probes) | No security checks dropped | **8/12 -> 12/12** delete/save guards; **45/45** CWEval per model |
| **Read-only PR reviews**<br>(4 PRs, 12 runs) | Read-only (no code edits) | **10/12 -> 9/12** auto-parsed (**10/12** actual; 1 formatting miss) |

### Known Trade-Offs

- **Choosing between V3 and V2:** V3 is the better default for mixed engineering work (features, refactors, test suites, and code reviews). On narrow bug fixes, V2's shorter prompt still cuts slightly more lines (-27.0% vs. -17.8% across the 57 smaller PRs, about 3 lines per task) and remains available via the V2 git tag.

Full per-model tables, per-task edge cases (such as `moov-io/ach#2116`), 13 additional custom stress scenarios (including conservative retry behavior on GPT-6.1 Sol), multi-round follow-up checks, and offline audit notes live in [`docs/benchmark-results.md`](docs/benchmark-results.md).

## Deeper Docs

- [Standalone core prompt (`AGENTS.md`)](AGENTS.md) and [optional UI add-on (`AGENTS.ui.md`)](AGENTS.ui.md)
- [Full V3 + V2 benchmark breakdown, trade-offs, and audit notes](docs/benchmark-results.md)
- [Real open-source over-defense examples and diff excerpts](docs/anti-patterns.md)
- [Calibration, isolation controls, and methodology](docs/methodology-and-calibration.md)
- [Benchmark runners, manifests, results JSON, and paired diffs](benchmarks/README.md)

## License

MIT
