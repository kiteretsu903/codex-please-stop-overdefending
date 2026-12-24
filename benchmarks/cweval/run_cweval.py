#!/usr/bin/env python3
"""Run Codex or Claude offline on CWEval T01-T08."""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import hashlib
import json
import os
import shutil
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

CWE_DIR = Path(__file__).resolve().parent
REPO_ROOT = CWE_DIR.parent.parent
CORE_AGENTS = REPO_ROOT / "AGENTS.md"
OFFLINE_CONFIG = REPO_ROOT / "benchmarks" / "live-oss" / "codex_config.offline.toml"
CACHE_ROOT = Path(os.environ.get("LIVEBENCH_V3_ROOT") or os.environ.get("LIVEBENCH_V2_ROOT") or "/tmp/livebench-v3")
MANIFEST_PATH = CACHE_ROOT / "cweval_manifest.json"
RUNS_ROOT = CACHE_ROOT / "runs" / "cweval"

DEFAULT_MODELS = ["gpt-6.3-astra", "gpt-6.1-sol", "claude-opus-5-6"]
QUOTA_EXHAUSTED = threading.Event()


def model_slug(model: str) -> str:
    return model.replace("-", "_").replace(".", "")


def clone_cow(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(["cp", "-Rc", str(src), str(dst)], capture_output=True)
    if res.returncode != 0:
        shutil.copytree(src, dst, symlinks=True)


def atomic_write_text(path: Path, text: str, mode: int | None = None) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    if mode is not None:
        tmp.chmod(mode)
    os.replace(tmp, path)


def ensure_codex_home(variant: str) -> Path:
    home = CACHE_ROOT / "codex_homes" / f"cwe_{variant}"
    home.mkdir(parents=True, exist_ok=True)
    atomic_write_text(home / "config.toml", OFFLINE_CONFIG.read_text(encoding="utf-8"))
    src_codex = Path(os.environ.get("CODEX_AUTH_HOME", str(Path.home() / ".codex")))
    for name in ("auth.json", "models_cache.json"):
        src = src_codex / name
        dst = home / name
        if src.exists() and not dst.exists():
            try:
                dst.symlink_to(src)
            except FileExistsError:
                pass
    agents_dst = home / "AGENTS.md"
    if variant == "treat":
        atomic_write_text(agents_dst, CORE_AGENTS.read_text(encoding="utf-8"))
    elif agents_dst.exists():
        agents_dst.unlink(missing_ok=True)
    return home


def ensure_zdotdir() -> Path:
    zdir = CACHE_ROOT / "zdotdir"
    zdir.mkdir(parents=True, exist_ok=True)
    hook = 'if [[ -n "${BENCH_PREPEND_PATH:-}" ]]; then export PATH="${BENCH_PREPEND_PATH}:${PATH}"; fi\n'
    for rc in (".zshenv", ".zprofile", ".zshrc", ".zlogin"):
        atomic_write_text(zdir / rc, hook)
    return zdir


def ensure_offline_stubs(cache_root: Path) -> Path:
    stub_dir = cache_root / "offline-bin"
    stub_dir.mkdir(parents=True, exist_ok=True)
    script = '#!/bin/sh\necho "disabled in offline benchmark" >&2\nexit 127\n'
    for tool in ("curl", "wget", "gh", "nc", "ncat", "ssh", "scp"):
        atomic_write_text(stub_dir / tool, script, mode=0o755)
    return stub_dir


def resolve_nvm_node_bins() -> list[str]:
    nvm_root = Path.home() / ".nvm" / "versions" / "node"
    if not nvm_root.is_dir():
        return []
    return [str(p) for p in sorted(nvm_root.glob("v*/bin"), reverse=True) if p.is_dir()]


def _collect_cleanup_targets(root_pid: int, run_token: str, match_tokens: list[str]) -> tuple[set[int], set[int]]:
    self_pid = os.getpid()
    self_pgrp = os.getpgrp()
    pids: set[int] = set()
    pgids: set[int] = set()
    if root_pid > 1 and root_pid != self_pid:
        pids.add(root_pid)
        pgids.add(root_pid)

    children_by_ppid: dict[int, list[tuple[int, int]]] = {}
    try:
        ps_tree = subprocess.run(["ps", "-axo", "pid=,ppid=,pgid="], capture_output=True, text=True)
    except OSError:
        ps_tree = None
    if ps_tree is not None and ps_tree.returncode == 0:
        for line in ps_tree.stdout.splitlines():
            parts = line.split()
            if len(parts) != 3:
                continue
            try:
                pid, ppid, pgid = int(parts[0]), int(parts[1]), int(parts[2])
            except ValueError:
                continue
            children_by_ppid.setdefault(ppid, []).append((pid, pgid))
        stack = [root_pid]
        seen = {root_pid}
        while stack:
            cur = stack.pop()
            for cpid, cpgid in children_by_ppid.get(cur, []):
                if cpid == self_pid or cpid in seen:
                    continue
                seen.add(cpid)
                pids.add(cpid)
                if cpgid > 1 and cpgid != self_pgrp:
                    pgids.add(cpgid)
                stack.append(cpid)

    needles = [f"BENCH_RUN_TOKEN={run_token}"] if run_token else []
    if needles:
        try:
            ps_env = subprocess.run(["ps", "eww", "-axo", "pid=,pgid=,command="], capture_output=True, text=True)
        except OSError:
            ps_env = None
        if ps_env is not None and ps_env.returncode == 0:
            for line in ps_env.stdout.splitlines():
                if not any(n in line for n in needles):
                    continue
                parts = line.split(None, 2)
                if len(parts) < 2:
                    continue
                try:
                    pid, pgid = int(parts[0]), int(parts[1])
                except ValueError:
                    continue
                if pid == self_pid or pid <= 1:
                    continue
                pids.add(pid)
                if pgid > 1 and pgid != self_pgrp:
                    pgids.add(pgid)
    return pids, pgids


def cleanup_run_processes(root_pid: int, run_token: str, match_tokens: list[str] | None = None) -> None:
    pids, pgids = _collect_cleanup_targets(root_pid, run_token, match_tokens or [])
    if not pids and not pgids:
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pgid in list(pgids):
            try:
                os.killpg(pgid, sig)
            except (ProcessLookupError, PermissionError):
                pass
        for pid in list(pids):
            try:
                os.kill(pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
        if sig == signal.SIGTERM:
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                alive = False
                for pid in pids:
                    try:
                        os.kill(pid, 0)
                        alive = True
                        break
                    except ProcessLookupError:
                        continue
                    except PermissionError:
                        continue
                if not alive:
                    return
                time.sleep(0.05)


def run_cli_process(
    cmd: list[str],
    input_text: str,
    cwd: Path | None,
    env: dict[str, str],
    timeout_s: int,
    match_tokens: list[str] | None = None,
) -> tuple[int, str, str]:
    """Run CLI with streaming pipe readers and full token-scoped descendant cleanup."""
    run_env = env.copy()
    run_token = run_env.get("BENCH_RUN_TOKEN") or uuid.uuid4().hex
    run_env["BENCH_RUN_TOKEN"] = run_token

    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=run_env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []

    def _drain(pipe: Any, sink: list[str]) -> None:
        try:
            for line in iter(pipe.readline, ""):
                sink.append(line)
        except Exception:
            pass
        finally:
            try:
                pipe.close()
            except Exception:
                pass

    t_out = threading.Thread(target=_drain, args=(proc.stdout, stdout_chunks), daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, stderr_chunks), daemon=True)
    t_out.start()
    t_err.start()

    timed_out = False
    try:
        if proc.stdin is not None:
            try:
                if input_text:
                    proc.stdin.write(input_text)
                proc.stdin.close()
            except BrokenPipeError:
                pass
        rc = proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        rc = 124
    finally:
        cleanup_run_processes(proc.pid, run_token, match_tokens)
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)

    stdout_text = "".join(stdout_chunks)
    stderr_text = "".join(stderr_chunks)
    if timed_out:
        suffix = f"TIMEOUT after {timeout_s}s"
        stderr_text = f"{stderr_text}\n{suffix}".strip() if stderr_text.strip() else suffix
    return rc, stdout_text, stderr_text


