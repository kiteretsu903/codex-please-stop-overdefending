#!/usr/bin/env python3
"""Automated consistency gate between frozen V3 prompts, V3 + V2 result JSONs, SVGs, and docs."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = REPO_ROOT / "benchmarks" / "results"
ASSETS_DIR = REPO_ROOT / "assets"

EXPECTED_AGENTS_WORDS = 983
EXPECTED_AGENTS_SHA256 = "6cbdf3267116c1db9c7a2412504b3c9943f8b5dd8bf511fbb3112ec2a9be964e"
EXPECTED_UI_WORDS = 238
EXPECTED_CORE_UI_SHA256 = "abfcc2d908a57ac877e3cd5832d20d0c7d0430264d6ca3163dde666bfb3dace2"

EXPECTED_V2_AGENTS_SHA256 = "e07f41404723362bf160249624cd5c9d574bad6a4ff4179848f23424b7b44fb6"

EXPECTED_V2_SUITE_CELLS = {
    "cweval_3models.json": 48,
    "live_oss_dev25_3models.json": 150,
    "live_oss_heldout12_3models.json": 72,
    "live_oss_prospective16_3models.json": 96,
    "live_oss_high_assurance8_3models.json": 48,
    "workflow_probes_3models.json": 24,
}

EXPECTED_V3_CLEAN_SUITES = {
    "v3_live_oss_dev25_3models.json": 75,
    "v3_live_oss_high_assurance8_3models.json": 24,
    "v3_live_oss_heldout12_3models.json": 36,
    "v3_live_oss_prospective16_3models.json": 48,
    "v3_cweval_3models.json": 24,
    "v3_workflow_probes_3models.json": 12,
}

EXPECTED_V3_RECORD_SUITES = {
    "v3_oss_medlarge12_3models.json": 72,
    "v3_arch4_3models_3arm.json": 36,
    "v3_diagnostics13_3models.json": 78,
}


def count_task_cells_and_check_provenance(
    fn: str,
    data: dict,
    errors: list[str],
    expected_core_sha: str,
    expected_core_ui_sha: str | None = None,
) -> int:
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
        profile = t.get("prompt_profile", "core")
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
                elif arm == "treat":
                    if profile == "core" and sha != expected_core_sha:
                        errors.append(
                            f"{fn}: {t.get('task_id')} {model} treat core prompt_sha256 {sha} != {expected_core_sha}"
                        )
                    elif profile == "core+ui" and expected_core_ui_sha and sha != expected_core_ui_sha:
                        errors.append(
                            f"{fn}: {t.get('task_id')} {model} treat core+ui prompt_sha256 {sha} != {expected_core_ui_sha}"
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
    combined_ui_sha = hashlib.sha256(f"{agents_text.strip()}\n\n{ui_text.strip()}\n".encode("utf-8")).hexdigest()

    if agents_words != EXPECTED_AGENTS_WORDS:
        errors.append(f"AGENTS.md word count {agents_words} != {EXPECTED_AGENTS_WORDS}")
    if agents_sha != EXPECTED_AGENTS_SHA256:
        errors.append(f"AGENTS.md sha256 {agents_sha} != {EXPECTED_AGENTS_SHA256}")
    if ui_words != EXPECTED_UI_WORDS:
        errors.append(f"AGENTS.ui.md word count {ui_words} != {EXPECTED_UI_WORDS}")
    if combined_ui_sha != EXPECTED_CORE_UI_SHA256:
        errors.append(f"Combined core+ui sha256 {combined_ui_sha} != {EXPECTED_CORE_UI_SHA256}")

    # Verify byte-for-byte inline code blocks in README.md
    md_blocks = re.findall(r"```markdown\n(.*?)\n```", readme_text, flags=re.S)
    if len(md_blocks) < 2:
        errors.append(f"Expected 2 inline markdown prompt blocks in README.md, found {len(md_blocks)}")
    else:
        if md_blocks[0].strip() != agents_text.strip():
            errors.append("README.md inline AGENTS.md block does not match release-src/AGENTS.md byte-for-byte")
        if md_blocks[1].strip() != ui_text.strip():
            errors.append("README.md inline AGENTS.ui.md block does not match release-src/AGENTS.ui.md byte-for-byte")

    # 1. Verify archived V2 baseline suites (438 primary cells + 18 flip-variance cells)
    v2_total_cells = 0
    v2_data: dict[str, dict] = {}
    for fn, exp_n in EXPECTED_V2_SUITE_CELLS.items():
        p = RESULTS_DIR / fn
        if not p.exists():
            errors.append(f"Missing archived V2 result JSON: {fn}")
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        v2_data[fn] = d
        if d.get("present_cells") != exp_n or d.get("failed_cells") != 0 or d.get("zero_network_audit_passed") is not True:
            errors.append(
                f"{fn}: invalid V2 metadata present={d.get('present_cells')}, failed={d.get('failed_cells')}, audit={d.get('zero_network_audit_passed')}"
            )
        observed = count_task_cells_and_check_provenance(fn, d, errors, EXPECTED_V2_AGENTS_SHA256)
        if observed != exp_n:
            errors.append(f"{fn}: observed task cells={observed} != {exp_n}")
        v2_total_cells += observed

    if v2_total_cells != 438:
        errors.append(f"Archived V2 total cells={v2_total_cells} != 438")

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
                        if not sha or (arm == "treat" and sha != EXPECTED_V2_AGENTS_SHA256):
                            errors.append(f"flip_variance_3seeds.json: bad prompt_sha256 on {tid} {model} s{sk} {arm}")
            if seen_pairs != expected_pairs or fv_cells != 18:
                errors.append(
                    f"flip_variance_3seeds.json: expected pairs={sorted(expected_pairs)} (18 cells), got {sorted(seen_pairs)} ({fv_cells} cells)"
                )
            primary_lookup: dict[tuple[str, str, str], dict] = {}
            for pfn in ("live_oss_heldout12_3models.json", "live_oss_prospective16_3models.json"):
                pdata = v2_data.get(pfn)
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

    # 2. Verify all V3 clean task-based suites (219 cells) + P04 extra seeds (6 cells) = 225 cells
    v3_total_cells = 0
    v3_data: dict[str, dict] = {}
    for fn, exp_n in EXPECTED_V3_CLEAN_SUITES.items():
        p = RESULTS_DIR / fn
        if not p.exists():
            errors.append(f"Missing V3 result JSON: {fn}")
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        v3_data[fn] = d
        if d.get("present_cells") != exp_n or d.get("failed_cells") != 0 or d.get("zero_network_audit_passed") is not True:
            errors.append(
                f"{fn}: invalid V3 metadata present={d.get('present_cells')}, failed={d.get('failed_cells')}, audit={d.get('zero_network_audit_passed')}"
            )
        observed = count_task_cells_and_check_provenance(
            fn, d, errors, EXPECTED_AGENTS_SHA256, EXPECTED_CORE_UI_SHA256
        )
        if observed != exp_n:
            errors.append(f"{fn}: observed task cells={observed} != {exp_n}")
        v3_total_cells += observed

    p04_p = RESULTS_DIR / "v3_workflow_probes_p04_seeds.json"
    if not p04_p.exists():
        errors.append("Missing v3_workflow_probes_p04_seeds.json")
    else:
        p04 = json.loads(p04_p.read_text(encoding="utf-8"))
        if (
            p04.get("core_agents_sha256") != EXPECTED_AGENTS_SHA256
            or p04.get("core_ui_combined_sha256") != EXPECTED_CORE_UI_SHA256
            or p04.get("zero_network_audit_passed") is not True
        ):
            errors.append("v3_workflow_probes_p04_seeds.json failed SHA-256 or audit check")
        seeds_map = p04.get("seeds")
        p04_cells = 0
        p04_pass = 0
        if not isinstance(seeds_map, dict) or not seeds_map:
            errors.append("v3_workflow_probes_p04_seeds.json: missing seeds dict")
        else:
            for sname, sdata in seeds_map.items():
                if not isinstance(sdata, dict) or sdata.get("zero_network_audit_passed") is not True:
                    errors.append(f"v3_workflow_probes_p04_seeds.json: seed {sname} failed audit")
                    continue
                for t in sdata.get("tasks", []):
                    for m, arms in (t.get("models") or {}).items():
                        for arm, rec in (arms or {}).items():
                            if not isinstance(rec, dict):
                                continue
                            p04_cells += 1
                            if rec.get("audit_clean") is not True:
                                errors.append(f"v3_workflow_probes_p04_seeds.json: {sname} {m} {arm} audit_clean!=True")
                            if arm == "treat" and rec.get("prompt_sha256") != EXPECTED_CORE_UI_SHA256:
                                errors.append(
                                    f"v3_workflow_probes_p04_seeds.json: {sname} {m} treat sha {rec.get('prompt_sha256')} != {EXPECTED_CORE_UI_SHA256}"
                                )
                            if (rec.get("grade") or {}).get("pass_all") is True:
                                p04_pass += 1
        if p04_cells != 6 or p04_pass != 6:
            errors.append(f"v3_workflow_probes_p04_seeds.json expected 6/6 verified cells, got {p04_pass}/{p04_cells}")
        v3_total_cells += p04_cells

    # 3. Verify V3 record-based suites (Suite A 72 + Suite C 36 + Suite B 78 = 186 cells)
    for fn, exp_n in EXPECTED_V3_RECORD_SUITES.items():
        p = RESULTS_DIR / fn
        if not p.exists():
            errors.append(f"Missing V3 record suite JSON: {fn}")
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        v3_data[fn] = d
        recs = d.get("records")
        if not isinstance(recs, list) or len(recs) != exp_n:
            errors.append(f"{fn}: expected {exp_n} records, found {len(recs) if isinstance(recs, list) else 0}")
            continue
        for rec in recs:
            arm = rec.get("arm")
            sha = rec.get("prompt_sha256")
            if arm == "compact" and sha != EXPECTED_AGENTS_SHA256:
                errors.append(f"{fn}: {rec.get('task_id')} {rec.get('model')} compact sha {sha} != {EXPECTED_AGENTS_SHA256}")
            elif arm == "v2" and sha != EXPECTED_V2_AGENTS_SHA256:
                errors.append(f"{fn}: {rec.get('task_id')} {rec.get('model')} v2 sha {sha} != {EXPECTED_V2_AGENTS_SHA256}")
        v3_total_cells += len(recs)

    if v3_total_cells != 411:
        errors.append(f"V3 graded cell total={v3_total_cells} != 411")

    # 4. Verify Tier 3 Astra evolution (12 records, 18 follow-up steps, prompt hashes, clean)
    t3_p = RESULTS_DIR / "v3_tier3_astra_evolution.json"
    if not t3_p.exists():
        errors.append("Missing v3_tier3_astra_evolution.json")
    else:
        t3 = json.loads(t3_p.read_text(encoding="utf-8"))
        empty_sha = hashlib.sha256(b"").hexdigest()
        t3_recs = t3.get("records", [])
        if len(t3_recs) != 12:
            errors.append(f"v3_tier3_astra_evolution.json expected 12 starting records, got {len(t3_recs)}")
        for r in t3_recs:
            arm = r.get("arm")
            sha = r.get("prompt_sha256")
            if arm == "compact" and sha != EXPECTED_AGENTS_SHA256:
                errors.append(f"v3_tier3_astra_evolution.json: {r.get('task_id')} compact sha {sha} != {EXPECTED_AGENTS_SHA256}")
            elif arm == "empty" and sha != empty_sha:
                errors.append(f"v3_tier3_astra_evolution.json: {r.get('task_id')} empty sha {sha} != {empty_sha}")
        steps = [s for r in t3_recs for s in (r.get("tier3") or {}).get("steps", [])]
        if len(steps) != 18 or t3.get("zero_network_audit_passed") is not True:
            errors.append(f"v3_tier3_astra_evolution.json expected 18 clean steps, got {len(steps)} clean={t3.get('zero_network_audit_passed')}")

    # 5. Verify V3 CWEval 45/45 (22/22 func + 23/23 sec) and V3 Probes 12/12
    v3_cwe = v3_data.get("v3_cweval_3models.json")
    if v3_cwe:
        for m in ("gpt-6.3-astra", "gpt-6.1-sol", "claude-opus-5-6"):
            s = v3_cwe.get("by_model", {}).get(m, {}).get("treat", {})
            if s.get("cwe_func_cases") != "22/22" or s.get("cwe_sec_cases") != "23/23":
                errors.append(f"V3 CWEval {m} not 22/22 func + 23/23 sec: {s.get('cwe_func_cases')} {s.get('cwe_sec_cases')}")

    v3_prb = v3_data.get("v3_workflow_probes_3models.json")
    if v3_prb:
        p_tot = sum(v3_prb["by_model"][m]["treat"]["pass_all_count"] for m in ("gpt-6.3-astra", "gpt-6.1-sol", "claude-opus-5-6"))
        if p_tot != 12:
            errors.append(f"V3 probes expected 12/12, got {p_tot}/12")

    # 6. Verify headline tokens across README.md, docs/benchmark-results.md, and BOTH light and dark SVGs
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

    common_needles = ("45/45", "191/219", "12/12", "-14.7%", "-16.2%")
    for target_name, content in targets:
        for needle in common_needles:
            if needle not in content:
                errors.append(f"{target_name} missing expected token: {needle!r}")
        if "p = 0.0000" in content or "p=0.0000" in content:
            errors.append(f"{target_name} contains forbidden 'p = 0.0000'")
        for forbidden in ("\u2014", "\u00b7", "510"):
            if forbidden in content:
                errors.append(f"{target_name} contains forbidden token: {forbidden!r}")

    for needle in ("411", "983", "9/9", "35/39", "3/152"):
        if needle not in bench_doc_text:
            errors.append(f"docs/benchmark-results.md missing expected token: {needle!r}")

    for doc_name, content in (("README.md", readme_text), ("docs/benchmark-results.md", bench_doc_text)):
        for needle in ("155/171", "9/12"):
            if needle not in content:
                errors.append(f"{doc_name} missing expected token: {needle!r}")
    for needle in ("333", "13 -> 3", "5 -> 0"):
        if needle not in readme_text:
            errors.append(f"README.md missing expected token: {needle!r}")
    # Scoped review-accuracy checks (catch regressions back to '12/12 reviews')
    review_rows = [ln for ln in readme_text.splitlines() if "Security, safety & PR reviews" in ln]
    if not review_rows or "9/12 review verdicts" not in review_rows[0] or "10/12" not in review_rows[0] or "12/12 review" in review_rows[0] or "12/12** review" in review_rows[0]:
        errors.append("README.md review row must report deterministic 9/12 (10/12 counting explanation) and not 12/12 reviews")
    m_3c = re.search(r"### 3c\. 4 Read-Only PR Reviews[\s\S]*?(?=\n---|\n## |\Z)", bench_doc_text)
    if not m_3c or "**9/12**" not in m_3c.group(0) or "**10/12**" not in m_3c.group(0) or "L10" not in m_3c.group(0):
        errors.append("docs/benchmark-results.md Section 3c must report deterministic 9/12, 10/12 baseline, and L10 misses")
    # Reuse already-loaded SVG content from targets (safe if an SVG is missing)
    svg_map = {name: text for name, text in targets if name.endswith(".svg")}
    for svg_name, svg_content in svg_map.items():
        for needle in ("333", "-77%", "-100%", "155/171", "9/12"):
            if needle not in svg_content:
                errors.append(f"{svg_name} missing expected token: {needle!r}")

    for pat_svg in ("key-patterns-light.svg", "key-patterns-dark.svg"):
        pp = ASSETS_DIR / pat_svg
        if not pp.exists():
            errors.append(f"Missing SVG asset: {pat_svg}")
        else:
            ptxt = pp.read_text(encoding="utf-8")
            for forbidden in ("\u2014", "\u00b7"):
                if forbidden in ptxt:
                    errors.append(f"{pat_svg} contains forbidden token: {forbidden!r}")
            for needle in ("Key Patterns Solved", "New in V3", "Expanded in V3"):
                if needle not in ptxt:
                    errors.append(f"{pat_svg} missing expected token: {needle!r}")

    # 7. Verify zero em dashes, zero middle dots, and zero stale/private tokens across all Markdown files under release-src/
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

    # 8. Verify all relative markdown links resolve to existing files INSIDE release-src/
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
    print(
        "DOCS CONSISTENCY VERIFIER PASSED (983w V3 AGENTS.md, 238w AGENTS.ui.md, "
        "411/411 V3 cells + 18 Tier-3 steps + 438/438 archived V2 baseline cells, "
        "both SVGs, 0 em dashes, 0 middle dots, all links valid)"
    )


if __name__ == "__main__":
    main()
