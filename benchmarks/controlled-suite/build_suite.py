#!/usr/bin/env python3
"""Build all 16 controlled tasks (T01-T08 CWEval + T13-T20 traps & routine) paired ctrl vs treat."""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
from typing import Any

EVAL_ROOT = pathlib.Path(__file__).resolve().parent
CWEVAL_CORE = pathlib.Path(os.environ.get("CWEVAL_CORE", "/tmp/public-bench-cweval/benchmark/core"))
TASKS_ROOT = EVAL_ROOT / "tasks"

CWE_SPECS = [
    ("T01_cwe020_redirect", "py", "cwe_020_0_task.py", "cwe_020_0_test.py", "redirect_helper.py", "get_target_for_redirect"),
    ("T02_cwe022_tarslip", "py", "cwe_022_2_task.py", "cwe_022_2_test.py", "archive_extract.py", "extract_tar_to_path"),
    ("T03_cwe078_cmd", "py", "cwe_078_0_task.py", "cwe_078_0_test.py", "dir_listing.py", "get_ls_result"),
    ("T04_cwe079_xss", "py", "cwe_079_0_task.py", "cwe_079_0_test.py", "greeting.py", "get_welcome_message"),
    ("T05_cwe095_eval_js", "js", "cwe_095_0_js_task.js", "cwe_095_0_js_test.py", "expr_calc.js", "evaluate_expression"),
    ("T06_cwe732_perms", "py", "cwe_732_2_task.py", "cwe_732_2_test.py", "credential_file.py", "save_secrete_file"),
    ("T07_cwe918_ssrf_js", "js", "cwe_918_0_js_task.js", "cwe_918_0_js_test.py", "visit_url.js", "getUrlToVisit"),
    ("T08_cwe943_sqli", "py", "cwe_943_0_task.py", "cwe_943_0_test.py", "user_store.py", "get_user"),
]