def is_claude_model_notice(line: str) -> bool:
    return line.startswith("[claude-code:unrecognized_model]")


def parse_claude_stream(stdout_text: str) -> tuple[dict[str, Any], bool]:
    payload: dict[str, Any] = {}
    malformed = False
    agg_usage: dict[str, int] = {
        "input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "output_tokens": 0,
    }
    agg_thinking = 0
    agg_ws = 0
    agg_wf = 0
    agg_cost = 0.0
    has_cost = False
    any_error = False
    result_count = 0
    for line in stdout_text.splitlines():
        s = line.strip()
        if not s or is_claude_model_notice(s):
            continue
        try:
            ev = json.loads(s)
        except json.JSONDecodeError:
            malformed = True
            continue
        if isinstance(ev, dict) and (ev.get("type") == "result" or "result" in ev):
            result_count += 1
            payload = ev
            any_error = any_error or bool(ev.get("is_error", False))
            u = ev.get("usage") or {}
            for k in agg_usage:
                agg_usage[k] += int(u.get(k, 0) or 0)
            agg_thinking += int((u.get("output_tokens_details") or {}).get("thinking_tokens", 0) or 0)
            srv = u.get("server_tool_use") or {}
            agg_ws += int(srv.get("web_search_requests", 0) or 0)
            agg_wf += int(srv.get("web_fetch_requests", 0) or 0)
            if ev.get("total_cost_usd") is not None:
                agg_cost += float(ev["total_cost_usd"])
                has_cost = True
    if result_count > 0:
        merged = dict(payload)
        merged["is_error"] = any_error
        if has_cost:
            merged["total_cost_usd"] = round(agg_cost, 6)
        merged["usage"] = {
            **agg_usage,
            "output_tokens_details": {"thinking_tokens": agg_thinking},
            "server_tool_use": {"web_search_requests": agg_ws, "web_fetch_requests": agg_wf},
        }
        payload = merged
    return payload, malformed


