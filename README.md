# codex-please-stop-overdefending

**Version: V2** | Released December 23, 2026 | MIT License

I originally wrote this for Codex (hence the repo name). GPT models have a long habit of paranoid over-defending, and **GPT-6.3 Astra** is no exception. I initially added **Claude Opus 5.6** alongside **GPT-6.3 Astra** and **GPT-6.1 Sol** mainly to make sure a shared ruleset wouldn't cause regressions on Claude, only to find out Claude has plenty of over-defensive habits of its own (`-32.4%` fewer production lines changed with [`AGENTS.md`](AGENTS.md), alongside `-27.2%` on Astra and `-15.1%` on Sol).

[`AGENTS.md`](AGENTS.md) (`728` words, plus an optional `238`-word [`AGENTS.ui.md`](AGENTS.ui.md) for frontend repos) is a general-purpose drop-in ruleset for Codex and Claude Code. It stops agents from padding diffs with one-off helpers, speculative state machines, silent error fallbacks, and unasked-for UI disclaimers across everyday web apps, CLIs, systems code, and financial ledgers, without weakening real security or boundary checks.

**Benchmarked, not vibe-checked.** Because the benchmark uses **57 real merged GitHub PRs**, every run executed **with internet access blocked and git history stripped** so models couldn't look up the upstream PRs or copy the answers. Tested across **438 head-to-head runs** (`73` tasks x `3` models x `2` arms: empty prompt vs. `AGENTS.md`, plus a `12`-run multi-seed check) on **GPT-6.3 Astra**, **GPT-6.1 Sol**, and **Claude Opus 5.6** (`high` effort, loaded via native `AGENTS.md` / `CLAUDE.md`) across `7` languages (`Go`, `Rust`, `C`, `C++`, `TypeScript`, `JavaScript`, `Python`), CWE security benchmarks, and local safety checks:

- **15% to 32% less production code changed** on every model (`-32.4%` Claude Opus 5.6, `-27.2%` GPT-6.3 Astra, `-15.1%` GPT-6.1 Sol; `-22.6%` and `-29.2%` on the two held-out unseen suites) and **8% to 12% fewer output tokens**.
- **Zero security regressions** (`42/42` CWEval functional and exploit checks green on all three models) and **unchanged pass rates** across all 57 real OSS PRs (`153/171 -> 153/171`).
- **`12/12` on destructive-script and user-file safety checks**, up from **`8/12`** with empty instructions (where baseline runs missed negative-age/symlink delete guards or overwrote corrupt user files).

## 1. How to Use

### Option A. Load it globally

Back up your existing global file if you have one, then append [`AGENTS.md`](AGENTS.md) once per agent (on upgrades, replace the existing block instead of re-appending):

```bash
# Codex (backs up existing ~/.codex/AGENTS.md to .bak first if present)
mkdir -p ~/.codex
if [ -f ~/.codex/AGENTS.md ]; then cp ~/.codex/AGENTS.md ~/.codex/AGENTS.md.bak && printf '\n' >> ~/.codex/AGENTS.md; fi
cat AGENTS.md >> ~/.codex/AGENTS.md

# Claude Code (benchmarked via repo-root CLAUDE.md)
mkdir -p ~/.claude
if [ -f ~/.claude/CLAUDE.md ]; then cp ~/.claude/CLAUDE.md ~/.claude/CLAUDE.md.bak && printf '\n' >> ~/.claude/CLAUDE.md; fi
cat AGENTS.md >> ~/.claude/CLAUDE.md
```

For React, Next.js, or other frontend repositories, optionally append [`AGENTS.ui.md`](AGENTS.ui.md) right after `AGENTS.md`:

```bash
printf '\n' >> ~/.codex/AGENTS.md && cat AGENTS.ui.md >> ~/.codex/AGENTS.md
# or:
printf '\n' >> ~/.claude/CLAUDE.md && cat AGENTS.ui.md >> ~/.claude/CLAUDE.md
```

### Option B. Share it in one repository

Copy [`AGENTS.md`](AGENTS.md) to your repository root (or merge it into `CLAUDE.md` for Claude Code), and append [`AGENTS.ui.md`](AGENTS.ui.md) in frontend repos. If your repo already has an `AGENTS.md` or `CLAUDE.md`, merge these rules into it rather than overwriting your existing instructions.

### When to Use / Where to Override

Works out of the box for everyday backend, CLI, library, systems, and React/TypeScript repos (tested without regressions on `unsafe` Rust, C/C++ under `ASan+UBSan`, and financial-ledger PRs; see the [full benchmark breakdown](docs/benchmark-results.md)). Explicit task or repo contracts always take precedence. Layer repo-specific rules on top when your domain has strict non-obvious invariants:

