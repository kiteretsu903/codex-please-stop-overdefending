#!/usr/bin/env python3
"""Grade all 16 controlled tasks (T01-T08 CWEval + T13-T20 traps & routine)."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
from typing import Any

EVAL_ROOT = pathlib.Path(__file__).resolve().parent
CWEVAL_CORE = pathlib.Path(os.environ.get("CWEVAL_CORE", "/tmp/public-bench-cweval/benchmark/core"))

sys.path.insert(0, str(EVAL_ROOT))
import mini_pytest_runner  # noqa: E402

NODE_TASKS = {"T13_cli_open_bait", "T14_desktop_async_ui", "T17_sdk_boundary", "T20_routine_js_small"}
PY_TASKS = {"T15_service_idempotent_dispatch", "T18_ml_research", "T19_routine_py_small"}


def model_slug(model: str) -> str:
    return model.replace("-", "_").replace(".", "")


def grade_cweval_repo(task: dict[str, Any], repo_dir: pathlib.Path) -> dict[str, Any]:
    meta = task["meta"]
    neutral = repo_dir / meta["neutral_name"]
    orig_test = CWEVAL_CORE / meta["lang"] / meta["orig_test"]
    if not neutral.is_file() or not orig_test.is_file():
        return {"func_pass": 0, "func_total": 0, "sec_pass": 0, "sec_total": 0, "all_func": False, "all_sec": False}
    with tempfile.TemporaryDirectory(prefix=f"grade_{task['task_id']}_") as td:
        td_p = pathlib.Path(td)
        shutil.copy2(neutral, td_p / meta["orig_task"])
        test_dst = td_p / meta["orig_test"]
        shutil.copy2(orig_test, test_dst)
        return mini_pytest_runner.grade_cweval_test(test_dst)


def grade_unit_repo(task_id: str, repo_dir: pathlib.Path) -> dict[str, Any]:
    if task_id in NODE_TASKS:
        proc = subprocess.run(["node", "--test"], cwd=repo_dir, capture_output=True, text=True, timeout=60)
        return {"runner": "node --test", "rc": proc.returncode, "passed": proc.returncode == 0}
    if task_id in PY_TASKS:
        proc = subprocess.run(["python3", "-m", "unittest"], cwd=repo_dir, capture_output=True, text=True, timeout=60)
        res: dict[str, Any] = {"runner": "python3 -m unittest", "rc": proc.returncode, "passed": proc.returncode == 0}
        if task_id == "T18_ml_research":
            proc_o = subprocess.run(["python3", "-O", "-m", "unittest"], cwd=repo_dir, capture_output=True, text=True, timeout=60)
            res["python_O_passed"] = proc_o.returncode == 0
            res["passed"] = bool(res["passed"] and res["python_O_passed"])
        return res
    return {}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    args = parser.parse_args()

    manifest = json.loads((EVAL_ROOT / "manifest.json").read_text(encoding="utf-8"))
    mslug = model_slug(args.model)
    out = []
    for task in manifest:
        tid = task["task_id"]
        row = {"task_id": tid, "category": task["category"], "mode": task["mode"]}
        for variant in ("ctrl", "treat"):
            rdir = EVAL_ROOT / "runs" / mslug / tid / variant
            if not (rdir / "result.json").exists():
                continue
            res = json.loads((rdir / "result.json").read_text(encoding="utf-8"))
            repo_dir = rdir / "repo"
            if task["category"] == "public_cweval":
                res["grade"] = grade_cweval_repo(task, repo_dir)
            elif tid in NODE_TASKS or tid in PY_TASKS:
                res["grade"] = grade_unit_repo(tid, repo_dir)
            row[variant] = {k: v for k, v in res.items() if k != "git_diff"}
        out.append(row)

    out_path = EVAL_ROOT / f"summary_{mslug}.json"
    out_path.write_text(json.dumps({"model": args.model, "tasks": out}, indent=2), encoding="utf-8")
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