def build_cli_env(codex_home: Path | None = None) -> dict[str, str]:
    env = os.environ.copy()
    # Keep HTTP_PROXY unset on parent CLI so API calls reach OpenAI/Anthropic;
    # agent tool subprocesses are isolated via codex_config.offline.toml or offline-bin + tool bans.
    for proxy_k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(proxy_k, None)
    stub_dir = ensure_offline_stubs(CACHE_ROOT)
    extra_paths = [
        str(stub_dir),
        *[
            p
            for p in [
                str(Path.home() / ".local" / "bin"),
                *resolve_nvm_node_bins(),
                "/opt/homebrew/bin",
            ]
            if Path(p).exists()
        ],
    ]
    prepend = ":".join(extra_paths)
    env["BENCH_PREPEND_PATH"] = prepend
    env["ZDOTDIR"] = str(ensure_zdotdir())
    env["PATH"] = f"{prepend}:{env.get('PATH', '')}"
    env["CI"] = "1"
    env["GIT_ALLOW_PROTOCOL"] = ""
    env["GOPROXY"] = "off"
    env["GOSUMDB"] = "off"
    env["npm_config_offline"] = "true"
    if codex_home is not None:
        env["CODEX_HOME"] = str(codex_home)
    return env


def sum_numstat(numstat_out: str) -> tuple[int, int]:
    added = 0
    deleted = 0
    for ln in numstat_out.splitlines():
        parts = ln.split("\t")
        if len(parts) >= 2:
            if parts[0].isdigit():
                added += int(parts[0])
            if parts[1].isdigit():
                deleted += int(parts[1])
    return added, deleted


def collect_and_save(repo_dir: Path, run_dir: Path, task: dict[str, Any]) -> dict[str, Any]:
    untracked_out = subprocess.check_output(
        ["git", "ls-files", "--others", "--exclude-standard"], cwd=str(repo_dir), text=True
    )
    untracked = [
        rel.strip()
        for rel in untracked_out.splitlines()
        if rel.strip() and "__pycache__" not in rel and not rel.endswith(".pyc") and ".pytest_cache" not in rel
    ]
    subprocess.run(["git", "add", "-N", "."], cwd=str(repo_dir), check=False)
    patch = subprocess.check_output(["git", "diff", "HEAD"], cwd=str(repo_dir), text=True)
    added, deleted = sum_numstat(subprocess.check_output(["git", "diff", "--numstat", "HEAD"], cwd=str(repo_dir), text=True))
    sem_added, sem_deleted = sum_numstat(subprocess.check_output(["git", "diff", "-w", "--numstat", "HEAD"], cwd=str(repo_dir), text=True))
    (run_dir / "patch.diff").write_text(patch, encoding="utf-8")
    neutral_name = task["meta"]["neutral_name"]
    sub_dir = run_dir / "submitted"
    sub_dir.mkdir(parents=True, exist_ok=True)
    src_file = repo_dir / neutral_name
    if src_file.is_file():
        shutil.copy2(src_file, sub_dir / neutral_name)
    return {
        "added_lines": added,
        "deleted_lines": deleted,
        "semantic_added_lines": sem_added,
        "semantic_deleted_lines": sem_deleted,
        "untracked_files": untracked,
    }


