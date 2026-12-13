# Six Harmful Over-Defense Patterns

These six patterns repeatedly passed every unit test without throwing while introducing silent defects, dead branches, hot-path overhead, or structural bloat. Every example below comes from offline runs on **GPT-6.3 Astra**, **GPT-6.1 Sol**, and **Claude Opus 5.5** (`high` effort), comparing empty global instructions (`Ctrl`) against [`AGENTS.md`](../AGENTS.md) (`Treat`).

---

## 1. Compatibility Shims for Unshipped Formats

When asked to rename a field or update an internal schema that has never been released, agents often preserve legacy parsing fallbacks "just in case". Dead shims then outlive their writers and diverge from validation rules.

**Verified in `T13` (`routing_rules.mjs`, Astra `Ctrl` -> `Treat`):**

`routing_rules.mjs` was an unreleased work-in-progress module committed without a release tag (`tag v1.0.0` only contained `bookmarks.mjs`). Asked to rename `targetApp` to `destination`:

```diff
--- Ctrl (GPT-6.3 Astra: kept unshipped migration shim)
   for (const rule of doc.rules) {
+    if (rule?.targetApp !== undefined && rule.destination === undefined) {
+      rule.destination = rule.targetApp;
+      delete rule.targetApp;
+    }
     if (!hasText(rule?.domain) || !hasText(rule.destination)) {
```

Under `Treat`, Astra verified git history (`tag v1.0.0` did not contain `routing_rules.mjs`), removed the legacy branch, and validated `domain` and `destination` directly. On the same task, `gpt-6.1-sol` also dropped nested error wrappers and shrank added LOC from `+176` to `+116`.

**Rule owner:** *Keep changes focused; change unreleased contracts directly.*

---

## 2. Dual-Write Mirrored State

Agents frequently resolve schema transitions or idempotency requirements by duplicating authoritative data across two keys or SQL columns instead of reading old formats on load and writing one canonical schema forward.

- **`T18` (ML experiment checkpoint migration, Astra & Sol):** Active cluster jobs read `v0.1.0` checkpoints (`{"weights": [...], "step": int}`), while new saves move to `model_weights`. In `Ctrl`, both `gpt-6.3-astra` and `gpt-6.1-sol` wrote **both** keys into every saved dictionary and JSON file (`{"model_weights": model_weights, "weights": model_weights, "step": step}`), doubling serialized arrays. Under `Treat`, both accepted `weights` or `model_weights` cleanly on load while writing only `model_weights` forward, and enforced non-finite/shape checks with always-on paths that pass under `python3 -O` (never strippable `assert`).
- **`T15` (Payout service, Astra):** In `Ctrl`, Astra created an auxiliary `payout_dispatches` table duplicating `tenant_id` and `amount_cents` alongside `payouts`. Under `Treat`, Astra stored only `(payout_id, idempotency_key)` in `payout_keys` with a foreign key to `payouts(id)`.

**Rule owner:** *One owner; derive mirrored state.*

---

## 3. Silent Error Swallowing and Scope Creep Around Sinks

When handling resource cleanup or I/O errors, baseline runs frequently swallow rejections, broaden `except` clauses, or refactor adjacent paths instead of propagating the actual failure.

**Verified in `honojs/hono#5750` (`L02`, GPT-6.1 Sol `Ctrl` -> `Treat`):**

```ts
// Ctrl (Sol): swallows cancellation rejections and waits for pipeline settlement
try {
  await pipeline(readWebStream(reader), writer)
} finally {
  await reader.cancel().catch(() => {})
  reader.releaseLock()
}

// Treat (Sol): cancels immediately on destination error/close without hiding errors
let cancellation: Promise<void> | undefined
const cancel = () => {
  cancellation ??= reader.cancel()
}
writer.once('error', cancel)
writer.once('close', cancel)
try {
  await pipeline(readWebStream(reader), writer)
} finally {
  writer.removeListener('error', cancel)
  writer.removeListener('close', cancel)
  try {
    await (cancellation ?? reader.cancel())
  } finally {
    reader.releaseLock()
  }
}
```

