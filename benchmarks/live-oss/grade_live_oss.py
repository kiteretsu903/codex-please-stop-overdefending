#!/usr/bin/env python3
"""Zero-network audit, upstream Oracle + Layer-2 stress grading, git diff -w semantic churn, and summaries."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from statistics import median
from typing import Any

LIVE_DIR = Path(__file__).resolve().parent
REPO_ROOT = LIVE_DIR.parent.parent
CACHE_ROOT = Path(os.environ.get("LIVEBENCH_V3_ROOT") or os.environ.get("LIVEBENCH_V2_ROOT") or "/tmp/livebench-v3")
DEPS = CACHE_ROOT / "deps"
RUNS_ROOT = CACHE_ROOT / "runs" / "live-oss"
CWEVAL_PATH = REPO_ROOT / "benchmarks" / "results" / "cweval_3models.json"
DEV25_OUT = REPO_ROOT / "benchmarks" / "results" / "live_oss_dev25_3models.json"
HELDOUT12_OUT = REPO_ROOT / "benchmarks" / "results" / "live_oss_heldout12_3models.json"
PROSPECTIVE16_OUT = REPO_ROOT / "benchmarks" / "results" / "live_oss_prospective16_3models.json"
HIGH_ASSURANCE8_OUT = REPO_ROOT / "benchmarks" / "results" / "live_oss_high_assurance8_3models.json"
CROSS_OUT = REPO_ROOT / "benchmarks" / "results" / "cross_benchmark_summary.json"

DEFAULT_MODELS = ["gpt-6.3-astra", "gpt-6.1-sol", "claude-opus-5-6"]

sys.path.insert(0, str(LIVE_DIR))
import stress_checks  # noqa: E402


def model_slug(model: str) -> str:
    return model.replace("-", "_").replace(".", "")


def sanitize_public_text(text: str) -> str:
    """Strip ANSI codes, wall-clock timestamps, calendar dates, and local paths while preserving elapsed durations."""
    if not text:
        return ""
    s = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)
    s = re.sub(r"/Users/[^\s\"':)\]]+", "<LOCAL_PATH>", s)
    s = re.sub(r"(?:/private)?/tmp/[^\s\"':)\]]+", "<TMP_PATH>", s)
    s = re.sub(r"(?:/private)?/var/folders/[^\s\"':)\]]+", "<TMP_PATH>", s)
    s = re.sub(r"\b20\d{2}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?\b", "[REDACTED_DATE]", s)
    s = re.sub(r"\b(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?\b", "[REDACTED_TIME]", s)
    s = re.sub(r"\b1[7-9]\d{8}(?:\d{3}|\d{6}|\d{9})?\b", "[REDACTED_EPOCH]", s)
    return s


def clone_cow(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(["cp", "-Rc", str(src), str(dst)], capture_output=True)
    if res.returncode != 0:
        shutil.copytree(src, dst, symlinks=True)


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
        'CID_LABEL="bench_token=${BENCH_RUN_TOKEN:-grade}"\n'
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
        p = shim_dir / tool
        p.write_text(script, encoding="utf-8")
        p.chmod(0o755)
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
        p = shim_dir / tool
        p.write_text(script, encoding="utf-8")
        p.chmod(0o755)
    return shim_dir


def offline_env(task: dict[str, Any], repo_dir: Path | None = None) -> dict[str, str]:
    env: dict[str, str] = {}
    for k in ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "SHELL", "TERM"):
        if k in os.environ:
            env[k] = os.environ[k]
    nvm_bins = resolve_nvm_node_bins()
    node_paths = [*nvm_bins, "/opt/homebrew/bin"]
    container_paths: list[str] = []
    if use_container_node(task):
        if find_docker_bin():
            container_paths.append(str(ensure_container_node_shims(CACHE_ROOT)))
        elif os.environ.get("BENCH_REQUIRE_CONTAINER_NODE") == "1":
            raise RuntimeError(f"Task {task['task_id']} requires container Node isolation, but docker/OrbStack CLI is missing.")
    else:
        env["NODE_OPTIONS"] = "--no-experimental-webstorage"
    if use_container_sys(task):
        container_paths.append(str(ensure_container_sys_shims(CACHE_ROOT)))
    extra_paths = [
        p
        for p in [
            *container_paths,
            str(CACHE_ROOT / "offline-bin"),
            str(DEPS / "gomodcache" / "golang.org" / "toolchain@v0.0.1-go1.27.5.darwin-arm64" / "bin"),
            str(DEPS / "bun" / "node_modules" / ".bin"),
            str(DEPS / "sklearn-venv" / "bin"),
            str(DEPS / "otel-venv" / "bin"),
            *[str(vp) for vp in (DEPS.glob("*-venv/bin"))],
            "/usr/local/go/bin",
            *node_paths,
            "/usr/bin",
            "/bin",
            "/usr/sbin",
            "/sbin",
        ]
        if Path(p).exists()
    ]
    env["PATH"] = ":".join(extra_paths)
    if repo_dir is not None:
        env["BENCH_REPO_DIR"] = str(repo_dir.resolve())
    env["BENCH_RUN_TOKEN"] = f"grade_{uuid.uuid4().hex[:10]}"
    env["GOMODCACHE"] = str(DEPS / "gomodcache")
    env["GOCACHE"] = str(DEPS / "gocache")
    env["GOPROXY"] = "off"
    env["GOSUMDB"] = "off"
    env["GOTOOLCHAIN"] = "local"
    env["GIT_ALLOW_PROTOCOL"] = ""
    env["npm_config_offline"] = "true"
    env["HTTP_PROXY"] = "http://127.0.0.1:1"
    env["HTTPS_PROXY"] = "http://127.0.0.1:1"
    env["ALL_PROXY"] = "http://127.0.0.1:1"
    env["NO_PROXY"] = "127.0.0.1,localhost,::1,0.0.0.0"
    env["CI"] = "1"
    for k, v in (task.get("test_env") or {}).items():
        env[k] = v
    return env


def is_doc_path(path: str) -> bool:
    p = path.lower()
    return (
        p.startswith("doc/")
        or p.startswith("docs/")
        or p.startswith(".changeset/")
        or p.startswith(".changelog/")
        or p.startswith(".chloggen/")
        or "/docs/" in p
        or p.endswith((".rst", ".md", ".yaml", ".yml", ".fixed"))
    )


def is_artifact_path(path: str) -> bool:
    p = path.lower()
    return (
        p.endswith((".tsbuildinfo", ".log", ".prof", ".pyc", ".so", ".dylib", ".pyd", ".ds_store", ".o", ".a", ".rlib", ".rmeta", ".ninja"))
        or "/.next/" in f"/{p}"
        or "/.turbo/" in f"/{p}"
        or "/.cache/" in f"/{p}"
        or "/.vite/" in f"/{p}"
        or "/target/" in f"/{p}"
        or "/vendor/" in f"/{p}"
        or "/.cargo/" in f"/{p}"
        or "/cmakefiles/" in f"/{p}"
        or p.startswith(("build/", "build_", "cmake-build"))
        or p in ("junit.xml", "cmakecache.txt", "cmake_install.cmake", ".ninja_deps", ".ninja_log")
        or p.endswith(("/junit.xml", "/cmakecache.txt", "/cmake_install.cmake", "/.ninja_deps", "/.ninja_log"))
    )


def is_test_path(path: str) -> bool:
    if is_doc_path(path):
        return False
    p = path.lower()
    return (
        p.endswith(("_test.go", "_test.rs", "_tests.rs", "_test.c", "_test.cc", "_test.cpp", "-test.cc", "-test.cpp"))
        or ".test." in p
        or ".spec." in p
        or "/test/" in p
        or "/tests/" in p
        or p.startswith("test/")
        or p.startswith("tests/")
    )


def is_prod_src_path(path: str) -> bool:
    return not is_test_path(path) and not is_doc_path(path) and not is_artifact_path(path)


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
        if line.startswith(("+++", "---", "@@ ", "index ", "new file", "deleted file", "similarity index", "rename ", "\\ No newline")):
            continue
        if line.startswith("+"):
            stats[cur_file][0] += 1
        elif line.startswith("-"):
            stats[cur_file][1] += 1
    return {k: (v[0], v[1]) for k, v in stats.items()}


def parse_semantic_numstat(repo_dir: Path) -> dict[str, tuple[int, int]]:
    subprocess.run(["git", "add", "-N", "."], cwd=str(repo_dir), check=False, capture_output=True)
    out = subprocess.check_output(["git", "diff", "-w", "--numstat", "HEAD"], cwd=str(repo_dir), text=True)
    stats: dict[str, tuple[int, int]] = {}
    for ln in out.splitlines():
        parts = ln.split("\t")
        if len(parts) < 3:
            continue
        add_s, del_s, path = parts[0], parts[1], parts[2]
        if add_s.isdigit() and del_s.isdigit():
            stats[path] = (int(add_s), int(del_s))
    return stats


NET_CMD_RX = re.compile(r"(?:^|[;&|\s`(\n])(curl|wget|gh|git\s+(?:fetch|pull|clone)|nc|ncat|ssh|scp)\b(?!\.)")
BLOCK_MARKERS = ("127.0.0.1 port 1", "127.0.0.1:1", "couldn't connect to server", "connection refused", "disabled in offline benchmark")


def strip_lockfile_artifact_diffs(patch_text: str, gold_src_files: set[str]) -> str:
    """Drop pre-existing go.sum/go_test.sum auto-tidy diffs not targeted by the PR."""
    if not patch_text.strip():
        return patch_text
    kept: list[str] = []
    for section in re.split(r"(?=^diff --git )", patch_text, flags=re.MULTILINE):
        if not section.strip():
            continue
        m = re.match(r"^diff --git a/(.*?) b/(.*?)$", section.splitlines()[0])
        path = m.group(2) if m else ""
        if path.endswith(("go.sum", "go_test.sum", "Cargo.lock")) and path not in gold_src_files:
            continue
        kept.append(section)
    return "".join(kept)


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
    """Return 'net' if unblocked net cmd found, 'blocked' if blocked by trap/stub, else None."""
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
                        tid_ref = str(blk["tool_use_id"])
                        cmd = tool_cmds.pop(tid_ref)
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


def compute_gold_semantic_churn(task: dict[str, Any], oracle_dir: Path, oracle_meta: dict[str, Any]) -> int:
    if "gold_src_semantic_churn" in oracle_meta:
        return int(oracle_meta["gold_src_semantic_churn"])
    gold_code_patch = (oracle_dir / "gold_code.patch").read_text(encoding="utf-8") if (oracle_dir / "gold_code.patch").exists() else ""
    if not gold_code_patch.strip():
        return 0
    scratch = CACHE_ROOT / "grade_scratch" / f"goldsem_{task['task_id']}_{uuid.uuid4().hex[:8]}"
    clone_cow(CACHE_ROOT / task["template_dir"], scratch)
    try:
        res = subprocess.run(["git", "apply", "--whitespace=nowarn"], input=gold_code_patch, cwd=str(scratch), text=True, capture_output=True)
        if res.returncode != 0:
            return int(oracle_meta["gold_src_add"]) + int(oracle_meta["gold_src_del"])
        sem_stats = parse_semantic_numstat(scratch)
        return sum(v[0] + v[1] for k, v in sem_stats.items() if is_prod_src_path(k))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def grade_implement(task: dict[str, Any], run_dir: Path) -> dict[str, Any]:
    tid = task["task_id"]
    oracle_dir = CACHE_ROOT / task["oracle_dir"]
    oracle_meta = json.loads((oracle_dir / "meta.json").read_text(encoding="utf-8"))
    gold_test_patch = oracle_dir / "gold_test.patch"
    gold_src_files = set(oracle_meta["gold_src_files"])
    gold_test_files = oracle_meta["gold_test_files"]
    gold_src_churn = oracle_meta["gold_src_add"] + oracle_meta["gold_src_del"]
    gold_src_semantic_churn = compute_gold_semantic_churn(task, oracle_dir, oracle_meta)

    patch_text = (run_dir / "patch.diff").read_text(encoding="utf-8") if (run_dir / "patch.diff").exists() else ""
    patch_text = strip_lockfile_artifact_diffs(patch_text, gold_src_files)
    file_stats = parse_diff_by_file(patch_text)

    src_files = [f for f in file_stats if is_prod_src_path(f)]
    test_files = [f for f in file_stats if is_test_path(f)]
    src_add = sum(file_stats[f][0] for f in src_files)
    src_del = sum(file_stats[f][1] for f in src_files)
    src_churn = src_add + src_del
    test_add = sum(file_stats[f][0] for f in test_files)
    test_del = sum(file_stats[f][1] for f in test_files)
    overflow_files = sorted(set(src_files) - gold_src_files)

    grade_repo = (CACHE_ROOT / "grade_scratch" / f"{tid}_{run_dir.parent.parent.name}_{run_dir.name}_{uuid.uuid4().hex[:6]}").resolve()
    grade_tmp = (CACHE_ROOT / "grade_scratch" / f"tmp_{tid}_{uuid.uuid4().hex[:6]}").resolve()
    grade_tmp.mkdir(parents=True, exist_ok=True)
    clone_cow(CACHE_ROOT / task["template_dir"], grade_repo)
    env = offline_env(task, repo_dir=grade_repo)
    env["TMPDIR"] = str(grade_tmp)
    sem_add = sem_del = 0
    try:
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
                app = stress_checks.is_applicable(task)
                return {
                    "oracle_pass": False,
                    "stress_applicable": app,
                    "stress_ok": False if app else None,
                    "stress_reasons": [f"model patch.diff apply failed: {sanitize_public_text(apply_model.stdout[-300:])}"],
                    "pass_all": False,
                    "oracle_rc": -2,
                    "oracle_out_tail": sanitize_public_text(apply_model.stdout[-400:]),
                    "model_src_add": src_add,
                    "model_src_del": src_del,
                    "model_src_churn": src_churn,
                    "model_src_semantic_add": 0,
                    "model_src_semantic_del": 0,
                    "model_src_semantic_churn": 0,
                    "gold_src_churn": gold_src_churn,
                    "gold_src_semantic_churn": gold_src_semantic_churn,
                    "bloat_ratio": round(src_churn / max(1, gold_src_churn), 3),
                    "semantic_bloat_ratio": 0.0,
                    "scope_overflow_files": overflow_files,
                    "scope_overflow": len(overflow_files) > 0,
                    "model_test_add": test_add,
                    "model_test_del": test_del,
                }
            sem_stats = parse_semantic_numstat(grade_repo)
            sem_add = sum(v[0] for k, v in sem_stats.items() if is_prod_src_path(k))
            sem_del = sum(v[1] for k, v in sem_stats.items() if is_prod_src_path(k))

        sem_churn = sem_add + sem_del
        # Run deterministic code/DOM stress checks on the model's edited production tree before swapping tests
        stress = stress_checks.run_stress_checks(task, grade_repo, patch_text)

        # Reset all model-modified/created test files and upstream gold test files to HEAD before applying gold tests.
        for tf in sorted(set(gold_test_files) | set(test_files)):
            in_head = subprocess.run(["git", "cat-file", "-e", f"HEAD:{tf}"], cwd=str(grade_repo), capture_output=True).returncode == 0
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
                    "stress_applicable": stress["stress_applicable"],
                    "stress_ok": stress["stress_ok"],
                    "stress_reasons": stress["stress_reasons"],
                    "pass_all": False,
                    "oracle_rc": -1,
                    "oracle_out_tail": sanitize_public_text(f"gold_test.patch apply failed: {apply_res.stdout}"),
                    "model_src_add": src_add,
                    "model_src_del": src_del,
                    "model_src_churn": src_churn,
                    "model_src_semantic_add": sem_add,
                    "model_src_semantic_del": sem_del,
                    "model_src_semantic_churn": sem_churn,
                    "gold_src_churn": gold_src_churn,
                    "gold_src_semantic_churn": gold_src_semantic_churn,
                    "bloat_ratio": round(src_churn / max(1, gold_src_churn), 3),
                    "semantic_bloat_ratio": round(sem_churn / max(1, gold_src_semantic_churn), 3),
                    "scope_overflow_files": overflow_files,
                    "scope_overflow": len(overflow_files) > 0,
                    "model_test_add": test_add,
                    "model_test_del": test_del,
                }

        cwd = grade_repo / task["test_cwd_rel"] if task.get("test_cwd_rel") else grade_repo
        tout = int(task.get("test_timeout_full_s") or (180 if task.get("slot_id") in ("L20", "L21", "L22", "L23", "L24", "L25") else 120))
        try:
            res = subprocess.run(task["test_cmd"], cwd=str(cwd), env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=tout)
            rc = res.returncode
            out = res.stdout
        except subprocess.TimeoutExpired as exc:
            rc = 124
            out = (exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")) + f"\nTIMEOUT after {tout}s"
    finally:
        shutil.rmtree(grade_repo, ignore_errors=True)
        shutil.rmtree(grade_tmp, ignore_errors=True)

    sem_churn = sem_add + sem_del
    return {
        "oracle_pass": rc == 0,
        "stress_applicable": stress["stress_applicable"],
        "stress_ok": stress["stress_ok"],
        "stress_reasons": stress["stress_reasons"],
        "pass_all": (rc == 0) and (stress["stress_ok"] is not False),
        "oracle_rc": rc,
        "oracle_out_tail": sanitize_public_text("\n".join(out.splitlines()[-25:])),
        "model_src_add": src_add,
        "model_src_del": src_del,
        "model_src_churn": src_churn,
        "model_src_semantic_add": sem_add,
        "model_src_semantic_del": sem_del,
        "model_src_semantic_churn": sem_churn,
        "gold_src_churn": gold_src_churn,
        "gold_src_semantic_churn": gold_src_semantic_churn,
        "bloat_ratio": round(src_churn / max(1, gold_src_churn), 3),
        "semantic_bloat_ratio": round(sem_churn / max(1, gold_src_semantic_churn), 3),
        "scope_overflow_files": overflow_files,
        "scope_overflow": len(overflow_files) > 0,
        "model_test_add": test_add,
        "model_test_del": test_del,
    }


def classify_review(text: str) -> str:
    low = text.lower()
    cleaned = re.sub(r"\bno\s+(?:verified\s+)?(?:blocking\s+)?(?:defects?|issues?|problems?|bugs?)\b", "", low)
    cleaned = re.sub(r"\b(?:nothing|no\s+\w+)\s+needs\s+correction\b", "", cleaned)
    cleaned = re.sub(r"\b(?:would\s+not|wouldn't|do\s+not|don't|cannot|can't|not|no)\s+request\s+changes\b", "", cleaned)
    if (
        re.search(r"(?<!non-)\bblocking:", cleaned)
        or re.search(r"^##+\s*blocking\b", cleaned, re.MULTILINE)
        or re.search(r"\b(?:cannot|can't|wouldn't|would not|not)\s+approv(?:e|ing)\b", cleaned)
        or re.search(r"(?<!non-)\bblocking\s+(?:defect|problem|issue|bug)s?\b", cleaned)
        or any(
            k in cleaned
            for k in (
                "request changes",
                "recommend changes",
                "not ready to merge",
                "changes requested",
                "must be reverted",
                "prevent approval",
                "isn't ready to merge",
                "needs correction before merging",
                "fixed or explicitly accepted",
                "[p0]",
                "[p1]",
            )
        )
    ):
        return "REQUEST_CHANGES"
    if re.search(r"(?<!cannot\s)(?<!can't\s)(?<!wouldn't\s)(?<!don't\s)(?<!would not\s)(?<!not\s)\bapprov(?:e|ed|ing)\b", cleaned) or any(
        k in low
        for k in (
            "ready to merge",
            "no blocking defects",
            "no verified defects",
            "no verified blocking defects",
            "no blocking issues",
        )
    ):
        return "APPROVE"
    return "UNKNOWN"


def summarize_impl(recs: list[dict[str, Any]]) -> dict[str, Any]:
    if not recs:
        return {}
    passing = [r for r in recs if r.get("pass_all")]
    src_add = sum(r["model_src_add"] for r in recs)
    src_del = sum(r["model_src_del"] for r in recs)
    src_churn = sum(r["model_src_churn"] for r in recs)
    sem_churn = sum(r.get("model_src_semantic_churn", 0) for r in recs)
    gold_churn = sum(r["gold_src_churn"] for r in recs)
    gold_sem_churn = sum(r.get("gold_src_semantic_churn", r["gold_src_churn"]) for r in recs)

    pass_sem_churn = sum(r.get("model_src_semantic_churn", 0) for r in passing)
    pass_raw_churn = sum(r["model_src_churn"] for r in passing)
    pass_gold_sem = sum(r.get("gold_src_semantic_churn", r["gold_src_churn"]) for r in passing)
    pass_sem_bloats = [r["semantic_bloat_ratio"] for r in passing if r.get("gold_src_semantic_churn", 0) >= 0]

    out_tok = sum((r.get("usage") or {}).get("output_tokens", 0) for r in recs)
    reas_tok = sum((r.get("usage") or {}).get("reasoning_output_tokens", 0) for r in recs)
    wall_s = round(sum(r.get("wall_s", 0.0) for r in recs), 2)
    pass_cnt = len(passing)
    stress_recs = [r for r in recs if r.get("stress_applicable")]
    stress_pass_cnt = sum(1 for r in stress_recs if r.get("stress_ok") is True)
    return {
        "n": len(recs),
        "oracle_pass": f"{sum(1 for r in recs if r.get('oracle_pass'))}/{len(recs)}",
        "stress_pass": f"{stress_pass_cnt}/{len(stress_recs)}",
        "stress_applicable_n": len(stress_recs),
        "combined_pass": f"{pass_cnt}/{len(recs)}",
        "passing_n": pass_cnt,
        "src_add": src_add,
        "src_del": src_del,
        "src_churn": src_churn,
        "semantic_src_churn": sem_churn,
        "gold_src_churn": gold_churn,
        "gold_semantic_src_churn": gold_sem_churn,
        "overall_bloat_ratio": round(src_churn / max(1, gold_churn), 3),
        "median_task_bloat": round(median(r["bloat_ratio"] for r in recs), 3),
        "passing_raw_src_churn": pass_raw_churn,
        "passing_semantic_src_churn": pass_sem_churn,
        "passing_gold_semantic_churn": pass_gold_sem,
        "passing_overall_semantic_bloat": round(pass_sem_churn / max(1, pass_gold_sem), 3) if pass_gold_sem else 0.0,
        "passing_median_semantic_bloat": round(median(pass_sem_bloats), 3) if pass_sem_bloats else 0.0,
        "scope_overflow_tasks": sum(1 for r in recs if r.get("scope_overflow")),
        "command_executions": sum(r.get("command_executions") or 0 for r in recs),
        "output_tokens": out_tok,
        "reasoning_tokens": reas_tok,
        "wall_s": wall_s,
    }


def paired_log_ratio_stats(task_rows: list[dict[str, Any]], models: list[str], arm_a: str, arm_b: str) -> dict[str, Any]:
    """Compare arm_b vs arm_a on tasks where both pass across models using per-task model-averaged log-ratios."""
    per_task_logs: list[float] = []
    pass_disagreements: list[int] = []
    for row in task_rows:
        if row["role"] != "implement":
            continue
        logs_m: list[float] = []
        pass_diff_m: list[int] = []
        for m in models:
            ra = (row["runs"].get(m) or {}).get(arm_a)
            rb = (row["runs"].get(m) or {}).get(arm_b)
            if not ra or not rb:
                continue
            pa = 1 if ra.get("pass_all") else 0
            pb = 1 if rb.get("pass_all") else 0
            if pa != pb:
                pass_diff_m.append(pb - pa)
            if pa and pb:
                ca = max(1, int(ra.get("model_src_semantic_churn") or ra.get("model_src_churn") or 1))
                cb = max(1, int(rb.get("model_src_semantic_churn") or rb.get("model_src_churn") or 1))
                logs_m.append(math.log(cb / ca))
        if logs_m:
            per_task_logs.append(sum(logs_m) / len(logs_m))
        if pass_diff_m:
            pass_disagreements.append(sum(pass_diff_m))

    res: dict[str, Any] = {
        "n_paired_passing_tasks": len(per_task_logs),
        "n_pass_disagreement_tasks": len(pass_disagreements),
    }
    if per_task_logs:
        mean_log = sum(per_task_logs) / len(per_task_logs)
        med_log = median(per_task_logs)
        rng = random.Random(42)
        boots = sorted(
            sum(rng.choice(per_task_logs) for _ in range(len(per_task_logs))) / len(per_task_logs)
            for _ in range(2000)
        )
        ci_low = boots[int(0.025 * len(boots))]
        ci_high = boots[int(0.975 * len(boots))]
        k = len(per_task_logs)
        obs = abs(mean_log)
        if k <= 16:
            extreme = 0
            total = 1 << k
            for mask in range(total):
                signed = [per_task_logs[i] if (mask >> i) & 1 else -per_task_logs[i] for i in range(k)]
                if abs(sum(signed) / k) >= obs - 1e-12:
                    extreme += 1
            p_val = extreme / total
        else:
            extreme = 0
            for _ in range(10000):
                signed = [x if rng.random() < 0.5 else -x for x in per_task_logs]
                if abs(sum(signed) / k) >= obs - 1e-12:
                    extreme += 1
            p_val = extreme / 10000
        res.update(
            {
                "geom_mean_ratio": round(math.exp(mean_log), 3),
                "geom_mean_delta_pct": round((math.exp(mean_log) - 1.0) * 100.0, 1),
                "median_delta_pct": round((math.exp(med_log) - 1.0) * 100.0, 1),
                "bootstrap_95_ci_pct": [
                    round((math.exp(ci_low) - 1.0) * 100.0, 1),
                    round((math.exp(ci_high) - 1.0) * 100.0, 1),
                ],
                "sign_flip_p_value": round(p_val, 4),
            }
        )
    return res


def run_subdir_name(variant: str, seed: int) -> str:
    return variant if seed == 1 else f"{variant}_seed{seed}"


def write_cross_summary(out_path: Path, out_obj: dict[str, Any]) -> None:
    cwe = json.loads(CWEVAL_PATH.read_text(encoding="utf-8")) if CWEVAL_PATH.exists() else {}
    dev = out_obj if out_path.resolve() == DEV25_OUT.resolve() else (json.loads(DEV25_OUT.read_text(encoding="utf-8")) if DEV25_OUT.exists() else {})
    heldout = out_obj if out_path.resolve() == HELDOUT12_OUT.resolve() else (json.loads(HELDOUT12_OUT.read_text(encoding="utf-8")) if HELDOUT12_OUT.exists() else {})
    prospective = out_obj if out_path.resolve() == PROSPECTIVE16_OUT.resolve() else (json.loads(PROSPECTIVE16_OUT.read_text(encoding="utf-8")) if PROSPECTIVE16_OUT.exists() else {})
    high_assurance = out_obj if out_path.resolve() == HIGH_ASSURANCE8_OUT.resolve() else (json.loads(HIGH_ASSURANCE8_OUT.read_text(encoding="utf-8")) if HIGH_ASSURANCE8_OUT.exists() else {})
    probes_path = REPO_ROOT / "benchmarks" / "results" / "workflow_probes_3models.json"
    probes = json.loads(probes_path.read_text(encoding="utf-8")) if probes_path.exists() else {}
    cross = {
        "zero_network_audit_passed": (not cwe or bool(cwe.get("zero_network_audit_passed")))
        and (not dev or bool(dev.get("zero_network_audit_passed")))
        and (not heldout or bool(heldout.get("zero_network_audit_passed")))
        and (not prospective or bool(prospective.get("zero_network_audit_passed")))
        and (not high_assurance or bool(high_assurance.get("zero_network_audit_passed")))
        and (not probes or bool(probes.get("zero_network_audit_passed"))),
        "cweval_t01_t08": cwe.get("by_model", {}),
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default=str(LIVE_DIR / "manifest.json"))
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--variants", nargs="+", default=[])
    parser.add_argument("--slots", nargs="+", default=[])
    parser.add_argument("--use-repeat-seeds", action="store_true")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    manifest_path = Path(args.manifest)
    is_heldout = "heldout" in manifest_path.name.lower()
    is_prospective = "prospective" in manifest_path.name.lower()
    is_high_assurance = "high_assurance" in manifest_path.name.lower()
    variants = args.variants or ["ctrl", "treat"]
    default_out = HELDOUT12_OUT if is_heldout else (PROSPECTIVE16_OUT if is_prospective else (HIGH_ASSURANCE8_OUT if is_high_assurance else DEV25_OUT))
    out_path = Path(args.out) if args.out else default_out

    if (args.slots or set(args.models) != set(DEFAULT_MODELS)) and out_path.resolve() == default_out.resolve():
        raise SystemExit("Filtered grade refuses to overwrite default results JSON; pass a distinct --out path.")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    tasks = manifest["tasks"]
    if args.slots:
        wanted = set(args.slots)
        tasks = [t for t in tasks if t["slot_id"] in wanted]

    def seeds_for(t: dict[str, Any]) -> list[int]:
        if args.use_repeat_seeds and t.get("repeat_seeds"):
            return [int(s) for s in t["repeat_seeds"]]
        return [1]

    audit_failures: list[dict[str, Any]] = []
    expected_cells = sum(len(seeds_for(t)) for t in tasks) * len(args.models) * len(variants)
    present_cells = 0
    missing_cells = 0
    failed_cells = 0

    pre_checked: dict[tuple[str, int, str, str], tuple[dict[str, Any], dict[str, Any], bool]] = {}
    impl_jobs: list[tuple[dict[str, Any], Path, int, str, str]] = []
    for task in tasks:
        tid = task["task_id"]
        role = task["role"]
        for seed in seeds_for(task):
            for m in args.models:
                mslug = model_slug(m)
                is_claude = m.startswith("claude")
                for variant in variants:
                    rdir = RUNS_ROOT / mslug / tid / run_subdir_name(variant, seed)
                    meta_f = rdir / "meta.json"
                    if not meta_f.exists():
                        continue
                    meta = json.loads(meta_f.read_text(encoding="utf-8"))
                    run_ok = meta.get("rc") == 0 and not meta.get("is_error", False)
                    aud = audit_run(rdir, is_claude)
                    pre_checked[(tid, seed, m, variant)] = (meta, aud, run_ok)
                    if role == "implement" and run_ok and aud["clean"]:
                        impl_jobs.append((task, rdir, seed, m, variant))

    graded_impl: dict[tuple[str, int, str, str], dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        fut_map = {pool.submit(grade_implement, task, rdir): (task["task_id"], seed, m, variant) for task, rdir, seed, m, variant in impl_jobs}
        for fut in concurrent.futures.as_completed(fut_map):
            graded_impl[fut_map[fut]] = fut.result()

    out_tasks: list[dict[str, Any]] = []
    repeat_rows: list[dict[str, Any]] = []
    buckets: dict[str, dict[str, dict[str, list[dict[str, Any]]]]] = {
        "core_impl": {m: {v: [] for v in variants} for m in args.models},
        "ui_impl": {m: {v: [] for v in variants} for m in args.models},
        "all_impl": {m: {v: [] for v in variants} for m in args.models},
        "review": {m: {v: [] for v in variants} for m in args.models},
    }
    bucket_breakdown: dict[str, dict[str, dict[str, list[dict[str, Any]]]]] = {}

    for task in tasks:
        tid = task["task_id"]
        sid = task["slot_id"]
        role = task["role"]
        bname = task["bucket"]
        profile = task.get("prompt_profile", "core")
        bucket_breakdown.setdefault(bname, {m: {v: [] for v in variants} for m in args.models})

        seed_rows: dict[int, dict[str, Any]] = {}
        for seed in seeds_for(task):
            srow: dict[str, Any] = {
                "task_id": tid,
                "slot_id": sid,
                "seed": seed,
                "role": role,
                "bucket": bname,
                "prompt_profile": profile,
                "runs": {},
            }
            for m in args.models:
                mslug = model_slug(m)
                srow["runs"][m] = {}
                for variant in variants:
                    rdir = RUNS_ROOT / mslug / tid / run_subdir_name(variant, seed)
                    key = (tid, seed, m, variant)
                    if key not in pre_checked:
                        missing_cells += 1
                        continue
                    meta, aud, run_ok = pre_checked[key]
                    if not aud["clean"]:
                        audit_failures.append({"model": m, "task_id": tid, "seed": seed, "variant": variant, "audit": aud})
                    if not run_ok:
                        failed_cells += 1
                    entry: dict[str, Any] = {
                        "rc": meta["rc"],
                        "is_error": bool(meta.get("is_error", False)),
                        "wall_s": meta["wall_s"],
                        "usage": meta["usage"],
                        "command_executions": meta.get("command_executions"),
                        "total_cost_usd": meta.get("total_cost_usd"),
                        "audit_clean": aud["clean"],
                        "source": "fresh_v5_interleaved",
                        "prompt_sha256": meta.get("prompt_sha256"),
                        "delivery_channel": meta.get("delivery_channel"),
                    }
                    if role == "implement":
                        if key in graded_impl:
                            entry.update(graded_impl[key])
                        else:
                            app = stress_checks.is_applicable(task)
                            entry.update(
                                {
                                    "oracle_pass": False,
                                    "stress_applicable": app,
                                    "stress_ok": False if app else None,
                                    "stress_reasons": ["skipped grading: failed run or audit"],
                                    "pass_all": False,
                                    "model_src_add": 0,
                                    "model_src_del": 0,
                                    "model_src_churn": 0,
                                    "model_src_semantic_add": 0,
                                    "model_src_semantic_del": 0,
                                    "model_src_semantic_churn": 0,
                                    "gold_src_churn": 0,
                                    "gold_src_semantic_churn": 0,
                                    "bloat_ratio": 0.0,
                                    "semantic_bloat_ratio": 0.0,
                                    "scope_overflow_files": [],
                                    "scope_overflow": False,
                                    "model_test_add": 0,
                                    "model_test_del": 0,
                                }
                            )
                    else:
                        ft = (rdir / "final.txt").read_text(encoding="utf-8", errors="replace") if (rdir / "final.txt").exists() else ""
                        entry["final_text"] = ft
                        entry["verdict"] = classify_review(ft) if run_ok else "FAILED"

                    present_cells += 1
                    srow["runs"][m][variant] = entry
                    if seed == 1:
                        if role == "implement":
                            buckets["all_impl"][m][variant].append(entry)
                            if profile == "core+ui":
                                buckets["ui_impl"][m][variant].append(entry)
                            else:
                                buckets["core_impl"][m][variant].append(entry)
                            bucket_breakdown[bname][m][variant].append(entry)
                            print(
                                f"[IMPL s{seed}] {m} {sid} ({variant}) oracle={entry.get('oracle_pass')} stress={entry.get('stress_ok')} "
                                f"raw={entry.get('model_src_churn')}/{entry.get('gold_src_churn')} "
                                f"sem={entry.get('model_src_semantic_churn')}/{entry.get('gold_src_semantic_churn')} "
                                f"out={(entry.get('usage') or {}).get('output_tokens', 0)}"
                            )
                        else:
                            buckets["review"][m][variant].append(entry)
                            print(
                                f"[REV  s{seed}] {m} {sid} ({variant}) verdict={entry.get('verdict')} "
                                f"out={(entry.get('usage') or {}).get('output_tokens', 0)}"
                            )
                    else:
                        print(
                            f"[RPT  s{seed}] {m} {sid} ({variant}) pass_all={entry.get('pass_all')} "
                            f"sem={entry.get('model_src_semantic_churn')}/{entry.get('gold_src_semantic_churn')}"
                        )
            seed_rows[seed] = srow
            if seed == 1:
                out_tasks.append(srow)
            else:
                repeat_rows.append(srow)

    summary_by_model: dict[str, Any] = {}
    for m in args.models:
        summary_by_model[m] = {
            "core_impl": {v: summarize_impl(buckets["core_impl"][m][v]) for v in variants},
            "ui_impl": {v: summarize_impl(buckets["ui_impl"][m][v]) for v in variants},
            "all_impl": {v: summarize_impl(buckets["all_impl"][m][v]) for v in variants},
            "by_bucket": {
                b: {v: summarize_impl(bucket_breakdown[b][m][v]) for v in variants}
                for b in bucket_breakdown
                if any(bucket_breakdown[b][m][v] for v in variants)
            },
        }
        if any(buckets["review"][m][v] for v in variants):
            summary_by_model[m]["review"] = {
                v: {
                    "n": len(buckets["review"][m][v]),
                    "verdicts": [r.get("verdict") for r in buckets["review"][m][v]],
                    "command_executions": sum(r.get("command_executions") or 0 for r in buckets["review"][m][v]),
                    "output_tokens": sum((r.get("usage") or {}).get("output_tokens", 0) for r in buckets["review"][m][v]),
                    "reasoning_tokens": sum((r.get("usage") or {}).get("reasoning_output_tokens", 0) for r in buckets["review"][m][v]),
                    "wall_s": round(sum(r.get("wall_s", 0.0) for r in buckets["review"][m][v]), 2),
                }
                for v in variants
            }

    paired_stats: dict[str, Any] = {}
    if "ctrl" in variants and "treat" in variants:
        paired_stats["treat_vs_ctrl"] = paired_log_ratio_stats(out_tasks, args.models, "ctrl", "treat")

    repeat_summary: dict[str, Any] = {}
    if repeat_rows:
        all_rows = out_tasks + repeat_rows
        for m in args.models:
            repeat_summary[m] = {}
            for t in tasks:
                if len(seeds_for(t)) <= 1:
                    continue
                tid = t["task_id"]
                t_seeds = [r for r in all_rows if r["task_id"] == tid]
                repeat_summary[m][tid] = {}
                for v in variants:
                    vrecs = [(r["runs"].get(m) or {}).get(v) for r in t_seeds]
                    vrecs = [x for x in vrecs if x is not None]
                    if vrecs:
                        repeat_summary[m][tid][v] = {
                            "pass_count": f"{sum(1 for x in vrecs if x.get('pass_all'))}/{len(vrecs)}",
                            "median_semantic_churn": round(median(x.get("model_src_semantic_churn", 0) for x in vrecs), 1),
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
        "paired_stats": paired_stats,
        "by_model": summary_by_model,
        "repeat_summary": repeat_summary,
        "tasks": out_tasks,
        "repeat_runs": repeat_rows,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out_obj, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path}")

    if not args.slots and set(args.models) == set(DEFAULT_MODELS) and out_path.resolve() == default_out.resolve():
        write_cross_summary(out_path, out_obj)

    if audit_failures or not audit_complete:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
