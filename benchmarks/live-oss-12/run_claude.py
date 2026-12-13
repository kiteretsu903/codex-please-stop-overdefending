#!/usr/bin/env python3
"""Run claude-opus-5-5 (high) offline on L01-L12 (ctrl vs treat)."""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent.parent
MANIFEST = BASE_DIR / "manifest.json"
PRINCIPLES_PATH = REPO_ROOT / "AGENTS.md"
RUNS_ROOT = BASE_DIR / "runs" / "claude_opus_55"


def build_offline_env() -> dict[str, str]:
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
    return env


def clone_template(tmpl_dir: Path, repo_dir: Path) -> None:
    if repo_dir.exists():
        shutil.rmtree(repo_dir)
    repo_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(tmpl_dir, repo_dir, symlinks=True)


def run_one(task: dict, variant: str) -> dict:
    tid = task["task_id"]
    run_dir = RUNS_ROOT / tid / variant
    repo_dir = run_dir / "repo"
    meta_file = run_dir / "meta.json"
    if meta_file.exists():
        old = json.loads(meta_file.read_text(encoding="utf-8"))
        if old.get("rc") == 0:
            return old

    tools = "Read,Edit,Write,Glob,Grep,Bash" if task["role"] == "implement" else "Read,Glob,Grep"
    tmpl_dir = BASE_DIR / task["template_dir"]
    env = build_offline_env()

    last_rec = {}
    for attempt in range(1, 4):
        clone_template(tmpl_dir, repo_dir)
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
            "claude-opus-5-5",
            "--effort",
            "high",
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
        try:
            res = subprocess.run(cmd, input=task["prompt"], cwd=str(repo_dir), env=env, text=True, capture_output=True, timeout=600)
            rc = res.returncode
            stdout_text = res.stdout
            stderr_text = res.stderr
        except subprocess.TimeoutExpired as exc:
            rc = 124
            stdout_text = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr_text = "TIMEOUT"
        wall_s = round(time.monotonic() - t0, 2)

        payload = {}
        if stdout_text.strip().startswith("{"):
            try:
                payload = json.loads(stdout_text)
            except json.JSONDecodeError:
                payload = {}

        usage = payload.get("usage") or {}
        srv = usage.get("server_tool_use") or {}
        final_text = payload.get("result", "")

        patch = ""
        if task["role"] == "implement":
            subprocess.run(["git", "add", "-N", "."], cwd=str(repo_dir), check=False)
            patch = subprocess.check_output(["git", "diff", "HEAD"], cwd=str(repo_dir), text=True)

        (run_dir / "claude.json").write_text(stdout_text, encoding="utf-8")
        (run_dir / "stderr.txt").write_text(stderr_text, encoding="utf-8")
        (run_dir / "final.txt").write_text(final_text, encoding="utf-8")
        (run_dir / "patch.diff").write_text(patch, encoding="utf-8")

        last_rec = {
            "model": "claude-opus-5-5",
            "task_id": tid,
            "role": task["role"],
            "variant": variant,
            "attempt": attempt,
            "rc": rc,
            "is_error": bool(payload.get("is_error", False)),
            "wall_s": wall_s,
            "total_cost_usd": payload.get("total_cost_usd"),
            "usage": {
                "input_tokens": int(usage.get("input_tokens", 0) or 0),
                "cache_creation_input_tokens": int(usage.get("cache_creation_input_tokens", 0) or 0),
                "cache_read_input_tokens": int(usage.get("cache_read_input_tokens", 0) or 0),
                "output_tokens": int(usage.get("output_tokens", 0) or 0),
            },
            "web_search_requests": int(srv.get("web_search_requests", 0) or 0),
            "web_fetch_requests": int(srv.get("web_fetch_requests", 0) or 0),
        }
        meta_file.write_text(json.dumps(last_rec, indent=2), encoding="utf-8")
        if rc == 0 and not last_rec["is_error"]:
            return last_rec
        time.sleep(3 * attempt)
    return last_rec


def main() -> None:
    RUNS_ROOT.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    jobs = [(t, v) for t in manifest["tasks"] for v in ("ctrl", "treat")]

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for fut in concurrent.futures.as_completed([pool.submit(run_one, *j) for j in jobs]):
            results.append(fut.result())

    results.sort(key=lambda r: (r["task_id"], r["variant"]))
    (RUNS_ROOT / "run_index_claude.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"COMPLETED Claude: {len(results)} runs")


if __name__ == "__main__":
    main()
