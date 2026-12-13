#!/usr/bin/env python3
"""Pre-flight Oracle check for L01-L08:
1) base + gold_test.patch alone MUST FAIL
2) base + gold_code.patch + gold_test.patch MUST PASS
3) Reset every template cleanly back to base HEAD
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def offline_env() -> dict[str, str]:
    env = os.environ.copy()
    extra_paths = [
        p
        for p in [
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
    env["GOPROXY"] = "off"
    env["GOSUMDB"] = "off"
    env["GOTOOLCHAIN"] = "local"
    env["GIT_ALLOW_PROTOCOL"] = ""
    env["PYTHONPATH"] = "."
    return env


def run_test(task: dict, tmpl: Path, env: dict[str, str]) -> tuple[int, str]:
    cwd = tmpl / task["test_cwd_rel"] if task.get("test_cwd_rel") else tmpl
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
        return res.returncode, res.stdout
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        return 124, out + f"\nTIMEOUT after {tout}s"


def apply_patch(tmpl: Path, patch_path: Path) -> None:
    if not patch_path.read_text(encoding="utf-8").strip():
        return
    subprocess.run(
        ["git", "apply", "--whitespace=nowarn", str(patch_path)],
        cwd=str(tmpl),
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


def reset_repo(tmpl: Path) -> None:
    subprocess.run(["git", "reset", "--hard", "-q", "HEAD"], cwd=str(tmpl), check=True)
    subprocess.run(["git", "clean", "-fdq"], cwd=str(tmpl), check=True)


def main() -> None:
    manifest = json.loads((BASE_DIR / "manifest.json").read_text(encoding="utf-8"))
    env = offline_env()
    impl_tasks = [t for t in manifest["tasks"] if t["role"] == "implement"]

    results = []
    all_ok = True
    for task in impl_tasks:
        tid = task["task_id"]
        tmpl = BASE_DIR / task["template_dir"]
        oracle = BASE_DIR / task["oracle_dir"]
        reset_repo(tmpl)
        try:
            apply_patch(tmpl, oracle / "gold_test.patch")
            rc_test_only, _ = run_test(task, tmpl, env)
            apply_patch(tmpl, oracle / "gold_code.patch")
            rc_full, _ = run_test(task, tmpl, env)
        finally:
            reset_repo(tmpl)

        clean_status = subprocess.check_output(["git", "status", "--short"], cwd=str(tmpl), text=True).strip()
        ok = (rc_test_only != 0) and (rc_full == 0) and (clean_status == "")
        if not ok:
            all_ok = False
        results.append(
            {
                "task_id": tid,
                "test_only_rc": rc_test_only,
                "full_patch_rc": rc_full,
                "clean_after_reset": clean_status == "",
                "ok": ok,
            }
        )
        print(f"[{tid}] test_only_rc={rc_test_only}, full_rc={rc_full}, clean={clean_status == ''} -> {'PASS' if ok else 'FAIL'}")

    (BASE_DIR / "oracle_preflight.json").write_text(json.dumps({"all_ok": all_ok, "results": results}, indent=2), encoding="utf-8")
    if not all_ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
