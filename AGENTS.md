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