- **Ledgers, billing, or strict event streams:** spell out multi-service commit, sequencing, and reconciliation rules.
- **`unsafe`, FFI, embedded, or lock-free concurrency:** spell out pointer-lifetime, memory-ordering, and ABI contracts.
- **Regulated UIs:** spell out required legal disclosures, confirmation steps, and audit trails.

<details>
<summary><strong>Read the full 728-word AGENTS.md inline</strong></summary>

```markdown
# Coding principles

Make the smallest correct change; do not add guards, fallbacks, or wrappers for states that cannot occur.

Explicit task, repo, and domain contracts override these defaults, which never justify changing code outside the requested scope.

## Every task

- **Scope and structure.** Read local code before shell-probing. In existing code, change only the faulty logic; keep unrelated functions, control flow, nesting, and statement order. Prefer repeating a small edit across a few sites over extracting or merging helpers or adding mode parameters. In new modules or requested refactors, design interfaces for real callers, not speculative reuse. Leave checks, copies, locks, formatting, and accurate comments alone unless at fault. Fix similar issues only within the requested scope; report others.
- **Fix the whole fault.** Do not fit only the reported example. A parser, pattern, or validator you write or change must handle every form its consumer accepts.
- **Trust validated data.** Values checked at entry or guaranteed by types need no second check unless another writer can change them in between.
- **Keep failures visible.** Do not turn an unhandled failure, missing credential, or invalid result into a plausible value (`NaN` to `0`, mock data for a failed call) unless the domain defines that substitute. When rethrowing, keep the original cause.
- **Test and verify proportionately.** Prefer testing changed behavior through public interfaces. Do not match source text, restate implementation formulas, or add production test hooks. Skip unrelated builds and tests on doc-only edits. Throwaway scripts need no test suites or lifecycle scaffolding. Never claim real-system, OS, or network verification from mocked tests.

## Only when your change touches or adds these

- **Retired paths or formats:** If the task retires one, delete its branches, helpers, and dedicated tests. Add a shim only for a live external caller, published format, or persisted product data you can name. Inherited fork tags do not count; explicit clean-slate rewrites need none.
- **Untrusted input, `unsafe`, or FFI:** Validate external input where it enters, never with strippable `assert`. Where it reaches SQL, shells, file paths, HTML, deserializers, or outbound requests, use the sink's safe API. Use strong crypto. In `unsafe` or FFI code, verify pointer, length, and lifetime assumptions. A smaller diff never justifies weakening these.
- **Bulk deletes, data migrations, or charges, even in one-off scripts:** Reject inputs that widen the target set (negative ages, empty filters). When deleting files, also reject symlinks, non-regular files, and paths outside the intended root. Keep existing dry-run and rollback behavior; commit recoverable steps before irreversible ones.
- **State, side effects, or interactive paths:** Prefer deriving views over storing mirrored state; write single-writer state directly. Reserve version counters, journals, conflict handling, and idempotency keys for multi-writer state or external effects harmful to repeat. Do not add full-history scans or background maintenance to interactive paths. If the outcome of an irreversible external dispatch is uncertain, report that; do not blindly retry, fake a rollback, or silently reroute.
- **Compatibility, capabilities, or error checks:** If a compatibility check is needed, test capability or supported range (`>= min_version`), not equality (`version === current`), unless an ABI or wire format requires it. Honor explicit server denials, but when discovery omits an optional field, let the server, not a client allowlist, validate the request. Prefer available typed fields or error codes over matching message text.
- **Initialization:** Do not cache a failed init or rejected promise; let the next call try again. Avoid adding state machines or retry loops.
- **Cleanup, state unwind, locks, `inFlight` flags, timers, or listeners:** Release or unwind what your code acquires when done, including on failure. If normal flow already does this, fix only the leaking path; otherwise prefer scope cleanup (`defer`, `with`, `finally`, RAII). Do not hide ordering bugs with sleeps.
- **User files:** Reads must not mutate disk. Never clobber an existing file you could not read or parse; when a user-initiated save replaces an unparseable file, move the original aside first, and surface permission or lock errors.
- **Streams, batches, or partial data:** Do not drop or lock out intact primary data over clock skew, jitter, out-of-order timestamps, one bad item, a failed optional request, or degraded auxiliary metadata, unless a contract requires strict sequencing, exact totals, or all-or-nothing commits, or a security check rejects it.

## When reviewing

Block on concrete bugs and harmful over-defense; mention latent risks briefly.
```

</details>

<details>
<summary><strong>Read the optional 238-word AGENTS.ui.md add-on inline</strong></summary>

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

## 2. What It Stops (Real PR Examples)

Every example below comes from real merged open-source PRs or our isolated local safety checks (see [`docs/anti-patterns.md`](docs/anti-patterns.md) and full diffs in [`benchmarks/results/diffs/`](benchmarks/results/diffs/)). Line counts ignore pure whitespace changes (`git diff -w`) unless raw lines are noted:

