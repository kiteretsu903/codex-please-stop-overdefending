#!/usr/bin/env python3
"""Generate clean 3-panel vertical bar SVG charts directly from V3 + V2 benchmark JSONs."""

from __future__ import annotations

import json
from pathlib import Path
from xml.sax.saxutils import escape

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = REPO_ROOT / "benchmarks" / "results"
ASSETS_DIR = REPO_ROOT / "assets"

THEMES = {
    "light": {
        "bg": "#ffffff",
        "card_border": "#e5e7eb",
        "ink": "#111827",
        "muted": "#6b7280",
        "subtle": "#9ca3af",
        "rule": "#e5e7eb",
        "bar_empty": "#e2e1db",
        "bar_empty_label": "#6b7280",
        "grad_start": "#1b4d4b",
        "grad_end": "#1b4d4b",
        "pill_bg": "#eef4f3",
        "pill_fg": "#1b4d4b",
        "pill_neutral_bg": "#f3f4f6",
        "pill_neutral_fg": "#4b5563",
        "bad_bg": "#f7f7f4",
        "bad_border": "#e5e5df",
        "bad_text": "#4b5563",
        "good_bg": "#f2f7f6",
        "good_border": "#cfe0dd",
        "badge_new_bg": "#e4efed",
        "badge_new_fg": "#184644",
        "badge_exp_bg": "#eff5f4",
        "badge_exp_fg": "#285c59",
    },
    "dark": {
        "bg": "#0d1117",
        "card_border": "#21262d",
        "ink": "#f0f6fc",
        "muted": "#8b949e",
        "subtle": "#6e7681",
        "rule": "#21262d",
        "bar_empty": "#2d333b",
        "bar_empty_label": "#8b949e",
        "grad_start": "#569992",
        "grad_end": "#569992",
        "pill_bg": "#122927",
        "pill_fg": "#8ec7c0",
        "pill_neutral_bg": "#21262d",
        "pill_neutral_fg": "#8b949e",
        "bad_bg": "#161b22",
        "bad_border": "#2d333b",
        "bad_text": "#9ca3af",
        "good_bg": "#102422",
        "good_border": "#224642",
        "badge_new_bg": "#15302d",
        "badge_new_fg": "#8ec7c0",
        "badge_exp_bg": "#142725",
        "badge_exp_fg": "#71ada6",
    },
}

FONT_STACK = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"


