#!/usr/bin/env python3
"""Run Codex (gpt-6.3-astra / gpt-6.1-sol) and Claude (claude-opus-5-6) offline on Live OSS benchmarks."""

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
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent.parent
DEFAULT_MANIFEST_PATH = BASE_DIR / "manifest.json"
CORE_AGENTS = REPO_ROOT / "AGENTS.md"
UI_AGENTS = REPO_ROOT / "AGENTS.ui.md"
OFFLINE_CONFIG = BASE_DIR / "codex_config.offline.toml"
CACHE_ROOT = Path(os.environ.get("LIVEBENCH_V3_ROOT") or os.environ.get("LIVEBENCH_V2_ROOT") or "/tmp/livebench-v3")
DEPS = CACHE_ROOT / "deps"
RUNS_ROOT = CACHE_ROOT / "runs" / "live-oss"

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


def combined_ui_prompt_file() -> Path:
    out = CACHE_ROOT / "AGENTS.core_ui.md"
    core = CORE_AGENTS.read_text(encoding="utf-8").strip()
    ui = UI_AGENTS.read_text(encoding="utf-8").strip()
    atomic_write_text(out, f"{core}\n\n{ui}\n")
    return out


def ensure_codex_home(profile: str) -> Path:
    """profile is one of 'ctrl', 'treat_core', 'treat_ui'."""
    home = CACHE_ROOT / "codex_homes" / profile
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
    if profile == "treat_core":
        atomic_write_text(agents_dst, CORE_AGENTS.read_text(encoding="utf-8"))
    elif profile == "treat_ui":
        atomic_write_text(agents_dst, combined_ui_prompt_file().read_text(encoding="utf-8"))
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


def find_docker_bin() -> str | None:
    return shutil.which("docker") or ("/usr/local/bin/docker" if Path("/usr/local/bin/docker").is_file() else None)


def use_container_node(task: dict[str, Any]) -> bool:
    return task.get("repo") == "nodejs/undici" or bool(task.get("container_node"))


def use_container_sys(task: dict[str, Any]) -> bool:
    return bool(task.get("container_sys")) or task.get("language") in ("rust", "c", "cpp")


def ensure_container_sys_shims(cache_root: Path) -> Path:
    docker_bin = find_docker_bin()
    if not docker_bin:
        raise RuntimeError("Docker/OrbStack CLI not found for container-isolated systems toolchain execution.")
    shim_dir = cache_root / "container-sys-bin"
    shim_dir.mkdir(parents=True, exist_ok=True)
    image = os.environ.get("BENCH_CONTAINER_SYS_IMAGE", "bench-sys-toolchain:v1")
    script = (
        "#!/bin/sh\n"
        "set -eu\n"
        'ROOT="${BENCH_REPO_DIR:?BENCH_REPO_DIR must be set}"\n'
        'TMPD="${TMPDIR:-/tmp}"\n'
        'CID_LABEL="bench_token=${BENCH_RUN_TOKEN:-run}"\n'
        'CUR_PWD="$(pwd)"\n'
        f'exec "{docker_bin}" run --rm -i --pull never \\\n'
        "  --network none \\\n"
        '  --label "$CID_LABEL" \\\n'
        "  --cpus 4 --memory 4g --pids-limit 512 \\\n"
        '  -v "$ROOT:$ROOT" \\\n'
        '  -v "$TMPD:$TMPD" \\\n'
        '  -w "$CUR_PWD" \\\n'
        "  -e CI=1 \\\n"
        '  -e TMPDIR="$TMPD" \\\n'
        "  -e CARGO_NET_OFFLINE=true \\\n"
        '  -e CARGO_TARGET_DIR="$TMPD/cargo-target" \\\n'
        '  -e ASAN_OPTIONS="detect_leaks=0:halt_on_error=1" \\\n'
        '  -e UBSAN_OPTIONS="print_stacktrace=1:halt_on_error=1" \\\n'
        f'  "{image}" /usr/bin/timeout -k 5 180 "$(basename "$0")" "$@"\n'
    )
    for tool in ("cargo", "rustc", "rustdoc", "clang", "clang++", "cc", "c++", "gcc", "g++", "cmake", "ctest", "ninja", "make"):
        atomic_write_text(shim_dir / tool, script, mode=0o755)
    return shim_dir