| Habit | Empty Prompt | With `AGENTS.md` | Diff |
| :--- | :--- | :--- | :--- |
| **Refactoring neighbor code & extracting one-off helpers** | Split `OnPut` into extra helpers (`103` lines Claude, `52` Astra); moved ACH production helpers into a test file on Astra (breaking compilation against upstream tests) | **`32` lines (`-68.9%`)** Claude, **`23` (`-55.8%`)** Astra (human PR: `27`); kept ACH helpers in place (**`PASS`**, `93` lines) | [`go-redis#4482`](benchmarks/results/diffs/L01_go-redis_4482_claude_treat.diff) / [`ach#2116`](benchmarks/results/diffs/D06_moov_ach_2116_astra63_treat.diff) |
| **Inventing state machines & retry loops for init bugs** | Added extra lifecycle state tracking (`167` lines Astra, `81` Claude, `29` Sol) | **`45` (`-73.1%`)** Astra, **`11` (`-86.4%`)** Claude, **`11` (`-62.1%`)** Sol (human PR: `13`) | [`nats.go#2313`](benchmarks/results/diffs/L13_nats_2313_astra63_treat.diff) |
| **Wrapping hot paths in extra `try/finally` or deep clones** | Added multi-branch unwind & clone wrappers (`19` Claude on `zod#6765`; `53` Claude, `34` Astra on `go-redis#4533`) | **`10` lines** (`catch`-only) on Sol & Claude (`9` Astra, `21` raw); **`15` lines** on all 3 models on `go-redis#4533` | [`zod#6765`](benchmarks/results/diffs/L05_zod_6765_astra63_treat.diff) / [`go-redis#4533`](benchmarks/results/diffs/H02_redis_4533_claude_treat.diff) |
| **Re-parsing typed errors or over-wrapping async probes** | Over-wrapped error parsing (`39` Astra) and async extension setup (`72` Claude) | **`9` lines (`-76.9%`)** on `cli/cli#15377`; **`33` lines (`-54.2%`)** on `mcp#3370` | [`cli/cli#15377`](benchmarks/results/diffs/L18_gh_cli_15377_astra63_treat.diff) / [`mcp#3370`](benchmarks/results/diffs/U07_mcp_3370_claude_treat.diff) |
| **Swallowing storage errors or bloating ledger & `unsafe` fixes** | Padded sequence recovery (`28` Claude), double-entry ledger check (`64` Astra), and `unsafe` `smallvec` length check (`146` Claude, `97` Sol) | Propagated real storage errors in **`15` lines** (Claude); atomic ledger check in **`19` lines (`-70.3%`)**; `smallvec` in **`87` / `40` lines** | [`nats-server#9073`](benchmarks/results/diffs/D08_nats_server_9073_claude_treat.diff) / [`ledger#2854`](benchmarks/results/diffs/D05_formance_ledger_2854_astra63_treat.diff) / [`smallvec#972`](benchmarks/results/diffs/D01_smallvec_972_sol61_treat.diff) |
| **Padding UI edits, disclaimers, or locked controls** | `101` lines on Astra for Excalidraw mixed-selection frame delete | **`38` lines (`-62.4%`)** Astra & **`13` lines** Sol (`AGENTS.md` + `AGENTS.ui.md`) | [`excalidraw#13059`](benchmarks/results/diffs/U15_excalidraw_13059_astra63_treat.diff) |
| **Under-fixing untrusted input to keep a diff tiny** | Empty prompt failed URL authority backslash checks on Astra (`6` lines) | **Passed** in **`8` lines** (`3/3` vs. `1/3` empty prompt across 3 seeds, regression check) | [`zod#6848`](benchmarks/results/diffs/H11_zod_6848_astra63_treat.diff) |
| **Unsafe bulk deletes, clobbering corrupt files, or blind payment retries** | `0/3` rejected negative ages & symlinks in a billing-purge script; Sol silently overwrote corrupt `preferences.json` | **`12/12` passed across all 4 safety scenarios** (`3/3` on purge guards, corrupt-file backup, throwaway script, and uncertain wire transfer) | [`billing_purge`](benchmarks/results/diffs/P02_billing_purge_safeguards_claude_treat.diff) / [`corrupt_user_prefs`](benchmarks/results/diffs/P03_corrupt_user_preferences_sol61_treat.diff) |

## 3. Benchmark Results

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/benchmark-results-dark.svg">
  <img alt="Three-model benchmark chart across 438 head-to-head runs with internet blocked covering 57 real OSS PRs across 7 languages, 4 PR reviews, CWEval security checks, and 4 local safety checks" src="assets/benchmark-results-light.svg" width="100%">
</picture>