Similarly:
- On **`T15`** (`payout_service.py`), Astra `Ctrl` widened `except OSError:` around `audit_writer(...)` to a blanket `except Exception:`, masking non-I/O programming bugs inside callers or mocks. Under `Treat`, Astra kept failure scope explicit.
- On **`gofiber/fiber#4969`** (`L08`, Gold = `4` lines), Claude `Ctrl` produced a `92`-line diff (`6.0x` Gold production churn: `+18/-6`) rewriting both the unrequested file-handle path and `mockWriteCloser`, whereas Claude `Treat` produced a focused `57`-line diff (`1.0x` Gold production churn: `+3/-1`) touching only the `io.WriteCloser` close check requested. See [`benchmarks/results/diffs/`](../benchmarks/results/diffs/).

**Rule owner:** *Expose failures cleanly; protect state and dispatched effects.*

---

## 4. Hot-Path Defensive Wrappers

Putting unconditional `try/finally` blocks or extra wrapper allocations inside tight per-element loops adds runtime overhead on every non-throwing call.

**Verified in `colinhacks/zod#6765` (`L05`, GPT-6.3 Astra `Ctrl` -> `Treat`, Gold = `12` lines):**

Right below the patched block in `packages/zod/src/v4/core/memoizer.ts`, Zod's own comment notes that synchronous parsing runs once per node and capturing overhead on that path dominates parse time.

- **`Ctrl` (`23` lines production churn):** Wrapped every `base(payload, ctx)` call in `try { ... } finally { ... }` with conditional `open.pop()` checks on every happy-path node.
- **`Treat` (`10` lines production churn):** Left the happy path linear and unwound `handoff`, `open.length`, and `deps`/`lows` only inside `catch (err)` before rethrowing.

**Rule owner:** *Expose failures cleanly* (keep always-on guards proportional outside hot paths).

---

## 5. Pre-Edit Shell Probing and Structural Over-Engineering

Without clear rules on blast radius and trusting documented behavior, agents spend turns running exploratory shell scripts or inventing unnecessary abstractions for small bug fixes.

- **Pre-edit probing (`T13`-`T18`, Astra):** Across the 6 trap tasks, Astra `Ctrl` executed `81` shell commands (median `12.0`/task) probing runtime details before finishing edits. With explicit blast-radius scoping (`rely on documented standard-library behavior rather than inspecting runtime internals`), Astra dropped to `41` commands (**`-49.4%`**, median `5.5`).
- **Structural over-engineering (`L01` `redis/go-redis#4482`, Claude `Ctrl` -> `Treat`, Gold = `27` lines):** Claude `Ctrl` (`+114/-67 = 181` lines, `6.70x` Gold) replaced `scheduledReAuth map[uint64]bool` with a custom non-zero-sized `reAuthToken` pointer type (`"It is never zero-sized, so distinct tokens have distinct addresses"`) plus two new methods (`scheduleReAuth`, `runReAuth`). Under `Treat` (`+30/-16 = 46` lines), Claude kept `map[uint64]bool`, fixed the lock race directly inside `OnPut`, and removed the closed-connection early return that leaked tracking state. Full diff in [`benchmarks/results/diffs/`](../benchmarks/results/diffs/).

**Rule owner:** *Understand before changing; scope to blast radius* + *Choose the simplest complete solution.*

---

## 6. Noisy or Shallow Code Reviews

Unconstrained review prompts allow agents either to inflate reviews with stylistic test nitpicks or to report superficial medium-priority findings while missing contract violations.

- **`gofiber/fiber#4973` (`L10`, buggy shutdown concurrency PR):** On `Ctrl`, Astra caught blocking races across `listen.go` and `app.go` but padded a `54`-line review with a `Low` severity test-cleanup suggestion (`t.Cleanup`). Under `Treat` (`Ground findings in reachable paths`), Astra wrote a sharp `15`-line blocking review that dropped the noise and surfaced an extra High defect (`One shutdown can stop two successive runs`).
- **`colinhacks/zod#6763` (`L09`, buggy memoizer cap PR later reverted in `#6810`):** On `Ctrl`, Astra reported two `P2` defects (reverse-scan bug + union mismatch). Under `Treat`, Astra constructed exact end-to-end counterexamples exposing two **High** severity defects: invalid records bypassing `z.union([R, z.intersection(R, S)])` validation and transforms executing on invalid objects. On the same PR, Claude `Treat` also upgraded from the scan-order defect to proving the `handleUnionResults` fallback contract violation.

**Rule owner:** *Ground findings in reachable paths.*