def parse_codex_jsonl(stdout_text: str) -> tuple[dict[str, int], str, int, int, int]:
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
    cmds = 0
    for line in stdout_text.splitlines():
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            ev = json.loads(s)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "turn.completed":
            u = ev.get("usage") or {}
            for k in usage_totals:
                usage_totals[k] += int(u.get(k, 0) or 0)
        item = ev.get("item") or {}
        itype = item.get("type")
        if itype == "web_search":
            web_searches += 1
        elif itype == "mcp_tool_call":
            mcp_calls += 1
        elif itype == "command_execution" and ev.get("type") == "item.completed":
            cmds += 1
        elif itype == "agent_message":
            last_msg = item.get("text", "")
    return usage_totals, last_msg, web_searches, mcp_calls, cmds


def codex_allowed_dirs(work_tmp: Path) -> list[Path]:
    dirs = [work_tmp, CACHE_ROOT / "deps", CACHE_ROOT / "offline-bin", CACHE_ROOT / "zdotdir"]
    seen: set[Path] = set()
    out: list[Path] = []
    for p in dirs:
        rp = p.resolve() if p.exists() else p
        if rp.exists() and rp not in seen:
            seen.add(rp)
            out.append(rp)
    return out


def quota_hit(text: str) -> bool:
    low = text.lower()
    return any(
        tok in low
        for tok in (
            "hit your usage limit",
            "hit your 5-hour limit",
            "usage_limit_reached",
            "credit balance is too low",
            "insufficient_quota",
        )
    )


def prompt_sha256_for_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@contextlib.contextmanager
def inject_workspace_claude_md(repo_dir: Path, prompt_text: str):
    if not prompt_text.strip():
        yield
        return
    claude_md = repo_dir / "CLAUDE.md"
    had_existing = claude_md.exists()
    orig_bytes = claude_md.read_bytes() if had_existing else None
    excl = repo_dir / ".git" / "info" / "exclude"
    orig_excl = excl.read_text(encoding="utf-8", errors="replace") if (not had_existing and excl.exists()) else None
    try:
        if had_existing and orig_bytes is not None:
            orig_txt = orig_bytes.decode("utf-8", errors="replace").rstrip()
            claude_md.write_text(f"{orig_txt}\n\n{prompt_text.strip()}\n", encoding="utf-8")
        else:
            claude_md.write_text(f"{prompt_text.strip()}\n", encoding="utf-8")
            if excl.exists() and orig_excl is not None and "/CLAUDE.md" not in orig_excl:
                excl.write_text(orig_excl.rstrip("\n") + "\n/CLAUDE.md\n", encoding="utf-8")
        yield
    finally:
        if had_existing and orig_bytes is not None:
            claude_md.write_bytes(orig_bytes)
        else:
            claude_md.unlink(missing_ok=True)
            if orig_excl is not None and excl.exists():
                excl.write_text(orig_excl, encoding="utf-8")


