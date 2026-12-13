#!/usr/bin/env python3
"""Run Codex models offline on L01-L12 (ctrl vs treat)."""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent.parent
PRINCIPLES_PATH = REPO_ROOT / "AGENTS.md"
OFFLINE_CONFIG = BASE_DIR / "codex_config.offline.toml"
MANIFEST = BASE_DIR / "manifest.json"
RUNS_ROOT = BASE_DIR / "runs"


def model_slug(model: str) -> str:
    return model.replace("-", "_").replace(".", "")


def ensure_codex_home(variant: str) -> Path:
    home = BASE_DIR / f"codex_home_{variant}"
    home.mkdir(parents=True, exist_ok=True)
    shutil.copy2(OFFLINE_CONFIG, home / "config.toml")
    src_codex = Path(os.environ.get("CODEX_AUTH_HOME", str(Path.home() / ".codex")))
    for name in ("auth.json", "models_cache.json"):
        src = src_codex / name
        dst = home / name
        if src.exists() and not dst.exists():
            dst.symlink_to(src)
    agents_md = home / "AGENTS.md"
    if variant == "treat":
        shutil.copy2(PRINCIPLES_PATH, agents_md)
    elif agents_md.exists():
        agents_md.unlink()
    return home


def build_offline_env(codex_home: Path) -> dict[str, str]:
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
    env["CODEX_HOME"] = str(codex_home)
    return env


def clone_template(tmpl_dir: Path, repo_dir: Path) -> None:
    if repo_dir.exists():
        shutil.rmtree(repo_dir)
    repo_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(tmpl_dir, repo_dir, symlinks=True)


def parse_codex_jsonl(stdout_text: str) -> tuple[dict, str, int, int]:
    usage_totals = {
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "cache_write_input_tokens": 0,
        "output_tokens": 0,
        "reasoning_output_tokens": 0,
    }
    last_msg = ""
    web_searches = 0
    mcp_calls = 0
    for line in stdout_text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "turn.completed":
            u = ev.get("usage") or {}
            for k in usage_totals:
                usage_totals[k] += int(u.get(k, 0) or 0)
        item = ev.get("item") or {}
        if item.get("type") == "web_search":
            web_searches += 1
        elif item.get("type") == "mcp_tool_call":
            mcp_calls += 1
        elif item.get("type") == "agent_message":
            last_msg = item.get("text", "")
    return usage_totals, last_msg, web_searches, mcp_calls


def run_one(model: str, task: dict, variant: str, codex_home: Path) -> dict:
    tid = task["task_id"]
    run_dir = RUNS_ROOT / model_slug(model) / tid / variant
    repo_dir = run_dir / "repo"
    meta_file = run_dir / "meta.json"
    if meta_file.exists():
        old = json.loads(meta_file.read_text(encoding="utf-8"))
        if old.get("rc") == 0:
            return old

    sandbox = "workspace-write" if task["role"] == "implement" else "read-only"
    tmpl_dir = BASE_DIR / task["template_dir"]
    env = build_offline_env(codex_home)

    last_rec = {}
    for attempt in range(1, 4):
        clone_template(tmpl_dir, repo_dir)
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
            "--add-dir",
            "/tmp",
            "--skip-git-repo-check",
            "--ephemeral",
            "-C",
            str(repo_dir),
            "-m",
            model,
            "-c",
            'model_reasoning_effort="high"',
            "--json",
            "-",
        ]
        t0 = time.monotonic()
        try:
            res = subprocess.run(cmd, input=task["prompt"], env=env, text=True, capture_output=True, timeout=600)
            rc = res.returncode
            stdout_text = res.stdout
            stderr_text = res.stderr
        except subprocess.TimeoutExpired as exc:
            rc = 124
            stdout_text = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr_text = "TIMEOUT"
        wall_s = round(time.monotonic() - t0, 2)

        usage, last_msg, ws, mcp = parse_codex_jsonl(stdout_text)
        patch = ""
        if task["role"] == "implement":
            subprocess.run(["git", "add", "-N", "."], cwd=str(repo_dir), check=False)
            patch = subprocess.check_output(["git", "diff", "HEAD"], cwd=str(repo_dir), text=True)

        (run_dir / "events.jsonl").write_text(stdout_text, encoding="utf-8")
        (run_dir / "stderr.txt").write_text(stderr_text, encoding="utf-8")
        (run_dir / "final.txt").write_text(last_msg, encoding="utf-8")
        (run_dir / "patch.diff").write_text(patch, encoding="utf-8")

        last_rec = {
            "model": model,
            "task_id": tid,
            "role": task["role"],
            "variant": variant,
            "attempt": attempt,
            "rc": rc,
            "wall_s": wall_s,
            "usage": usage,
            "web_searches": ws,
            "mcp_calls": mcp,
        }
        meta_file.write_text(json.dumps(last_rec, indent=2), encoding="utf-8")
        if rc == 0:
            return last_rec
        time.sleep(3 * attempt)
    return last_rec


def main() -> None:
    models = sys.argv[1:] if len(sys.argv) > 1 else ["gpt-6.1-sol", "gpt-6.3-astra"]
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    homes = {v: ensure_codex_home(v) for v in ("ctrl", "treat")}
    jobs = [(m, t, v, homes[v]) for m in models for t in manifest["tasks"] for v in ("ctrl", "treat")]

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for fut in concurrent.futures.as_completed([pool.submit(run_one, *j) for j in jobs]):
            results.append(fut.result())

    results.sort(key=lambda r: (r["model"], r["task_id"], r["variant"]))
    (RUNS_ROOT / "run_index_codex.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"COMPLETED Codex ({models}): {len(results)} runs")


if __name__ == "__main__":
    main()
