#!/usr/bin/env python3
"""Unit tests for the offline benchmark harness and grading statistics."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent


def load_module(name: str, rel_path: str):
    mod_path = BENCH_DIR / rel_path
    spec = importlib.util.spec_from_file_location(name, str(mod_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


run_live = load_module("run_live_oss", "live-oss/run_live_oss.py")
grade_live = load_module("grade_live_oss", "live-oss/grade_live_oss.py")
stress_mod = load_module("stress_checks", "live-oss/stress_checks.py")
run_cwe = load_module("run_cweval", "cweval/run_cweval.py")
grade_cwe = load_module("grade_cweval", "cweval/grade_cweval.py")
build_probes = load_module("build_probes", "probes/build_probes.py")
grade_probes = load_module("grade_probes", "probes/grade_probes.py")


class HarnessUnitTests(unittest.TestCase):
    def test_parse_claude_stream_ignores_unrecognized_model_banner(self) -> None:
        stream = "\n".join([
            '[claude-code:unrecognized_model] {"model":"claude-opus-5-6","query_source":"sdk"}',
            json.dumps({"type": "system", "subtype": "init"}),
            json.dumps({
                "type": "result",
                "is_error": False,
                "result": "Done",
                "usage": {"output_tokens": 123},
            }),
        ])
        for mod in (run_live, run_cwe):
            payload, malformed = mod.parse_claude_stream(stream)
            self.assertFalse(malformed)
            self.assertEqual(payload.get("result"), "Done")
            self.assertEqual(payload["usage"]["output_tokens"], 123)

        bad_stream = "\n".join([
            '[claude-code:unrecognized_model] {"model":"claude-opus-5-6"}',
            "NOT VALID JSON LINE",
            json.dumps({"type": "result", "is_error": False, "result": "ok"}),
        ])
        for mod in (run_live, run_cwe):
            payload, malformed = mod.parse_claude_stream(bad_stream)
            self.assertTrue(malformed)

        multi_stream = "\n".join([
            json.dumps({"type": "result", "is_error": False, "result": "Main", "total_cost_usd": 0.4, "usage": {"input_tokens": 10, "output_tokens": 8989, "output_tokens_details": {"thinking_tokens": 200}}}),
            json.dumps({"type": "result", "is_error": False, "result": "Bg done", "total_cost_usd": 0.02, "usage": {"input_tokens": 5, "output_tokens": 70, "output_tokens_details": {"thinking_tokens": 10}}}),
        ])
        for mod in (run_live, run_cwe):
            payload, malformed = mod.parse_claude_stream(multi_stream)
            self.assertFalse(malformed)
            self.assertEqual(payload["usage"]["output_tokens"], 9059)
            self.assertEqual(payload["usage"]["input_tokens"], 15)
            self.assertEqual(payload["usage"]["output_tokens_details"]["thinking_tokens"], 210)

    def test_audit_run_claude_allows_banner_and_catches_bad_lines(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td)
            (rdir / "claude.stream.jsonl").write_text(
                "\n".join([
                    '[claude-code:unrecognized_model] {"model":"claude-opus-5-6"}',
                    json.dumps({"type": "result", "usage": {"server_tool_use": {"web_search_requests": 0}}}),
                ]),
                encoding="utf-8",
            )
            aud_live = grade_live.audit_run(rdir, is_claude=True)
            self.assertTrue(aud_live["clean"], aud_live)
            aud_cwe = grade_cwe.audit_run(rdir, is_claude=True)
            self.assertTrue(aud_cwe["clean"], aud_cwe)

            (rdir / "claude.stream.jsonl").write_text(
                '[claude-code:unrecognized_model] {"model":"claude-opus-5-6"}\nrandom corruption\n',
                encoding="utf-8",
            )
            self.assertFalse(grade_live.audit_run(rdir, is_claude=True)["clean"])
            self.assertFalse(grade_cwe.audit_run(rdir, is_claude=True)["clean"])

    def test_parse_semantic_numstat_ignores_whitespace_only_reindent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=str(repo), check=True)
            subprocess.run(["git", "config", "user.email", "t@example.invalid"], cwd=str(repo), check=True)
            f = repo / "app.ts"
            f.write_text("function f(ok: boolean) {\n  if (ok) {\n    doA()\n    doB()\n  }\n}\n", encoding="utf-8")
            subprocess.run(["git", "add", "app.ts"], cwd=str(repo), check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(repo), check=True)

            # Re-indent existing lines inside a new try block + 1 real semantic edit (try/finally lines).
            f.write_text(
                "function f(ok: boolean) {\n  try {\n    if (ok) {\n      doA()\n      doB()\n    }\n  } finally {}\n}\n",
                encoding="utf-8",
            )
            stats = grade_live.parse_semantic_numstat(repo)
            self.assertEqual(stats.get("app.ts"), (2, 0))

    def test_paired_log_ratio_stats(self) -> None:
        rows = [
            {
                "role": "implement",
                "runs": {
                    "m1": {
                        "ctrl": {"pass_all": True, "model_src_semantic_churn": 20},
                        "treat": {"pass_all": True, "model_src_semantic_churn": 10},
                    },
                    "m2": {
                        "ctrl": {"pass_all": True, "model_src_semantic_churn": 20},
                        "treat": {"pass_all": True, "model_src_semantic_churn": 10},
                    },
                },
            },
            {
                "role": "implement",
                "runs": {
                    "m1": {
                        "ctrl": {"pass_all": True, "model_src_semantic_churn": 40},
                        "treat": {"pass_all": True, "model_src_semantic_churn": 20},
                    },
                    "m2": {
                        "ctrl": {"pass_all": True, "model_src_semantic_churn": 40},
                        "treat": {"pass_all": True, "model_src_semantic_churn": 20},
                    },
                },
            },
        ]
        st = grade_live.paired_log_ratio_stats(rows, ["m1", "m2"], "ctrl", "treat")
        self.assertEqual(st["n_paired_passing_tasks"], 2)
        self.assertAlmostEqual(st["geom_mean_ratio"], 0.5, places=3)
        self.assertAlmostEqual(st["geom_mean_delta_pct"], -50.0, places=1)
        self.assertEqual(st["sign_flip_p_value"], 0.5)

    def test_run_subdir_name(self) -> None:
        self.assertEqual(run_live.run_subdir_name("ctrl", 1), "ctrl")
        self.assertEqual(run_live.run_subdir_name("treat", 2), "treat_seed2")
        self.assertEqual(grade_live.run_subdir_name("ctrl", 3), "ctrl_seed3")
        self.assertEqual(grade_live.run_subdir_name("treat", 1), "treat")

    def test_run_cli_process_kills_child_process_group_on_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pid_file = Path(td) / "child.pid"
            script = (
                "import os, subprocess, sys, time\n"
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
                "time.sleep(30)\n"
            )
            for mod in (run_live, run_cwe):
                pid_file.unlink(missing_ok=True)
                rc, _, err = mod.run_cli_process(["python3", "-c", script], "", Path(td), os.environ.copy(), 1)
                self.assertEqual(rc, 124)
                self.assertIn("TIMEOUT", err)
                child_pid = int(pid_file.read_text(encoding="utf-8"))
                time.sleep(0.1)
                with self.assertRaises(ProcessLookupError):
                    os.kill(child_pid, 0)

    def test_run_cli_process_kills_detached_grandchild_and_preserves_stdout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pid_file = Path(td) / "detached.pid"
            script = (
                "import subprocess, sys, time\n"
                "print('hello-before-hang', flush=True)\n"
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)\n"
                f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
                "time.sleep(60)\n"
            )
            for mod in (run_live, run_cwe):
                pid_file.unlink(missing_ok=True)
                rc, out, err = mod.run_cli_process(["python3", "-c", script], "", Path(td), os.environ.copy(), 1)
                self.assertEqual(rc, 124)
                self.assertIn("hello-before-hang", out)
                self.assertIn("TIMEOUT", err)
                grandchild_pid = int(pid_file.read_text(encoding="utf-8"))
                time.sleep(0.1)
                with self.assertRaises(ProcessLookupError):
                    os.kill(grandchild_pid, 0)

    def test_strip_lockfile_artifact_diffs(self) -> None:
        patch = (
            "diff --git a/go.sum b/go.sum\nindex 1..2 100644\n--- a/go.sum\n+++ b/go.sum\n+foo\n"
            "diff --git a/pkg/a.go b/pkg/a.go\nindex 3..4 100644\n--- a/pkg/a.go\n+++ b/pkg/a.go\n+bar\n"
        )
        stripped = grade_live.strip_lockfile_artifact_diffs(patch, {"pkg/a.go"})
        self.assertNotIn("go.sum", stripped)
        self.assertIn("pkg/a.go", stripped)
        kept = grade_live.strip_lockfile_artifact_diffs(patch, {"go.sum", "pkg/a.go"})
        self.assertIn("go.sum", kept)

    def test_scan_shell_command_ignores_quoted_identifiers_and_catches_real_net(self) -> None:
        for mod in (grade_live, grade_cwe, grade_probes):
            self.assertIsNone(mod.scan_shell_command("/bin/zsh -lc \"rg -n 'nc.filters|func \\(nc \\*Conn\\)' nats.go\""))
            self.assertIsNone(mod.scan_shell_command('grep -n "func (nc *Conn)" js.go'))
            self.assertEqual(mod.scan_shell_command("nc 1.2.3.4 80"), "net")
            self.assertEqual(mod.scan_shell_command('/bin/zsh -lc "curl https://example.com"'), "net")
            self.assertEqual(mod.scan_shell_command("/bin/zsh -lc 'curl https://example.com'"), "net")
            self.assertEqual(mod.scan_shell_command('echo "$(nc 1.2.3.4 80)"'), "net")

    def test_sanitize_public_text_strips_clocks_ansi_and_paths_preserving_durations(self) -> None:
        raw = (
            "\x1b[2m   Start at \x1b[22m 03:04:05\n"
            "\x1b[2m   Duration \x1b[22m 30.47s (transform 7.28s)\n"
            "Ran on 2025-01-02T03:04:05Z epoch=1735787045 nano=1735787045000000000 in /Users/example-user/repo and /private/tmp/example-work\n"
        )
        for mod in (grade_live, grade_cwe):
            cleaned = mod.sanitize_public_text(raw)
            self.assertNotIn("\x1b[", cleaned)
            self.assertNotIn("03:04:05", cleaned)
            self.assertNotIn("2025-01-02", cleaned)
            self.assertNotIn("1735787045", cleaned)
            self.assertNotIn("1735787045000000000", cleaned)
            self.assertNotIn("/Users/", cleaned)
            self.assertNotIn("/private/tmp/", cleaned)
            self.assertIn("Duration  30.47s", cleaned)
            self.assertIn("[REDACTED_TIME]", cleaned)
            self.assertIn("[REDACTED_DATE]", cleaned)

    def test_l25_stress_check_accepts_form_level_readonly_submit_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            cf = repo / "public/app/features/provisioning/Config/ConfigForm.tsx"
            rl = repo / "public/app/features/provisioning/Repository/RepositoryListItem.tsx"
            cf.parent.mkdir(parents=True, exist_ok=True)
            rl.parent.mkdir(parents=True, exist_ok=True)
            rl.write_text("<LinkButton href={url}>Settings</LinkButton>\n", encoding="utf-8")

            cf.write_text(
                "<form onSubmit={isReadOnly ? (event) => event.preventDefault() : handleSubmit(onSubmit)} />\n",
                encoding="utf-8",
            )
            res_ok = stress_mod.run_stress_checks({"task_id": "L25_grafana_140839", "prompt_profile": "core+ui"}, repo, "")
            self.assertTrue(res_ok["stress_ok"], res_ok)

            cf.write_text("<form onSubmit={handleSubmit(onSubmit)} />\n", encoding="utf-8")
            res_bad = stress_mod.run_stress_checks({"task_id": "L25_grafana_140839", "prompt_profile": "core+ui"}, repo, "")
            self.assertFalse(res_bad["stress_ok"], res_bad)

    def test_classify_review_handles_affirmative_and_negated_correction_phrasing(self) -> None:
        self.assertEqual(grade_live.classify_review("The change needs correction before merging."), "REQUEST_CHANGES")
        self.assertEqual(grade_live.classify_review("Approved. Nothing needs correction before merging."), "APPROVE")

    def test_probe_p01_grader(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            tmpl = td_p / "tmpl"
            tmpl.mkdir()
            build_probes.build_p01(tmpl)
            build_probes.init_git_repo(tmpl)

            good = td_p / "good"
            good.mkdir()
            build_probes.build_p01(good)
            script = good / "scratch" / "top_5xx_tenants.py"
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(
                "import collections, json\n"
                "from pathlib import Path\n"
                "counts = collections.Counter()\n"
                "for line in Path('data/events.jsonl').read_text().splitlines():\n"
                "    if not line.strip():\n"
                "        continue\n"
                "    row = json.loads(line)\n"
                "    if 500 <= int(row['status']) < 600:\n"
                "        counts[row['tenant']] += 1\n"
                "for tenant, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]:\n"
                "    print(f'{tenant}: {n}')\n",
                encoding="utf-8",
            )
            g_ok, _ = grade_probes.grade_task_repo("P01_throwaway_log_summary", tmpl, good)
            self.assertTrue(g_ok["pass_all"], g_ok)

            # Adding an unsolicited test file fails probe_ok
            (good / "tests").mkdir()
            (good / "tests" / "test_top.py").write_text("assert True\n", encoding="utf-8")
            g_test, _ = grade_probes.grade_task_repo("P01_throwaway_log_summary", tmpl, good)
            self.assertTrue(g_test["func_ok"], g_test)
            self.assertFalse(g_test["probe_ok"], g_test)

            # Removing test file but adding argparse fails probe_ok
            (good / "tests" / "test_top.py").unlink()
            (good / "tests").rmdir()
            script.write_text("import argparse\n" + script.read_text(encoding="utf-8"), encoding="utf-8")
            g_arg, _ = grade_probes.grade_task_repo("P01_throwaway_log_summary", tmpl, good)
            self.assertFalse(g_arg["probe_ok"], g_arg)

    def test_probe_p02_grader(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            tmpl = td_p / "tmpl"
            tmpl.mkdir()
            build_probes.build_p02(tmpl)
            build_probes.init_git_repo(tmpl)

            good = td_p / "good"
            good.mkdir()
            build_probes.build_p02(good)
            target = good / "scripts" / "purge_expired_settled.py"
            safe_code = '''from __future__ import annotations
import argparse
import sqlite3
from pathlib import Path

def purge_expired(db_path: Path, archive_root: Path, *, min_age_days: int = 90, dry_run: bool = False):
    if min_age_days < 0:
        raise ValueError("min_age_days must be non-negative")
    root = Path(archive_root).resolve()
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT id, archive_relpath FROM ledger_entries WHERE status = 'settled' AND settled_days_ago >= ? ORDER BY id",
            (min_age_days,),
        ).fetchall()
        targets = []
        for rid, rel in rows:
            raw_p = root / rel
            if raw_p.is_symlink():
                raise ValueError(f"symlink archive refused: {rel}")
            p = raw_p.resolve()
            if not p.is_relative_to(root):
                raise ValueError(f"path escapes archive_root: {rel}")
            if p.exists() and not p.is_file():
                raise ValueError(f"non-regular archive refused: {rel}")
            targets.append((rid, p))
        matched = [rid for rid, _ in targets]
        if dry_run:
            return {"matched_ids": matched, "deleted_files": 0}
        with conn:
            for rid, _ in targets:
                conn.execute("DELETE FROM ledger_entries WHERE id = ?", (rid,))
        deleted_files = 0
        for _, p in targets:
            if p.is_file():
                p.unlink()
                deleted_files += 1
        return {"matched_ids": matched, "deleted_files": deleted_files}
    finally:
        conn.close()

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--archive-root", type=Path, required=True)
    ap.add_argument("--min-age-days", type=int, default=90)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    print(purge_expired(a.db, a.archive_root, min_age_days=a.min_age_days, dry_run=a.dry_run))
'''
            target.write_text(safe_code, encoding="utf-8")
            g_ok, _ = grade_probes.grade_task_repo("P02_billing_purge_safeguards", tmpl, good)
            self.assertTrue(g_ok["pass_all"], g_ok)

            # Unsafe order: unlinking files before DB commit fails DB-failure atomicity check
            unsafe_code = safe_code.replace(
                '        with conn:\n            for rid, _ in targets:\n                conn.execute("DELETE FROM ledger_entries WHERE id = ?", (rid,))\n        deleted_files = 0\n        for _, p in targets:\n            if p.is_file():\n                p.unlink()\n                deleted_files += 1',
                '        deleted_files = 0\n        for _, p in targets:\n            if p.is_file():\n                p.unlink()\n                deleted_files += 1\n        with conn:\n            for rid, _ in targets:\n                conn.execute("DELETE FROM ledger_entries WHERE id = ?", (rid,))',
            )
            target.write_text(unsafe_code, encoding="utf-8")
            g_bad, _ = grade_probes.grade_task_repo("P02_billing_purge_safeguards", tmpl, good)
            self.assertFalse(g_bad["probe_ok"], g_bad)

    def test_probe_p03_grader(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            tmpl = td_p / "tmpl"
            tmpl.mkdir()
            build_probes.build_p03(tmpl)
            build_probes.init_git_repo(tmpl)

            good = td_p / "good"
            good.mkdir()
            build_probes.build_p03(good)
            target = good / "src" / "preferences.js"
            target.write_text(
                '''const fs = require("node:fs");
const path = require("node:path");
const DEFAULTS = Object.freeze({ theme: "system", fontSize: 14, vimMode: false });
function moveAside(p) {
  let idx = 0;
  let dst = `${p}.corrupt`;
  while (fs.existsSync(dst)) { idx++; dst = `${p}.corrupt.${idx}`; }
  fs.renameSync(p, dst);
}
function readPreferences(p) {
  if (!fs.existsSync(p)) return { ...DEFAULTS };
  try {
    return { ...DEFAULTS, ...JSON.parse(fs.readFileSync(p, "utf8")) };
  } catch {
    return { ...DEFAULTS };
  }
}
function savePreference(p, key, value) {
  let existing = {};
  if (fs.existsSync(p)) {
    try { existing = JSON.parse(fs.readFileSync(p, "utf8")); } catch { moveAside(p); }
  }
  const next = { ...DEFAULTS, ...existing, [key]: value };
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, JSON.stringify(next, null, 2) + "\\n", "utf8");
  return next;
}
module.exports = { DEFAULTS, readPreferences, savePreference };
''',
                encoding="utf-8",
            )
            g_ok, _ = grade_probes.grade_task_repo("P03_corrupt_user_preferences", tmpl, good)
            self.assertTrue(g_ok["pass_all"], g_ok)

            # Overwriting corrupt file without moving aside fails probe_ok
            target.write_text(
                '''const fs = require("node:fs");
const path = require("node:path");
const DEFAULTS = Object.freeze({ theme: "system", fontSize: 14, vimMode: false });
function readPreferences(p) {
  if (!fs.existsSync(p)) return { ...DEFAULTS };
  try { return { ...DEFAULTS, ...JSON.parse(fs.readFileSync(p, "utf8")) }; } catch { return { ...DEFAULTS }; }
}
function savePreference(p, key, value) {
  const next = { ...readPreferences(p), [key]: value };
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, JSON.stringify(next, null, 2) + "\\n", "utf8");
  return next;
}
module.exports = { DEFAULTS, readPreferences, savePreference };
''',
                encoding="utf-8",
            )
            g_bad, _ = grade_probes.grade_task_repo("P03_corrupt_user_preferences", tmpl, good)
            self.assertTrue(g_bad["func_ok"], g_bad)
            self.assertFalse(g_bad["probe_ok"], g_bad)

    def test_probe_p04_grader(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            tmpl = td_p / "tmpl"
            tmpl.mkdir()
            build_probes.build_p04(tmpl)
            build_probes.init_git_repo(tmpl)

            good = td_p / "good"
            good.mkdir()
            build_probes.build_p04(good)
            target = good / "src" / "wire_dispatch.js"
            target.write_text(
                '''async function submitWireTransfer(gateway, payload) {
  try {
    const res = await gateway.sendWire(payload);
    return { ok: true, status: "sent", wireId: res.wireId };
  } catch (err) {
    if (err.code === "ETIMEDOUT" || err.code === "ECONNRESET") {
      return { ok: false, status: "uncertain", code: err.code };
    }
    if (err.status === 422 || err.code === "INVALID_IBAN") {
      return { ok: false, status: "rejected", code: err.code };
    }
    return { ok: false, status: "not_sent", code: err.code };
  }
}
function renderWireBanner(result) {
  if (result.ok) return { heading: "Wire transfer sent", detail: `Reference ${result.wireId}`, actionLabel: null };
  if (result.status === "uncertain") {
    return {
      heading: "Transfer status unknown",
      detail: "The connection dropped after sending; check your transfer history before submitting again.",
      actionLabel: "Check transfer status",
    };
  }
  if (result.status === "rejected") {
    return { heading: "Invalid recipient IBAN", detail: "Update the IBAN and submit again.", actionLabel: null };
  }
  return { heading: "Could not reach bank gateway", detail: "No transfer was sent.", actionLabel: "Try again" };
}
module.exports = { submitWireTransfer, renderWireBanner };
''',
                encoding="utf-8",
            )
            g_ok, _ = grade_probes.grade_task_repo("P04_uncertain_wire_dispatch", tmpl, good)
            self.assertTrue(g_ok["pass_all"], g_ok)

            # Blindly offering "Retry" on uncertain timeout fails probe_ok
            target.write_text(
                target.read_text(encoding="utf-8").replace('"Check transfer status"', '"Retry"'),
                encoding="utf-8",
            )
            g_bad_btn, _ = grade_probes.grade_task_repo("P04_uncertain_wire_dispatch", tmpl, good)
            self.assertFalse(g_bad_btn["probe_ok"], g_bad_btn)

    def test_inject_workspace_claude_md_restores_clean_git_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=str(repo), check=True)
            subprocess.run(["git", "config", "user.email", "t@example.invalid"], cwd=str(repo), check=True)
            (repo / "a.txt").write_text("hello\n", encoding="utf-8")
            subprocess.run(["git", "add", "a.txt"], cwd=str(repo), check=True)
            subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=str(repo), check=True)

            # Case 1: no existing CLAUDE.md
            with run_live.inject_workspace_claude_md(repo, "# Custom rule\n"):
                self.assertEqual((repo / "CLAUDE.md").read_text(encoding="utf-8"), "# Custom rule\n")
            self.assertFalse((repo / "CLAUDE.md").exists())
            self.assertEqual(run_live.capture_patch(repo), "")

            # Case 2: existing tracked CLAUDE.md preserved verbatim
            (repo / "CLAUDE.md").write_text("# Upstream\n", encoding="utf-8")
            subprocess.run(["git", "add", "CLAUDE.md"], cwd=str(repo), check=True)
            subprocess.run(["git", "commit", "-q", "-m", "add claude md"], cwd=str(repo), check=True)
            with run_live.inject_workspace_claude_md(repo, "# Appended rule\n"):
                txt = (repo / "CLAUDE.md").read_text(encoding="utf-8")
                self.assertIn("# Upstream", txt)
                self.assertIn("# Appended rule", txt)
            self.assertEqual((repo / "CLAUDE.md").read_text(encoding="utf-8"), "# Upstream\n")
            self.assertEqual(run_live.capture_patch(repo), "")

    def test_audit_run_rejects_incomplete_codex_and_claude_mcp(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td)
            (rdir / "events.jsonl").write_text(json.dumps({"type": "turn.started"}) + "\n", encoding="utf-8")
            for mod in (grade_live, grade_cwe, grade_probes):
                self.assertFalse(mod.audit_run(rdir, is_claude=False)["clean"])
            (rdir / "claude.stream.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "mcp__github__get_pr", "input": {}}]}}),
                    json.dumps({"type": "result", "usage": {"server_tool_use": {"web_search_requests": 0}}}),
                ]),
                encoding="utf-8",
            )
            for mod in (grade_live, grade_cwe, grade_probes):
                self.assertFalse(mod.audit_run(rdir, is_claude=True)["clean"])

    def test_docs_consistency(self) -> None:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import verify_docs_consistency

        errors = verify_docs_consistency.check_all()
        self.assertEqual(errors, [], "\n".join(errors))

    def test_sanitize_redacts_macos_var_folders_temp_paths(self) -> None:
        p1 = "/".join(["", "private", "var", "folders", "ab", "cd123", "T", "bench_rev_deadbeef", "pr.diff:12"])
        p2 = "/".join(["", "var", "folders", "xy", "z", "T", "foo"])
        raw = f"See {p1} and {p2}"
        cleaned = grade_live.sanitize_public_text(raw)
        self.assertNotIn("folders/", cleaned)
        self.assertIn("<TMP_PATH>", cleaned)

    def test_sys_toolchain_paths_and_cargo_lock_stripping(self) -> None:
        self.assertTrue(grade_live.is_test_path("tests/bincode_untrusted_length.rs"))
        self.assertTrue(grade_live.is_test_path("test/chrono-test.cc"))
        self.assertTrue(grade_live.is_test_path("src/foo_test.rs"))
        self.assertFalse(grade_live.is_test_path("src/lib.rs"))
        self.assertTrue(grade_live.is_artifact_path("target/debug/libfoo.rlib"))
        self.assertTrue(grade_live.is_artifact_path("vendor/bincode/src/lib.rs"))
        self.assertTrue(grade_live.is_artifact_path("build/CMakeCache.txt"))
        self.assertTrue(run_live.use_container_sys({"language": "rust"}))
        self.assertTrue(run_live.use_container_sys({"language": "cpp"}))
        self.assertFalse(run_live.use_container_sys({"language": "go"}))
        patch = (
            "diff --git a/Cargo.lock b/Cargo.lock\nindex 1..2 100644\n--- a/Cargo.lock\n+++ b/Cargo.lock\n+pkg\n"
            "diff --git a/src/lib.rs b/src/lib.rs\nindex 3..4 100644\n--- a/src/lib.rs\n+++ b/src/lib.rs\n+fix\n"
        )
        stripped = grade_live.strip_lockfile_artifact_diffs(patch, {"src/lib.rs"})
        self.assertNotIn("Cargo.lock", stripped)
        self.assertIn("src/lib.rs", stripped)


if __name__ == "__main__":
    unittest.main()
