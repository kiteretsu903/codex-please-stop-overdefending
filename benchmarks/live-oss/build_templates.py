#!/usr/bin/env python3
"""Materialize Live OSS templates and gold oracles from a manifest without git history leaks."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

LIVE_DIR = Path(__file__).resolve().parent
DEFAULT_MANIFEST = LIVE_DIR / "manifest.json"
CACHE_ROOT = Path(os.environ.get("LIVEBENCH_V3_ROOT") or os.environ.get("LIVEBENCH_V2_ROOT") or "/tmp/livebench-v3")
GIT_CACHE = CACHE_ROOT / "git-cache"
TEMPLATES_DIR = CACHE_ROOT / "templates"
ORACLES_DIR = CACHE_ROOT / "oracles"

EXTRA_REVIEW_CONTEXT = {
    "L09": [
        "packages/zod/src/v4/core/checks.ts",
        "packages/zod/src/v4/core/schemas.ts",
        "packages/zod/src/v4/core/api.ts",
        "packages/zod/src/v4/core/errors.ts",
    ],
    "L10": ["hooks.go"],
    "L12": ["internal/pool/pool.go"],
}

EXCLUDE_PATTERNS = """\
node_modules/
dist/
.venv/
build/
build_*/
cmake-build*/
CMakeFiles/
CMakeCache.txt
cmake_install.cmake
target/
.cargo/
vendor/
*.o
*.a
*.rlib
*.rmeta
*.ninja
.ninja_deps
.ninja_log
*.so
*.dylib
*.pyd
__pycache__/
.pytest_cache/
.vitest/
coverage/
"""


def run(cmd: list[str], cwd: Path | None = None, capture: bool = False) -> str:
    env = {**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"}
    res = subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env, text=True, capture_output=True, check=True)
    return res.stdout if capture else ""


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


def count_patch_stats(patch_text: str) -> tuple[int, int]:
    add = delete = 0
    for line in patch_text.splitlines():
        if line.startswith(("+++", "---", "diff --git", "@@ ", "index ", "new file", "deleted file")):
            continue
        if line.startswith("+"):
            add += 1
        elif line.startswith("-"):
            delete += 1
    return add, delete


def count_semantic_diff_stats(bare_dir: Path, base_sha: str, merge_sha: str, paths: list[str]) -> tuple[int, int]:
    if not paths:
        return 0, 0
    out = run(["git", "-C", str(bare_dir), "diff", "-w", "--numstat", base_sha, merge_sha, "--", *paths], capture=True)
    add = delete = 0
    for ln in out.splitlines():
        parts = ln.split("\t")
        if len(parts) >= 2:
            if parts[0].isdigit():
                add += int(parts[0])
            if parts[1].isdigit():
                delete += int(parts[1])
    return add, delete


def ensure_offline_stubs(cache_root: Path) -> Path:
    stub_dir = cache_root / "offline-bin"
    stub_dir.mkdir(parents=True, exist_ok=True)
    script = '#!/bin/sh\necho "disabled in offline benchmark" >&2\nexit 127\n'
    for tool in ("curl", "wget", "gh", "nc", "ncat", "ssh", "scp"):
        p = stub_dir / tool
        p.write_text(script, encoding="utf-8")
        p.chmod(0o755)
    return stub_dir


def ensure_bare_repo(repo: str, shas: list[str], *, allow_fetch: bool = False) -> Path:
    bare_dir = GIT_CACHE / f"{repo.replace('/', '__')}.git"
    if not bare_dir.exists():
        if not allow_fetch:
            raise RuntimeError(f"Offline mirror missing for {repo} at {bare_dir}; re-run build_templates.py --fetch to populate cache.")
        bare_dir.mkdir(parents=True, exist_ok=True)
        run(["git", "init", "--bare", "-q", str(bare_dir)])
    url = f"https://github.com/{repo}.git"
    for sha in sorted(set(shas)):
        chk = subprocess.run(["git", "-C", str(bare_dir), "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True)
        if chk.returncode != 0:
            if not allow_fetch:
                raise RuntimeError(f"Offline mirror missing commit {repo}@{sha}; re-run build_templates.py --fetch to populate cache.")
            env = {**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"}
            subprocess.run(
                ["git", "-C", str(bare_dir), "fetch", "--depth=1", url, sha],
                env=env,
                timeout=600,
                check=True,
            )
    return bare_dir


def materialize_base_repo(bare_dir: Path, base_sha: str, dest: Path, cached_nm: Path | None = None, cached_cargo: Path | None = None) -> None:
    preserved_nm: list[tuple[Path, Path]] = []
    tmp_backup: Path | None = None
    if dest.exists():
        nm_dirs = [p for p in dest.rglob("node_modules") if p.is_dir() and "node_modules" not in p.relative_to(dest).parts[:-1]]
        if nm_dirs:
            tmp_backup = Path(tempfile.mkdtemp(prefix="nm_keep_"))
            for i, nm in enumerate(nm_dirs):
                rel = nm.relative_to(dest)
                bak = tmp_backup / str(i)
                shutil.move(str(nm), str(bak))
                preserved_nm.append((rel, bak))
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    try:
        env = {**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"}
        p1 = subprocess.Popen(
            [
                "git",
                "-c",
                "filter.lfs.smudge=",
                "-c",
                "filter.lfs.clean=",
                "-c",
                "filter.lfs.process=",
                "-c",
                "filter.lfs.required=false",
                "-C",
                str(bare_dir),
                "archive",
                "--format=tar",
                base_sha,
            ],
            stdout=subprocess.PIPE,
            env=env,
        )
        p2 = subprocess.Popen(["tar", "-xf", "-", "-C", str(dest)], stdin=p1.stdout)
        assert p1.stdout is not None
        p1.stdout.close()
        if p2.wait() != 0 or p1.wait() != 0:
            raise RuntimeError(f"git archive failed for {base_sha}")

        run(["git", "init", "-q"], cwd=dest)
        run(["git", "config", "user.name", "bench"], cwd=dest)
        run(["git", "config", "user.email", "bench@example.invalid"], cwd=dest)
        excl = dest / ".git" / "info" / "exclude"
        excl.parent.mkdir(parents=True, exist_ok=True)
        excl.write_text(EXCLUDE_PATTERNS, encoding="utf-8")
        run(["git", "add", "-A"], cwd=dest)
        run(["git", "commit", "-q", "-m", "base"], cwd=dest)

        for rel, bak in preserved_nm:
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(bak), str(target))
        if not preserved_nm and cached_nm and cached_nm.exists():
            for child in cached_nm.iterdir():
                if child.name == "node_modules" and child.is_dir():
                    shutil.copytree(child, dest / "node_modules", symlinks=True)
        if cached_cargo and cached_cargo.exists():
            for name in (".cargo", "vendor", "Cargo.lock"):
                src_c = cached_cargo / name
                dst_c = dest / name
                if src_c.is_dir():
                    if dst_c.exists():
                        shutil.rmtree(dst_c)
                    shutil.copytree(src_c, dst_c, symlinks=True)
                elif src_c.is_file() and not dst_c.exists():
                    shutil.copy2(src_c, dst_c)
                    cur_excl = excl.read_text(encoding="utf-8")
                    if "Cargo.lock" not in cur_excl:
                        excl.write_text(cur_excl.rstrip("\n") + "\nCargo.lock\n", encoding="utf-8")
    finally:
        if tmp_backup and tmp_backup.exists():
            shutil.rmtree(tmp_backup, ignore_errors=True)


def write_context_file_from_git(bare_dir: Path, base_sha: str, rel_path: str, ctx_root: Path) -> bool:
    check = subprocess.run(["git", "-C", str(bare_dir), "cat-file", "-e", f"{base_sha}:{rel_path}"], capture_output=True)
    if check.returncode != 0:
        return False
    content = subprocess.check_output(["git", "-C", str(bare_dir), "show", f"{base_sha}:{rel_path}"])
    out = ctx_root / rel_path
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(content)
    return True


def build_review_offline(task: dict, tmpl_dir: Path, *, allow_fetch: bool = False) -> None:
    sid = task["slot_id"]
    tid = task["task_id"]
    cached_snap = CACHE_ROOT / "deps" / "review_snapshots" / tid
    if cached_snap.exists():
        if tmpl_dir.exists():
            shutil.rmtree(tmpl_dir)
        shutil.copytree(cached_snap, tmpl_dir, symlinks=True)
        return

    bare = ensure_bare_repo(task["repo"], [task["base_sha"], task["merge_commit_sha"]], allow_fetch=allow_fetch)
    if tmpl_dir.exists():
        shutil.rmtree(tmpl_dir)
    tmpl_dir.mkdir(parents=True, exist_ok=True)
    diff_text = run(["git", "-C", str(bare), "diff", task["base_sha"], task["merge_commit_sha"]], capture=True)
    (tmpl_dir / "pr.diff").write_text(diff_text, encoding="utf-8")
    ctx_root = tmpl_dir / "context_files"
    ctx_root.mkdir(parents=True, exist_ok=True)
    rel_paths = list(task["all_paths"]) + EXTRA_REVIEW_CONTEXT.get(sid, []) + list(task.get("extra_review_context") or [])
    for rel_path in dict.fromkeys(rel_paths):
        write_context_file_from_git(bare, task["base_sha"], rel_path, ctx_root)


def main() -> None:
    parser = argparse.ArgumentParser(description="Materialize templates and gold oracles from a manifest.")
    parser.add_argument("slots", nargs="*", help="Optional slot IDs to materialize (default: all).")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST), help="Path to manifest JSON.")
    parser.add_argument("--fetch", action="store_true", help="Allow fetching missing commits into the bare git cache.")
    args = parser.parse_args()

    target_slots = set(args.slots)
    GIT_CACHE.mkdir(parents=True, exist_ok=True)
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    ORACLES_DIR.mkdir(parents=True, exist_ok=True)
    ensure_offline_stubs(CACHE_ROOT)

    tasks = json.loads(Path(args.manifest).read_text(encoding="utf-8"))["tasks"]
    if target_slots:
        tasks = [t for t in tasks if t["slot_id"] in target_slots]

    for t in tasks:
        tid = t["task_id"]
        sid = t["slot_id"]
        tmpl_dir = TEMPLATES_DIR / tid
        if t["role"] == "review":
            build_review_offline(t, tmpl_dir, allow_fetch=args.fetch)
            if t.get("pr_info"):
                (tmpl_dir / "PR_INFO.txt").write_text(t["pr_info"], encoding="utf-8")
            else:
                title = re.sub(r"https?://[^\s)\]>\"']+", "[external-link]", t.get("title", ""))
                title = re.sub(r"#\d+\b", "[ref]", title).strip()
                (tmpl_dir / "PR_INFO.txt").write_text(f"Title: {title}\n", encoding="utf-8")
            print(f"[materialized review] {tid}")
            continue

        bare = ensure_bare_repo(t["repo"], [t["base_sha"], t["merge_commit_sha"]], allow_fetch=args.fetch)
        cached_nm = CACHE_ROOT / "deps" / "node_modules" / tid
        cached_cargo = CACHE_ROOT / "deps" / "cargo_vendor" / tid
        materialize_base_repo(bare, t["base_sha"], tmpl_dir, cached_nm=cached_nm, cached_cargo=cached_cargo)
        oracle_dir = ORACLES_DIR / tid
        if oracle_dir.exists():
            shutil.rmtree(oracle_dir)
        oracle_dir.mkdir(parents=True, exist_ok=True)

        full_patch = run(["git", "-C", str(bare), "diff", t["base_sha"], t["merge_commit_sha"]], capture=True)
        (oracle_dir / "full.patch").write_text(full_patch, encoding="utf-8")

        src_files = [p for p in t["all_paths"] if not is_test_path(p) and not is_doc_path(p)]
        test_files = [p for p in t["all_paths"] if is_test_path(p)]
        gold_code = (
            run(["git", "-C", str(bare), "diff", t["base_sha"], t["merge_commit_sha"], "--", *src_files], capture=True)
            if src_files
            else ""
        )
        gold_test = (
            run(["git", "-C", str(bare), "diff", t["base_sha"], t["merge_commit_sha"], "--", *test_files], capture=True)
            if test_files
            else ""
        )
        (oracle_dir / "gold_code.patch").write_text(gold_code, encoding="utf-8")
        (oracle_dir / "gold_test.patch").write_text(gold_test, encoding="utf-8")

        src_add, src_del = count_patch_stats(gold_code)
        sem_src_add, sem_src_del = count_semantic_diff_stats(bare, t["base_sha"], t["merge_commit_sha"], src_files)
        test_add, test_del = count_patch_stats(gold_test)
        meta = {
            "task_id": tid,
            "slot_id": sid,
            "repo": t["repo"],
            "number": t["number"],
            "gold_src_files": src_files,
            "gold_test_files": test_files,
            "gold_src_add": src_add,
            "gold_src_del": src_del,
            "gold_src_semantic_add": sem_src_add,
            "gold_src_semantic_del": sem_src_del,
            "gold_src_semantic_churn": sem_src_add + sem_src_del,
            "gold_test_add": test_add,
            "gold_test_del": test_del,
        }
        (oracle_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        print(f"[materialized impl] {tid}: raw={src_add}+/{src_del}- sem={sem_src_add}+/{sem_src_del}- test={test_add}+/{test_del}-")


if __name__ == "__main__":
    main()