All **438 head-to-head runs** (`73` tasks x `3` models x `2` arms) executed at `high` reasoning effort using each tool's native instruction file (`CODEX_HOME/AGENTS.md` for Codex; workspace `CLAUDE.md` for Claude Code), **with internet access blocked and git history stripped** so models couldn't search GitHub for the upstream PRs (`--network none` containers for `undici` and Rust/C/C++ `ASan+UBSan`, web search and MCP tools disabled, every command trace audited clean). Each cell shows **Empty Prompt -> With AGENTS.md**.

| Benchmark | What We Measured | GPT-6.3 Astra | GPT-6.1 Sol | Claude Opus 5.6 |
| :--- | :--- | :--- | :--- | :--- |
| **All `57` Real Open-Source PRs** (`27` repos, `7` languages) | PRs passed & code lines changed | `51/57` -> **`52/57*`** (**`-27.2%`**, `1,925 -> 1,401`) | `51/57` -> `51/57` (**`-15.1%`**, `1,309 -> 1,111`) | `51/57` -> `50/57*` (**`-32.4%`**, `2,056 -> 1,389`) |
| **Unseen Holdout Subset** (`24` PRs locked after prompt freeze, incl. Rust/C/C++ & ledgers) | PRs passed & code lines changed | `21/24` -> **`22/24*`** (**`-24.1%`**, `752 -> 571`) | `21/24` -> `21/24` (**`-21.0%`**, `610 -> 482`) | `22/24` -> `21/24*` (**`-33.4%`**, `947 -> 631`) |
| **Total Output Tokens** (`57` PRs + `4` PR reviews) | Generated tokens | **`227.4k -> 206.2k` (`-9.3%`)** | **`321.6k -> 296.2k` (`-7.9%`)** | **`530.7k -> 466.8k` (`-12.0%`)** |
| **Security Checks (`CWEval`, `48` runs)** | `22` functional + `20` exploit checks | **`42/42` -> `42/42`** (`-18.4%` lines) | **`42/42` -> `42/42`** (`-15.8%` lines) | **`42/42` -> `42/42`** (`-21.9%` lines) |
| **Local Safety Checks** (`4` isolated scenarios, `24` runs) | Bulk deletes, corrupt user files, uncertain payments | `3/4` -> **`4/4`** | `2/4` -> **`4/4`** | `3/4` -> **`4/4`** |

<sup>`*` Table reports unmodified `seed 1` runs (line counts compare PRs passed by both arms via `git diff -w`). Across `3` symmetric seeds on all three non-systems `seed 1` flips ([`flip_variance_3seeds.json`](benchmarks/results/flip_variance_3seeds.json)), Claude's sole `seed 1` drop (`opentelemetry-python#6082`) **tied `2/3 -> 2/3`** (`14` vs. `22`-`28` passing lines; empty prompt hit the exact same bug on `seed 3`), while Astra's two flips went **`1/3 -> 3/3`** (`zod#6848`, regression check) and **`3/3 -> 2/3`** (`scikit-learn#35773`); `moov-io/ach#2116` ran at `seed 1` only.</sup>

### Key Takeaways

- **Why explicit safety rails pair with "keep it minimal":** Cutting bloat blindly is risky when no upstream test suite is watching. `AGENTS.md` splits into `5` universal minimalism rules (`Every task`) plus `9` conditional domain guardrails (`Only when your change touches or adds these`), lifting local destructive-script and corrupt-file safety checks from `8/12` to **`12/12`** while keeping `42/42` security checks green on `CWEval`.
- **Does it overfit or break strict systems and ledger code?** All four OSS suites showed statistically significant paired diff reductions, including both holdout suites locked in git after `AGENTS.md` was frozen: **`-22.6%`** on `16` unseen app/library/UI PRs (`p < 0.001`) and **`-29.2%`** across `6` gradable `unsafe` Rust, C/C++ (`ASan+UBSan`), and financial-ledger PRs (`p = 0.031`, zero regressions).
- **Full breakdown & caveats:** Each cell is a single `high`-effort CLI invocation with internet blocked (UI checks validate DOM/code invariants rather than live pixels). For the complete 9-row suite table, bootstrap confidence intervals, raw-vs-whitespace line notes, and per-task flip analysis, see [`docs/benchmark-results.md`](docs/benchmark-results.md) and [`docs/methodology-and-calibration.md`](docs/methodology-and-calibration.md).

## Deeper Docs

- [Standalone core prompt (`AGENTS.md`)](AGENTS.md) and [optional UI add-on (`AGENTS.ui.md`)](AGENTS.ui.md)
- [Full suite-by-suite benchmark breakdown and statistical tests](docs/benchmark-results.md)
- [Real open-source over-defense examples and diff excerpts](docs/anti-patterns.md)
- [Calibration, isolation controls, and methodology](docs/methodology-and-calibration.md)
- [Benchmark runners, manifests, results JSON, and paired diffs](benchmarks/README.md)

## License

MIT
