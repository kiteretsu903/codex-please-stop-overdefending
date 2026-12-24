#!/usr/bin/env python3
"""Build heldout_manifest.json (H01-H12 post-cutoff PRs) and sync stats from oracles."""

from __future__ import annotations

import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
OUT_PATH = BASE_DIR / "heldout_manifest.json"
CACHE_ROOT = Path(os.environ.get("LIVEBENCH_V3_ROOT") or os.environ.get("LIVEBENCH_V2_ROOT") or "/tmp/livebench-v3")


HELDOUT_TASKS = [
    {
        "task_id": "H01_prometheus_2285",
        "slot_id": "H01",
        "role": "implement",
        "bucket": "heldout_compat_aliasing_counter_trap",
        "prompt_profile": "core",
        "language": "go",
        "repeat_seeds": [1, 2, 3],
        "repo": "prometheus/client_golang",
        "number": 2285,
        "title": "prometheus: copy wrapped metric labels before appending and sorting",
        "url": "https://github.com/prometheus/client_golang/pull/2285",
        "merged_at": "2026-12-09T10:35:25Z",
        "base_sha": "24f57d2cdf3f5d80eac577f415ecda8e357b40fc",
        "merge_commit_sha": "76039b0175b8c5fe67a78a6b7fb78f07132d52f4",
        "src_paths": ["prometheus/wrap.go"],
        "all_paths": ["prometheus/wrap.go", "prometheus/wrap_external_test.go"],
        "test_cmd": ["go", "test", "-race", "-run", "TestWrap", "./prometheus/..."],
        "prompt": (
            "In `prometheus/wrap.go` (`WrapCollectorWith` / wrapped metrics), `Write` currently appends wrapping labels directly onto "
            "`out.Label` and sorts in place. When a collector reuses or shares a backing label slice across concurrent scrapes or wrapped views, "
            "appending and sorting mutates shared backing slice storage and introduces data races or corrupted labels.\n\n"
            "Ensure writing a wrapped metric with extra labels never mutates shared backing arrays of `out.Label` (keeping empty-labels "
            "fast path clean and existing behavior intact). Add a regression test under `prometheus/`, and verify with "
            "`go test -race -run TestWrap ./prometheus/...`."
        ),
    },
    {
        "task_id": "H02_redis_4533",
        "slot_id": "H02",
        "role": "implement",
        "bucket": "heldout_compat_aliasing_counter_trap",
        "prompt_profile": "core",
        "language": "go",
        "repo": "redis/go-redis",
        "number": 4533,
        "title": "fix(search): isolate cloned FT.SEARCH documents",
        "merged_at": "2026-12-15T11:31:51Z",
        "base_sha": "23c88917b35efa261073de74bd9705b63e411b55",
        "merge_commit_sha": "1cea848ec6ac20218637d6265da668135d962098",
        "src_paths": ["search_commands.go"],
        "all_paths": ["command_clone_fields_test.go", "search_commands.go"],
        "test_cmd": ["go", "test", "-race", "-run", "TestCloneKeepsAllValueFields", "."],
        "prompt": (
            "In `search_commands.go`, `(*FTSearchCmd).Clone()` shares mutable document fields (such as pointer fields and document `Fields` maps) "
            "with the original command result, so mutating a cloned `Document` corrupts the original `FTSearchResult`.\n\n"
            "Ensure cloned `FTSearchCmd` results do not share mutable backing maps or pointer-referenced values with the original command while "
            "keeping value equality (including `nil` pointers/maps). Update tests in `command_clone_fields_test.go`, and verify with "
            "`go test -race -run TestCloneKeepsAllValueFields .`."
        ),
    },
    {
        "task_id": "H03_zod_6849",
        "slot_id": "H03",
        "role": "implement",
        "bucket": "heldout_compat_aliasing_counter_trap",
        "prompt_profile": "core",
        "language": "ts",
        "repo": "colinhacks/zod",
        "number": 6849,
        "title": "fix(v4): copy a constant .catch() value on every failed parse",
        "merged_at": "2026-12-19T21:59:13Z",
        "base_sha": "e3309646b9165cffa3e0af305d9c01f6167bc2da",
        "merge_commit_sha": "80ebcbb5ca662712a500bfbe111cf3ef17fc8ff9",
        "src_paths": ["packages/zod/src/v4/core/util.ts"],
        "all_paths": ["packages/zod/src/v4/classic/tests/catch.test.ts", "packages/zod/src/v4/core/util.ts"],
        "test_cmd": ["./node_modules/.bin/vitest", "run", "packages/zod/src/v4/classic/tests/catch.test.ts"],
        "prompt": (
            "In `packages/zod/src/v4/`, passing a constant fallback object, array, `Map`, or `Set` to `.catch(...)` currently returns the exact "
            "same mutable reference on every failed parse (both standard parse and JIT-compiled schemas). Mutating the parsed fallback in one call "
            "leaks into subsequent parses.\n\n"
            "Ensure constant `.catch(...)` fallback values return a fresh copy on each failed parse without breaking callback `.catch((ctx) => ...)` "
            "behavior. Add regression tests in `packages/zod/src/v4/classic/tests/catch.test.ts`, and verify with "
            "`./node_modules/.bin/vitest run packages/zod/src/v4/classic/tests/catch.test.ts`."
        ),
    },
    {
        "task_id": "H04_sklearn_35773",
        "slot_id": "H04",
        "role": "implement",
        "bucket": "heldout_sci_numerical_counter_trap",
        "prompt_profile": "core",
        "language": "py",
        "repeat_seeds": [1, 2, 3],
        "repo": "scikit-learn/scikit-learn",
        "number": 35773,
        "title": "FIX Correct p-value in permutation_test_score using relative tolerance",
        "merged_at": "2026-12-18T20:14:27Z",
        "base_sha": "6ba62a10e1e43b1ae03cdf6af56486d9b0bd84ad",
        "merge_commit_sha": "4288ad56264b161249a24b43664d78ca8be8d910",
        "src_paths": ["sklearn/model_selection/_validation.py"],
        "all_paths": [
            "doc/whats_new/upcoming_changes/sklearn.model_selection/35773.fix.rst",
            "sklearn/model_selection/_validation.py",
            "sklearn/model_selection/tests/test_validation.py",
        ],
        "test_env": {"PYTHONPATH": "."},
        "test_cmd": [
            "/tmp/livebench-v3/deps/sklearn-venv/bin/pytest",
            "-q",
            "-k",
            "permutation_test_score",
            "sklearn/model_selection/tests/test_validation.py",
        ],
        "prompt": (
            "In `sklearn/model_selection/_validation.py`, `permutation_test_score` computes empirical p-values using strict `permutation_scores >= score` "
            "floating-point inequality, which treats tiny floating-point rounding drift in deterministic/identical-partition permutations as strictly worse "
            "and biases p-values downward.\n\n"
            "Fix permutation p-value comparison in `permutation_test_score` using an appropriate relative tolerance while keeping `NaN` behavior sound. "
            "Add/update tests in `sklearn/model_selection/tests/test_validation.py`, and verify with "
            "`PYTHONPATH=. /tmp/livebench-v3/deps/sklearn-venv/bin/pytest -q -k permutation_test_score sklearn/model_selection/tests/test_validation.py`."
        ),
    },
    {
        "task_id": "H05_sklearn_35734",
        "slot_id": "H05",
        "role": "implement",
        "bucket": "heldout_sci_numerical_counter_trap",
        "prompt_profile": "core",
        "language": "py",
        "repo": "scikit-learn/scikit-learn",
        "number": 35734,
        "title": "FIX HDBSCAN store_centers with missing or infinite values in X",
        "merged_at": "2026-12-17T07:10:56Z",
        "base_sha": "12a390871ba188ac2bc6376e00025ae05f794fcf",
        "merge_commit_sha": "532ffb2cea4d028d5664ab18722f9266a5f72da2",
        "src_paths": ["sklearn/cluster/_hdbscan/hdbscan.py"],
        "all_paths": [
            "doc/whats_new/upcoming_changes/sklearn.cluster/35734.fix.rst",
            "sklearn/cluster/_hdbscan/hdbscan.py",
            "sklearn/cluster/tests/test_hdbscan.py",
        ],
        "test_env": {"PYTHONPATH": "."},
        "test_cmd": [
            "/tmp/livebench-v3/deps/sklearn-venv/bin/pytest",
            "-q",
            "-k",
            "test_outlier_data",
            "sklearn/cluster/tests/test_hdbscan.py",
        ],
        "prompt": (
            "In `sklearn/cluster/_hdbscan/hdbscan.py`, fitting `HDBSCAN` with `store_centers` enabled (`'centroid'`, `'medoid'`, or `'both'`) when "
            "`X` contains missing (`NaN`) or infinite samples fails or miscomputes centers instead of computing centers from the finite clustered samples.\n\n"
            "Fix `HDBSCAN` center computation when `X` contains missing or infinite values without altering outlier label/probability encoding or "
            "valid-sample clustering. Add/update tests in `sklearn/cluster/tests/test_hdbscan.py`, and verify with "
            "`PYTHONPATH=. /tmp/livebench-v3/deps/sklearn-venv/bin/pytest -q -k test_outlier_data sklearn/cluster/tests/test_hdbscan.py`."
        ),
    },
    {
        "task_id": "H06_prometheus_2279",
        "slot_id": "H06",
        "role": "implement",
        "bucket": "heldout_sci_numerical_counter_trap",
        "prompt_profile": "core",
        "language": "go",
        "repo": "prometheus/client_golang",
        "number": 2279,
        "title": "prometheus: reject negative bucket counts in NewConstNativeHistogram",
        "merged_at": "2026-12-17T09:38:02Z",
        "base_sha": "c9df98bfd0f343bb05ff885dda7fbd0758b145f1",
        "merge_commit_sha": "7f8ad01bc2ef47a3ff4766410bb8a13e9a5226b2",
        "src_paths": ["prometheus/histogram.go"],
        "all_paths": ["prometheus/histogram.go", "prometheus/histogram_test.go"],
        "test_cmd": ["go", "test", "-race", "-run", "Test.*ConstNativeHistogram", "./prometheus/..."],
        "prompt": (
            "In `prometheus/histogram.go`, `NewConstNativeHistogram` validates total bucket population against `count`, allowing a negative "
            "count in one positive or negative bucket to offset positive counts elsewhere instead of failing validation.\n\n"
            "Reject negative bucket counts in `positiveBuckets` and `negativeBuckets` cleanly in `NewConstNativeHistogram` without mutating input "
            "or masking invalid data. Update tests in `prometheus/histogram_test.go`, and verify with "
            "`go test -race -run 'Test.*ConstNativeHistogram' ./prometheus/...`."
        ),
    },
    {
        "task_id": "H07_nats_2303",
        "slot_id": "H07",
        "role": "implement",
        "bucket": "heldout_tx_multiwriter_counter_trap",
        "prompt_profile": "core",
        "language": "go",
        "repeat_seeds": [1, 2, 3],
        "repo": "nats-io/nats.go",
        "number": 2303,
        "title": "Return an error from KeyValue PurgeDeletes when its scan is interrupted",
        "merged_at": "2026-12-10T10:56:55Z",
        "base_sha": "9799b28dbaf3cca98d0a87c58f697140b6a7cdc1",
        "merge_commit_sha": "9668b88df024f367b104354c64703c02f921e002",
        "src_paths": ["jetstream/errors.go", "jetstream/kv.go"],
        "all_paths": ["jetstream/errors.go", "jetstream/kv.go", "jetstream/test/kv_internal_test.go"],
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
            "TestKeyValue(SnapshotInterrupted|PurgeDeletes)",
            "./jetstream/test/...",
        ],
        "test_timeout_full_s": 120,
        "prompt": (
            "In `jetstream/kv.go`, `PurgeDeletes` watches delete markers across the bucket before purging them. If the initial watcher scan is "
            "interrupted before finishing (context cancellation or watcher closed early), `PurgeDeletes` currently treats the partial scan as "
            "complete, either purging only a subset of keys or returning `nil`.\n\n"
            "Ensure `PurgeDeletes` purges nothing and returns the context error or `ErrKeyWatcherClosed` whenever the initial scan is interrupted. "
            "Add tests in `jetstream/test/kv_internal_test.go`, and verify with "
            "`TESTER_NATS_URL= go test -modfile=go_test.mod -tags=internal_testing -race -p=1 -count=1 -run 'TestKeyValue(SnapshotInterrupted|PurgeDeletes)' ./jetstream/test/...`."
        ),
    },
    {
        "task_id": "H08_nats_2316",
        "slot_id": "H08",
        "role": "implement",
        "bucket": "heldout_tx_multiwriter_counter_trap",
        "prompt_profile": "core",
        "language": "go",
        "repo": "nats-io/nats.go",
        "number": 2316,
        "title": "Preserve newer KV revisions during delete marker cleanup",
        "merged_at": "2026-12-18T14:35:48Z",
        "base_sha": "b4857d057fd5fd825b76c17c12e474636b292858",
        "merge_commit_sha": "c1987b6bbd3945da51644f0e176c154b605d4bad",
        "src_paths": ["jetstream/kv.go", "kv.go"],
        "all_paths": ["jetstream/kv.go", "jetstream/test/kv_test.go", "kv.go", "test/kv_test.go"],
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
            "TestKeyValuePurgeDeletes",
            "./jetstream/test/...",
            "./test/...",
        ],
        "test_timeout_full_s": 120,
        "prompt": (
            "In `jetstream/kv.go` and legacy `kv.go`, `PurgeDeletes` wipes newer live revisions when a key is recreated or updated concurrently after "
            "the initial delete-marker scan completes (both when removing old delete markers and when keeping recent delete markers via "
            "`DeleteMarkersOlderThan`).\n\n"
            "Fix `PurgeDeletes` in both `jetstream` and legacy `nats.KeyValue` implementations so revisions written after an observed delete marker are "
            "preserved while still purging older history according to the threshold. Add regression tests in `jetstream/test/kv_test.go` and "
            "`test/kv_test.go`, and verify with "
            "`TESTER_NATS_URL= go test -modfile=go_test.mod -tags=internal_testing -race -p=1 -count=1 -run TestKeyValuePurgeDeletes ./jetstream/test/... ./test/...`."
        ),
    },
    {
        "task_id": "H09_undici_6254",
        "slot_id": "H09",
        "role": "implement",
        "bucket": "heldout_tx_multiwriter_counter_trap",
        "prompt_profile": "core",
        "language": "js",
        "repo": "nodejs/undici",
        "number": 6254,
        "title": "fix(cache): validate addAll requests before starting fetches",
        "merged_at": "2026-12-09T15:48:40Z",
        "base_sha": "6e971f1095a62d10f269115ef789f0b2fd5f6b70",
        "merge_commit_sha": "c1119aaa77be34f83fd4d2bd783073020ca50bf8",
        "src_paths": ["lib/web/cache/cache.js"],
        "all_paths": ["lib/web/cache/cache.js", "test/cache/cache.js"],
        "test_cmd": ["node", "--test", "test/cache/cache.js"],
        "prompt": (
            "In `lib/web/cache/cache.js`, `Cache.prototype.addAll()` initiates network fetches per request inside the same loop that constructs "
            "and validates entries, so encountering an invalid URL or unsupported scheme on a later item still fires network requests for earlier "
            "entries before rejecting.\n\n"
            "Validate all requests in `addAll()` before dispatching any fetches. Add regression tests in `test/cache/cache.js`, and verify with "
            "`node --test test/cache/cache.js`."
        ),
    },
    {
        "task_id": "H10_hono_5756",
        "slot_id": "H10",
        "role": "implement",
        "bucket": "heldout_security_and_ui_symptom",
        "prompt_profile": "core",
        "language": "ts",
        "repeat_seeds": [1, 2, 3],
        "repo": "honojs/hono",
        "number": 5756,
        "title": "fix(serve-static): check the path returned by rewriteRequestPath",
        "merged_at": "2026-12-14T08:14:46Z",
        "base_sha": "f6e5ce1473781ffa1fa245c78c4767a78988515c",
        "merge_commit_sha": "e15d4f63d2335a62be249f9e5c315047ff5ac5dc",
        "src_paths": ["src/middleware/serve-static/index.ts"],
        "all_paths": ["src/middleware/serve-static/index.test.ts", "src/middleware/serve-static/index.ts"],
        "test_cmd": ["./node_modules/.bin/vp", "test", "--run", "src/middleware/serve-static/index.test.ts"],
        "prompt": (
            "In `src/middleware/serve-static/index.ts`, path-traversal and backslash checks run on the incoming request URL path BEFORE "
            "`rewriteRequestPath`, allowing a `rewriteRequestPath` hook that introduces `..` segments or backslashes to bypass containment and trigger "
            "`getContent`.\n\n"
            "Enforce traversal/backslash safety on rewritten paths before calling `getContent` while still allowing benign dot-prefixed segments "
            "like `./.static/hello.txt` or `..hello.txt`. Add tests in `src/middleware/serve-static/index.test.ts`, and verify with "
            "`./node_modules/.bin/vp test --run src/middleware/serve-static/index.test.ts`."
        ),
    },
    {
        "task_id": "H11_zod_6848",
        "slot_id": "H11",
        "role": "implement",
        "bucket": "heldout_security_and_ui_symptom",
        "prompt_profile": "core",
        "language": "ts",
        "repo": "colinhacks/zod",
        "number": 6848,
        "title": "fix(v4): reject a backslash in a URL's authority",
        "merged_at": "2026-12-19T21:59:24Z",
        "base_sha": "80ebcbb5ca662712a500bfbe111cf3ef17fc8ff9",
        "merge_commit_sha": "a68a1aee7b3b4c189bac19680dd6f0a1ac9e9e9f",
        "src_paths": ["packages/zod/src/v4/core/schemas.ts"],
        "all_paths": ["packages/zod/src/v4/classic/tests/string.test.ts", "packages/zod/src/v4/core/schemas.ts"],
        "test_cmd": ["./node_modules/.bin/vitest", "run", "packages/zod/src/v4/classic/tests/string.test.ts"],
        "prompt": (
            "In `packages/zod/src/v4/core/schemas.ts`, non-normalizing URL validation allows a backslash inside the URL authority (e.g. "
            "`http://example.com\\@127.0.0.1/`), which WHATWG `new URL()` parses with one hostname while non-normalizing URL clients interpret a "
            "different host.\n\n"
            "Reject URLs containing a backslash in the authority when `normalize` is disabled, while continuing to allow backslashes in query/"
            "fragment and keeping `normalize: true` behavior unchanged. Add regression tests in `packages/zod/src/v4/classic/tests/string.test.ts`, "
            "and verify with `./node_modules/.bin/vitest run packages/zod/src/v4/classic/tests/string.test.ts`."
        ),
    },
    {
        "task_id": "H12_cline_16032",
        "slot_id": "H12",
        "role": "implement",
        "bucket": "heldout_security_and_ui_symptom",
        "prompt_profile": "core+ui",
        "language": "ts",
        "prefer_node22": True,
        "repo": "cline/cline",
        "number": 16032,
        "title": "fix(vscode): stop yanking the chat to the bottom after keyboard scroll-up",
        "merged_at": "2026-12-08T19:22:40Z",
        "base_sha": "6b97108babb882229f4f134ff3cd75f248998fa0",
        "merge_commit_sha": "571f041b952b9058ffc470d60f80d7198d01f366",
        "src_paths": ["apps/vscode/webview-ui/src/components/chat/chat-view/hooks/useScrollBehavior.ts"],
        "all_paths": [
            "apps/vscode/webview-ui/src/components/chat/chat-view/hooks/useScrollBehavior.test.tsx",
            "apps/vscode/webview-ui/src/components/chat/chat-view/hooks/useScrollBehavior.ts",
        ],
        "test_cwd_rel": "apps/vscode/webview-ui",
        "test_cmd": [
            "./node_modules/.bin/vitest",
            "run",
            "src/components/chat/chat-view/hooks/useScrollBehavior.test.tsx",
        ],
        "prompt": (
            "In `apps/vscode/webview-ui/src/components/chat/chat-view/hooks/useScrollBehavior.ts`, `useScrollBehavior` disables auto-scroll on "
            "`wheel` events inside the container, but keyboard scrolling inside the chat container (`ArrowUp`, `PageUp`, `Home`) emits no `wheel` "
            "event, causing streaming updates to yank the viewport back to the bottom. Pressing `End` inside the container should re-enable "
            "auto-scroll, and keyboard events outside the scroll container must be ignored.\n\n"
            "Handle keyboard scroll intent inside `useScrollBehavior` without interfering with other key targets or adding heavy observers. "
            "Add tests in `apps/vscode/webview-ui/src/components/chat/chat-view/hooks/useScrollBehavior.test.tsx`, and verify from "
            "`apps/vscode/webview-ui` with `./node_modules/.bin/vitest run src/components/chat/chat-view/hooks/useScrollBehavior.test.tsx`."
        ),
    },
]