def load_series() -> dict:
    v2_dev = json.loads((RESULTS_DIR / "live_oss_dev25_3models.json").read_text(encoding="utf-8"))
    v2_ho = json.loads((RESULTS_DIR / "live_oss_heldout12_3models.json").read_text(encoding="utf-8"))
    v2_pro = json.loads((RESULTS_DIR / "live_oss_prospective16_3models.json").read_text(encoding="utf-8"))
    v2_ha = json.loads((RESULTS_DIR / "live_oss_high_assurance8_3models.json").read_text(encoding="utf-8"))

    v3_dev = json.loads((RESULTS_DIR / "v3_live_oss_dev25_3models.json").read_text(encoding="utf-8"))
    v3_ho = json.loads((RESULTS_DIR / "v3_live_oss_heldout12_3models.json").read_text(encoding="utf-8"))
    v3_pro = json.loads((RESULTS_DIR / "v3_live_oss_prospective16_3models.json").read_text(encoding="utf-8"))
    v3_ha = json.loads((RESULTS_DIR / "v3_live_oss_high_assurance8_3models.json").read_text(encoding="utf-8"))

    v3_oss12 = json.loads((RESULTS_DIR / "v3_oss_medlarge12_3models.json").read_text(encoding="utf-8"))
    v3_arch4 = json.loads((RESULTS_DIR / "v3_arch4_3models_3arm.json").read_text(encoding="utf-8"))
    v3_cwe = json.loads((RESULTS_DIR / "v3_cweval_3models.json").read_text(encoding="utf-8"))
    v3_probes = json.loads((RESULTS_DIR / "v3_workflow_probes_3models.json").read_text(encoding="utf-8"))
    v3_p04 = json.loads((RESULTS_DIR / "v3_workflow_probes_p04_seeds.json").read_text(encoding="utf-8"))

    models = [
        ("gpt-6.3-astra", "Astra"),
        ("gpt-6.1-sol", "Sol"),
        ("claude-opus-5-6", "Opus"),
    ]

    # Panel 1: Suite A (12 medium/large real OSS PRs) prod & test lines added
    a_empty_prod = sum(r["prod_added_lines"] for r in v3_oss12["records"] if r["arm"] == "empty")
    a_v3_prod = sum(r["prod_added_lines"] for r in v3_oss12["records"] if r["arm"] == "compact")
    a_empty_test = sum(r["test_added_lines"] for r in v3_oss12["records"] if r["arm"] == "empty")
    a_v3_test = sum(r["test_added_lines"] for r in v3_oss12["records"] if r["arm"] == "compact")

    # Panel 2: Whole-suite test runs across real OSS PRs (12 med/large PRs + 4 cross-file PRs)
    a_empty_fs = sum(
        ((r.get("test_quality") or {}).get("full_suite_command_audit") or {}).get("full_suite_command_count", 0)
        for r in v3_oss12["records"]
        if r["arm"] == "empty"
    )
    a_v3_fs = sum(
        ((r.get("test_quality") or {}).get("full_suite_command_audit") or {}).get("full_suite_command_count", 0)
        for r in v3_oss12["records"]
        if r["arm"] == "compact"
    )
    c_empty_fs = sum(
        ((r.get("test_quality") or {}).get("full_suite_command_audit") or {}).get("full_suite_command_count", 0)
        for r in v3_arch4["records"]
        if r["arm"] == "empty"
    )
    c_v3_fs = sum(
        ((r.get("test_quality") or {}).get("full_suite_command_audit") or {}).get("full_suite_command_count", 0)
        for r in v3_arch4["records"]
        if r["arm"] == "compact"
    )

    # Panel 3: Pass rate across all 73 real GitHub PRs by model (57 legacy + 12 med/large + 4 cross-file)
    model_pass_rows = []
    leg_ctrl_pass = leg_v2_pass = leg_v3_pass = leg_total = 0
    leg_ctrl_sem = leg_v2_sem = leg_v3_sem = 0

    for key, short_label in models:
        c_sem = v2_sem = v3_sem = 0
        cp = p2 = p3 = 0
        for s2, s3 in ((v2_dev, v3_dev), (v2_ho, v3_ho), (v2_pro, v3_pro), (v2_ha, v3_ha)):
            dc = s2["by_model"][key]["all_impl"]["ctrl"]
            dt2 = s2["by_model"][key]["all_impl"]["treat"]
            dt3 = s3["by_model"][key]["all_impl"]["treat"]
            c_sem += dc["semantic_src_churn"]
            v2_sem += dt2["semantic_src_churn"]
            v3_sem += dt3["semantic_src_churn"]
            cp += dc["passing_n"]
            p2 += dt2["passing_n"]
            p3 += dt3["passing_n"]
            leg_total += dc["n"]
        leg_ctrl_pass += cp
        leg_v2_pass += p2
        leg_v3_pass += p3
        leg_ctrl_sem += c_sem
        leg_v2_sem += v2_sem
        leg_v3_sem += v3_sem

        a_e = sum(1 for r in v3_oss12["records"] if r["model"] == key and r["arm"] == "empty" and r["tier1_pass"])
        a_k = sum(1 for r in v3_oss12["records"] if r["model"] == key and r["arm"] == "compact" and r["tier1_pass"])
        c_e = sum(1 for r in v3_arch4["records"] if r["model"] == key and r["arm"] == "empty" and r["tier1_pass"])
        c_k = sum(1 for r in v3_arch4["records"] if r["model"] == key and r["arm"] == "compact" and r["tier1_pass"])
        model_pass_rows.append(
            {
                "label": short_label,
                "empty": cp + a_e + c_e,
                "v3": p3 + a_k + c_k,
                "total": 73,
            }
        )

    arch_empty_pass = sum(1 for r in v3_arch4["records"] if r["arm"] == "empty" and r["tier1_pass"])
    arch_v2_pass = sum(1 for r in v3_arch4["records"] if r["arm"] == "v2" and r["tier1_pass"])
    arch_v3_pass = sum(1 for r in v3_arch4["records"] if r["arm"] == "compact" and r["tier1_pass"])
    arch_empty_test = sum(r["test_added_lines"] for r in v3_arch4["records"] if r["arm"] == "empty")
    arch_v3_test = sum(r["test_added_lines"] for r in v3_arch4["records"] if r["arm"] == "compact")

    oss73_empty_pass = sum(r["empty"] for r in model_pass_rows)
    oss73_v3_pass = sum(r["v3"] for r in model_pass_rows)
    oss73_total = sum(r["total"] for r in model_pass_rows)

    cwe_all_green = all(
        v3_cwe["by_model"][m]["treat"]["cwe_func_cases"] == "22/22"
        and v3_cwe["by_model"][m]["treat"]["cwe_sec_cases"] == "23/23"
        for m, _ in models
    )
    probe_v3_pass = sum(v3_probes["by_model"][m]["treat"]["pass_all_count"] for m, _ in models)
    probe_total = sum(v3_probes["by_model"][m]["treat"]["n"] for m, _ in models)

    p04_primary_tasks = [
        t for t in v3_probes.get("tasks", [])
        if t.get("slot_id") == "P04" or str(t.get("task_id", "")).startswith("P04")
    ]
    p04_primary_pass = 0
    p04_primary_tot = 0
    for t in p04_primary_tasks:
        for m, _ in models:
            rec = (t.get("models") or {}).get(m, {}).get("treat")
            if isinstance(rec, dict):
                p04_primary_tot += 1
                if (rec.get("grade") or {}).get("pass_all"):
                    p04_primary_pass += 1
    p04_extra_pass = sum(v3_p04["per_model_p04_pass_totals"][m]["pass_all"] for m, _ in models)
    p04_extra_tot = sum(v3_p04["per_model_p04_pass_totals"][m]["total"] for m, _ in models)

    return {
        "a_empty_prod": a_empty_prod,
        "a_v3_prod": a_v3_prod,
        "a_prod_pct": (a_v3_prod - a_empty_prod) / a_empty_prod * 100.0,
        "a_empty_test": a_empty_test,
        "a_v3_test": a_v3_test,
        "a_test_pct": (a_v3_test - a_empty_test) / a_empty_test * 100.0,
        "a_empty_fs": a_empty_fs,
        "a_v3_fs": a_v3_fs,
        "a_fs_pct": (a_v3_fs - a_empty_fs) / a_empty_fs * 100.0,
        "c_empty_fs": c_empty_fs,
        "c_v3_fs": c_v3_fs,
        "c_fs_pct": (c_v3_fs - c_empty_fs) / c_empty_fs * 100.0,
        "model_pass_rows": model_pass_rows,
        "oss73_empty_pass": oss73_empty_pass,
        "oss73_v3_pass": oss73_v3_pass,
        "oss73_total": oss73_total,
        "leg_ctrl_pass": leg_ctrl_pass,
        "leg_v3_pass": leg_v3_pass,
        "leg_total": leg_total,
        "leg_v2_pct": (leg_v2_sem - leg_ctrl_sem) / leg_ctrl_sem * 100.0,
        "leg_v3_pct": (leg_v3_sem - leg_ctrl_sem) / leg_ctrl_sem * 100.0,
        "arch_empty_pass": arch_empty_pass,
        "arch_v2_pass": arch_v2_pass,
        "arch_v3_pass": arch_v3_pass,
        "arch_test_pct": (arch_v3_test - arch_empty_test) / arch_empty_test * 100.0,
        "cwe_all_green": cwe_all_green,
        "probe_v3_pass": probe_v3_pass,
        "probe_total": probe_total,
        "p04_total_pass": p04_extra_pass + p04_primary_pass,
        "p04_total": p04_extra_tot + p04_primary_tot,
    }