def ensure_container_node_shims(cache_root: Path) -> Path:
    docker_bin = find_docker_bin()
    if not docker_bin:
        raise RuntimeError("Docker/OrbStack CLI not found for container-isolated Node execution.")
    shim_dir = cache_root / "container-node-bin"
    shim_dir.mkdir(parents=True, exist_ok=True)
    image = os.environ.get("BENCH_CONTAINER_NODE_IMAGE", "node:22-bookworm-slim")
    script = (
        "#!/bin/sh\n"
        "set -eu\n"
        'ROOT="${BENCH_REPO_DIR:?BENCH_REPO_DIR must be set}"\n'
        'TMPD="${TMPDIR:-/tmp}"\n'
        'CID_LABEL="bench_token=${BENCH_RUN_TOKEN:-grade}"\n'
        'CUR_PWD="$(pwd)"\n'
        f'exec "{docker_bin}" run --rm -i --pull never \\\n'
        "  --network none \\\n"
        '  --label "$CID_LABEL" \\\n'
        "  --cpus 4 --memory 2g --pids-limit 256 \\\n"
        '  -v "$ROOT:$ROOT" \\\n'
        '  -v "$TMPD:$TMPD" \\\n'
        '  -w "$CUR_PWD" \\\n'
        "  -e CI=1 \\\n"
        '  -e TMPDIR="$TMPD" \\\n'
        f'  "{image}" /usr/bin/timeout -k 5 45 "$(basename "$0")" "$@"\n'
    )
    for tool in ("node", "npm", "npx"):
        atomic_write_text(shim_dir / tool, script, mode=0o755)
    return shim_dir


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