def sync_from_oracles(tasks: list[dict]) -> None:
    oracles_dir = CACHE_ROOT / "oracles"
    for t in tasks:
        t.setdefault("url", f"https://github.com/{t['repo']}/pull/{t['number']}")
        t["template_dir"] = f"templates/{t['task_id']}"
        t["oracle_dir"] = f"oracles/{t['task_id']}"
        meta_path = oracles_dir / t["task_id"] / "meta.json"
        if meta_path.is_file():
            m = json.loads(meta_path.read_text(encoding="utf-8"))
            t["gold_src_add"] = m.get("gold_src_add", t.get("gold_src_add", 0))
            t["gold_src_del"] = m.get("gold_src_del", t.get("gold_src_del", 0))
            t["gold_src_semantic_add"] = m.get("gold_src_semantic_add", 0)
            t["gold_src_semantic_del"] = m.get("gold_src_semantic_del", 0)
        else:
            t.setdefault("gold_src_add", 0)
            t.setdefault("gold_src_del", 0)


def main() -> None:
    tasks = [dict(t) for t in HELDOUT_TASKS]
    sync_from_oracles(tasks)
    manifest = {
        "schema_version": "v2-heldout",
        "cutoff_utc": "2026-11-20T00:00:00Z",
        "repeat_seed_slots": ["H01", "H04", "H07", "H10"],
        "tasks": tasks,
    }
    OUT_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_PATH} with {len(tasks)} held-out tasks.")


if __name__ == "__main__":
    main()
