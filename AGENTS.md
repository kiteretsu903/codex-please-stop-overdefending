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