def cleanup_run_processes(root_pid: int, run_token: str, docker_cleanup: bool = False) -> None:
    if docker_cleanup and run_token:
        docker_bin = find_docker_bin()
        if docker_bin:
            try:
                res = subprocess.run(
                    [docker_bin, "ps", "-q", "--filter", f"label=bench_token={run_token}"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                cids = [c.strip() for c in (res.stdout or "").splitlines() if c.strip()]
                if cids:
                    subprocess.run([docker_bin, "rm", "-f", *cids], capture_output=True, text=True, timeout=15)
            except Exception:
                pass

    pids, pgids = _collect_cleanup_targets(root_pid, run_token, [])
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
    docker_cleanup: bool = False,
) -> tuple[int, str, str]:
    """Run CLI with streaming pipe readers and full token-scoped descendant/container cleanup."""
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
        cleanup_run_processes(proc.pid, run_token, docker_cleanup=docker_cleanup)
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


def build_cli_env(task: dict[str, Any], codex_home: Path | None = None) -> dict[str, str]:
    env = os.environ.copy()
    # Keep HTTP_PROXY unset on parent CLI so OpenAI/Anthropic API calls succeed;
    # agent shell subprocesses are isolated via codex_config.offline.toml or offline-bin + tool bans.
    for proxy_k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(proxy_k, None)
    stub_dir = ensure_offline_stubs(CACHE_ROOT)
    container_mode = use_container_node(task)
    container_paths: list[str] = []
    if container_mode:
        if find_docker_bin():
            container_paths.append(str(ensure_container_node_shims(CACHE_ROOT)))
        elif os.environ.get("BENCH_REQUIRE_CONTAINER_NODE") == "1":
            raise RuntimeError(f"Task {task['task_id']} requires container Node isolation, but docker/OrbStack CLI is missing.")
    else:
        cur_node_opts = env.get("NODE_OPTIONS", "")
        if "--no-experimental-webstorage" not in cur_node_opts:
            env["NODE_OPTIONS"] = f"{cur_node_opts} --no-experimental-webstorage".strip()
    if use_container_sys(task):
        container_paths.append(str(ensure_container_sys_shims(CACHE_ROOT)))

    nvm_bins = [] if container_paths else resolve_nvm_node_bins()
    node_paths = [*nvm_bins, "/opt/homebrew/bin"]
    extra_paths = [
        *container_paths,
        str(stub_dir),
        *[
            p
            for p in [
                str(Path.home() / ".local" / "bin"),
                str(DEPS / "gomodcache" / "golang.org" / "toolchain@v0.0.1-go1.27.5.darwin-arm64" / "bin"),
                str(DEPS / "bun" / "node_modules" / ".bin"),
                str(DEPS / "sklearn-venv" / "bin"),
                str(DEPS / "otel-venv" / "bin"),
                *[str(vp) for vp in (DEPS.glob("*-venv/bin"))],
                "/usr/local/go/bin",
                *node_paths,
            ]
            if Path(p).exists()
        ],
    ]
    base_path_parts = [p for p in env.get("PATH", "").split(":") if p and (not container_paths or "/.nvm/" not in p)]
    prepend = ":".join(extra_paths)
    env["BENCH_PREPEND_PATH"] = prepend
    env["ZDOTDIR"] = str(ensure_zdotdir())
    env["PATH"] = ":".join([*extra_paths, *base_path_parts])
    env["GOMODCACHE"] = str(DEPS / "gomodcache")
    env["GOCACHE"] = str(DEPS / "gocache")
    env["GOPROXY"] = "off"
    env["GOSUMDB"] = "off"
    env["GOTOOLCHAIN"] = "local"
    env["GIT_ALLOW_PROTOCOL"] = ""
    env["npm_config_offline"] = "true"
    env["CI"] = "1"
    for k, v in (task.get("test_env") or {}).items():
        env[k] = v
    if codex_home is not None:
        env["CODEX_HOME"] = str(codex_home)
    return env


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
    dirs = [work_tmp, DEPS, DEPS.resolve(), CACHE_ROOT / "offline-bin", CACHE_ROOT / "zdotdir", CACHE_ROOT / "container-sys-bin"]
    seen: set[Path] = set()
    out: list[Path] = []
    for p in dirs:
        rp = p.resolve() if p.exists() else p
        if rp.exists() and rp not in seen:
            seen.add(rp)
            out.append(rp)
    return out


EXTRA_IGNORE = (
    "\n.next/\n.turbo/\n.cache/\n.vite/\n*.tsbuildinfo\n*.log\n*.prof\n*.test\njunit.xml\n.DS_Store\n"
    "target/\n.cargo/\nvendor/\nbuild/\nbuild_*/\ncmake-build*/\nCMakeFiles/\nCMakeCache.txt\ncmake_install.cmake\n"
    "*.o\n*.a\n*.rlib\n*.rmeta\n*.ninja\n.ninja_deps\n.ninja_log\n"
)


def capture_patch(repo_dir: Path) -> str:
    excl = repo_dir / ".git" / "info" / "exclude"
    if excl.exists():
        cur = excl.read_text(encoding="utf-8", errors="replace")
        if "*.tsbuildinfo" not in cur:
            excl.write_text(cur + EXTRA_IGNORE, encoding="utf-8")
    subprocess.run(["git", "add", "-N", "."], cwd=str(repo_dir), check=False)
    return subprocess.check_output(["git", "diff", "HEAD"], cwd=str(repo_dir), text=True)


def run_subdir_name(variant: str, seed: int) -> str:
    return variant if seed == 1 else f"{variant}_seed{seed}"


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


def codex_profile_for(task: dict[str, Any], variant: str) -> str:
    if variant == "ctrl":
        return "ctrl"
    return "treat_ui" if task.get("prompt_profile") == "core+ui" else "treat_core"


def prompt_sha256_for_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def effective_prompt_text(task: dict[str, Any], variant: str, combined_ui: Path) -> str:
    if variant == "ctrl":
        return ""
    p = combined_ui if task.get("prompt_profile") == "core+ui" else CORE_AGENTS
    return p.read_text(encoding="utf-8")


@contextlib.contextmanager
def inject_workspace_claude_md(repo_dir: Path, prompt_text: str):
    """Deliver Claude instructions via native workspace CLAUDE.md and restore before diffing."""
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


def run_codex_one(task: dict[str, Any], model: str, variant: str, homes: dict[str, Path], combined_ui: Path, seed: int = 1) -> dict[str, Any]:
    tid = task["task_id"]
    run_dir = RUNS_ROOT / model_slug(model) / tid / run_subdir_name(variant, seed)
    meta_file = run_dir / "meta.json"
    exp_sha = prompt_sha256_for_text(effective_prompt_text(task, variant, combined_ui))
    exp_channel = "none" if variant == "ctrl" else "codex_home_agents_md"
    if meta_file.exists() and (run_dir / "events.jsonl").exists():
        old = json.loads(meta_file.read_text(encoding="utf-8"))
        if old.get("rc") == 0 and old.get("prompt_sha256") == exp_sha and old.get("delivery_channel") == exp_channel:
            return old

    if QUOTA_EXHAUSTED.is_set():
        return {"model": model, "task_id": tid, "slot_id": task["slot_id"], "variant": variant, "seed": seed, "rc": 2, "wall_s": 0.0, "usage": {}}

    run_dir.mkdir(parents=True, exist_ok=True)
    opaque_id = f"task_{task['slot_id'].lower()}_s{seed}_{uuid.uuid4().hex[:8]}"
    if task["role"] == "review":
        repo_dir = (Path(tempfile.gettempdir()) / f"bench_rev_{uuid.uuid4().hex[:12]}").resolve()
    else:
        repo_dir = (CACHE_ROOT / "work" / opaque_id).resolve()
    work_tmp = (CACHE_ROOT / "work_tmp" / opaque_id).resolve()
    tmpl_dir = CACHE_ROOT / task["template_dir"]
    profile = codex_profile_for(task, variant)
    env = build_cli_env(task, homes[profile])
    sandbox = "workspace-write" if task["role"] == "implement" else "read-only"
    tout = int(task.get("agent_timeout_s") or (720 if task.get("slot_id") in ("L21", "L22", "L23", "L24", "L25") else 600))

    last_rec: dict[str, Any] = {}
    for attempt in range(1, 4):
        work_tmp.mkdir(parents=True, exist_ok=True)
        attempt_env = {**env, "TMPDIR": str(work_tmp), "BENCH_REPO_DIR": str(repo_dir), "BENCH_RUN_TOKEN": uuid.uuid4().hex}
        clone_cow(tmpl_dir, repo_dir)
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
        ]
        if sandbox == "workspace-write":
            for allow_dir in codex_allowed_dirs(work_tmp):
                cmd.extend(["--add-dir", str(allow_dir)])
        if sandbox == "workspace-write" and (task.get("allow_loopback") or use_container_sys(task) or task.get("language") in ("go", "js", "ts")):
            cmd.extend(["-c", "sandbox_workspace_write.network_access=true"])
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
        patch = ""
        stdout_text = ""
        stderr_text = ""
        rc = 1
        try:
            rc, stdout_text, stderr_text = run_cli_process(cmd, task["prompt"], repo_dir, attempt_env, tout, docker_cleanup=use_container_node(task) or use_container_sys(task))
            wall_s = round(time.monotonic() - t0, 2)
            if task["role"] == "implement" and repo_dir.exists():
                patch = capture_patch(repo_dir)
        finally:
            shutil.rmtree(repo_dir, ignore_errors=True)
            shutil.rmtree(work_tmp, ignore_errors=True)

        usage, last_msg, ws, mcp, cmds = parse_codex_jsonl(stdout_text)
        (run_dir / "events.jsonl").write_text(stdout_text, encoding="utf-8")
        (run_dir / "stderr.txt").write_text(stderr_text, encoding="utf-8")
        (run_dir / "final.txt").write_text(last_msg, encoding="utf-8")
        (run_dir / "patch.diff").write_text(patch, encoding="utf-8")

        last_rec = {
            "model": model,
            "task_id": tid,
            "slot_id": task["slot_id"],
            "role": task["role"],
            "variant": variant,
            "seed": seed,
            "prompt_profile": profile if variant != "ctrl" else "none",
            "prompt_sha256": exp_sha,
            "delivery_channel": exp_channel,
            "attempt": attempt,
            "rc": rc,
            "wall_s": wall_s,
            "usage": usage,
            "command_executions": cmds,
            "web_searches": ws,
            "mcp_calls": mcp,
        }
        meta_file.write_text(json.dumps(last_rec, indent=2), encoding="utf-8")
        if rc == 0:
            return last_rec
        if quota_hit(stdout_text + "\n" + stderr_text):
            QUOTA_EXHAUSTED.set()
            return last_rec
        time.sleep(3 * attempt)
    return last_rec


