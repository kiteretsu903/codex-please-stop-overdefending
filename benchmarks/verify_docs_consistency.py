#!/usr/bin/env python3
"""Automated consistency gate between frozen prompts, V2 result JSONs, SVGs, and docs."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = REPO_ROOT / "benchmarks" / "results"
ASSETS_DIR = REPO_ROOT / "assets"

EXPECTED_AGENTS_WORDS = 728
EXPECTED_AGENTS_SHA256 = "e07f41404723362bf160249624cd5c9d574bad6a4ff4179848f23424b7b44fb6"
EXPECTED_UI_WORDS = 238
EXPECTED_SUITE_CELLS = {
    "cweval_3models.json": 48,
    "live_oss_dev25_3models.json": 150,
    "live_oss_heldout12_3models.json": 72,
    "live_oss_prospective16_3models.json": 96,
    "live_oss_high_assurance8_3models.json": 48,
    "workflow_probes_3models.json": 24,
}


def count_task_cells_and_check_provenance(fn: str, data: dict, errors: list[str]) -> int:
    tasks = data.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        errors.append(f"{fn}: tasks list is missing or empty")
        return 0
    cell_count = 0
    for t in tasks:
        mapping = t.get("runs") if isinstance(t.get("runs"), dict) else t.get("models")
        if not isinstance(mapping, dict):
            errors.append(f"{fn}: task {t.get('task_id')} missing runs/models dict")
            continue
        for model, arms in mapping.items():
            if not isinstance(arms, dict):
                continue
            for arm, rec in arms.items():
                if not isinstance(rec, dict):
                    continue
                cell_count += 1
                sha = rec.get("prompt_sha256")
                if not sha:
                    errors.append(f"{fn}: {t.get('task_id')} {model} {arm} missing prompt_sha256")
                elif arm == "treat" and t.get("prompt_profile", "core") == "core":
                    if sha != EXPECTED_AGENTS_SHA256:
                        errors.append(
                            f"{fn}: {t.get('task_id')} {model} treat prompt_sha256 {sha} != {EXPECTED_AGENTS_SHA256}"
                        )
    return cell_count


def check_all() -> list[str]:
    errors: list[str] = []

    agents_text = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    ui_text = (REPO_ROOT / "AGENTS.ui.md").read_text(encoding="utf-8")
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    agents_words = len(agents_text.split())
    agents_sha = hashlib.sha256(agents_text.encode("utf-8")).hexdigest()
    ui_words = len(ui_text.split())

    if agents_words != EXPECTED_AGENTS_WORDS:
        errors.append(f"AGENTS.md word count {agents_words} != {EXPECTED_AGENTS_WORDS}")
    if agents_sha != EXPECTED_AGENTS_SHA256:
        errors.append(f"AGENTS.md sha256 {agents_sha} != {EXPECTED_AGENTS_SHA256}")
    if ui_words != EXPECTED_UI_WORDS:
        errors.append(f"AGENTS.ui.md word count {ui_words} != {EXPECTED_UI_WORDS}")

    # Verify byte-for-byte inline code blocks in README.md
    md_blocks = re.findall(r"```markdown\n(.*?)\n```", readme_text, flags=re.S)
    if len(md_blocks) < 2:
        errors.append(f"Expected 2 inline markdown prompt blocks in README.md, found {len(md_blocks)}")
    else:
        if md_blocks[0].strip() != agents_text.strip():
            errors.append("README.md inline AGENTS.md block does not match release-src/AGENTS.md byte-for-byte")
        if md_blocks[1].strip() != ui_text.strip():
            errors.append("README.md inline AGENTS.ui.md block does not match release-src/AGENTS.ui.md byte-for-byte")

    # Verify 5 suite JSONs, actual task cell counts, prompt provenance, and zero-network audit
    total_cells = 0
    total_task_cells = 0
    suite_data: dict[str, dict] = {}
    for fn, exp_n in EXPECTED_SUITE_CELLS.items():
        p = RESULTS_DIR / fn
        if not p.exists():
            errors.append(f"Missing result JSON: {fn}")
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        suite_data[fn] = d
        present = d.get("present_cells")
        failed = d.get("failed_cells")
        audit = d.get("zero_network_audit_passed")
        if present != exp_n:
            errors.append(f"{fn}: present_cells={present} != {exp_n}")
        if failed != 0:
            errors.append(f"{fn}: failed_cells={failed} != 0")
        if audit is not True:
            errors.append(f"{fn}: zero_network_audit_passed={audit} != True")
        observed = count_task_cells_and_check_provenance(fn, d, errors)
        if observed != exp_n:
            errors.append(f"{fn}: observed task cells={observed} != {exp_n}")
        total_cells += int(present or 0)
        total_task_cells += observed

    if total_cells != 438 or total_task_cells != 438:
        errors.append(f"Total cells mismatch: present={total_cells}, observed={total_task_cells} (expected 438)")

    fv_p = RESULTS_DIR / "flip_variance_3seeds.json"
    if not fv_p.exists():
        errors.append("Missing flip_variance_3seeds.json")
    else:
        fv = json.loads(fv_p.read_text(encoding="utf-8"))
        if fv.get("present_cells") != 18 or fv.get("failed_cells") != 0 or fv.get("zero_network_audit_passed") is not True:
            errors.append(
                f"flip_variance_3seeds.json invalid: present={fv.get('present_cells')}, failed={fv.get('failed_cells')}, audit={fv.get('zero_network_audit_passed')}"
            )
        expected_pairs = {
            ("H04_sklearn_35773", "gpt-6.3-astra"),
            ("H11_zod_6848", "gpt-6.3-astra"),
            ("U12_otel_py_6082", "claude-opus-5-6"),
        }
        pairs = fv.get("pairs")
        if not isinstance(pairs, list):
            errors.append("flip_variance_3seeds.json: pairs missing or not a list")
        else:
            seen_pairs = set()
            fv_cells = 0
            for pair in pairs:
                tid = pair.get("task_id")
                model = pair.get("model")
                seen_pairs.add((tid, model))
                seeds_map = pair.get("seeds") or {}
                for sk in ("1", "2", "3"):
                    arms_map = seeds_map.get(sk) or {}
                    for arm in ("ctrl", "treat"):
                        rec = arms_map.get(arm)
                        if not isinstance(rec, dict):
                            errors.append(f"flip_variance_3seeds.json: missing {tid} {model} seed={sk} arm={arm}")
                            continue
                        fv_cells += 1
                        if rec.get("audit_clean") is not True:
                            errors.append(f"flip_variance_3seeds.json: audit_clean!=True on {tid} {model} s{sk} {arm}")
                        sha = rec.get("prompt_sha256")
                        if not sha or (arm == "treat" and sha != EXPECTED_AGENTS_SHA256):
                            errors.append(f"flip_variance_3seeds.json: bad prompt_sha256 on {tid} {model} s{sk} {arm}")
            if seen_pairs != expected_pairs or fv_cells != 18:
                errors.append(f"flip_variance_3seeds.json: expected pairs={sorted(expected_pairs)} (18 cells), got {sorted(seen_pairs)} ({fv_cells} cells)")
            # Cross-check seed-1 pass_all and model_src_semantic_churn against primary suite JSONs
            primary_lookup: dict[tuple[str, str, str], dict] = {}
            for pfn in ("live_oss_heldout12_3models.json", "live_oss_prospective16_3models.json"):
                pdata = suite_data.get(pfn)
                if not pdata:
                    continue
                for pt in pdata.get("tasks", []):
                    ptid = pt.get("task_id")
                    for pm, parms in (pt.get("runs") or pt.get("models") or {}).items():
                        if not isinstance(parms, dict):
                            continue
                        for parm, prec in parms.items():
                            if isinstance(prec, dict):
                                primary_lookup[(ptid, pm, parm)] = prec
            for pair in pairs:
                tid = pair.get("task_id")
                model = pair.get("model")
                s1 = (pair.get("seeds") or {}).get("1") or {}
                for arm in ("ctrl", "treat"):
                    frec = s1.get(arm)
                    prec = primary_lookup.get((tid, model, arm))
                    if not isinstance(frec, dict) or not isinstance(prec, dict):
                        errors.append(f"flip_variance_3seeds.json: cannot cross-check seed 1 for {tid} {model} {arm}")
                        continue
                    for field in ("pass_all", "model_src_semantic_churn"):
                        if frec.get(field) != prec.get(field):
                            errors.append(
                                f"flip_variance_3seeds.json seed 1 mismatch on {tid} {model} {arm} {field}: "
                                f"{frec.get(field)} != {prec.get(field)}"
                            )

    cross_p = RESULTS_DIR / "cross_benchmark_summary.json"
    if not cross_p.exists():
        errors.append("Missing cross_benchmark_summary.json")
    else:
        cross = json.loads(cross_p.read_text(encoding="utf-8"))
        if cross.get("zero_network_audit_passed") is not True:
            errors.append("cross_benchmark_summary.json zero_network_audit_passed is not True")

    # Verify CWEval 42/42 across all 3 models
    cwe = suite_data.get("cweval_3models.json")
    if cwe:
        for m in ("gpt-6.3-astra", "gpt-6.1-sol", "claude-opus-5-6"):
            for arm in ("ctrl", "treat"):
                s = cwe.get("by_model", {}).get(m, {}).get(arm, {})
                if s.get("cwe_func_cases") != "22/22" or s.get("cwe_sec_cases") != "20/20":
                    errors.append(f"CWEval {m} {arm} not 42/42: {s.get('cwe_func_cases')} {s.get('cwe_sec_cases')}")

    # Verify headline numbers in README.md and BOTH light and dark SVGs (guarded if any JSON missing)
    required_for_headlines = (
        "live_oss_dev25_3models.json",
        "live_oss_prospective16_3models.json",
        "live_oss_heldout12_3models.json",
        "live_oss_high_assurance8_3models.json",
        "workflow_probes_3models.json",
    )
    if all(k in suite_data for k in required_for_headlines):
        dev = suite_data["live_oss_dev25_3models.json"]
        pro = suite_data["live_oss_prospective16_3models.json"]
        ho = suite_data["live_oss_heldout12_3models.json"]
        ha = suite_data["live_oss_high_assurance8_3models.json"]
        probes = suite_data["workflow_probes_3models.json"]

        dev_geo = f"{dev['paired_stats']['treat_vs_ctrl']['geom_mean_delta_pct']:+.1f}%"
        pro_geo = f"{pro['paired_stats']['treat_vs_ctrl']['geom_mean_delta_pct']:+.1f}%"
        ho_geo = f"{ho['paired_stats']['treat_vs_ctrl']['geom_mean_delta_pct']:+.1f}%"
        ha_geo = f"{ha['paired_stats']['treat_vs_ctrl']['geom_mean_delta_pct']:+.1f}%"
        p_ctrl = sum(probes["by_model"][m]["ctrl"]["pass_all_count"] for m in ("gpt-6.3-astra", "gpt-6.1-sol", "claude-opus-5-6"))
        p_treat = sum(probes["by_model"][m]["treat"]["pass_all_count"] for m in ("gpt-6.3-astra", "gpt-6.1-sol", "claude-opus-5-6"))
        p_tot = sum(probes["by_model"][m]["treat"]["n"] for m in ("gpt-6.3-astra", "gpt-6.1-sol", "claude-opus-5-6"))
        probe_treat_str = f"{p_treat}/{p_tot}"
        probe_ctrl_str = f"{p_ctrl}/{p_tot}"

        claude_tok_t = (
            dev["by_model"]["claude-opus-5-6"]["all_impl"]["treat"]["output_tokens"]
            + dev["by_model"]["claude-opus-5-6"]["review"]["treat"]["output_tokens"]
            + ho["by_model"]["claude-opus-5-6"]["all_impl"]["treat"]["output_tokens"]
            + pro["by_model"]["claude-opus-5-6"]["all_impl"]["treat"]["output_tokens"]
            + ha["by_model"]["claude-opus-5-6"]["all_impl"]["treat"]["output_tokens"]
        )
        claude_tok_str = f"{claude_tok_t / 1000.0:.1f}k"

        bench_doc_p = REPO_ROOT / "docs" / "benchmark-results.md"
        bench_doc_text = bench_doc_p.read_text(encoding="utf-8") if bench_doc_p.exists() else ""
        if not bench_doc_p.exists():
            errors.append("Missing docs/benchmark-results.md")

        targets = [("README.md", readme_text), ("docs/benchmark-results.md", bench_doc_text)]
        for svg_name in ("benchmark-results-light.svg", "benchmark-results-dark.svg"):
            sp = ASSETS_DIR / svg_name
            if not sp.exists():
                errors.append(f"Missing SVG asset: {svg_name}")
            else:
                targets.append((svg_name, sp.read_text(encoding="utf-8")))

        common_needles = ("438", "728", "42/42", "153/171", probe_treat_str, probe_ctrl_str, pro_geo, ha_geo, claude_tok_str)
        for target_name, content in targets:
            for needle in common_needles:
                if needle not in content:
                    errors.append(f"{target_name} missing expected token: {needle!r}")
            if "p = 0.0000" in content or "p=0.0000" in content:
                errors.append(f"{target_name} contains forbidden 'p = 0.0000'")
            for forbidden in ("\u2014", "\u00b7", "510"):
                if forbidden in content:
                    errors.append(f"{target_name} contains forbidden token: {forbidden!r}")
        if bench_doc_text:
            for needle in (dev_geo, ho_geo):
                if needle not in bench_doc_text:
                    errors.append(f"docs/benchmark-results.md missing expected token: {needle!r}")

    # Verify zero em dashes, zero middle dots, and zero stale/private tokens across all Markdown files under release-src/
    md_files = [
        REPO_ROOT / "README.md",
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / "AGENTS.ui.md",
        REPO_ROOT / "docs" / "benchmark-results.md",
        REPO_ROOT / "docs" / "anti-patterns.md",
        REPO_ROOT / "docs" / "methodology-and-calibration.md",
        REPO_ROOT / "benchmarks" / "README.md",
    ]
    for mf in md_files:
        txt = mf.read_text(encoding="utf-8")
        if "\u2014" in txt:
            errors.append(f"{mf.relative_to(REPO_ROOT)} contains em dash U+2014")
        if "\u00b7" in txt:
            errors.append(f"{mf.relative_to(REPO_ROOT)} contains middle dot U+00B7")
        for forbidden_tok in ("49 real OSS", "`49` real OSS", "510"):
            if forbidden_tok in txt:
                errors.append(f"{mf.relative_to(REPO_ROOT)} contains forbidden token {forbidden_tok!r}")

    # Verify all relative markdown links resolve to existing files INSIDE release-src/
    repo_resolved = REPO_ROOT.resolve()
    link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
    for mf in (
        REPO_ROOT / "README.md",
        REPO_ROOT / "docs" / "benchmark-results.md",
        REPO_ROOT / "docs" / "anti-patterns.md",
        REPO_ROOT / "docs" / "methodology-and-calibration.md",
        REPO_ROOT / "benchmarks" / "README.md",
    ):
        txt = mf.read_text(encoding="utf-8")
        for raw_href in link_re.findall(txt):
            href = raw_href.split("#", 1)[0].strip()
            if not href or href.startswith(("http://", "https://", "mailto:")):
                continue
            target = (mf.parent / href).resolve()
            if not target.is_relative_to(repo_resolved):
                errors.append(f"Link escapes release-src in {mf.relative_to(REPO_ROOT)}: {raw_href}")
            elif not target.exists():
                errors.append(f"Broken link in {mf.relative_to(REPO_ROOT)}: {raw_href}")

    return errors


def main() -> None:
    errors = check_all()
    if errors:
        for e in errors:
            print(f"[FAIL] {e}", file=sys.stderr)
        sys.exit(1)
    print("DOCS CONSISTENCY VERIFIER PASSED (728w AGENTS.md, 238w AGENTS.ui.md, 438/438 primary + 18/18 flip-variance cells, both SVGs, 0 em dashes, 0 middle dots, all links valid)")


if __name__ == "__main__":
    main()