def _top_rounded_bar(x: float, y: float, w: float, h: float, r: float = 6.0) -> str:
    """SVG path for a vertical bar with rounded top corners and flat bottom."""
    h = max(h, 2.0)
    rr = min(r, w / 2.0, h)
    bottom = y + h
    return (
        f"M {x:.1f},{bottom:.1f} "
        f"L {x:.1f},{y + rr:.1f} "
        f"Q {x:.1f},{y:.1f} {x + rr:.1f},{y:.1f} "
        f"L {x + w - rr:.1f},{y:.1f} "
        f"Q {x + w:.1f},{y:.1f} {x + w:.1f},{y + rr:.1f} "
        f"L {x + w:.1f},{bottom:.1f} Z"
    )


def _pill(cx: float, y: float, text: str, bg: str, fg: str, width: float = 54.0) -> list[str]:
    x = cx - width / 2.0
    return [
        f'  <rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="20" rx="10" fill="{bg}"/>',
        f'  <text x="{cx:.1f}" y="{y + 13.8:.1f}" text-anchor="middle" font-family="{FONT_STACK}" font-size="11.2" font-weight="700" style="font-variant-numeric: tabular-nums" fill="{fg}">{escape(text)}</text>',
    ]


def render_svg(theme_name: str, data: dict) -> str:
    t = THEMES[theme_name]
    w, h = 1120, 444
    grad_id = f"v3Grad_{theme_name}"

    baseline_y = 304.0
    chart_top_y = 166.0
    max_bar_h = baseline_y - chart_top_y  # 138px

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="V3 benchmark across 333 offline runs covering 73 real GitHub PRs, security checks, and local safety checks">',
        "  <defs>",
        f'    <linearGradient id="{grad_id}" x1="0" y1="1" x2="0" y2="0">',
        f'      <stop offset="0%" stop-color="{t["grad_start"]}"/>',
        f'      <stop offset="100%" stop-color="{t["grad_end"]}"/>',
        "    </linearGradient>",
        "  </defs>",
        f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="12" fill="{t["bg"]}" stroke="{t["card_border"]}" stroke-width="1"/>',
    ]

    # Header bar
    lines.extend([
        f'  <text x="32" y="38" font-family="{FONT_STACK}" font-size="17" font-weight="700" fill="{t["ink"]}">V3 Benchmark</text>',
        f'  <text x="158" y="38" font-family="{FONT_STACK}" font-size="12.5" fill="{t["muted"]}">333 offline runs | 73 real GitHub PRs | GPT-6.3 Astra, GPT-6.1 Sol, Claude Opus 5.6</text>',
        f'  <rect x="974" y="27" width="12" height="12" rx="3" fill="{t["bar_empty"]}"/>',
        f'  <text x="992" y="37.5" font-family="{FONT_STACK}" font-size="12" fill="{t["muted"]}">No rules</text>',
        f'  <rect x="1056" y="27" width="12" height="12" rx="3" fill="url(#{grad_id})"/>',
        f'  <text x="1074" y="37.5" font-family="{FONT_STACK}" font-size="12" font-weight="600" fill="{t["ink"]}">V3</text>',
        f'  <line x1="32" y1="56" x2="{w - 32}" y2="56" stroke="{t["rule"]}" stroke-width="1"/>',
    ])

    # Three panel x-ranges: [32..362], [394..724], [756..1088]
    p1_x, p2_x, p3_x = 32.0, 394.0, 756.0
    p_w = 330.0

    # --- Panel 1: Less code & test bloat (12 medium/large PRs, lines added) ---
    lines.extend([
        f'  <text x="{p1_x:.0f}" y="90" font-family="{FONT_STACK}" font-size="16" font-weight="700" fill="{t["ink"]}">Less code &amp; test bloat</text>',
        f'  <text x="{p1_x:.0f}" y="110" font-family="{FONT_STACK}" font-size="12" fill="{t["muted"]}">12 medium/large PRs, lines added</text>',
        f'  <line x1="{p1_x:.0f}" y1="{baseline_y:.0f}" x2="{p1_x + p_w:.0f}" y2="{baseline_y:.0f}" stroke="{t["rule"]}" stroke-width="1"/>',
    ])
    p1_groups = [
        ("Production", data["a_empty_prod"], data["a_v3_prod"], f"{data['a_prod_pct']:+.1f}%", p1_x + 84.0),
        ("Tests", data["a_empty_test"], data["a_v3_test"], f"{data['a_test_pct']:+.1f}%", p1_x + 246.0),
    ]
    p1_max = 8200.0
    bar_w1 = 44.0
    gap1 = 8.0
    for grp_lbl, val_e, val_v3, pct_txt, cx in p1_groups:
        h_e = (val_e / p1_max) * max_bar_h
        h_v3 = (val_v3 / p1_max) * max_bar_h
        x_e = cx - bar_w1 - gap1 / 2.0
        x_v3 = cx + gap1 / 2.0
        y_e = baseline_y - h_e
        y_v3 = baseline_y - h_v3
        lines.append(f'  <path d="{_top_rounded_bar(x_e, y_e, bar_w1, h_e, 6.0)}" fill="{t["bar_empty"]}"/>')
        lines.append(f'  <path d="{_top_rounded_bar(x_v3, y_v3, bar_w1, h_v3, 6.0)}" fill="url(#{grad_id})"/>')
        lines.append(
            f'  <text x="{x_e + bar_w1 / 2:.1f}" y="{y_e - 7:.1f}" text-anchor="middle" font-family="{FONT_STACK}" font-size="11.5" style="font-variant-numeric: tabular-nums" fill="{t["bar_empty_label"]}">{val_e:,}</text>'
        )
        lines.append(
            f'  <text x="{x_v3 + bar_w1 / 2:.1f}" y="{y_v3 - 7:.1f}" text-anchor="middle" font-family="{FONT_STACK}" font-size="11.8" font-weight="700" style="font-variant-numeric: tabular-nums" fill="{t["ink"]}">{val_v3:,}</text>'
        )
        lines.extend(_pill(cx, 124.0, pct_txt, t["pill_bg"], t["pill_fg"], 56.0))
        lines.append(
            f'  <text x="{cx:.1f}" y="{baseline_y + 22:.1f}" text-anchor="middle" font-family="{FONT_STACK}" font-size="12.5" font-weight="600" fill="{t["ink"]}">{escape(grp_lbl)}</text>'
        )

    # --- Panel 2: Fewer full-suite runs ---
    lines.extend([
        f'  <text x="{p2_x:.0f}" y="90" font-family="{FONT_STACK}" font-size="16" font-weight="700" fill="{t["ink"]}">Fewer full-suite runs</text>',
        f'  <text x="{p2_x:.0f}" y="110" font-family="{FONT_STACK}" font-size="12" fill="{t["muted"]}">Whole-suite test runs, lower is better</text>',
        f'  <line x1="{p2_x:.0f}" y1="{baseline_y:.0f}" x2="{p2_x + p_w:.0f}" y2="{baseline_y:.0f}" stroke="{t["rule"]}" stroke-width="1"/>',
    ])
    p2_groups = [
        ("12 med/large PRs", data["a_empty_fs"], data["a_v3_fs"], f"{round(data['a_fs_pct']):+d}%", p2_x + 84.0),
        ("4 cross-file PRs", data["c_empty_fs"], data["c_v3_fs"], f"{round(data['c_fs_pct']):+d}%", p2_x + 246.0),
    ]
    p2_max = 14.5
    for grp_lbl, val_e, val_v3, pct_txt, cx in p2_groups:
        h_e = (val_e / p2_max) * max_bar_h if val_e > 0 else 0.0
        h_v3 = (val_v3 / p2_max) * max_bar_h if val_v3 > 0 else 0.0
        x_e = cx - bar_w1 - gap1 / 2.0
        x_v3 = cx + gap1 / 2.0
        y_e = baseline_y - h_e
        y_v3 = baseline_y - h_v3
        if h_e > 0:
            lines.append(f'  <path d="{_top_rounded_bar(x_e, y_e, bar_w1, h_e, 6.0)}" fill="{t["bar_empty"]}"/>')
        if h_v3 > 0:
            lines.append(f'  <path d="{_top_rounded_bar(x_v3, y_v3, bar_w1, h_v3, 6.0)}" fill="url(#{grad_id})"/>')
        else:
            lines.append(f'  <rect x="{x_v3:.1f}" y="{baseline_y - 2.5:.1f}" width="{bar_w1:.1f}" height="2.5" rx="1.25" fill="url(#{grad_id})"/>')
        lines.append(
            f'  <text x="{x_e + bar_w1 / 2:.1f}" y="{y_e - 7:.1f}" text-anchor="middle" font-family="{FONT_STACK}" font-size="11.8" style="font-variant-numeric: tabular-nums" fill="{t["bar_empty_label"]}">{val_e}</text>'
        )
        lines.append(
            f'  <text x="{x_v3 + bar_w1 / 2:.1f}" y="{(y_v3 - 7) if h_v3 > 0 else (baseline_y - 9):.1f}" text-anchor="middle" font-family="{FONT_STACK}" font-size="12" font-weight="700" style="font-variant-numeric: tabular-nums" fill="{t["ink"]}">{val_v3}</text>'
        )
        lines.extend(_pill(cx, 124.0, pct_txt, t["pill_bg"], t["pill_fg"], 56.0))
        lines.append(
            f'  <text x="{cx:.1f}" y="{baseline_y + 22:.1f}" text-anchor="middle" font-family="{FONT_STACK}" font-size="12.5" font-weight="600" fill="{t["ink"]}">{escape(grp_lbl)}</text>'
        )

    # --- Panel 3: Correctness preserved (3 pairs of bars by model across all 73 real GitHub PRs) ---
    lines.extend([
        f'  <text x="{p3_x:.0f}" y="90" font-family="{FONT_STACK}" font-size="16" font-weight="700" fill="{t["ink"]}">Correctness preserved</text>',
        f'  <text x="{p3_x:.0f}" y="110" font-family="{FONT_STACK}" font-size="12" fill="{t["muted"]}">All 73 real PRs, no net drop ({data["oss73_empty_pass"]} -&gt; {data["oss73_v3_pass"]}/{data["oss73_total"]})</text>',
        f'  <line x1="{p3_x + 22:.0f}" y1="{baseline_y:.0f}" x2="{p3_x + p_w:.0f}" y2="{baseline_y:.0f}" stroke="{t["rule"]}" stroke-width="1"/>',
        f'  <text x="{p3_x:.0f}" y="{baseline_y + 4:.0f}" font-family="{FONT_STACK}" font-size="10.5" style="font-variant-numeric: tabular-nums" fill="{t["subtle"]}">50</text>',
    ])
    p3_min = 50.0
    p3_max = 70.0
    bar_w3 = 32.0
    gap3 = 6.0
    centers_3 = [p3_x + 76.0, p3_x + 176.0, p3_x + 276.0]
    for row, cx in zip(data["model_pass_rows"], centers_3):
        val_e = row["empty"]
        val_v3 = row["v3"]
        h_e = ((val_e - p3_min) / (p3_max - p3_min)) * max_bar_h
        h_v3 = ((val_v3 - p3_min) / (p3_max - p3_min)) * max_bar_h
        x_e = cx - bar_w3 - gap3 / 2.0
        x_v3 = cx + gap3 / 2.0
        y_e = baseline_y - h_e
        y_v3 = baseline_y - h_v3
        lines.append(f'  <path d="{_top_rounded_bar(x_e, y_e, bar_w3, h_e, 5.5)}" fill="{t["bar_empty"]}"/>')
        lines.append(f'  <path d="{_top_rounded_bar(x_v3, y_v3, bar_w3, h_v3, 5.5)}" fill="url(#{grad_id})"/>')
        lines.append(
            f'  <text x="{x_e + bar_w3 / 2:.1f}" y="{y_e - 7:.1f}" text-anchor="middle" font-family="{FONT_STACK}" font-size="11.5" style="font-variant-numeric: tabular-nums" fill="{t["bar_empty_label"]}">{val_e}</text>'
        )
        lines.append(
            f'  <text x="{x_v3 + bar_w3 / 2:.1f}" y="{y_v3 - 7:.1f}" text-anchor="middle" font-family="{FONT_STACK}" font-size="11.8" font-weight="700" style="font-variant-numeric: tabular-nums" fill="{t["ink"]}">{val_v3}</text>'
        )
        lines.append(
            f'  <text x="{cx:.1f}" y="{baseline_y + 22:.1f}" text-anchor="middle" font-family="{FONT_STACK}" font-size="12.5" font-weight="600" fill="{t["ink"]}">{escape(row["label"])}</text>'
        )

    # --- Footer Strip (3 clean columns) ---
    lines.append(f'  <line x1="32" y1="358" x2="{w - 32}" y2="358" stroke="{t["rule"]}" stroke-width="1"/>')
    sec_val = (
        f"45/45 CWEval per model, {data['probe_v3_pass']}/{data['probe_total']} safety checks"
        if data["cwe_all_green"]
        else "CWEval check failed"
    )
    footer_cols = [
        (
            32.0,
            "57 smaller real PRs",
            f"V3 {data['leg_v3_pct']:+.1f}% lines changed (V2 {data['leg_v2_pct']:+.1f}%), {data['leg_v3_pass']}/{data['leg_total']}",
        ),
        (
            394.0,
            "4 cross-file PRs",
            f"V3 {data['arch_v3_pass']}/12 vs. {data['arch_v2_pass']}/12 no rules & V2, tests {data['arch_test_pct']:+.1f}%",
        ),
        (
            756.0,
            "Security & local safety",
            sec_val,
        ),
    ]
    for fx, head, val in footer_cols:
        lines.append(
            f'  <text x="{fx:.0f}" y="386" font-family="{FONT_STACK}" font-size="12" font-weight="700" fill="{t["ink"]}">{escape(head)}</text>'
        )
        lines.append(
            f'  <text x="{fx:.0f}" y="408" font-family="{FONT_STACK}" font-size="12" style="font-variant-numeric: tabular-nums" fill="{t["muted"]}">{escape(val)}</text>'
        )

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def render_patterns_svg(theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = 1120, 566

    cards = [
        (
            "Calibration & compatibility",
            "Expanded in V3",
            "Copying legacy guards, internal shims, exact-version checks",
            "Calibrate to callers & data; check capability or min version",
        ),
        (
            "Architecture & scope",
            "Expanded in V3",
            "Neighbor refactors, speculative layers, locks, plan docs",
            "Patch in place, one owner per fact, earn every moving part",
        ),
        (
            "Mocking & DI theater",
            "New in V3",
            "Single-use interfaces, injected internal classes, test flags",
            "Call directly; inject only OS/time/net seams or pure logic",
        ),
        (
            "Tests & full-suite runs",
            "New in V3",
            "Branch-mirror tests, mocking code under test, whole-suite runs",
            "Test behavior once, retire stale tests, run targeted checks",
        ),
        (
            "Hot paths & error noise",
            "",
            "Rechecked types, error-text parsing, scans, readbacks, sleeps",
            "Trust validated data, fail visibly, fix only leaking paths",
        ),
        (
            "Streams, init & partial data",
            "Expanded in V3",
            "Cached failed init, retry loops, lockouts over jitter/bad items",
            "Retry init on next call; keep intact data & report skipped",
        ),
        (
            "Code-review spirals",
            "New in V3",
            "Stacking new defensive patches on top of earlier review guards",
            "Trace real triggers; delete bloated guards and fix root cause",
        ),
        (
            "Safety & numerical floor",
            "Expanded in V3",
            "Example-only fixes, NaN -> 0, unsafe deletes, clobbered files",
            "Fix the whole fault; keep input, file, delete & math checks",
        ),
    ]

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="Key over-defending patterns solved by AGENTS.md across calibration, architecture, mocking, tests, hot paths, streams, code reviews, and safety">',
        f'  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="12" fill="{t["bg"]}" stroke="{t["card_border"]}" stroke-width="1"/>',
        f'  <text x="32" y="38" font-family="{FONT_STACK}" font-size="17" font-weight="700" fill="{t["ink"]}">Key Patterns Solved</text>',
        f'  <text x="214" y="38" font-family="{FONT_STACK}" font-size="12.5" fill="{t["muted"]}">Full AGENTS.md coverage (badges mark V3 additions)</text>',
        f'  <line x1="32" y1="56" x2="{w - 32}" y2="56" stroke="{t["rule"]}" stroke-width="1"/>',
        # Clean 2x4 hairline editorial grid (no nested boxes, no vertical accent stripes)
        f'  <line x1="560" y1="68" x2="560" y2="504" stroke="{t["rule"]}" stroke-width="1"/>',
        f'  <line x1="32" y1="172" x2="{w - 32}" y2="172" stroke="{t["rule"]}" stroke-width="1"/>',
        f'  <line x1="32" y1="286" x2="{w - 32}" y2="286" stroke="{t["rule"]}" stroke-width="1"/>',
        f'  <line x1="32" y1="400" x2="{w - 32}" y2="400" stroke="{t["rule"]}" stroke-width="1"/>',
    ]

    col_xs = (32.0, 588.0)
    col_rights = (532.0, 1088.0)
    row_ys = (58.0, 172.0, 286.0, 400.0)

    for idx, (title, badge, stops_txt, instead_txt) in enumerate(cards):
        col = idx % 2
        cx = col_xs[col]
        c_right = col_rights[col]
        cy = row_ys[idx // 2]

        # Title
        lines.append(
            f'  <text x="{cx:.0f}" y="{cy + 30:.0f}" font-family="{FONT_STACK}" font-size="14.5" font-weight="700" fill="{t["ink"]}">{escape(title)}</text>'
        )
        # Optional right-aligned V3 pill
        if badge:
            is_new = badge == "New in V3"
            b_bg = t["badge_new_bg"] if is_new else t["badge_exp_bg"]
            b_fg = t["badge_new_fg"] if is_new else t["badge_exp_fg"]
            b_w = 68.0 if is_new else 92.0
            bx = c_right - b_w
            lines.append(f'  <rect x="{bx:.0f}" y="{cy + 15:.0f}" width="{b_w:.0f}" height="19" rx="9.5" fill="{b_bg}"/>')
            lines.append(
                f'  <text x="{bx + b_w / 2:.1f}" y="{cy + 28:.1f}" text-anchor="middle" font-family="{FONT_STACK}" font-size="10.5" font-weight="700" fill="{b_fg}">{escape(badge)}</text>'
            )

        # Stops row
        lines.append(
            f'  <text x="{cx:.0f}" y="{cy + 61:.0f}" font-family="{FONT_STACK}" font-size="11.5" font-weight="600" fill="{t["subtle"]}">Stops</text>'
        )
        lines.append(
            f'  <text x="{cx + 58:.0f}" y="{cy + 61:.0f}" font-family="{FONT_STACK}" font-size="12.4" fill="{t["bad_text"]}">{escape(stops_txt)}</text>'
        )
        # Instead row
        lines.append(
            f'  <text x="{cx:.0f}" y="{cy + 87:.0f}" font-family="{FONT_STACK}" font-size="11.5" font-weight="700" fill="{t["pill_fg"]}">Instead</text>'
        )
        lines.append(
            f'  <text x="{cx + 58:.0f}" y="{cy + 87:.0f}" font-family="{FONT_STACK}" font-size="12.4" font-weight="600" fill="{t["ink"]}">{escape(instead_txt)}</text>'
        )

    # Footer strip for optional UI add-on
    lines.extend([
        f'  <line x1="32" y1="516" x2="{w - 32}" y2="516" stroke="{t["rule"]}" stroke-width="1"/>',
        f'  <text x="32" y="544" font-family="{FONT_STACK}" font-size="12.2" fill="{t["muted"]}"><tspan font-weight="700" fill="{t["ink"]}">Optional AGENTS.ui.md:</tspan> no unrequested disclaimers, dead buttons, or needless disabled states.</text>',
        "</svg>",
    ])
    return "\n".join(lines) + "\n"


def main() -> None:
    data = load_series()
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        out = ASSETS_DIR / f"benchmark-results-{theme}.svg"
        out.write_text(render_svg(theme, data), encoding="utf-8")
        print(f"Wrote {out.relative_to(REPO_ROOT)}")
        pat_out = ASSETS_DIR / f"key-patterns-{theme}.svg"
        pat_out.write_text(render_patterns_svg(theme), encoding="utf-8")
        print(f"Wrote {pat_out.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