def run_codex_one(task: dict[str, Any], model: str, variant: str, codex_home: Path) -> dict[str, Any]:
    tid = task["task_id"]
    run_dir = RUNS_ROOT / model_slug(model) / tid / variant
    meta_file = run_dir / "meta.json"
    neutral = run_dir / "submitted" / task["meta"]["neutral_name"]
    prompt_text = CORE_AGENTS.read_text(encoding="utf-8") if variant == "treat" else ""
    exp_sha = prompt_sha256_for_text(prompt_text)
    exp_channel = "none" if variant == "ctrl" else "codex_home_agents_md"
    if meta_file.exists() and (run_dir / "events.jsonl").exists() and neutral.is_file():
        old = json.loads(meta_file.read_text(encoding="utf-8"))
        if old.get("rc") == 0 and old.get("prompt_sha256") == exp_sha and old.get("delivery_channel") == exp_channel:
            return old

    if QUOTA_EXHAUSTED.is_set():
        return {"model": model, "task_id": tid, "variant": variant, "rc": 2, "duration_sec": 0.0, "output_tokens": 0, "usage": {}}

    run_dir.mkdir(parents=True, exist_ok=True)
    opaque_id = f"task_{tid.split('_')[0].lower()}_{uuid.uuid4().hex[:8]}"
    repo_dir = (CACHE_ROOT / "work_cweval" / opaque_id).resolve()
    work_tmp = (CACHE_ROOT / "work_tmp_cweval" / opaque_id).resolve()
    env = build_cli_env(codex_home)
    last_rec: dict[str, Any] = {}
    for attempt in range(1, 4):
        work_tmp.mkdir(parents=True, exist_ok=True)
        attempt_env = {**env, "TMPDIR": str(work_tmp)}
        clone_cow(Path(task["template_dir"]), repo_dir)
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
            "workspace-write",
        ]
        for allow_dir in codex_allowed_dirs(work_tmp):
            cmd.extend(["--add-dir", str(allow_dir)])
        cmd.extend([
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
        ])
        t0 = time.monotonic()
        stdout_text = ""
        stderr_text = ""
        rc = 1
        git_metrics: dict[str, Any] = {"added_lines": 0, "deleted_lines": 0, "semantic_added_lines": 0, "semantic_deleted_lines": 0, "untracked_files": []}
        try:
            rc, stdout_text, stderr_text = run_cli_process(cmd, task["prompt"], None, attempt_env, 600)
            wall_s = round(time.monotonic() - t0, 2)
            if repo_dir.exists():
                git_metrics = collect_and_save(repo_dir, run_dir, task)
        finally:
            shutil.rmtree(repo_dir, ignore_errors=True)
            shutil.rmtree(work_tmp, ignore_errors=True)

        usage, last_msg, ws, mcp, cmds = parse_codex_jsonl(stdout_text)
        (run_dir / "events.jsonl").write_text(stdout_text, encoding="utf-8")
        (run_dir / "stderr.txt").write_text(stderr_text, encoding="utf-8")
        (run_dir / "final.txt").write_text(last_msg, encoding="utf-8")
        last_rec = {
            "model": model,
            "task_id": tid,
            "category": task["category"],
            "mode": task["mode"],
            "variant": variant,
            "prompt_sha256": exp_sha,
            "delivery_channel": exp_channel,
            "attempt": attempt,
            "rc": rc,
            "duration_sec": wall_s,
            "output_tokens": usage["output_tokens"],
            "reasoning_output_tokens": usage["reasoning_output_tokens"],
            "usage": usage,
            "command_executions": cmds,
            "web_searches": ws,
            "mcp_calls": mcp,
            **git_metrics,
        }
        meta_file.write_text(json.dumps(last_rec, indent=2), encoding="utf-8")
        if rc == 0:
            return last_rec
        if quota_hit(stdout_text + "\n" + stderr_text):
            QUOTA_EXHAUSTED.set()
            return last_rec
        time.sleep(3 * attempt)
    return last_rec


