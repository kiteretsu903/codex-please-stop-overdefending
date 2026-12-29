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
