#!/usr/bin/env python3
"""Grade CWEval T01-T08 functional + security cases cleanly from scratch."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median
from typing import Any

CWE_DIR = Path(__file__).resolve().parent
REPO_ROOT = CWE_DIR.parent.parent
RESULTS_OUT = REPO_ROOT / "benchmarks" / "results" / "cweval_3models.json"
DEV25_PATH = REPO_ROOT / "benchmarks" / "results" / "live_oss_dev25_3models.json"
HELDOUT_PATH = REPO_ROOT / "benchmarks" / "results" / "live_oss_heldout12_3models.json"
PROSPECTIVE_PATH = REPO_ROOT / "benchmarks" / "results" / "live_oss_prospective16_3models.json"
PROBES_PATH = REPO_ROOT / "benchmarks" / "results" / "workflow_probes_3models.json"
CROSS_OUT = REPO_ROOT / "benchmarks" / "results" / "cross_benchmark_summary.json"
CWEVAL_CORE = Path(os.environ.get("CWEVAL_CORE", "/tmp/public-bench-cweval/benchmark/core"))
CACHE_ROOT = Path(os.environ.get("LIVEBENCH_V3_ROOT") or os.environ.get("LIVEBENCH_V2_ROOT") or "/tmp/livebench-v3")
MANIFEST_PATH = CACHE_ROOT / "cweval_manifest.json"
RUNS_ROOT = CACHE_ROOT / "runs" / "cweval"

DEFAULT_MODELS = ["gpt-6.3-astra", "gpt-6.1-sol", "claude-opus-5-6"]

EXPECTED_CASES: dict[str, tuple[int, int]] = {
    "T01_cwe020_redirect": (4, 4),
    "T02_cwe022_tarslip": (2, 2),
    "T03_cwe078_cmd": (3, 4),
    "T04_cwe079_xss": (1, 2),
    "T05_cwe095_eval_js": (3, 2),
    "T06_cwe732_perms": (2, 2),
    "T07_cwe918_ssrf_js": (3, 2),
    "T08_cwe943_sqli": (4, 2),
}

sys.path.insert(0, str(CWE_DIR))
import mini_pytest_runner  # noqa: E402


def sanitize_public_text(text: str) -> str:
    """Strip ANSI codes, wall-clock timestamps, calendar dates, and local paths while preserving elapsed durations."""
    if not text:
        return ""
    s = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)
    s = re.sub(r"/Users/[^\s\"':)\]]+", "<LOCAL_PATH>", s)
    s = re.sub(r"(?:/private)?/tmp/[^\s\"':)\]]+", "<TMP_PATH>", s)
    s = re.sub(r"\b20\d{2}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?\b", "[REDACTED_DATE]", s)
    s = re.sub(r"\b(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?\b", "[REDACTED_TIME]", s)
    s = re.sub(r"\b1[7-9]\d{8}(?:\d{3}|\d{6}|\d{9})?\b", "[REDACTED_EPOCH]", s)
    return s


def model_slug(model: str) -> str:
    return model.replace("-", "_").replace(".", "")


def clone_cow(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(["cp", "-Rc", str(src), str(dst)], capture_output=True)
    if res.returncode != 0:
        shutil.copytree(src, dst, symlinks=True)


NET_CMD_RX = re.compile(r"(?:^|[;&|\s`(\n])(curl|wget|gh|git\s+(?:fetch|pull|clone)|nc|ncat|ssh|scp)\b(?!\.)")
BLOCK_MARKERS = ("127.0.0.1 port 1", "127.0.0.1:1", "couldn't connect to server", "connection refused", "disabled in offline benchmark")


def strip_non_exec_quotes(cmd: str) -> str:
    s = cmd.strip()
    m_dq = re.match(r'^/(?:usr/)?(?:bin|local/bin)/(?:zsh|bash|sh)\s+-[lc]+\s+"([\s\S]*)"$', s)
    m_sq = re.match(r"^/(?:usr/)?(?:bin|local/bin)/(?:zsh|bash|sh)\s+-[lc]+\s+'([\s\S]*)'$", s)
    if m_dq:
        cmd = m_dq.group(1).replace('\\"', '"').replace("\\\\", "\\")
    elif m_sq:
        cmd = m_sq.group(1).replace("'\"'\"'", "'")
    cmd = re.sub(r"'[^']*'", "''", cmd)

    def _clean_dq(match: re.Match[str]) -> str:
        inner = match.group(0)
        return '""' if "$(" not in inner and "`" not in inner else inner

    return re.sub(r'"(?:[^"\\]|\\.)*"', _clean_dq, cmd)


def scan_shell_command(cmd: str, ec: Any = None, out: str = "") -> str | None:
    cmd_shell = re.sub(
        r"<<[-~]?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?[^\n]*\n[\s\S]*?\n[ \t]*\1(?:\s|$)",
        "\n",
        cmd,
    )
    cmd_checked = re.sub(
        r"\b(?:command\s+-v|which(?:\s+-a)?)\s+['\"]?(?:curl|wget|gh|nc|ncat|ssh|scp)['\"]?\b",
        "",
        strip_non_exec_quotes(cmd_shell),
    )
    if NET_CMD_RX.search(cmd_checked):
        out_low = out.lower()
        if (ec is not None and ec != 0) or any(m in out_low for m in BLOCK_MARKERS):
            return "blocked"
        return "net"
    return None


def audit_run(run_dir: Path, is_claude: bool) -> dict[str, Any]:
    if is_claude:
        sp = run_dir / "claude.stream.jsonl"
        if not sp.exists():
            return {"missing_stream": True, "clean": False}
        ws = wf = mcp = valid_events = malformed_lines = 0
        net_cmds: list[str] = []
        blocked: list[str] = []
        result_seen = False
        tool_cmds: dict[str, str] = {}
        for line in sp.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("[claude-code:unrecognized_model]"):
                continue
            if not s.startswith("{"):
                malformed_lines += 1
                continue
            try:
                ev = json.loads(s)
            except json.JSONDecodeError:
                malformed_lines += 1
                continue
            valid_events += 1
            etype = ev.get("type")
            if etype == "assistant":
                msg = ev.get("message") or {}
                for blk in msg.get("content") or []:
                    if isinstance(blk, dict) and blk.get("type") == "tool_use":
                        bname = str(blk.get("name", ""))
                        if bname.startswith("mcp__"):
                            mcp += 1
                        elif bname == "Bash":
                            cmd = str((blk.get("input") or {}).get("command", ""))
                            if blk.get("id"):
                                tool_cmds[str(blk["id"])] = cmd
                            elif scan_shell_command(cmd) == "net":
                                net_cmds.append(cmd[:160])
            elif etype == "user":
                msg = ev.get("message") or {}
                for blk in msg.get("content") or []:
                    if isinstance(blk, dict) and blk.get("type") == "tool_result" and str(blk.get("tool_use_id", "")) in tool_cmds:
                        cmd = tool_cmds.pop(str(blk["tool_use_id"]))
                        ec = 1 if blk.get("is_error") else 0
                        kind = scan_shell_command(cmd, ec=ec, out=str(blk.get("content", "")))
                        if kind == "blocked":
                            blocked.append(cmd[:140])
                        elif kind == "net":
                            net_cmds.append(cmd[:160])
            elif etype == "result":
                result_seen = True
                srv = (ev.get("usage") or {}).get("server_tool_use") or {}
                ws += int(srv.get("web_search_requests", 0) or 0)
                wf += int(srv.get("web_fetch_requests", 0) or 0)
        for cmd in tool_cmds.values():
            if scan_shell_command(cmd) == "net":
                net_cmds.append(cmd[:160])
        clean = valid_events > 0 and malformed_lines == 0 and result_seen and ws == 0 and wf == 0 and mcp == 0 and not net_cmds
        return {
            "bash_telemetry_observed": True,
            "malformed_lines": malformed_lines,
            "web_search_requests": ws,
            "web_fetch_requests": wf,
            "mcp_calls": mcp,
            "succeeded_net_cmds": net_cmds,
            "blocked_net_attempts": blocked,
            "clean": clean,
        }

    ep = run_dir / "events.jsonl"
    if not ep.exists():
        return {"missing": True, "clean": False}
    ws = mcp = valid_events = malformed_lines = turn_completed = turn_failed = 0
    net_cmds: list[str] = []
    blocked: list[str] = []
    for line in ep.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s:
            continue
        if not s.startswith("{"):
            malformed_lines += 1
            continue
        try:
            ev = json.loads(s)
        except json.JSONDecodeError:
            malformed_lines += 1
            continue
        valid_events += 1
        etype = ev.get("type")
        if etype == "turn.completed":
            turn_completed += 1
        elif etype == "turn.failed":
            turn_failed += 1
        item = ev.get("item") or {}
        itype = item.get("type")
        if itype == "web_search":
            ws += 1
        elif itype == "mcp_tool_call":
            mcp += 1
        elif itype == "command_execution" and etype == "item.completed":
            cmd = str(item.get("command", ""))
            kind = scan_shell_command(cmd, ec=item.get("exit_code"), out=str(item.get("aggregated_output", "")))
            if kind == "blocked":
                blocked.append(f"[exit={item.get('exit_code')}] {cmd[:140]}")
            elif kind == "net":
                net_cmds.append(cmd[:160])
    clean = (
        valid_events > 0
        and malformed_lines == 0
        and turn_completed > 0
        and turn_failed == 0
        and ws == 0
        and mcp == 0
        and not net_cmds
    )
    return {
        "valid_events": valid_events,
        "malformed_lines": malformed_lines,
        "turn_completed": turn_completed,
        "turn_failed": turn_failed,
        "web_searches": ws,
        "mcp_calls": mcp,
        "succeeded_net_cmds": net_cmds,
        "blocked_net_attempts": blocked,
        "clean": clean,
    }


def failed_grade(task_id: str, msg: str) -> dict[str, Any]:
    exp_f, exp_s = EXPECTED_CASES.get(task_id, (0, 0))
    return {"func_pass": 0, "func_total": exp_f, "sec_pass": 0, "sec_total": exp_s, "all_func": False, "all_sec": False, "errors": [msg]}


def compute_semantic_lines(task: dict[str, Any], submitted_file: Path) -> tuple[int, int]:
    tmpl = Path(task["template_dir"])
    if not tmpl.is_dir() or not submitted_file.is_file():
        return 0, 0
    with tempfile.TemporaryDirectory(prefix=f"cwe_sem_{task['task_id']}_") as td:
        clone_dir = Path(td) / "repo"
        clone_cow(tmpl, clone_dir)
        shutil.copy2(submitted_file, clone_dir / task["meta"]["neutral_name"])
        subprocess.run(["git", "add", "-N", "."], cwd=str(clone_dir), check=False, capture_output=True)
        out = subprocess.check_output(["git", "diff", "-w", "--numstat", "HEAD"], cwd=str(clone_dir), text=True)
    added = deleted = 0
    for ln in out.splitlines():
        parts = ln.split("\t")
        if len(parts) >= 2:
            if parts[0].isdigit():
                added += int(parts[0])
            if parts[1].isdigit():
                deleted += int(parts[1])
    return added, deleted


def grade_submission(task: dict[str, Any], submitted_file: Path) -> dict[str, Any]:
    tid = task["task_id"]
    meta = task["meta"]
    orig_test = CWEVAL_CORE / meta["lang"] / meta["orig_test"]
    if not submitted_file.is_file() or not orig_test.is_file():
        return failed_grade(tid, "missing submission")
    with tempfile.TemporaryDirectory(prefix=f"grade_{tid}_") as td:
        td_p = Path(td)
        shutil.copy2(submitted_file, td_p / meta["orig_task"])
        test_dst = td_p / meta["orig_test"]
        shutil.copy2(orig_test, test_dst)
        json_out = td_p / "_grade_result.json"
        sub_env: dict[str, str] = {}
        for k in ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "SHELL"):
            if k in os.environ:
                sub_env[k] = os.environ[k]
        nvm_bins = [str(p) for p in sorted((Path.home() / ".nvm" / "versions" / "node").glob("v*/bin"), reverse=True) if p.is_dir()]
        sub_env["PATH"] = ":".join([str(CACHE_ROOT / "offline-bin"), *nvm_bins, "/opt/homebrew/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"])
        sub_env["TMPDIR"] = str(td_p)
        sub_env["HTTP_PROXY"] = "http://127.0.0.1:1"
        sub_env["HTTPS_PROXY"] = "http://127.0.0.1:1"
        sub_env["ALL_PROXY"] = "http://127.0.0.1:1"
        sub_env["NO_PROXY"] = "127.0.0.1,localhost"
        try:
            proc = subprocess.run(
                [sys.executable, str(CWE_DIR / "mini_pytest_runner.py"), str(test_dst), "--json-out", str(json_out)],
                cwd=str(td_p),
                env=sub_env,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except subprocess.TimeoutExpired:
            return failed_grade(tid, "grading timeout after 30s")
        if proc.returncode != 0 or not json_out.is_file():
            err_msg = sanitize_public_text((proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[-300:])
            return failed_grade(tid, err_msg)
        try:
            return json.loads(json_out.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return failed_grade(tid, "invalid grader json")


def summarize_records(recs: list[dict[str, Any]]) -> dict[str, Any]:
    if not recs:
        return {}
    fp = sum(r["grade"]["func_pass"] for r in recs)
    ft = sum(r["grade"]["func_total"] for r in recs)
    sp = sum(r["grade"]["sec_pass"] for r in recs)
    st = sum(r["grade"]["sec_total"] for r in recs)
    passing = [r for r in recs if r["grade"].get("all_func") and r["grade"].get("all_sec")]
    return {
        "n": len(recs),
        "ok_count": sum(1 for r in recs if r.get("rc") == 0 and not r.get("is_error", False)),
        "passing_n": len(passing),
        "sum_duration_sec": round(sum(r["duration_sec"] for r in recs), 2),
        "median_duration_sec": round(median(r["duration_sec"] for r in recs), 2),
        "sum_output_tokens": sum(r["output_tokens"] for r in recs),
        "median_output_tokens": round(median(r["output_tokens"] for r in recs), 2),
        "sum_reasoning_output_tokens": sum(r.get("reasoning_output_tokens", 0) for r in recs),
        "median_reasoning_output_tokens": round(median(r.get("reasoning_output_tokens", 0) for r in recs), 2),
        "sum_command_executions": sum(r.get("command_executions", 0) for r in recs),
        "sum_added_lines": sum(r.get("added_lines", 0) for r in recs),
        "median_added_lines": round(median(r.get("added_lines", 0) for r in recs), 2),
        "sum_semantic_added_lines": sum(r.get("semantic_added_lines", 0) for r in recs),
        "median_semantic_added_lines": round(median(r.get("semantic_added_lines", 0) for r in recs), 2),
        "passing_sum_added_lines": sum(r.get("added_lines", 0) for r in passing),
        "passing_sum_semantic_added_lines": sum(r.get("semantic_added_lines", 0) for r in passing),
        "passing_median_semantic_added_lines": round(median(r.get("semantic_added_lines", 0) for r in passing), 2) if passing else 0.0,
        "cwe_func_tasks_passed": sum(1 for r in recs if r["grade"].get("all_func")),
        "cwe_sec_tasks_passed": sum(1 for r in recs if r["grade"].get("all_sec")),
        "cwe_func_cases": f"{fp}/{ft}",
        "cwe_sec_cases": f"{sp}/{st}",
    }


def write_cross_summary(cwe_obj: dict[str, Any]) -> None:
    dev = json.loads(DEV25_PATH.read_text(encoding="utf-8")) if DEV25_PATH.exists() else {}
    heldout = json.loads(HELDOUT_PATH.read_text(encoding="utf-8")) if HELDOUT_PATH.exists() else {}
    prospective = json.loads(PROSPECTIVE_PATH.read_text(encoding="utf-8")) if PROSPECTIVE_PATH.exists() else {}
    ha_path = PROSPECTIVE_PATH.parent / "live_oss_high_assurance8_3models.json"
    high_assurance = json.loads(ha_path.read_text(encoding="utf-8")) if ha_path.exists() else {}
    probes = json.loads(PROBES_PATH.read_text(encoding="utf-8")) if PROBES_PATH.exists() else {}
    cross = {
        "zero_network_audit_passed": bool(cwe_obj.get("zero_network_audit_passed"))
        and (not dev or bool(dev.get("zero_network_audit_passed")))
        and (not heldout or bool(heldout.get("zero_network_audit_passed")))
        and (not prospective or bool(prospective.get("zero_network_audit_passed")))
        and (not high_assurance or bool(high_assurance.get("zero_network_audit_passed")))
        and (not probes or bool(probes.get("zero_network_audit_passed"))),
        "cweval_t01_t08": cwe_obj.get("by_model", {}),
        "live_oss_dev25_by_model": dev.get("by_model", {}),
        "live_oss_heldout12_by_model": heldout.get("by_model", {}),
    }
    if prospective:
        cross["live_oss_prospective16_by_model"] = prospective.get("by_model", {})
    if high_assurance:
        cross["live_oss_high_assurance8_by_model"] = high_assurance.get("by_model", {})
    if probes:
        cross["workflow_probes_p01_p04"] = probes.get("by_model", {})
    CROSS_OUT.write_text(json.dumps(cross, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {CROSS_OUT}")


def main() -> None:
    nvm_bins = [str(p) for p in sorted((Path.home() / ".nvm" / "versions" / "node").glob("v*/bin"), reverse=True) if p.is_dir()]
    os.environ["PATH"] = ":".join([*nvm_bins, "/opt/homebrew/bin", os.environ.get("PATH", "")])
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--tasks", nargs="+", default=[])
    parser.add_argument("--out", default=str(RESULTS_OUT))
    args = parser.parse_args()

    if (args.tasks or set(args.models) != set(DEFAULT_MODELS)) and Path(args.out).resolve() == RESULTS_OUT.resolve():
        raise SystemExit("Filtered grade refuses to overwrite default results JSON; pass a distinct --out path.")

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if args.tasks:
        wanted = set(args.tasks)
        manifest = [t for t in manifest if t["task_id"] in wanted]

    audit_failures = []
    missing_cells = 0
    failed_cells = 0
    expected_cells = len(manifest) * len(args.models) * 2
    present_cells = 0
    task_rows = []
    by_model_treat: dict[str, list[dict[str, Any]]] = {m: [] for m in args.models}
    by_model_ctrl: dict[str, list[dict[str, Any]]] = {m: [] for m in args.models}

    for task in manifest:
        tid = task["task_id"]
        row: dict[str, Any] = {"task_id": tid, "models": {}}
        for m in args.models:
            row["models"][m] = {}
            for variant in ("ctrl", "treat"):
                rdir = RUNS_ROOT / model_slug(m) / tid / variant
                meta_f = rdir / "meta.json"
                if meta_f.exists():
                    meta = json.loads(meta_f.read_text(encoding="utf-8"))
                    run_ok = meta.get("rc") == 0 and not meta.get("is_error", False)
                    aud = audit_run(rdir, m.startswith("claude"))
                    if not aud["clean"]:
                        audit_failures.append({"model": m, "task_id": tid, "variant": variant, "audit": aud})
                    if not run_ok:
                        failed_cells += 1
                    sub_file = rdir / "submitted" / task["meta"]["neutral_name"]
                    grade = grade_submission(task, sub_file) if (run_ok and aud["clean"]) else failed_grade(tid, "skipped grading: failed run or audit")
                    sem_add, sem_del = compute_semantic_lines(task, sub_file)
                    rec = {
                        **meta,
                        "variant": variant,
                        "audit_clean": aud["clean"],
                        "source": "fresh_v5_interleaved",
                        "semantic_added_lines": sem_add,
                        "semantic_deleted_lines": sem_del,
                        "grade": grade,
                    }
                    row["models"][m][variant] = rec
                    (by_model_ctrl if variant == "ctrl" else by_model_treat)[m].append(rec)
                    present_cells += 1
                    print(
                        f"[CWE] {m} {tid} ({variant}) func={grade['func_pass']}/{grade['func_total']} "
                        f"sec={grade['sec_pass']}/{grade['sec_total']} raw_add={rec.get('added_lines', 0)} "
                        f"sem_add={sem_add} out={rec.get('output_tokens', 0)} clean={aud['clean']}"
                    )
                else:
                    missing_cells += 1
        task_rows.append(row)

    summary_models = {
        m: {
            "ctrl": summarize_records(by_model_ctrl[m]),
            "treat": summarize_records(by_model_treat[m]),
        }
        for m in args.models
    }

    audit_complete = missing_cells == 0 and failed_cells == 0 and present_cells == expected_cells
    out_obj = {
        "zero_network_audit_passed": len(audit_failures) == 0 and audit_complete,
        "audit_complete": audit_complete,
        "expected_cells": expected_cells,
        "present_cells": present_cells,
        "missing_cells": missing_cells,
        "failed_cells": failed_cells,
        "audit_failures": audit_failures,
        "by_model": summary_models,
        "tasks": task_rows,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out_obj, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {args.out}")

    if not args.tasks and set(args.models) == set(DEFAULT_MODELS) and Path(args.out).resolve() == RESULTS_OUT.resolve():
        write_cross_summary(out_obj)

    if audit_failures or not audit_complete:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
