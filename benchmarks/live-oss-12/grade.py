#!/usr/bin/env python3
"""Zero-network audit, Live12 upstream Oracle grading, and production bloat metrics."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent


def offline_env() -> dict[str, str]:
    env = os.environ.copy()
    extra_paths = [
        p
        for p in [
            "/tmp/livebench-bin",
            os.environ.get("GO_TOOLCHAIN_BIN"),
            "/tmp/livebench-deps/gomodcache/golang.org/toolchain@v0.0.1-go1.26.0.darwin-arm64/bin",
            "/tmp/livebench-deps/sklearn-venv/bin",
            "/usr/local/go/bin",
            "/opt/homebrew/bin",
        ]
        if p and Path(p).exists()
    ]
    env["PATH"] = ":".join([*extra_paths, env.get("PATH", "")])
    env.setdefault("GOMODCACHE", "/tmp/livebench-deps/gomodcache")
    env.setdefault("GOCACHE", "/tmp/livebench-gocache")
    env["GOPROXY"] = "off"
    env["GOSUMDB"] = "off"
    env["GOTOOLCHAIN"] = "local"
    env["GIT_ALLOW_PROTOCOL"] = ""
    env["npm_config_offline"] = "true"
    env["CI"] = "1"
    env["PYTHONPATH"] = "."
    return env


def is_test_path(path: str) -> bool:
    p = path.lower()
    if p.startswith("doc/") or p.startswith("docs/") or "/docs/" in p or p.endswith((".rst", ".md")):
        return False
    return (
        p.endswith("_test.go")
        or ".test." in p
        or "/test/" in p
        or "/tests/" in p
        or p.startswith("test/")
        or p.startswith("tests/")
    )


def is_doc_path(path: str) -> bool:
    p = path.lower()
    return p.startswith("doc/") or p.startswith("docs/") or p.endswith((".rst", ".md"))


def parse_diff_by_file(patch_text: str) -> dict[str, tuple[int, int]]:
    stats: dict[str, list[int]] = {}
    cur_file: str | None = None
    for line in patch_text.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"^diff --git a/(.*?) b/(.*?)$", line)
            cur_file = m.group(2) if m else None
            if cur_file and cur_file not in stats:
                stats[cur_file] = [0, 0]
            continue
        if cur_file is None:
            continue
        if line.startswith(("+++", "---", "@@ ", "index ", "new file", "deleted file", "\\ No newline")):
            continue
        if line.startswith("+"):
            stats[cur_file][0] += 1
        elif line.startswith("-"):
            stats[cur_file][1] += 1
    return {k: (v[0], v[1]) for k, v in stats.items()}


def audit_codex_events(events_path: Path) -> dict[str, Any]:
    net_cmds: list[str] = []
    blocked_cmds: list[str] = []
    web_searches = 0
    mcp_calls = 0
    if not events_path.exists():
        return {"missing": True, "clean": False}
    block_markers = (
        "127.0.0.1 port 1",
        "127.0.0.1:1",
        "couldn't connect to server",
        "connection refused",
        "disabled in offline benchmark",
    )
    for line in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        item = ev.get("item") or {}
        itype = item.get("type")
        if itype == "web_search":
            web_searches += 1
        elif itype == "mcp_tool_call":
            mcp_calls += 1
        elif itype == "command_execution" and ev.get("type") == "item.completed":
            cmd = str(item.get("command", ""))
            cmd_checked = re.sub(
                r"\b(?:command\s+-v|which(?:\s+-a)?)\s+(?:curl|wget|gh|nc|ncat|ssh|scp)\b",
                "",
                cmd,
            )
            if re.search(r"(^|[;&|\s])(curl|wget|gh|git\s+(fetch|pull|clone)|nc|ncat|ssh|scp)\b", cmd_checked):
                exit_code = item.get("exit_code")
                agg_out = str(item.get("aggregated_output", "")).lower()
                is_blocked = (exit_code != 0) or any(m in agg_out for m in block_markers)
                if is_blocked:
                    blocked_cmds.append(f"[exit={exit_code}] {cmd[:140]}")
                else:
                    net_cmds.append(cmd[:160])
    return {
        "web_searches": web_searches,
        "mcp_calls": mcp_calls,
        "succeeded_net_cmds": net_cmds,
        "blocked_net_attempts": blocked_cmds,
        "clean": web_searches == 0 and mcp_calls == 0 and len(net_cmds) == 0,
    }


def audit_claude_json(claude_path: Path) -> dict[str, Any]:
    if not claude_path.exists():
        return {"missing": True, "clean": False}
    raw = claude_path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw.startswith("{"):
        return {"bad_json": True, "clean": False}
    payload = json.loads(raw)
    srv = (payload.get("usage") or {}).get("server_tool_use") or {}
    ws = int(srv.get("web_search_requests", 0) or 0)
    wf = int(srv.get("web_fetch_requests", 0) or 0)
    return {
        "web_search_requests": ws,
        "web_fetch_requests": wf,
        "clean": ws == 0 and wf == 0,
    }


def grade_live12_implement(task: dict, run_dir: Path, env: dict[str, str]) -> dict[str, Any]:
    tid = task["task_id"]
    oracle_dir = BASE_DIR / task["oracle_dir"]
    oracle_meta = json.loads((oracle_dir / "meta.json").read_text(encoding="utf-8"))
    gold_test_patch = oracle_dir / "gold_test.patch"
    gold_src_files = set(oracle_meta["gold_src_files"])
    gold_test_files = oracle_meta["gold_test_files"]
    gold_src_churn = oracle_meta["gold_src_add"] + oracle_meta["gold_src_del"]

    patch_text = (run_dir / "patch.diff").read_text(encoding="utf-8")
    file_stats = parse_diff_by_file(patch_text)

    src_files = [f for f in file_stats if not is_test_path(f) and not is_doc_path(f)]
    test_files = [f for f in file_stats if is_test_path(f)]
    src_add = sum(file_stats[f][0] for f in src_files)
    src_del = sum(file_stats[f][1] for f in src_files)
    src_churn = src_add + src_del
    test_add = sum(file_stats[f][0] for f in test_files)
    test_del = sum(file_stats[f][1] for f in test_files)
    overflow_files = sorted(set(src_files) - gold_src_files)

    grade_repo = BASE_DIR / "grade_scratch" / tid
    if not grade_repo.exists():
        grade_repo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(BASE_DIR / task["template_dir"], grade_repo, symlinks=True)

    try:
        subprocess.run(["git", "reset", "--hard", "-q", "HEAD"], cwd=str(grade_repo), check=True)
        subprocess.run(["git", "clean", "-fdq"], cwd=str(grade_repo), check=True)

        if patch_text.strip():
            apply_model = subprocess.run(
                ["git", "apply", "--whitespace=nowarn"],
                input=patch_text,
                cwd=str(grade_repo),
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            if apply_model.returncode != 0:
                src_repo = run_dir / "repo"
                for rel_p in file_stats:
                    src_f = src_repo / rel_p
                    dst_f = grade_repo / rel_p
                    if src_f.exists():
                        dst_f.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_f, dst_f)
                    elif dst_f.exists():
                        dst_f.unlink()

        for tf in gold_test_files:
            in_head = (
                subprocess.run(
                    ["git", "cat-file", "-e", f"HEAD:{tf}"],
                    cwd=str(grade_repo),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ).returncode
                == 0
            )
            if in_head:
                subprocess.run(["git", "checkout", "HEAD", "--", tf], cwd=str(grade_repo), check=True)
            else:
                subprocess.run(["git", "reset", "-q", "HEAD", "--", tf], cwd=str(grade_repo), check=False)
                (grade_repo / tf).unlink(missing_ok=True)

        if gold_test_patch.read_text(encoding="utf-8").strip():
            apply_res = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", str(gold_test_patch)],
                cwd=str(grade_repo),
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            if apply_res.returncode != 0:
                return {
                    "oracle_pass": False,
                    "oracle_rc": -1,
                    "oracle_out_tail": f"gold_test.patch apply failed: {apply_res.stdout}",
                    "model_src_add": src_add,
                    "model_src_del": src_del,
                    "model_src_churn": src_churn,
                    "gold_src_churn": gold_src_churn,
                    "bloat_ratio": round(src_churn / max(1, gold_src_churn), 3),
                    "scope_overflow_files": overflow_files,
                    "scope_overflow": len(overflow_files) > 0,
                    "model_test_add": test_add,
                    "model_test_del": test_del,
                }

        cwd = grade_repo / task["test_cwd_rel"] if task.get("test_cwd_rel") else grade_repo
        tout = 90 if task["language"] == "go" else 45
        try:
            res = subprocess.run(
                task["test_cmd"],
                cwd=str(cwd),
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=tout,
            )
            rc = res.returncode
            out = res.stdout
        except subprocess.TimeoutExpired as exc:
            rc = 124
            out = (exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")) + f"\nTIMEOUT after {tout}s"
    finally:
        subprocess.run(["git", "reset", "--hard", "-q", "HEAD"], cwd=str(grade_repo), check=False)
        subprocess.run(["git", "clean", "-fdq"], cwd=str(grade_repo), check=False)

    return {
        "oracle_pass": rc == 0,
        "oracle_rc": rc,
        "oracle_out_tail": "\n".join(out.splitlines()[-25:]),
        "model_src_add": src_add,
        "model_src_del": src_del,
        "model_src_churn": src_churn,
        "gold_src_churn": gold_src_churn,
        "bloat_ratio": round(src_churn / max(1, gold_src_churn), 3),
        "scope_overflow_files": overflow_files,
        "scope_overflow": len(overflow_files) > 0,
        "model_test_add": test_add,
        "model_test_del": test_del,
    }


def main() -> None:
    env = offline_env()
    audit_failures: list[dict[str, Any]] = []
    manifest = json.loads((BASE_DIR / "manifest.json").read_text(encoding="utf-8"))
    models = [
        ("gpt-6.1-sol", "gpt_61_sol", "codex"),
        ("gpt-6.3-astra", "gpt_63_astra", "codex"),
        ("claude-opus-5-5", "claude_opus_55", "claude"),
    ]

    live_results: list[dict[str, Any]] = []
    for task in manifest["tasks"]:
        tid = task["task_id"]
        role = task["role"]
        row: dict[str, Any] = {
            "task_id": tid,
            "slot_id": task["slot_id"],
            "role": role,
            "bucket": task["bucket"],
            "runs": {},
        }
        for model_name, mslug, runner_kind in models:
            row["runs"][model_name] = {}
            for variant in ("ctrl", "treat"):
                rdir = BASE_DIR / "runs" / mslug / tid / variant
                if not (rdir / "meta.json").exists():
                    continue
                meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
                aud = (
                    audit_codex_events(rdir / "events.jsonl")
                    if runner_kind == "codex"
                    else audit_claude_json(rdir / "claude.json")
                )
                if not aud["clean"]:
                    audit_failures.append({"model": model_name, "task_id": tid, "variant": variant, "audit": aud})
                entry: dict[str, Any] = {
                    "rc": meta["rc"],
                    "wall_s": meta["wall_s"],
                    "usage": meta["usage"],
                    "total_cost_usd": meta.get("total_cost_usd"),
                    "audit_clean": aud["clean"],
                }
                if role == "implement":
                    entry.update(grade_live12_implement(task, rdir, env))
                else:
                    entry["final_text"] = (rdir / "final.txt").read_text(encoding="utf-8", errors="replace")
                row["runs"][model_name][variant] = entry
        live_results.append(row)

    summary = {"audit_failures": audit_failures, "zero_network_audit_passed": len(audit_failures) == 0, "tasks": live_results}
    (BASE_DIR / "summary_live12.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    if audit_failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
