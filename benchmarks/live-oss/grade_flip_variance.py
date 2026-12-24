#!/usr/bin/env python3
"""Grade symmetric 3-seed variance diagnostic on all L/H/U seed-1 pass-flip (model, task) pairs."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

LIVE_DIR = Path(__file__).resolve().parent
REPO_ROOT = LIVE_DIR.parent.parent
OUT_PATH = REPO_ROOT / "benchmarks" / "results" / "flip_variance_3seeds.json"

sys.path.insert(0, str(LIVE_DIR))
import grade_live_oss as glo  # noqa: E402

FLIP_PAIRS = [
    ("heldout_manifest.json", "H04", "gpt-6.3-astra"),
    ("heldout_manifest.json", "H11", "gpt-6.3-astra"),
    ("prospective_manifest.json", "U12", "claude-opus-5-6"),
]
SEEDS = [1, 2, 3]
VARIANTS = ["ctrl", "treat"]


def main() -> None:
    manifests: dict[str, dict[str, Any]] = {}
    for mf, _, _ in FLIP_PAIRS:
        if mf not in manifests:
            manifests[mf] = json.loads((LIVE_DIR / mf).read_text(encoding="utf-8"))

    expected_cells = len(FLIP_PAIRS) * len(SEEDS) * len(VARIANTS)
    present_cells = 0
    missing_cells = 0
    failed_cells = 0
    audit_failures: list[dict[str, Any]] = []
    pairs_out: list[dict[str, Any]] = []

    for mf, slot_id, model in FLIP_PAIRS:
        task = next(t for t in manifests[mf]["tasks"] if t["slot_id"] == slot_id)
        tid = task["task_id"]
        mslug = glo.model_slug(model)
        is_claude = model.startswith("claude")

        pair_rec: dict[str, Any] = {
            "manifest": mf,
            "slot_id": slot_id,
            "task_id": tid,
            "model": model,
            "seeds": {},
            "summary": {},
        }
        pass_counts = {v: 0 for v in VARIANTS}

        for seed in SEEDS:
            seed_key = str(seed)
            pair_rec["seeds"][seed_key] = {}
            for variant in VARIANTS:
                rdir = glo.RUNS_ROOT / mslug / tid / glo.run_subdir_name(variant, seed)
                meta_f = rdir / "meta.json"
                if not meta_f.exists():
                    missing_cells += 1
                    continue
                meta = json.loads(meta_f.read_text(encoding="utf-8"))
                run_ok = meta.get("rc") == 0 and not meta.get("is_error", False)
                aud = glo.audit_run(rdir, is_claude)
                if not aud["clean"]:
                    audit_failures.append({"model": model, "task_id": tid, "seed": seed, "variant": variant, "audit": aud})
                if not run_ok:
                    failed_cells += 1
                entry: dict[str, Any] = {
                    "rc": meta["rc"],
                    "is_error": bool(meta.get("is_error", False)),
                    "wall_s": meta["wall_s"],
                    "attempt": meta.get("attempt", 1),
                    "audit_clean": aud["clean"],
                    "prompt_sha256": meta.get("prompt_sha256"),
                    "delivery_channel": meta.get("delivery_channel"),
                }
                if run_ok and aud["clean"]:
                    graded = glo.grade_implement(task, rdir)
                    entry.update(
                        {
                            "oracle_pass": graded["oracle_pass"],
                            "stress_ok": graded["stress_ok"],
                            "pass_all": graded["pass_all"],
                            "model_src_churn": graded["model_src_churn"],
                            "model_src_semantic_churn": graded["model_src_semantic_churn"],
                            "gold_src_semantic_churn": graded["gold_src_semantic_churn"],
                            "oracle_out_tail": glo.sanitize_public_text(graded.get("oracle_out_tail", "")),
                        }
                    )
                else:
                    entry.update(
                        {
                            "oracle_pass": False,
                            "stress_ok": False,
                            "pass_all": False,
                            "model_src_churn": 0,
                            "model_src_semantic_churn": 0,
                            "gold_src_semantic_churn": 0,
                            "oracle_out_tail": "skipped grading: failed run or audit",
                        }
                    )
                if entry["pass_all"]:
                    pass_counts[variant] += 1
                present_cells += 1
                pair_rec["seeds"][seed_key][variant] = entry
                print(
                    f"[FLIP s{seed}] {model} {slot_id} ({variant}) pass={entry['pass_all']} sem={entry['model_src_semantic_churn']}",
                    flush=True,
                )

        for variant in VARIANTS:
            pair_rec["summary"][variant] = {
                "pass_count": f"{pass_counts[variant]}/{len(SEEDS)}",
                "passes": pass_counts[variant],
                "total": len(SEEDS),
            }
        pairs_out.append(pair_rec)

    audit_complete = missing_cells == 0 and failed_cells == 0 and present_cells == expected_cells
    out_obj = {
        "purpose": "Symmetric 3-seed variance diagnostic on all L/H/U seed-1 pass-flip (model, task) pairs; primary seed-1 benchmark tables remain unmodified.",
        "zero_network_audit_passed": len(audit_failures) == 0 and audit_complete,
        "audit_complete": audit_complete,
        "expected_cells": expected_cells,
        "present_cells": present_cells,
        "missing_cells": missing_cells,
        "failed_cells": failed_cells,
        "audit_failures": audit_failures,
        "pairs": pairs_out,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(out_obj, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_PATH} ({present_cells}/{expected_cells}, audit_passed={out_obj['zero_network_audit_passed']})")
    if audit_failures or not audit_complete:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
