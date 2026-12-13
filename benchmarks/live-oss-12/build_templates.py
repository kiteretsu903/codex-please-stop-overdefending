#!/usr/bin/env python3
"""Materialize L01-L12 offline templates and gold oracles without git history leaks."""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = BASE_DIR / "manifest.json"
TEMPLATES_DIR = BASE_DIR / "templates"
ORACLES_DIR = BASE_DIR / "oracles"
GIT_CACHE = Path("/tmp/livebench-git-cache")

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
*.so
*.dylib
*.pyd
__pycache__/
.pytest_cache/
.vitest/
coverage/
vendor/
"""


def run(cmd: list[str], cwd: Path | None = None, capture: bool = False) -> str:
    res = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=capture,
        check=True,
    )
    return res.stdout if capture else ""


def is_test_path(path: str) -> bool:
    p = path.lower()
    if p.startswith("doc/") or p.startswith("docs/") or "/docs/" in p or p.endswith((".rst", ".md")):
        return False
    return (
        p.endswith("_test.go")
        or ".test." in p
        or "/test/" in p
        or "/tests/" in p
        or p.startswith("test/")
        or p.startswith("tests/")
    )


def is_doc_path(path: str) -> bool:
    p = path.lower()
    return p.startswith("doc/") or p.startswith("docs/") or p.endswith((".rst", ".md"))


def count_patch_stats(patch_text: str) -> tuple[int, int]:
    add = 0
    delete = 0
    for line in patch_text.splitlines():
        if line.startswith(("+++", "---", "diff --git", "@@ ", "index ", "new file", "deleted file")):
            continue
        if line.startswith("+"):
            add += 1
        elif line.startswith("-"):
            delete += 1
    return add, delete


def deidentify_text(text: str) -> str:
    text = re.sub(r"https?://[^\s)\]>\"']+", "[external-link]", text)
    text = re.sub(r"#\d+\b", "[ref]", text)
    return text.strip()


def ensure_bare_repo(repo: str, shas: list[str]) -> Path:
    bare_dir = GIT_CACHE / f"{repo.replace('/', '__')}.git"
    if not bare_dir.exists():
        bare_dir.mkdir(parents=True, exist_ok=True)
        run(["git", "init", "--bare", "-q", str(bare_dir)])

    missing = [
        sha
        for sha in sorted(set(shas))
        if subprocess.run(
            ["git", "-C", str(bare_dir), "cat-file", "-e", f"{sha}^{{commit}}"],
            capture_output=True,
        ).returncode
        != 0
    ]
    if missing:
        url = f"https://github.com/{repo}.git"
        for sha in missing:
            run(["git", "-C", str(bare_dir), "fetch", "--depth=1", url, sha])
    return bare_dir


def materialize_base_repo(bare_dir: Path, base_sha: str, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    archive_cmd = ["git", "-C", str(bare_dir), "archive", "--format=tar", base_sha]
    p1 = subprocess.Popen(archive_cmd, stdout=subprocess.PIPE)
    p2 = subprocess.Popen(["tar", "-xf", "-", "-C", str(dest)], stdin=p1.stdout)
    assert p1.stdout is not None
    p1.stdout.close()
    if p2.wait() != 0 or p1.wait() != 0:
        raise RuntimeError(f"git archive failed for {base_sha}")

    run(["git", "init", "-q"], cwd=dest)
    run(["git", "config", "user.name", "bench"], cwd=dest)
    run(["git", "config", "user.email", "bench@example.invalid"], cwd=dest)
    exclude_file = dest / ".git" / "info" / "exclude"
    exclude_file.parent.mkdir(parents=True, exist_ok=True)
    exclude_file.write_text(EXCLUDE_PATTERNS, encoding="utf-8")
    run(["git", "add", "-A"], cwd=dest)
    run(["git", "commit", "-q", "-m", "base"], cwd=dest)


def write_context_file_from_git(bare_dir: Path, base_sha: str, rel_path: str, ctx_root: Path) -> bool:
    check = subprocess.run(
        ["git", "-C", str(bare_dir), "cat-file", "-e", f"{base_sha}:{rel_path}"],
        capture_output=True,
    )
    if check.returncode != 0:
        return False
    content = subprocess.check_output(["git", "-C", str(bare_dir), "show", f"{base_sha}:{rel_path}"])
    out = ctx_root / rel_path
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(content)
    return True


def fetch_review_via_gh(task: dict, tmpl_dir: Path) -> None:
    if tmpl_dir.exists():
        shutil.rmtree(tmpl_dir)
    tmpl_dir.mkdir(parents=True, exist_ok=True)
    repo = task["repo"]
    number = task["number"]
    base_sha = task["base_sha"]

    diff_text = run(
        ["gh", "api", "-H", "Accept: application/vnd.github.v3.diff", f"repos/{repo}/pulls/{number}"],
        capture=True,
    )
    (tmpl_dir / "pr.diff").write_text(diff_text, encoding="utf-8")

    ctx_root = tmpl_dir / "context_files"
    ctx_root.mkdir(parents=True, exist_ok=True)
    paths = list(task["all_paths"])
    dir_json = json.loads(
        run(["gh", "api", f"repos/{repo}/contents/src/sentry/integrations/aws?ref={base_sha}"], capture=True)
    )
    for item in dir_json:
        if item.get("type") == "file" and item["path"] not in paths:
            paths.append(item["path"])
    for rel_path in paths:
        obj = json.loads(run(["gh", "api", f"repos/{repo}/contents/{rel_path}?ref={base_sha}"], capture=True))
        out = ctx_root / rel_path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(base64.b64decode(obj["content"]))


def write_pr_info(task: dict, tmpl_dir: Path) -> None:
    if task.get("pr_info"):
        (tmpl_dir / "PR_INFO.txt").write_text(task["pr_info"], encoding="utf-8")
        return
    title = deidentify_text(task.get("title", ""))
    (tmpl_dir / "PR_INFO.txt").write_text(f"Title: {title}\n", encoding="utf-8")


def main() -> None:
    GIT_CACHE.mkdir(parents=True, exist_ok=True)
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    ORACLES_DIR.mkdir(parents=True, exist_ok=True)

    target_slots = set(sys.argv[1:])
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    tasks = [t for t in manifest["tasks"] if not target_slots or t["slot_id"] in target_slots]

    repo_shas: dict[str, list[str]] = {}
    for t in tasks:
        if t["repo"] == "getsentry/sentry":
            continue
        repo_shas.setdefault(t["repo"], []).extend([t["base_sha"], t["merge_commit_sha"]])
    bare_repos = {repo: ensure_bare_repo(repo, shas) for repo, shas in repo_shas.items()}

    for t in tasks:
        sid = t["slot_id"]
        lid = t["task_id"]
        tmpl_dir = BASE_DIR / t["template_dir"]
        if t["role"] == "implement":
            bare = bare_repos[t["repo"]]
            materialize_base_repo(bare, t["base_sha"], tmpl_dir)

            oracle_dir = BASE_DIR / t["oracle_dir"]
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
            test_add, test_del = count_patch_stats(gold_test)
            meta = {
                "task_id": lid,
                "slot_id": sid,
                "repo": t["repo"],
                "number": t["number"],
                "gold_src_files": src_files,
                "gold_test_files": test_files,
                "gold_src_add": src_add,
                "gold_src_del": src_del,
                "gold_test_add": test_add,
                "gold_test_del": test_del,
            }
            (oracle_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            print(f"[built implement] {lid}: src=+{src_add}/-{src_del} test=+{test_add}/-{test_del}")
        elif t["repo"] == "getsentry/sentry":
            fetch_review_via_gh(t, tmpl_dir)
            write_pr_info(t, tmpl_dir)
            print(f"[built review]    {lid} (via gh api)")
        else:
            bare = bare_repos[t["repo"]]
            if tmpl_dir.exists():
                shutil.rmtree(tmpl_dir)
            tmpl_dir.mkdir(parents=True, exist_ok=True)
            diff_text = run(["git", "-C", str(bare), "diff", t["base_sha"], t["merge_commit_sha"]], capture=True)
            (tmpl_dir / "pr.diff").write_text(diff_text, encoding="utf-8")
            ctx_root = tmpl_dir / "context_files"
            ctx_root.mkdir(parents=True, exist_ok=True)
            ctx_paths = list(t["all_paths"]) + EXTRA_REVIEW_CONTEXT.get(sid, [])
            for rel_path in dict.fromkeys(ctx_paths):
                write_context_file_from_git(bare, t["base_sha"], rel_path, ctx_root)
            write_pr_info(t, tmpl_dir)
            print(f"[built review]    {lid} (context files={len(ctx_paths)})")


if __name__ == "__main__":
    main()
