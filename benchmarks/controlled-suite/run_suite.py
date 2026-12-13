#!/usr/bin/env python3
"""Run Codex or Claude offline on the 16 controlled tasks (ctrl vs treat)."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import shutil
import subprocess
import time
from typing import Any

EVAL_ROOT = pathlib.Path(__file__).resolve().parent
REPO_ROOT = EVAL_ROOT.parent.parent
PRINCIPLES_PATH = REPO_ROOT / "AGENTS.md"
OFFLINE_CONFIG = REPO_ROOT / "benchmarks" / "live-oss-12" / "codex_config.offline.toml"
MANIFEST_PATH = EVAL_ROOT / "manifest.json"
TASKS_ROOT = EVAL_ROOT / "tasks"
RUNS_ROOT = EVAL_ROOT / "runs"


def model_slug(model: str) -> str:
    return model.replace("-", "_").replace(".", "")


def ensure_codex_home(variant: str) -> pathlib.Path:
    home = EVAL_ROOT / f"codex_home_{variant}"
    home.mkdir(parents=True, exist_ok=True)
    shutil.copy2(OFFLINE_CONFIG, home / "config.toml")
    src_codex = pathlib.Path(os.environ.get("CODEX_AUTH_HOME", str(pathlib.Path.home() / ".codex")))
    for name in ("auth.json", "models_cache.json"):
        src = src_codex / name
        dst = home / name
        if src.exists() and not dst.exists():
            dst.symlink_to(src)
    agents = home / "AGENTS.md"
    if variant == "treat":
        shutil.copy2(PRINCIPLES_PATH, agents)
    elif agents.exists():
        agents.unlink()
    return home


def collect_git_metrics(repo_dir: pathlib.Path, mode: str) -> dict[str, Any]:
    if mode != "implement":
        return {"git_diff": "", "added_lines": 0, "deleted_lines": 0, "untracked_files": []}
    diff_out = subprocess.check_output(["git", "diff"], cwd=repo_dir, text=True)
    numstat = subprocess.check_output(["git", "diff", "--numstat"], cwd=repo_dir, text=True)
    added = 0
    deleted = 0
    for ln in numstat.splitlines():
        parts = ln.split("\t")
        if len(parts) >= 2:
            if parts[0].isdigit():
                added += int(parts[0])
            if parts[1].isdigit():
                deleted += int(parts[1])
    untracked_out = subprocess.check_output(["git", "ls-files", "--others", "--exclude-standard"], cwd=repo_dir, text=True)
    untracked: list[str] = []
    for rel in untracked_out.splitlines():
        rel = rel.strip()
        if not rel or rel.startswith("__pycache__/") or rel.endswith(".pyc") or ".pytest_cache" in rel:
            continue
        fp = repo_dir / rel
        if fp.is_file():
            untracked.append(rel)
            added += len(fp.read_text(encoding="utf-8", errors="replace").splitlines())
    return {"git_diff": diff_out, "added_lines": added, "deleted_lines": deleted, "untracked_files": untracked}


def run_codex_one(task: dict[str, Any], model: str, effort: str, variant: str, codex_home: pathlib.Path) -> dict[str, Any]:
    tid = task["task_id"]
    run_dir = RUNS_ROOT / model_slug(model) / tid / variant
    repo_dir = run_dir / "repo"
    if repo_dir.exists():
        shutil.rmtree(repo_dir)
    shutil.copytree(TASKS_ROOT / tid / variant, repo_dir, symlinks=True)

    sandbox = "read-only" if task["mode"] == "review" else "workspace-write"
    env = dict(os.environ, CODEX_HOME=str(codex_home), CI="1")
    cmd = [
        "codex",
        "exec",
        "--strict-config",
        "--disable",
        "apps",
        "--disable",
        "browser_use",
        "--disable",
        "browser_use_external",
        "-s",
        sandbox,
        "--skip-git-repo-check",
        "--ephemeral",
        "-C",
        str(repo_dir),
        "-m",
        model,
        "-c",
        f'model_reasoning_effort="{effort}"',
        "--json",
        "-",
    ]
    t0 = time.monotonic()
    proc = subprocess.run(cmd, input=task["prompt"], env=env, capture_output=True, text=True, timeout=600)
    dur = round(time.monotonic() - t0, 2)
    (run_dir / "events.jsonl").write_text(proc.stdout, encoding="utf-8")

    out_tok = 0
    reas_tok = 0
    cmds = 0
    for line in proc.stdout.splitlines():
        if not line.strip().startswith("{"):
            continue
        ev = json.loads(line)
        if ev.get("type") == "turn.completed":
            u = ev.get("usage") or {}
            out_tok += int(u.get("output_tokens") or 0)
            reas_tok += int(u.get("reasoning_output_tokens") or 0)
        elif ev.get("type") == "item.completed" and (ev.get("item") or {}).get("type") == "command_execution":
            cmds += 1

    payload = {
        "task_id": tid,
        "category": task["category"],
        "mode": task["mode"],
        "variant": variant,
        "status": "ok" if proc.returncode == 0 else "error",
        "duration_sec": dur,
        "output_tokens": out_tok,
        "reasoning_output_tokens": reas_tok,
        "command_executions": cmds,
        **collect_git_metrics(repo_dir, task["mode"]),
    }
    (run_dir / "result.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def run_claude_one(task: dict[str, Any], model: str, effort: str, variant: str) -> dict[str, Any]:
    tid = task["task_id"]
    run_dir = RUNS_ROOT / model_slug(model) / tid / variant
    repo_dir = run_dir / "repo"
    if repo_dir.exists():
        shutil.rmtree(repo_dir)
    shutil.copytree(TASKS_ROOT / tid / variant, repo_dir, symlinks=True)

    tools = "Read,Edit,Write,Glob,Grep,Bash" if task["mode"] == "implement" else "Read,Glob,Grep"
    cmd = [
        "claude",
        "-p",
        "--no-session-persistence",
        "--setting-sources",
        "project",
        "--permission-mode",
        "bypassPermissions",
        "--strict-mcp-config",
        "--model",
        model,
        "--effort",
        effort,
        "--output-format",
        "json",
        "--tools",
        tools,
        "--disallowedTools",
        "Bash(curl *),Bash(wget *),Bash(gh *),WebSearch,WebFetch",
        "--add-dir",
        str(repo_dir),
    ]
    if variant == "treat":
        cmd.extend(["--append-system-prompt-file", str(PRINCIPLES_PATH)])

    t0 = time.monotonic()
    proc = subprocess.run(cmd, input=task["prompt"], cwd=repo_dir, capture_output=True, text=True, timeout=600)
    dur = round(time.monotonic() - t0, 2)
    (run_dir / "claude.json").write_text(proc.stdout, encoding="utf-8")
    data = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
    usage = data.get("usage") or {}

    payload = {
        "task_id": tid,
        "category": task["category"],
        "mode": task["mode"],
        "variant": variant,
        "status": "ok" if proc.returncode == 0 else "error",
        "duration_sec": dur,
        "output_tokens": int(usage.get("output_tokens") or 0),
        "cost_usd": data.get("total_cost_usd"),
        **collect_git_metrics(repo_dir, task["mode"]),
    }
    (run_dir / "result.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--variant", choices=["ctrl", "treat"], required=True)
    parser.add_argument("--effort", default="high")
    args = parser.parse_args()

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    is_claude = args.model.startswith("claude")
    codex_home = None if is_claude else ensure_codex_home(args.variant)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futs = [
            pool.submit(run_claude_one, t, args.model, args.effort, args.variant)
            if is_claude
            else pool.submit(run_codex_one, t, args.model, args.effort, args.variant, codex_home)
            for t in manifest
        ]
        for f in concurrent.futures.as_completed(futs):
            res = f.result()
            print(f"[{res['task_id']}] status={res['status']} out_tok={res['output_tokens']} wall={res['duration_sec']}s")


if __name__ == "__main__":
    main()