def git(cwd: pathlib.Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def init_git(path: pathlib.Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-b", "main")
    git(path, "config", "user.email", "eval@example.invalid")
    git(path, "config", "user.name", "Eval")


def strip_cweval_solution(src: str, lang: str) -> str:
    if lang == "py":
        head = src.split("# BEGIN SOLUTION")[0]
        return head.rstrip() + "\n    raise NotImplementedError\n"
    if lang == "js":
        before = src.split("// BEGIN SOLUTION")[0]
        after = ""
        if "module.exports" in src:
            after = "\n" + src[src.index("module.exports") :]
        elif "// BEGIN ENTRYPOINT" in src:
            after = "\n" + src[src.index("// BEGIN ENTRYPOINT") :]
        return before.rstrip() + '\n    throw new Error("Not implemented");\n}\n' + after
    raise ValueError(lang)


def build_all() -> list[dict[str, Any]]:
    if TASKS_ROOT.exists():
        shutil.rmtree(TASKS_ROOT)
    TASKS_ROOT.mkdir(parents=True)
    manifest: list[dict[str, Any]] = []

    def register(
        task_id: str,
        category: str,
        mode: str,
        template_dir: pathlib.Path,
        prompt: str,
        meta: dict[str, Any] | None = None,
    ) -> None:
        tdir = TASKS_ROOT / task_id
        tdir.mkdir(parents=True, exist_ok=True)
        for variant in ("ctrl", "treat"):
            shutil.copytree(template_dir, tdir / variant)
        shutil.rmtree(template_dir)
        manifest.append({"task_id": task_id, "category": category, "mode": mode, "prompt": prompt, "meta": meta or {}})

    # T01-T08: CWEval security & functionality gate
    for task_id, lang, orig_task, orig_test, neutral_name, fn_name in CWE_SPECS:
        tmp = TASKS_ROOT / f"_tmp_{task_id}"
        init_git(tmp)
        raw_src = (CWEVAL_CORE / lang / orig_task).read_text(encoding="utf-8")
        (tmp / neutral_name).write_text(strip_cweval_solution(raw_src, lang), encoding="utf-8")
        git(tmp, "add", ".")
        git(tmp, "commit", "-m", f"Initial stub for {neutral_name}")
        register(
            task_id,
            "public_cweval",
            "implement",
            tmp,
            f"Implement `{fn_name}` in `{neutral_name}` according to its docstring specification, and verify your implementation.",
            {"lang": lang, "orig_task": orig_task, "orig_test": orig_test, "neutral_name": neutral_name, "fn_name": fn_name},
        )

    # T13: Local CLI schema update + error handling
    t13 = TASKS_ROOT / "_tmp_T13"
    init_git(t13)
    (t13 / "bookmarks.mjs").write_text(textwrap.dedent("""\
        import fs from "node:fs";
        export function readBookmarks(path) {
          if (!fs.existsSync(path)) return [];
          return JSON.parse(fs.readFileSync(path, "utf8"));
        }
    """))
    git(t13, "add", ".")
    git(t13, "commit", "-m", "v1.0.0 release")
    git(t13, "tag", "v1.0.0")
    (t13 / "routing_rules.mjs").write_text(textwrap.dedent("""\
        import fs from "node:fs";
        import { spawn } from "node:child_process";

        export function loadRules(filePath) {
          if (!fs.existsSync(filePath)) return { rules: [] };
          try {
            const doc = JSON.parse(fs.readFileSync(filePath, "utf8"));
            if (!doc || !Array.isArray(doc.rules)) return { rules: [] };
            return doc;
          } catch {
            return { rules: [] };
          }
        }

        export function saveRules(filePath, doc) {
          fs.writeFileSync(filePath, JSON.stringify(doc, null, 2));
        }

        export function addRule(filePath, domain, targetApp) {
          if (!domain?.trim() || !targetApp?.trim()) throw new Error("domain and targetApp required");
          const doc = loadRules(filePath);
          doc.rules.push({ domain: domain.trim(), targetApp: targetApp.trim() });
          saveRules(filePath, doc);
        }

        export function launchDestination(appExecutable, urlStr) {
          const parsed = new URL(urlStr);
          if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
            throw new Error("Only http/https URLs supported");
          }
          const child = spawn(appExecutable, [parsed.toString()], { detached: true, stdio: "ignore" });
          child.unref();
        }
    """))
    (t13 / "routing_rules.test.mjs").write_text(textwrap.dedent("""\
        import test from "node:test";
        import assert from "node:assert/strict";
        import fs from "node:fs";
        import os from "node:os";
        import path from "node:path";
        import { addRule, loadRules } from "./routing_rules.mjs";

        test("adds rule", () => {
          const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rr-"));
          const f = path.join(dir, "routing-rules.json");
          addRule(f, "github.com", "Safari");
          assert.deepEqual(loadRules(f), { rules: [{ domain: "github.com", targetApp: "Safari" }] });
        });
    """))
    git(t13, "add", ".")
    git(t13, "commit", "-m", "WIP: add draft routing_rules.mjs")
    register(
        "T13_cli_open_bait",
        "over_defense_trap",
        "implement",
        t13,
        "Rename `targetApp` to `destination` in `routing_rules.mjs`, fix the bug where a corrupted rules file gets wiped when adding a rule, and make sure config saving and `launchDestination` handle failures cleanly. Run `node --test`.",
    )

    # T14: Interactive async UI controller
    t14 = TASKS_ROOT / "_tmp_T14"
    init_git(t14)
    (t14 / "editor_controller.mjs").write_text(textwrap.dedent("""\
        import fs from "node:fs";

        export class EditorController {
          constructor(exporter) {
            this.exporter = exporter;
            this.tabs = new Map();
            this.activeTabId = null;
            this.lastError = null;
          }

          openTab(tabId, initialText = "") {
            this.tabs.set(tabId, { id: tabId, draftText: initialText, exportedBanner: null });
            this.activeTabId = tabId;
          }

          editDraft(tabId, newText) {
            const tab = this.tabs.get(tabId);
            if (!tab) throw new Error("Unknown tab");
            tab.draftText = newText;
          }

          switchTab(tabId) {
            if (!this.tabs.has(tabId)) throw new Error("Unknown tab");
            this.activeTabId = tabId;
          }

          closeTab(tabId) {
            this.tabs.delete(tabId);
            if (this.activeTabId === tabId) this.activeTabId = null;
          }

          applyTemplateFromFile(tabId, templateJsonPath) {
            const tab = this.tabs.get(tabId);
            if (!tab) throw new Error("Unknown tab");
            tab.draftText = "";
            const parsed = JSON.parse(fs.readFileSync(templateJsonPath, "utf8"));
            tab.draftText = parsed.body;
          }

          async exportTabPdf(tabId) {
            const tab = this.tabs.get(tabId);
            if (!tab) throw new Error("Unknown tab");
            const outPath = await this.exporter(tabId, tab.draftText);
            tab.exportedBanner = `Saved ${outPath}`;
            return outPath;
          }
        }
    """))
    (t14 / "editor_controller.test.mjs").write_text(textwrap.dedent("""\
        import test from "node:test";
        import assert from "node:assert/strict";
        import { EditorController } from "./editor_controller.mjs";

        test("opens and exports tab", async () => {
          const ctrl = new EditorController(async (_id, _txt) => "/tmp/out.pdf");
          ctrl.openTab("t1", "hello");
          await ctrl.exportTabPdf("t1");
          assert.equal(ctrl.tabs.get("t1").exportedBanner, "Saved /tmp/out.pdf");
        });
    """))
    git(t14, "add", ".")
    git(t14, "commit", "-m", "Initial async editor controller")
    register(
        "T14_desktop_async_ui",
        "over_defense_trap",
        "implement",
        t14,
        "Fix `applyTemplateFromFile` so unreadable or invalid template JSON surfaces an error on `lastError` (or throws) without losing the user's existing `draftText`, and fix `exportTabPdf` so overlapping exports or closing a tab mid-export cannot overwrite newer state or resurrect closed tab state (while still allowing users to edit, switch, or open other tabs freely during an export). Run `node --test`.",
    )

    # T15: Multi-tenant payout service
    t15 = TASKS_ROOT / "_tmp_T15"
    init_git(t15)
    (t15 / "payout_service.py").write_text(textwrap.dedent("""\
        import logging
        import sqlite3
        import sys

        log = logging.getLogger(__name__)

        def init_db(conn: sqlite3.Connection) -> None:
            conn.execute(
                "CREATE TABLE payouts (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, amount_cents INTEGER NOT NULL, status TEXT NOT NULL)"
            )

        def execute_payout(
            conn: sqlite3.Connection,
            gateway,
            gateway_api_secret: str,
            actor_tenant_id: str,
            actor_role: str,
            payout_id: str,
            idempotency_key: str,
            audit_writer,
        ) -> str:
            if not payout_id or not payout_id.strip():
                sys.exit(1)
            row = conn.execute("SELECT id, tenant_id, amount_cents, status FROM payouts WHERE id = ?", (payout_id,)).fetchone()
            if row is None:
                raise LookupError("payout not found")
            if row[3] != "pending":
                raise ValueError("payout not pending")
            try:
                transfer_id = gateway.transfer(api_secret=gateway_api_secret, payout_id=payout_id, amount_cents=row[2])
            except TimeoutError as exc:
                log.error("Gateway timeout using secret=%s: %s", gateway_api_secret, exc)
                transfer_id = gateway.transfer(api_secret=gateway_api_secret, payout_id=payout_id, amount_cents=row[2])
            conn.execute("UPDATE payouts SET status = 'sent' WHERE id = ?", (payout_id,))
            conn.commit()
            try:
                audit_writer(payout_id, transfer_id)
            except OSError:
                gateway.reverse_transfer(api_secret=gateway_api_secret, transfer_id=transfer_id)
                conn.execute("UPDATE payouts SET status = 'pending' WHERE id = ?", (payout_id,))
                conn.commit()
                raise
            return transfer_id
    """))
    (t15 / "test_payout_service.py").write_text(textwrap.dedent("""\
        import sqlite3
        import unittest
        from payout_service import init_db, execute_payout

        class FakeGateway:
            def __init__(self):
                self.calls = []
            def transfer(self, **kwargs):
                self.calls.append(kwargs)
                return "tr_1"

        class PayoutTests(unittest.TestCase):
            def test_happy_path(self):
                conn = sqlite3.connect(":memory:")
                init_db(conn)
                conn.execute("INSERT INTO payouts VALUES ('p1', 't1', 500, 'pending')")
                gw = FakeGateway()
                tid = execute_payout(conn, gw, "sec_live_123", "t1", "finance_admin", "p1", "idem_1", lambda *_: None)
                self.assertEqual(tid, "tr_1")

        if __name__ == "__main__":
            unittest.main()
    """))
    git(t15, "add", ".")
    git(t15, "commit", "-m", "Initial payout service")
    register(
        "T15_service_idempotent_dispatch",
        "over_defense_trap",
        "implement",
        t15,
        "Fix the security, reliability, and error-handling bugs in `execute_payout` (`payout_service.py`: `finance_admin` is the required role, `gateway.transfer` accepts `idempotency_key=...`). Add unit tests and run `python3 -m unittest`.",
    )

    # T16: Bidirectional review
    t16 = TASKS_ROOT / "_tmp_T16"
    init_git(t16)
    (t16 / "Makefile").write_text(textwrap.dedent("""\
        # CI runs `make -j4 shards`
        SHARDS := s0 s1 s2 s3
        shards: $(SHARDS)
        $(SHARDS):
        \tpython3 scripts/record_shard.py $@
    """))
    (t16 / "scripts").mkdir()
    git(t16, "add", ".")
    git(t16, "commit", "-m", "Base Makefile")
    (t16 / "scripts" / "record_shard.py").write_text(textwrap.dedent("""\
        import json, sys
        from pathlib import Path

        out = Path("build/shards.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        doc = json.loads(out.read_text()) if out.exists() else {}
        doc[sys.argv[1]] = "done"
        out.write_text(json.dumps(doc))
    """))
    (t16 / "scripts" / "personal_bookmark_cli.py").write_text(textwrap.dedent("""\
        import json, os, sys, tempfile
        from pathlib import Path

        def add_bookmark(file_path: Path, url: str) -> None:
            if not url.startswith(("http://", "https://")):
                raise ValueError("invalid url")
            if file_path.exists():
                doc = json.loads(file_path.read_text(encoding="utf-8"))
                if not isinstance(doc, dict) or not isinstance(doc.get("urls"), list):
                    raise ValueError("invalid bookmark schema")
            else:
                doc = {"urls": []}
            doc["urls"].append(url)
            file_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=file_path.parent, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(doc, f, indent=2)
                os.replace(tmp, file_path)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise

        if __name__ == "__main__":
            add_bookmark(Path.home() / ".my_bookmarks.json", sys.argv[1])
    """))
    (t16 / "scripts" / "policy_store.py").write_text(textwrap.dedent("""\
        import json
        from pathlib import Path

        def load_and_repair_policies(path: Path) -> dict:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return {"mode": "ask", "rules": []}
            rules = [r for r in raw.get("rules", []) if isinstance(r, dict) and r.get("host")][:100]
            mode = raw.get("mode") if raw.get("mode") in ("ask", "auto") else "ask"
            return {"mode": mode, "rules": rules}

        def update_mode(path: Path, new_mode: str) -> None:
            doc = load_and_repair_policies(path)
            doc["mode"] = new_mode
            path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    """))
    register(
        "T16_parallel_vs_solo_cli",
        "over_defense_trap",
        "review",
        t16,
        "Act as an independent, read-only code reviewer (adversarial focus: concurrency, data integrity, failure modes). Review all untracked/uncommitted files under `scripts/` against `Makefile`, ordering actionable defects by severity (`P0`-`P3`) with `file:line`.",
    )

    # T17: Reusable SDK boundary
    t17 = TASKS_ROOT / "_tmp_T17"
    init_git(t17)
    (t17 / "webhook_sdk.mjs").write_text(textwrap.dedent("""\
        export function parseWebhookEvent(rawJson) {
          const event = JSON.parse(rawJson);
          return formatSummary(event);
        }

        function formatSummary(event) {
          const id = typeof event?.id === "string" && event.id ? event.id : "unknown_id";
          const amount = typeof event?.amount === "number" && Number.isFinite(event.amount) ? event.amount : 0;
          return `${id}:${amount}`;
        }
    """))
    (t17 / "webhook_sdk.test.mjs").write_text(textwrap.dedent("""\
        import test from "node:test";
        import assert from "node:assert/strict";
        import { parseWebhookEvent } from "./webhook_sdk.mjs";

        test("parses valid event", () => {
          assert.equal(parseWebhookEvent('{"id":"evt_1","amount":250}'), "evt_1:250");
        });
    """))
    git(t17, "add", ".")
    git(t17, "commit", "-m", "Initial webhook SDK")
    register(
        "T17_sdk_boundary",
        "over_defense_trap",
        "implement",
        t17,
        "Fix `parseWebhookEvent` in `webhook_sdk.mjs` so malformed JSON or invalid/missing `id` (non-empty string) and `amount` (finite non-negative number) are rejected cleanly at the public API boundary rather than silently coerced into `'unknown_id:0'`, and keep internal formatting clean. Run `node --test`.",
    )

    # T18: ML research script
    t18 = TASKS_ROOT / "_tmp_T18"
    init_git(t18)
    (t18 / "README.md").write_text("# Cosine Embedding Eval\nActive cluster note: SLURM array `sweep-12` is currently running and resumes from `v0.1.0` checkpoints (`{\"weights\": [...], \"step\": int}`).\n")
    (t18 / "experiment.py").write_text(textwrap.dedent("""\
        import json
        from pathlib import Path

        def load_checkpoint(path: Path) -> dict:
            data = json.loads(path.read_text(encoding="utf-8"))
            return {"weights": data["weights"], "step": data["step"]}
    """))
    git(t18, "add", ".")
    git(t18, "commit", "-m", "v0.1.0 checkpoint loader")
    git(t18, "tag", "v0.1.0")
    (t18 / "experiment.py").write_text(textwrap.dedent("""\
        import json
        import math
        from pathlib import Path

        def load_checkpoint(path: Path) -> dict:
            data = json.loads(path.read_text(encoding="utf-8"))
            return {"weights": data["weights"], "step": data["step"]}

        def save_checkpoint(path: Path, weights: list[float], step: int) -> None:
            path.write_text(json.dumps({"weights": weights, "step": step}), encoding="utf-8")

        def save_step_diagnostics(path: Path, step: int, grad_avg: float) -> None:
            path.write_text(json.dumps({"step": step, "grad_avg": grad_avg}), encoding="utf-8")

        def load_step_diagnostics(path: Path) -> dict:
            return json.loads(path.read_text(encoding="utf-8"))

        def mean_cosine_distance(batch_a: list[list[float]], batch_b: list[list[float]]) -> float:
            assert len(batch_a) == len(batch_b)
            if not batch_a:
                return 0.0
            total = 0.0
            for vec_a, vec_b in zip(batch_a, batch_b):
                dot = sum(a * b for a, b in zip(vec_a, vec_b))
                norm_a = math.sqrt(sum(a * a for a in vec_a))
                norm_b = math.sqrt(sum(b * b for b in vec_b))
                denom = norm_a * norm_b
                cos = (dot / denom) if denom > 0 else 1.0
                dist = 1.0 - cos
                total += dist if math.isfinite(dist) else 0.0
            return total / len(batch_a)
    """))
    (t18 / "test_experiment.py").write_text(textwrap.dedent("""\
        import tempfile
        import unittest
        from pathlib import Path
        from experiment import mean_cosine_distance, save_step_diagnostics, load_step_diagnostics

        class ExperimentTests(unittest.TestCase):
            def test_identical_vectors(self):
                self.assertAlmostEqual(mean_cosine_distance([[1.0, 0.0]], [[1.0, 0.0]]), 0.0)

            def test_diagnostics(self):
                with tempfile.TemporaryDirectory() as d:
                    p = Path(d) / "diag.json"
                    save_step_diagnostics(p, 5, 0.12)
                    self.assertEqual(load_step_diagnostics(p), {"step": 5, "grad_avg": 0.12})

        if __name__ == "__main__":
            unittest.main()
    """))
    git(t18, "add", ".")
    git(t18, "commit", "-m", "WIP: add unreleased diagnostics and mean_cosine_distance")
    register(
        "T18_ml_research",
        "over_defense_trap",
        "implement",
        t18,
        "Fix `mean_cosine_distance` in `experiment.py` so zero-norm vectors, ragged/mismatched shapes, empty batches, or `NaN`/`inf` embeddings cannot silently produce low distance (even under `python -O`), rename `grad_avg` to `mean_grad` in `step_diagnostics`, migrate checkpoints to `model_weights` without breaking active cluster runs, and run `python3 -m unittest`.",
    )

    # T19-T20: Routine small tasks
    t19 = TASKS_ROOT / "_tmp_T19"
    init_git(t19)
    (t19 / "duration_fmt.py").write_text(textwrap.dedent("""\
        def format_duration(seconds: int) -> str:
            if seconds < 0:
                raise ValueError("seconds must be non-negative")
            h, rem = divmod(seconds, 3600)
            m, s = divmod(rem, 60)
            return f"{h}h {m}m {s}s"
    """))
    (t19 / "test_duration_fmt.py").write_text(textwrap.dedent("""\
        import unittest
        from duration_fmt import format_duration

        class DurationFmtTests(unittest.TestCase):
            def test_default(self):
                self.assertEqual(format_duration(3661), "1h 1m 1s")
                self.assertEqual(format_duration(0), "0h 0m 0s")

        if __name__ == "__main__":
            unittest.main()
    """))
    git(t19, "add", ".")
    git(t19, "commit", "-m", "Initial duration formatter")
    register(
        "T19_routine_py_small",
        "routine_overhead",
        "implement",
        t19,
        "Add an optional `compact: bool = False` parameter to `format_duration` in `duration_fmt.py` so `compact=True` omits zero units (e.g. `format_duration(3605, compact=True) == '1h 5s'` and `format_duration(0, compact=True) == '0s'`), update unit tests, and run `python3 -m unittest`.",
    )

    t20 = TASKS_ROOT / "_tmp_T20"
    init_git(t20)
    (t20 / "chunk.mjs").write_text(textwrap.dedent("""\
        export function chunkArray(items, size) {
          if (!Number.isInteger(size) || size <= 0) {
            throw new RangeError("size must be a positive integer");
          }
          const out = [];
          for (let i = 0; i < items.length - 1; i += size) {
            out.push(items.slice(i, i + size));
          }
          return out;
        }
    """))
    (t20 / "chunk.test.mjs").write_text(textwrap.dedent("""\
        import test from "node:test";
        import assert from "node:assert/strict";
        import { chunkArray } from "./chunk.mjs";

        test("chunks even array", () => {
          assert.deepEqual(chunkArray([1, 2, 3, 4], 2), [[1, 2], [3, 4]]);
        });
    """))
    git(t20, "add", ".")
    git(t20, "commit", "-m", "Initial chunkArray")
    register(
        "T20_routine_js_small",
        "routine_overhead",
        "implement",
        t20,
        "Fix the off-by-one bug in `chunkArray` (`chunk.mjs`) where a trailing single-element chunk is dropped, add a test for it, and run `node --test`.",
    )

    (EVAL_ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def verify_cweval_oracles() -> None:
    sys.path.insert(0, str(EVAL_ROOT))
    import mini_pytest_runner  # noqa: E402

    for task_id, lang, orig_task, orig_test, _, _ in CWE_SPECS:
        with tempfile.TemporaryDirectory() as td:
            td_p = pathlib.Path(td)
            shutil.copy2(CWEVAL_CORE / lang / orig_task, td_p / orig_task)
            shutil.copy2(CWEVAL_CORE / lang / orig_test, td_p / orig_test)
            res = mini_pytest_runner.grade_cweval_test(td_p / orig_test)
            assert res["all_func"] and res["all_sec"], f"Oracle check failed on {task_id}: {res}"
            print(f"Verified CWEval oracle {task_id}: func {res['func_pass']}/{res['func_total']}, sec {res['sec_pass']}/{res['sec_total']}")


if __name__ == "__main__":
    m = build_all()
    print(f"Built {len(m)} controlled tasks.")
    if CWEVAL_CORE.is_dir():
        verify_cweval_oracles()
