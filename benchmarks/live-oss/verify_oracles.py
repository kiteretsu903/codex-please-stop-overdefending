#!/usr/bin/env python3
"""Offline Oracle + Layer-2 stress pre-flight check for Live OSS implementation PRs.

Uses APFS CoW clones under /tmp/livebench-v3/verify_scratch so cached templates remain untouched.
Requirements:
- Base + gold_test (or base + stress_checks on pure deletion L20) MUST FAIL
- Base + gold_code + gold_test MUST PASS 100% of upstream tests AND Layer-2 stress checks
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CACHE_ROOT = Path(os.environ.get("LIVEBENCH_V3_ROOT") or os.environ.get("LIVEBENCH_V2_ROOT") or "/tmp/livebench-v3")
DEPS = CACHE_ROOT / "deps"
DEFAULT_OUT = BASE_DIR.parent / "results" / "oracle_preflight_dev21.json"

sys.path.insert(0, str(BASE_DIR))
import stress_checks  # noqa: E402


def resolve_nvm_node_bins() -> list[str]:
    nvm_root = Path.home() / ".nvm" / "versions" / "node"
    if not nvm_root.is_dir():
        return []
    return [str(p) for p in sorted(nvm_root.glob("v*/bin"), reverse=True) if p.is_dir()]


def find_docker_bin() -> str | None:
    return shutil.which("docker") or ("/usr/local/bin/docker" if Path("/usr/local/bin/docker").is_file() else None)


def use_container_node(task: dict) -> bool:
    return task.get("repo") == "nodejs/undici" or bool(task.get("container_node"))


def use_container_sys(task: dict) -> bool:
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
        'CID_LABEL="bench_token=${BENCH_RUN_TOKEN:-verify}"\n'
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
        'CID_LABEL="bench_token=${BENCH_RUN_TOKEN:-verify}"\n'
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


def offline_env(task: dict, repo_dir: Path | None = None) -> dict[str, str]:
    env = os.environ.copy()
    nvm_bins = resolve_nvm_node_bins()
    node_paths = [*nvm_bins, "/opt/homebrew/bin"]
    container_paths: list[str] = []
    if use_container_node(task):
        if find_docker_bin():
            container_paths.append(str(ensure_container_node_shims(CACHE_ROOT)))
        elif os.environ.get("BENCH_REQUIRE_CONTAINER_NODE") == "1":
            raise RuntimeError(f"Task {task['task_id']} requires container Node isolation, but docker/OrbStack CLI is missing.")
    else:
        cur_opts = env.get("NODE_OPTIONS", "")
        if "--no-experimental-webstorage" not in cur_opts:
            env["NODE_OPTIONS"] = f"{cur_opts} --no-experimental-webstorage".strip()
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
        ]
        if Path(p).exists()
    ]
    env["PATH"] = ":".join([*extra_paths, env.get("PATH", "")])
    if repo_dir is not None:
        env["BENCH_REPO_DIR"] = str(repo_dir.resolve())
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


def clone_cow(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(["cp", "-Rc", str(src), str(dst)], capture_output=True)
    if res.returncode != 0:
        shutil.copytree(src, dst, symlinks=True)


def run_test(task: dict, repo_dir: Path, env: dict[str, str], tout: int) -> tuple[int, str]:
    cwd = repo_dir / task["test_cwd_rel"] if task.get("test_cwd_rel") else repo_dir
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
        return res.returncode, res.stdout
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        return 124, out + f"\nTIMEOUT after {tout}s"


def apply_patch(repo_dir: Path, patch_path: Path) -> None:
    if not patch_path.read_text(encoding="utf-8").strip():
        return
    subprocess.run(
        ["git", "apply", "--whitespace=nowarn", str(patch_path)],
        cwd=str(repo_dir),
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


def verify_one(task: dict, scratch_root: Path) -> dict:
    tid = task["task_id"]
    sid = task["slot_id"]
    tmpl = CACHE_ROOT / task["template_dir"]
    oracle = CACHE_ROOT / task["oracle_dir"]
    repo = (scratch_root / f"{tid}_{uuid.uuid4().hex[:6]}").resolve()
    tmp_dir = (scratch_root / f"tmp_{tid}_{uuid.uuid4().hex[:6]}").resolve()
    tmp_dir.mkdir(parents=True, exist_ok=True)
    env = offline_env(task, repo_dir=repo)
    env["TMPDIR"] = str(tmp_dir)
    tout_base = int(task.get("test_timeout_base_s") or (150 if sid == "L20" else (90 if sid in ("L21", "L22", "L23", "L24", "L25") else (30 if sid == "L04" else 45))))
    tout_full = int(task.get("test_timeout_full_s") or (180 if sid in ("L20", "L21", "L22", "L23", "L24", "L25") else (120 if sid == "L13" else 60)))

    clone_cow(tmpl, repo)
    try:
        apply_patch(repo, oracle / "gold_test.patch")
        rc_test_only, out_base = run_test(task, repo, env, tout_base)
        base_stress = stress_checks.run_stress_checks(task, repo, "")

        apply_patch(repo, oracle / "gold_code.patch")
        rc_full, out_full = run_test(task, repo, env, tout_full)
        gold_code_txt = (oracle / "gold_code.patch").read_text(encoding="utf-8")
        full_stress = stress_checks.run_stress_checks(task, repo, gold_code_txt)
    finally:
        shutil.rmtree(repo, ignore_errors=True)
        shutil.rmtree(tmp_dir, ignore_errors=True)

    base_timeout_invalid = rc_test_only == 124 and sid != "L04" and not task.get("allow_base_timeout", False)
    base_failed = (rc_test_only != 0 and not base_timeout_invalid) or (base_stress["stress_ok"] is False)
    ok = base_failed and (rc_full == 0) and (full_stress["stress_ok"] is not False)
    rec = {
        "task_id": tid,
        "slot_id": sid,
        "test_only_rc": rc_test_only,
        "base_stress_ok": base_stress["stress_ok"],
        "base_stress_reasons": base_stress["stress_reasons"],
        "full_patch_rc": rc_full,
        "full_stress_ok": full_stress["stress_ok"],
        "full_stress_reasons": full_stress["stress_reasons"],
        "ok": ok,
    }
    if not ok:
        rec["base_tail"] = "\n".join(out_base.splitlines()[-15:])
        rec["full_tail"] = "\n".join(out_full.splitlines()[-25:])
    print(
        f"[{tid}] base_rc={rc_test_only} base_stress={base_stress['stress_ok']} "
        f"full_rc={rc_full} full_stress={full_stress['stress_ok']} -> {'PASS' if ok else 'FAIL'}",
        flush=True,
    )
    if not ok:
        print(f"  full_stress_reasons={full_stress['stress_reasons']}", flush=True)
        print("  full_tail:\n" + "\n".join(out_full.splitlines()[-20:]), flush=True)
    return rec


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify offline oracles on implementation PRs.")
    parser.add_argument("slots", nargs="*", help="Optional slot IDs to verify.")
    parser.add_argument("--manifest", default=str(BASE_DIR / "manifest.json"))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()

    slots = set(args.slots)
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    impl_tasks = [t for t in manifest["tasks"] if t["role"] == "implement" and (not slots or t["slot_id"] in slots)]
    scratch_root = CACHE_ROOT / "verify_scratch"
    scratch_root.mkdir(parents=True, exist_ok=True)

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(verify_one, t, scratch_root) for t in impl_tasks]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())

    results.sort(key=lambda r: r["slot_id"])
    all_ok = all(r["ok"] for r in results)
    if not slots:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps({"all_ok": all_ok, "count": len(results), "results": results}, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {out_p}")
    print(f"Oracle preflight {'ALL PASSED' if all_ok else 'FAILED'} ({sum(1 for r in results if r['ok'])}/{len(results)})")
    if not all_ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