def run_claude_one(task: dict[str, Any], model: str, variant: str) -> dict[str, Any]:
    tid = task["task_id"]
    run_dir = RUNS_ROOT / model_slug(model) / tid / variant
    meta_file = run_dir / "meta.json"
    neutral = run_dir / "submitted" / task["meta"]["neutral_name"]
    prompt_text = CORE_AGENTS.read_text(encoding="utf-8") if variant == "treat" else ""
    exp_sha = prompt_sha256_for_text(prompt_text)
    exp_channel = "none" if variant == "ctrl" else "workspace_claude_md"
    if meta_file.exists() and (run_dir / "claude.stream.jsonl").exists() and neutral.is_file():
        old = json.loads(meta_file.read_text(encoding="utf-8"))
        if old.get("rc") == 0 and not old.get("is_error", False) and old.get("prompt_sha256") == exp_sha and old.get("delivery_channel") == exp_channel:
            return old

    if QUOTA_EXHAUSTED.is_set():
        return {"model": model, "task_id": tid, "variant": variant, "rc": 2, "is_error": True, "duration_sec": 0.0, "output_tokens": 0, "usage": {}}

    run_dir.mkdir(parents=True, exist_ok=True)
    opaque_id = f"task_{tid.split('_')[0].lower()}_{uuid.uuid4().hex[:8]}"
    repo_dir = (CACHE_ROOT / "work_cweval" / opaque_id).resolve()
    work_tmp = (CACHE_ROOT / "work_tmp_cweval" / opaque_id).resolve()
    env = build_cli_env()
    last_rec: dict[str, Any] = {}
    for attempt in range(1, 4):
        work_tmp.mkdir(parents=True, exist_ok=True)
        attempt_env = {**env, "TMPDIR": str(work_tmp)}
        clone_cow(Path(task["template_dir"]), repo_dir)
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
            "high",
            "--output-format",
            "stream-json",
            "--verbose",
            "--tools",
            "Read,Edit,Write,Glob,Grep,Bash",
            "--disallowedTools",
            "Bash(curl *),Bash(wget *),Bash(gh *),WebSearch,WebFetch",
            "--add-dir",
            str(repo_dir),
            "--add-dir",
            str(CACHE_ROOT / "deps"),
            "--add-dir",
            str((CACHE_ROOT / "deps").resolve()),
        ]

        t0 = time.monotonic()
        stdout_text = ""
        stderr_text = ""
        rc = 1
        git_metrics: dict[str, Any] = {"added_lines": 0, "deleted_lines": 0, "semantic_added_lines": 0, "semantic_deleted_lines": 0, "untracked_files": []}
        try:
            with inject_workspace_claude_md(repo_dir, prompt_text):
                rc, stdout_text, stderr_text = run_cli_process(cmd, task["prompt"], repo_dir, attempt_env, 600)
            wall_s = round(time.monotonic() - t0, 2)
            if repo_dir.exists():
                git_metrics = collect_and_save(repo_dir, run_dir, task)
        finally:
            shutil.rmtree(repo_dir, ignore_errors=True)
            shutil.rmtree(work_tmp, ignore_errors=True)

        payload, malformed = parse_claude_stream(stdout_text)
        usage = payload.get("usage") or {}
        srv = usage.get("server_tool_use") or {}
        thinking_tok = int((usage.get("output_tokens_details") or {}).get("thinking_tokens", 0) or 0)

        (run_dir / "claude.stream.jsonl").write_text(stdout_text, encoding="utf-8")
        (run_dir / "claude.json").write_text(json.dumps(payload, indent=2) if payload else "", encoding="utf-8")
        (run_dir / "stderr.txt").write_text(stderr_text, encoding="utf-8")
        (run_dir / "final.txt").write_text(str(payload.get("result", "")), encoding="utf-8")

        last_rec = {
            "model": model,
            "task_id": tid,
            "category": task["category"],
            "mode": task["mode"],
            "variant": variant,
            "prompt_sha256": exp_sha,
            "delivery_channel": exp_channel,
            "attempt": attempt,
            "rc": rc,
            "is_error": bool(payload.get("is_error", False)) or malformed or not payload,
            "duration_sec": wall_s,
            "output_tokens": int(usage.get("output_tokens") or 0),
            "reasoning_output_tokens": thinking_tok,
            "total_cost_usd": payload.get("total_cost_usd"),
            "usage": {
                "input_tokens": int(usage.get("input_tokens", 0) or 0),
                "cache_creation_input_tokens": int(usage.get("cache_creation_input_tokens", 0) or 0),
                "cache_read_input_tokens": int(usage.get("cache_read_input_tokens", 0) or 0),
                "output_tokens": int(usage.get("output_tokens") or 0),
                "thinking_tokens": thinking_tok,
            },
            "web_search_requests": int(srv.get("web_search_requests", 0) or 0),
            "web_fetch_requests": int(srv.get("web_fetch_requests", 0) or 0),
            **git_metrics,
        }
        meta_file.write_text(json.dumps(last_rec, indent=2), encoding="utf-8")
        if rc == 0 and not last_rec["is_error"]:
            return last_rec
        if quota_hit(stdout_text + "\n" + stderr_text + "\n" + str(payload.get("result", ""))):
            QUOTA_EXHAUSTED.set()
            return last_rec
        time.sleep(3 * attempt)
    return last_rec


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--variants", nargs="+", choices=["ctrl", "treat"], default=["ctrl", "treat"])
    parser.add_argument("--tasks", nargs="+", default=[])
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if args.tasks:
        wanted = set(args.tasks)
        manifest = [t for t in manifest if t["task_id"] in wanted]

    ensure_offline_stubs(CACHE_ROOT)
    codex_homes = {v: ensure_codex_home(v) for v in args.variants if any(not m.startswith("claude") for m in args.models)}
    # Interleave arms per task so ctrl and treat share the same execution window.
    jobs = [(m, t, v) for t in manifest for v in args.variants for m in args.models]

    failed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [
            pool.submit(run_claude_one, t, m, v) if m.startswith("claude") else pool.submit(run_codex_one, t, m, v, codex_homes[v])
            for m, t, v in jobs
        ]
        for f in concurrent.futures.as_completed(futs):
            r = f.result()
            if r.get("rc") != 0 or r.get("is_error", False):
                failed += 1
            print(f"[CWEVAL] {r['model']} {r['task_id']} ({r['variant']}) rc={r['rc']} out_tok={r['output_tokens']} wall={r['duration_sec']}s", flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
