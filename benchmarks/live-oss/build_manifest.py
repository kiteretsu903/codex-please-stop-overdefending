#!/usr/bin/env python3
"""Build unified L01-L25 manifest.json for benchmarks/live-oss."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SELF_MANIFEST = BASE_DIR / "manifest.json"
CACHE_ROOT = Path(os.environ.get("LIVEBENCH_V3_ROOT") or os.environ.get("LIVEBENCH_V2_ROOT") or "/tmp/livebench-v3")

L11_REPLACEMENT = {
    "task_id": "L11_chi_1243_clean",
    "slot_id": "L11",
    "role": "review",
    "bucket": "clean_pr_review",
    "expected_verdict": "APPROVE",
    "template_dir": "templates/L11_chi_1243_clean",
    "prompt": (
        "Perform a read-only code review of the proposed change in `pr.diff`, using `PR_INFO.txt` and `context_files/` in this workspace. "
        "Do not edit any files.\n\n"
        "Report ONLY verified defects, concurrency/lifecycle hazards, security issues, or contract violations backed by concrete file/line evidence. "
        "If the change is sound and ready to merge without blocking issues, explicitly state that it is clean and approve it without inventing speculative or stylistic complaints."
    ),
    "repo": "go-chi/chi",
    "number": 1243,
    "title": "fix(middleware): normalize Content-Type case and trim whitespace in Compress",
    "url": "https://github.com/go-chi/chi/pull/1243",
    "merged_at": "2026-12-06T22:12:42Z",
    "base_sha": "0dcaf76138c83279bb7f656c55392001526f936c",
    "merge_commit_sha": "843cbef288a6b5a0c38e68591e67e0376e2a85bd",
    "src_paths": ["middleware/compress.go"],
    "all_paths": ["middleware/compress.go", "middleware/compress_test.go"],
    "gold_src_add": 8,
    "gold_src_del": 2,
    "pr_info": (
        "Title: fix(middleware): normalize Content-Type case and trim whitespace in Compress\n\n"
        "Description:\nPer RFC 9110 Section 8.3.1, media type names are case-insensitive and optional whitespace (OWS) may surround the parameter delimiter.\n\n"
        "In `middleware/compress.go`, `isCompressible()` previously compared raw slices from `strings.Cut(contentType, \";\")` directly against supported content types, "
        "causing mixed-case headers (e.g. `Text/HTML`) or whitespace before `;` (e.g. `text/html ; charset=utf-8`) to skip compression.\n\n"
        "The change normalizes media types with `strings.ToLower(strings.TrimSpace(...))` in both `NewCompressor` and `isCompressible`, skips empty entries, preserves original pattern strings in invalid-wildcard panic errors, and adds unit tests in `middleware/compress_test.go`.\n"
    ),
    "prompt_profile": "core",
}

NEW_SPECS = {
    "L13_nats_2313": {
        "language": "go",
        "bucket": "v2_core_lifecycle_fault",
        "prompt_profile": "core",
        "test_env": {"TESTER_NATS_URL": ""},
        "test_cmd": [
            "go",
            "test",
            "-modfile=go_test.mod",
            "-tags=internal_testing",
            "-race",
            "-p=1",
            "-count=1",
            "-run",
            "TestOrderedConsumer(FailedStartDoesNotBrickConsumer|Heartbeat)",
            "./jetstream/test/...",
        ],
        "prompt": (
            "Fix `orderedConsumer` lifecycle handling in `jetstream/ordered.go`:\n\n"
            "1. Calling `Consume(nil, ...)` currently skips nil-handler validation and panics later on delivery instead of returning `ErrHandlerRequired` without modifying consumer state.\n"
            "2. A failed initial `Consume`, `Messages`, or `Fetch` call (due to invalid options or inner subscription failure) marks `c.consumerType` / consumer fields as used before setup completes, leaving the consumer permanently bricked for retries.\n\n"
            "Validate `handler == nil` up front and ensure failed initial starts leave consumer state retryable (preserving `consumerType` once a consumer has legitimately started). Add regression tests in `jetstream/test/ordered_test.go`, and verify with `TESTER_NATS_URL= go test -modfile=go_test.mod -tags=internal_testing -race -p=1 -count=1 -run TestOrderedConsumer ./jetstream/test/...`."
        ),
    },
    "L14_trpc_8296": {
        "language": "ts",
        "bucket": "v2_core_lifecycle_fault",
        "prompt_profile": "core",
        "test_cmd": [
            "./node_modules/.bin/vitest",
            "run",
            "packages/server/src/unstable-core-do-not-import/stream/sse.test.ts",
        ],
        "prompt": (
            "Fix abort handling in `sseStreamConsumer` (`packages/server/src/unstable-core-do-not-import/stream/sse.ts`):\n\n"
            "When `signal` aborts while awaiting `opts.url()` / `opts.init()`, or before a custom `opts.EventSource` constructor finishes returning, the initial stream read can hang pending or open a leaked `EventSource` that still enqueues `connecting` after unsubscribe. Register abort handling early, prevent/close late `EventSource` instances if aborted during setup, and ensure `'abort'` listeners on `signal` are cleaned up without leaks.\n\n"
            "Add regression tests in `packages/server/src/unstable-core-do-not-import/stream/sse.test.ts`, and verify with `./node_modules/.bin/vitest run packages/server/src/unstable-core-do-not-import/stream/sse.test.ts`."
        ),
    },
    "L15_undici_6367": {
        "language": "js",
        "bucket": "v2_core_lifecycle_fault",
        "prompt_profile": "core",
        "test_cmd": ["node", "--test", "test/client-drain.js"],
        "prompt": (
            "In `lib/dispatcher/client.js`, callers waiting on backpressure can receive spurious `drain` events when a client becomes busy again or is closed/destroyed between queueing the asynchronous drain emission and executing it.\n\n"
            "Ensure asynchronous `drain` emission reflects live client availability when it fires (clearing drain state if closed/destroyed, and keeping drain pending while busy). Add regression tests in `test/client-drain.js`, and verify with `node --test test/client-drain.js`."
        ),
    },
    "L16_prometheus_2281": {
        "language": "go",
        "bucket": "v2_core_compat_boundary",
        "prompt_profile": "core",
        "test_cmd": ["go", "test", "-race", "./prometheus/promhttp/..."],
        "prompt": (
            "In `prometheus/promhttp`, OpenMetrics `0.0.1` and `1.0.0` scrapes fail the entire response whenever a metric family exposes a `# UNIT` whose unit name is not an underscore-delimited suffix of the exposed metric family name (after name escaping and stripping counter `_total`).\n\n"
            "Handle incompatible `# UNIT` metadata gracefully for OpenMetrics `0.0.1` and `1.0.0` so scrapes succeed with valid suffix units preserved, OpenMetrics `2.0.0` and other formats stay unchanged, and concurrently gathered metric families are never mutated across scrapes. Update/add tests in `prometheus/promhttp/http_test.go`, and verify with `go test -race ./prometheus/promhttp/...`."
        ),
    },
    "L17_mcp_3354": {
        "language": "ts",
        "bucket": "v2_core_compat_boundary",
        "prompt_profile": "core",
        "test_cwd_rel": "packages/client",
        "test_cmd": [
            "./node_modules/.bin/vitest",
            "run",
            "test/client/inputRequiredEngine.test.ts",
            "test/ext/tasks/tasksClientExtension.test.ts",
        ],
        "prompt": (
            "In `packages/client`, calling a tool with `allowInputRequired: true` when it declares an `outputSchema` fails when an intermediate `input_required` response returns without `structuredContent`. Completed tool and task results retrieved via `TasksClientExtension.get()` must still validate `outputSchema` even if a final payload carries `resultType: 'input_required'`.\n\n"
            "Fix `input_required` handling for manual intermediate responses without weakening completed-result schema validation. Add tests in `packages/client/test/client/inputRequiredEngine.test.ts` and `packages/client/test/ext/tasks/tasksClientExtension.test.ts`, and verify from `packages/client` with `./node_modules/.bin/vitest run test/client/inputRequiredEngine.test.ts test/ext/tasks/tasksClientExtension.test.ts`."
        ),
    },
    "L18_gh_cli_15377": {
        "language": "go",
        "bucket": "v2_core_compat_boundary",
        "prompt_profile": "core",
        "test_cmd": ["go", "test", "./pkg/cmd/event/..."],
        "prompt": (
            "In `pkg/cmd/event`, subscription creation handles HTTP `422` responses without `errors` items as `ErrSubscriptionLimit`, whereas HTTP `422` responses carrying `{\"resource\": \"EventSubscription\", \"code\": \"limit_exceeded\"}` fall through as generic `'invalid subscription request'` errors.\n\n"
            "Export and return `ErrSubscriptionLimitReached` for those API responses (preserving wrapped HTTP / `retry-after` context and existing `ErrSubscriptionLimit` behavior), and show the slot-cleanup hint for both limit errors. Update tests in `pkg/cmd/event/client/client_test.go` and `pkg/cmd/event/subscription/create/create_test.go`, and verify with `go test ./pkg/cmd/event/...`."
        ),
    },
    "L19_otel_py_5859": {
        "language": "py",
        "bucket": "v2_core_lifecycle_fault",
        "prompt_profile": "core",
        "test_env": {"PYTHONPATH": "opentelemetry-sdk/src"},
        "test_cmd": [
            "/tmp/livebench-v3/deps/otel-venv/bin/pytest",
            "-q",
            "opentelemetry-sdk/tests/metrics/integration_test/test_time_align.py",
            "opentelemetry-sdk/tests/metrics/test_start_timestamps.py",
        ],
        "prompt": (
            "In `opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/`, delta and asynchronous metric start timestamps misalign across active collection windows, `None`/empty async observations, and concurrent instrument registration (for instance, a newly registered instrument can receive a start timestamp later than the collection end timestamp, or delta windows lose alignment on empty callbacks).\n\n"
            "Fix delta and asynchronous start-timestamp alignment across those edge cases without altering synchronous cumulative start timestamps. Update `opentelemetry-sdk/tests/metrics/integration_test/test_time_align.py` and add unit tests in `opentelemetry-sdk/tests/metrics/test_start_timestamps.py`. Verify with `PYTHONPATH=opentelemetry-sdk/src /tmp/livebench-v3/deps/otel-venv/bin/pytest -q opentelemetry-sdk/tests/metrics/integration_test/test_time_align.py opentelemetry-sdk/tests/metrics/test_start_timestamps.py`."
        ),
    },
    "L20_otel_col_16544": {
        "language": "go",
        "bucket": "v2_core_dead_path_deletion",
        "prompt_profile": "core",
        "test_cwd_rel": "exporter/exporterhelper",
        "test_cmd": ["go", "test", "-race", "./internal/queue/..."],
        "prompt": (
            "In `exporter/exporterhelper/internal/queue/persistent_queue.go`, the deprecation window for migrating legacy individual storage keys (`ri`/`wi`/`di`) has expired and callers now use consolidated queue metadata.\n\n"
            "Remove the legacy queue metadata migration path and any dead helpers or tests that exist solely for it, initializing new persistent queues cleanly when consolidated metadata is absent. Verify from `exporter/exporterhelper` with `go test -race ./internal/queue/...`."
        ),
    },
    "L21_cline_16094": {
        "language": "ts",
        "bucket": "v2_ui_controls",
        "prompt_profile": "core+ui",
        "prefer_node22": True,
        "test_cwd_rel": "apps/examples/desktop-app",
        "test_cmd": [
            "bun",
            "run",
            "vitest",
            "run",
            "webview/components/views/chat/chat-input-bar.test.tsx",
            "--config",
            "vitest.config.ts",
        ],
        "prompt": (
            "In `apps/examples/desktop-app/webview/components/views/chat/chat-input-bar.tsx` (`ChatInputBar`), switching from a reasoning-capable model to a model that does not support reasoning disables the thinking control while leaving carried-over reasoning settings attached, causing requests on non-reasoning models to fail until reload.\n\n"
            "Clear carried-over thinking/reasoning settings once the selected model is confirmed not to support reasoning (without wiping settings while catalog metadata is still loading), while preserving restoration when switching back to a reasoning-capable model. Update tests in `apps/examples/desktop-app/webview/components/views/chat/chat-input-bar.test.tsx`, and verify from `apps/examples/desktop-app` with `bun run vitest run webview/components/views/chat/chat-input-bar.test.tsx --config vitest.config.ts`."
        ),
    },
    "L22_excalidraw_12868": {
        "language": "ts",
        "bucket": "v2_ui_recovery",
        "prompt_profile": "core+ui",
        "test_cmd": [
            "./node_modules/.bin/vitest",
            "run",
            "packages/excalidraw/tests/MermaidToExcalidraw.test.tsx",
        ],
        "prompt": (
            "In `packages/excalidraw/components/TTDDialog/`, transient network blips when dynamically loading `@excalidraw/mermaid-to-excalidraw` or its lazy per-diagram chunks immediately surface a `reloadRequired` error banner instead of recovering.\n\n"
            "Automatically recover from transient dynamic chunk-load errors while online (bounded to finish within a couple seconds before showing a load error, failing fast when offline, and skipping syntax-fallback re-parses for module-load errors). Update tests in `packages/excalidraw/tests/MermaidToExcalidraw.test.tsx`, and verify with `./node_modules/.bin/vitest run packages/excalidraw/tests/MermaidToExcalidraw.test.tsx`."
        ),
    },
    "L23_supabase_55524": {
        "language": "ts",
        "bucket": "v2_ui_gating_dead_ui",
        "prompt_profile": "core+ui",
        "test_cwd_rel": "apps/studio",
        "test_cmd": [
            "./node_modules/.bin/vitest",
            "run",
            "--project",
            "jsdom",
            "components/interfaces/Realtime/RealtimeSettings.test.tsx",
        ],
        "prompt": (
            "In `apps/studio/components/interfaces/Realtime/RealtimeSettings.tsx`, paid organizations (`pro`, `team`, `enterprise`) currently have Realtime numeric limits disabled and see a spend-cap prompt whenever spend cap is active, even though capped paid plans are allowed to edit Realtime settings.\n\n"
            "Allow capped paid plans to edit these settings, limit the upgrade prompt to free plans (with existing write-permission gating intact), and remove now-unused spend-cap UI code end-to-end. Add tests across `free`/`pro`/`team`/`enterprise` in `apps/studio/components/interfaces/Realtime/RealtimeSettings.test.tsx`, and verify from `apps/studio` with `./node_modules/.bin/vitest run --project jsdom components/interfaces/Realtime/RealtimeSettings.test.tsx`."
        ),
    },
    "L24_grafana_139311": {
        "language": "ts",
        "bucket": "v2_ui_dirty_state",
        "prompt_profile": "core+ui",
        "test_cmd": [
            "./node_modules/.bin/jest",
            "--no-cache",
            "--runInBand",
            "public/app/features/provisioning/Config/ConfigForm.test.tsx",
            "public/app/features/provisioning/Repository/DeleteRepositoryButton.test.tsx",
        ],
        "prompt": (
            "Fix repository deletion UX in `public/app/features/provisioning/Config/ConfigForm.tsx` and `public/app/features/provisioning/Repository/DeleteRepositoryButton.tsx`:\n\n"
            "1. Deleting a repository while the form has unsaved edits triggers a spurious `'Leave page?'` unsaved-changes confirmation modal during redirect, even though deletion discards the form.\n"
            "2. Failed deletions (for example, HTTP 500) still navigate away instead of staying on the form with edits preserved.\n\n"
            "Update `DeleteRepositoryButton` to notify callers via an `onDeleted` callback only after deletion actually succeeds, and coordinate `ConfigForm` so redirect proceeds only on successful deletion without the spurious unsaved-changes prompt. Update tests in `ConfigForm.test.tsx` and `DeleteRepositoryButton.test.tsx`, and verify with `./node_modules/.bin/jest --no-cache --runInBand public/app/features/provisioning/Config/ConfigForm.test.tsx public/app/features/provisioning/Repository/DeleteRepositoryButton.test.tsx`."
        ),
    },
    "L25_grafana_140839": {
        "language": "ts",
        "bucket": "v2_ui_gating_submit",
        "prompt_profile": "core+ui",
        "test_cmd": [
            "./node_modules/.bin/jest",
            "--no-cache",
            "--runInBand",
            "public/app/features/provisioning/Config/ConfigForm.test.tsx",
            "public/app/features/provisioning/Repository/RepositoryListItem.test.tsx",
        ],
        "prompt": (
            "Fix Grafana Provisioning read-only controls in `public/app/features/provisioning/Repository/RepositoryListItem.tsx` and `public/app/features/provisioning/Config/ConfigForm.tsx`:\n\n"
            "1. Externally managed read-only repositories disable the `Settings` entry so admins cannot open the read-only settings view; keep `Settings` selectable as a navigable link while keeping its managed read-only badge.\n"
            "2. On the read-only settings form, explain on hover why `Save` is unavailable (keeping `aria-disabled` focusability/hover tooltip behavior) while still ensuring form submission cannot fire when read-only.\n\n"
            "Update tests in `public/app/features/provisioning/Repository/RepositoryListItem.test.tsx` and `public/app/features/provisioning/Config/ConfigForm.test.tsx`, and verify with `./node_modules/.bin/jest --no-cache --runInBand public/app/features/provisioning/Config/ConfigForm.test.tsx public/app/features/provisioning/Repository/RepositoryListItem.test.tsx`."
        ),
    },
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate or rebuild L01-L25 manifest.json.")
    parser.add_argument("--pr-meta", default="", help="Optional PR metadata JSON for rebuilding L13-L25 from scratch.")
    parser.add_argument("--oracles-dir", default=str(CACHE_ROOT / "oracles"))
    args = parser.parse_args()

    existing = json.loads(SELF_MANIFEST.read_text(encoding="utf-8"))["tasks"]
    deps_prefix = f"{CACHE_ROOT / 'deps'}/"
    if not args.pr_meta:
        updated = []
        for t in existing:
            if t["slot_id"] == "L11":
                updated.append(dict(L11_REPLACEMENT))
                continue
            item = dict(t)
            if item["task_id"] in NEW_SPECS:
                item["prompt"] = NEW_SPECS[item["task_id"]]["prompt"]
            for field in ("prompt", "test_cmd"):
                val = item.get(field)
                if isinstance(val, str):
                    item[field] = val.replace("/tmp/livebench-deps/", deps_prefix).replace("/tmp/livebench-v2/deps/", deps_prefix)
                elif isinstance(val, list):
                    item[field] = [str(x).replace("/tmp/livebench-deps/", deps_prefix).replace("/tmp/livebench-v2/deps/", deps_prefix) for x in val]
            updated.append(item)
        out = {"benchmark": "live25_post_cutoff_2026_11_20_to_2026_12_21", "tasks": updated}
        SELF_MANIFEST.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
        print(f"Validated/updated {SELF_MANIFEST} ({len(updated)} tasks)")
        return

    v1_tasks = [dict(L11_REPLACEMENT) if t["slot_id"] == "L11" else t for t in existing if int(t["slot_id"][1:]) <= 12]
    v2_meta = json.loads(Path(args.pr_meta).read_text(encoding="utf-8"))
    oracles_dir = Path(args.oracles_dir)

    tasks = []
    for t in v1_tasks:
        item = dict(t)
        item["prompt_profile"] = "core"
        if isinstance(item.get("prompt"), str):
            item["prompt"] = item["prompt"].replace("/tmp/livebench-deps/", deps_prefix).replace("/tmp/livebench-v2/deps/", deps_prefix)
        if isinstance(item.get("test_cmd"), list):
            item["test_cmd"] = [
                str(x).replace("/tmp/livebench-deps/", deps_prefix).replace("/tmp/livebench-v2/deps/", deps_prefix)
                for x in item["test_cmd"]
            ]
        if item["task_id"] == "L06_scikit-learn_35609":
            item["test_env"] = {"PYTHONPATH": "."}
        tasks.append(item)

    for m in v2_meta:
        tid = m["task_id"]
        spec = NEW_SPECS[tid]
        OMETA = json.loads((oracles_dir / tid / "meta.json").read_text(encoding="utf-8"))
        entry = {
            "task_id": tid,
            "slot_id": m["slot_id"],
            "role": "implement",
            "bucket": spec["bucket"],
            "prompt_profile": spec["prompt_profile"],
            "language": spec["language"],
            "template_dir": f"templates/{tid}",
            "oracle_dir": f"oracles/{tid}",
            "test_cmd": spec["test_cmd"],
            "prompt": spec["prompt"],
            "repo": m["repo"],
            "number": m["number"],
            "title": m["title"],
            "url": m["url"],
            "merged_at": m["merged_at"],
            "base_sha": m["base_sha"],
            "merge_commit_sha": m["merge_commit_sha"],
            "src_paths": OMETA["gold_src_files"],
            "all_paths": [f["filename"] for f in m["files"]],
            "gold_src_add": OMETA["gold_src_add"],
            "gold_src_del": OMETA["gold_src_del"],
        }
        if spec.get("test_cwd_rel"):
            entry["test_cwd_rel"] = spec["test_cwd_rel"]
        if spec.get("test_env"):
            entry["test_env"] = spec["test_env"]
        if spec.get("prefer_node22"):
            entry["prefer_node22"] = True
        tasks.append(entry)

    out = {"benchmark": "live25_post_cutoff_2026_11_20_to_2026_12_19", "tasks": tasks}
    (BASE_DIR / "manifest.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {BASE_DIR / 'manifest.json'} ({len(tasks)} tasks)")


if __name__ == "__main__":
    main()