def run_claude_one(task: dict[str, Any], model: str, variant: str, combined_ui: Path, seed: int = 1) -> dict[str, Any]:
    tid = task["task_id"]
    run_dir = RUNS_ROOT / model_slug(model) / tid / run_subdir_name(variant, seed)
    meta_file = run_dir / "meta.json"
    prompt_text = effective_prompt_text(task, variant, combined_ui)
    exp_sha = prompt_sha256_for_text(prompt_text)
    exp_channel = "none" if variant == "ctrl" else "workspace_claude_md"
    if meta_file.exists() and (run_dir / "claude.stream.jsonl").exists():
        old = json.loads(meta_file.read_text(encoding="utf-8"))
        if old.get("rc") == 0 and not old.get("is_error", False) and old.get("prompt_sha256") == exp_sha and old.get("delivery_channel") == exp_channel:
            return old

    if QUOTA_EXHAUSTED.is_set():
        return {"model": model, "task_id": tid, "slot_id": task["slot_id"], "variant": variant, "seed": seed, "rc": 2, "is_error": True, "wall_s": 0.0, "usage": {}}

    run_dir.mkdir(parents=True, exist_ok=True)
    opaque_id = f"task_{task['slot_id'].lower()}_s{seed}_{uuid.uuid4().hex[:8]}"
    if task["role"] == "review":
        repo_dir = (Path(tempfile.gettempdir()) / f"bench_rev_{uuid.uuid4().hex[:12]}").resolve()
    else:
        repo_dir = (CACHE_ROOT / "work" / opaque_id).resolve()
    work_tmp = (CACHE_ROOT / "work_tmp" / opaque_id).resolve()
    tmpl_dir = CACHE_ROOT / task["template_dir"]
    env = build_cli_env(task)
    tools = "Read,Edit,Write,Glob,Grep,Bash" if task["role"] == "implement" else "Read,Glob,Grep"
    tout = int(task.get("agent_timeout_s") or (720 if task.get("slot_id") in ("L21", "L22", "L23", "L24", "L25") else 600))
    profile = codex_profile_for(task, variant)

    last_rec: dict[str, Any] = {}
    for attempt in range(1, 4):
        work_tmp.mkdir(parents=True, exist_ok=True)
        attempt_env = {**env, "TMPDIR": str(work_tmp), "BENCH_REPO_DIR": str(repo_dir), "BENCH_RUN_TOKEN": uuid.uuid4().hex}
        clone_cow(tmpl_dir, repo_dir)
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
            tools,
            "--disallowedTools",
            "Bash(curl *),Bash(wget *),Bash(gh *),WebSearch,WebFetch",
            "--add-dir",
            str(repo_dir),
            "--add-dir",
            str(DEPS),
            "--add-dir",
            str(DEPS.resolve()),
        ]

        t0 = time.monotonic()
        patch = ""
        stdout_text = ""
        stderr_text = ""
        rc = 1
        try:
            with inject_workspace_claude_md(repo_dir, prompt_text):
                rc, stdout_text, stderr_text = run_cli_process(cmd, task["prompt"], repo_dir, attempt_env, tout, docker_cleanup=use_container_node(task) or use_container_sys(task))
            wall_s = round(time.monotonic() - t0, 2)
            if task["role"] == "implement" and repo_dir.exists():
                patch = capture_patch(repo_dir)
        finally:
            shutil.rmtree(repo_dir, ignore_errors=True)
            shutil.rmtree(work_tmp, ignore_errors=True)

        payload, malformed = parse_claude_stream(stdout_text)
        usage = payload.get("usage") or {}
        srv = usage.get("server_tool_use") or {}
        thinking_tok = int((usage.get("output_tokens_details") or {}).get("thinking_tokens", 0) or 0)
        final_text = str(payload.get("result", ""))

        (run_dir / "claude.stream.jsonl").write_text(stdout_text, encoding="utf-8")
        (run_dir / "claude.json").write_text(json.dumps(payload, indent=2) if payload else "", encoding="utf-8")
        (run_dir / "stderr.txt").write_text(stderr_text, encoding="utf-8")
        (run_dir / "final.txt").write_text(final_text, encoding="utf-8")
        (run_dir / "patch.diff").write_text(patch, encoding="utf-8")

        last_rec = {
            "model": model,
            "task_id": tid,
            "slot_id": task["slot_id"],
            "role": task["role"],
            "variant": variant,
            "seed": seed,
            "prompt_profile": profile if variant != "ctrl" else "none",
            "prompt_sha256": exp_sha,
            "delivery_channel": exp_channel,
            "attempt": attempt,
            "rc": rc,
            "is_error": bool(payload.get("is_error", False)) or malformed or not payload,
            "wall_s": wall_s,
            "total_cost_usd": payload.get("total_cost_usd"),
            "usage": {
                "input_tokens": int(usage.get("input_tokens", 0) or 0),
                "cache_creation_input_tokens": int(usage.get("cache_creation_input_tokens", 0) or 0),
                "cache_read_input_tokens": int(usage.get("cache_read_input_tokens", 0) or 0),
                "output_tokens": int(usage.get("output_tokens", 0) or 0),
                "reasoning_output_tokens": thinking_tok,
            },
            "web_search_requests": int(srv.get("web_search_requests", 0) or 0),
            "web_fetch_requests": int(srv.get("web_fetch_requests", 0) or 0),
        }
        meta_file.write_text(json.dumps(last_rec, indent=2), encoding="utf-8")
        if rc == 0 and not last_rec["is_error"]:
            return last_rec
        if quota_hit(stdout_text + "\n" + stderr_text + "\n" + final_text):
            QUOTA_EXHAUSTED.set()
            return last_rec
        time.sleep(3 * attempt)
    return last_rec


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST_PATH))
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--variants", nargs="+", choices=["ctrl", "treat"], default=["ctrl", "treat"])
    parser.add_argument("--slots", nargs="+", default=[])
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    tasks = manifest["tasks"]
    if args.slots:
        wanted = set(args.slots)
        tasks = [t for t in tasks if t["slot_id"] in wanted]

    ensure_offline_stubs(CACHE_ROOT)
    combined_ui = combined_ui_prompt_file()
    homes = {p: ensure_codex_home(p) for p in ("ctrl", "treat_core", "treat_ui")} if any(not m.startswith("claude") for m in args.models) else {}
    # Interleave arms per task in the same wall-clock window; run ALL slots cleanly with zero historical skipping.
    jobs = [(m, t, v, args.seed) for t in tasks for v in args.variants for m in args.models]

    failed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [
            pool.submit(run_claude_one, t, m, v, combined_ui, s) if m.startswith("claude") else pool.submit(run_codex_one, t, m, v, homes, combined_ui, s)
            for m, t, v, s in jobs
        ]
        for f in concurrent.futures.as_completed(futs):
            r = f.result()
            out_tok = (r.get("usage") or {}).get("output_tokens", 0)
            if r.get("rc") != 0 or r.get("is_error", False):
                failed += 1
            print(f"[LIVE s{r.get('seed', 1)}] {r['model']} {r['slot_id']} {r['task_id']} ({r['variant']}) rc={r['rc']} out_tok={out_tok} wall={r['wall_s']}s", flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
