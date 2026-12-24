#!/usr/bin/env python3
"""Generate clean Tufte-style SVG charts directly from V2 438-run benchmark JSON."""

from __future__ import annotations

import json
import math
from pathlib import Path
from statistics import median
from xml.sax.saxutils import escape

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = REPO_ROOT / "benchmarks" / "results"
ASSETS_DIR = REPO_ROOT / "assets"

THEMES = {
    "light": {
        "bg": "#faf9f5",
        "ink": "#111827",
        "muted": "#4b5563",
        "axis": "#9ca3af",
        "grid": "#e5e3dc",
        "guide": "#f0eee8",
        "accent": "#1d4ed8",
        "gold": "#b45309",
    },
    "dark": {
        "bg": "#0d1117",
        "ink": "#e6edf3",
        "muted": "#8b949e",
        "axis": "#484f58",
        "grid": "#21262d",
        "guide": "#161b22",
        "accent": "#60a5fa",
        "gold": "#f59e0b",
    },
}

FONT_STACK = "Helvetica Neue, Helvetica, Arial, sans-serif"


def fmt_k(val: float) -> str:
    return f"{val / 1000.0:.1f}k"


def fmt_p(p: float) -> str:
    if p < 0.001:
        return "p < 0.001"
    return f"p = {p:.3f}"


def load_series() -> dict:
    cwe = json.loads((RESULTS_DIR / "cweval_3models.json").read_text(encoding="utf-8"))
    dev = json.loads((RESULTS_DIR / "live_oss_dev25_3models.json").read_text(encoding="utf-8"))
    ho = json.loads((RESULTS_DIR / "live_oss_heldout12_3models.json").read_text(encoding="utf-8"))
    pro = json.loads((RESULTS_DIR / "live_oss_prospective16_3models.json").read_text(encoding="utf-8"))
    ha = json.loads((RESULTS_DIR / "live_oss_high_assurance8_3models.json").read_text(encoding="utf-8"))
    probes = json.loads((RESULTS_DIR / "workflow_probes_3models.json").read_text(encoding="utf-8"))

    models = [
        ("claude-opus-5-6", "Claude Opus 5.6"),
        ("gpt-6.3-astra", "GPT-6.3 Astra"),
        ("gpt-6.1-sol", "GPT-6.1 Sol"),
    ]

    # Panel a: strictly paired passing-only semantic production churn across all 57 real OSS impl PRs
    loc_rows = []
    tok_rows = []
    gold_ref_list = []
    oss_ctrl_pass = 0
    oss_treat_pass = 0
    oss_total = 0

    for key, label in models:
        c_sum = t_sum = g_sum = paired_n = 0
        ratios = []
        for suite in (dev, ho, pro, ha):
            for task in suite["tasks"]:
                if task.get("role") != "implement":
                    continue
                c_run = task["runs"][key]["ctrl"]
                t_run = task["runs"][key]["treat"]
                oss_total += 1
                if c_run["pass_all"]:
                    oss_ctrl_pass += 1
                if t_run["pass_all"]:
                    oss_treat_pass += 1
                if c_run["pass_all"] and t_run["pass_all"]:
                    paired_n += 1
                    cs = c_run["model_src_semantic_churn"]
                    ts = t_run["model_src_semantic_churn"]
                    c_sum += cs
                    t_sum += ts
                    g_sum += c_run["gold_src_semantic_churn"]
                    ratios.append((ts + 1) / (cs + 1))
        lpct = (t_sum - c_sum) / c_sum * 100.0
        geo_pct = (math.exp(sum(math.log(r) for r in ratios) / len(ratios)) - 1.0) * 100.0
        med_pct = (median(ratios) - 1.0) * 100.0
        gold_ref_list.append(g_sum)
        loc_rows.append(
            {
                "label": label,
                "paired_n": paired_n,
                "ctrl": c_sum,
                "treat": t_sum,
                "gold": g_sum,
                "pct": lpct,
                "geo_pct": geo_pct,
                "med_pct": med_pct,
                "note": f"{c_sum:,} -> {t_sum:,} ({lpct:+.1f}%, {paired_n} PRs)",
            }
        )

        d_c = dev["by_model"][key]["all_impl"]["ctrl"]
        d_t = dev["by_model"][key]["all_impl"]["treat"]
        r_c = dev["by_model"][key]["review"]["ctrl"]
        r_t = dev["by_model"][key]["review"]["treat"]
        h_c = ho["by_model"][key]["all_impl"]["ctrl"]
        h_t = ho["by_model"][key]["all_impl"]["treat"]
        p_c = pro["by_model"][key]["all_impl"]["ctrl"]
        p_t = pro["by_model"][key]["all_impl"]["treat"]
        a_c = ha["by_model"][key]["all_impl"]["ctrl"]
        a_t = ha["by_model"][key]["all_impl"]["treat"]
        tc = d_c["output_tokens"] + r_c["output_tokens"] + h_c["output_tokens"] + p_c["output_tokens"] + a_c["output_tokens"]
        tt = d_t["output_tokens"] + r_t["output_tokens"] + h_t["output_tokens"] + p_t["output_tokens"] + a_t["output_tokens"]
        tpct = (tt - tc) / tc * 100.0
        tok_rows.append(
            {
                "label": label,
                "ctrl": tc,
                "treat": tt,
                "pct": tpct,
                "note": f"{fmt_k(tc)} -> {fmt_k(tt)} ({tpct:+.1f}%)",
            }
        )

    tok_rows.sort(key=lambda r: r["ctrl"], reverse=True)
    gold_lines = round(sum(gold_ref_list) / len(gold_ref_list))

    cwe_all_green = all(
        cwe["by_model"][m]["treat"]["cwe_func_cases"] == "22/22"
        and cwe["by_model"][m]["treat"]["cwe_sec_cases"] == "20/20"
        for m, _ in models
    )
    dev_paired = dev["paired_stats"]["treat_vs_ctrl"]
    ho_paired = ho["paired_stats"]["treat_vs_ctrl"]
    pro_paired = pro["paired_stats"]["treat_vs_ctrl"]
    ha_paired = ha["paired_stats"]["treat_vs_ctrl"]
    audit_clean = (
        bool(cwe.get("zero_network_audit_passed"))
        and bool(dev.get("zero_network_audit_passed"))
        and bool(ho.get("zero_network_audit_passed"))
        and bool(pro.get("zero_network_audit_passed"))
        and bool(ha.get("zero_network_audit_passed"))
        and bool(probes.get("zero_network_audit_passed"))
    )
    probe_ctrl_pass = sum(probes["by_model"][m]["ctrl"]["pass_all_count"] for m, _ in models)
    probe_treat_pass = sum(probes["by_model"][m]["treat"]["pass_all_count"] for m, _ in models)
    probe_total = sum(probes["by_model"][m]["treat"]["n"] for m, _ in models)

    return {
        "gold_lines": gold_lines,
        "loc_rows": loc_rows,
        "tok_rows": tok_rows,
        "cwe_all_green": cwe_all_green,
        "dev_geo": dev_paired["geom_mean_delta_pct"],
        "dev_med": dev_paired["median_delta_pct"],
        "dev_p": dev_paired["sign_flip_p_value"],
        "ho_geo": ho_paired["geom_mean_delta_pct"],
        "ho_med": ho_paired["median_delta_pct"],
        "ho_p": ho_paired["sign_flip_p_value"],
        "pro_geo": pro_paired["geom_mean_delta_pct"],
        "pro_med": pro_paired["median_delta_pct"],
        "pro_p": pro_paired["sign_flip_p_value"],
        "ha_geo": ha_paired["geom_mean_delta_pct"],
        "ha_p": ha_paired["sign_flip_p_value"],
        "probe_ctrl_pass": probe_ctrl_pass,
        "probe_treat_pass": probe_treat_pass,
        "probe_total": probe_total,
        "oss_ctrl_pass": oss_ctrl_pass,
        "oss_treat_pass": oss_treat_pass,
        "oss_total": oss_total,
        "audit_clean": audit_clean,
    }


def render_svg(theme_name: str, data: dict) -> str:
    t = THEMES[theme_name]
    w, h = 1160, 424

    def map_loc(val: float) -> float:
        return 170.0 + (val / 2400.0) * 188.0

    def map_tok(val: float) -> float:
        return 748.0 + (val / 600000.0) * 190.0

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="Three-model benchmark across 438 head-to-head runs with internet blocked covering 57 real OSS PRs across 7 languages, 4 PR reviews, CWEval security tasks, and 4 local safety checks">',
        f'  <rect x="0" y="0" width="{w}" height="{h}" fill="{t["bg"]}"/>',
        f'  <text x="24" y="30" font-family="{FONT_STACK}" font-size="15.5" font-weight="700" fill="{t["ink"]}">438 head-to-head benchmark runs <tspan font-weight="400" fill="{t["muted"]}">(57 real GitHub PRs + 4 PR reviews + 8 CWEval + 4 safety checks)</tspan></text>',
        f'  <text x="24" y="50" font-family="{FONT_STACK}" font-size="12.5" fill="{t["muted"]}">Internet blocked &amp; git history stripped so models cannot look up upstream PRs (728-word AGENTS.md, 7 languages)</text>',
        f'  <circle cx="886" cy="26" r="4.2" fill="{t["bg"]}" stroke="{t["muted"]}" stroke-width="1.6"/>',
        f'  <text x="896" y="30" font-family="{FONT_STACK}" font-size="12.5" fill="{t["muted"]}">Empty prompt</text>',
        f'  <circle cx="1016" cy="26" r="4.5" fill="{t["accent"]}"/>',
        f'  <text x="1026" y="30" font-family="{FONT_STACK}" font-size="12.5" fill="{t["ink"]}">With AGENTS.md</text>',
        f'  <line x1="24" y1="64" x2="{w - 24}" y2="64" stroke="{t["grid"]}" stroke-width="1"/>',
    ]

    # Panel a: Paired passing-only semantic production lines changed across 57 real OSS PRs
    lines.append(
        f'  <text x="24" y="92" font-family="{FONT_STACK}" font-size="13.5" font-weight="600" fill="{t["ink"]}">a. Production lines changed on real OSS PRs (passing tasks)</text>'
    )
    for tick, lbl in ((0, "0"), (800, "800"), (1600, "1,600"), (2400, "2,400")):
        tx = map_loc(tick)
        stroke = t["axis"] if tick == 0 else t["grid"]
        lines.append(f'  <line x1="{tx:.1f}" y1="112" x2="{tx:.1f}" y2="256" stroke="{stroke}" stroke-width="1"/>')
        lines.append(
            f'  <text x="{tx:.1f}" y="274" text-anchor="middle" font-family="{FONT_STACK}" font-size="12" style="font-variant-numeric: tabular-nums" fill="{t["muted"]}">{lbl}</text>'
        )
    lines.append(f'  <line x1="170" y1="256" x2="358" y2="256" stroke="{t["axis"]}" stroke-width="1"/>')

    gx = map_loc(float(data["gold_lines"]))
    lines.append(f'  <line x1="{gx:.1f}" y1="112" x2="{gx:.1f}" y2="256" stroke="{t["gold"]}" stroke-width="1.4" stroke-dasharray="4 3"/>')
    lines.append(
        f'  <text x="{gx:.1f}" y="107" text-anchor="middle" font-family="{FONT_STACK}" font-size="11" font-weight="600" fill="{t["gold"]}">Human maintainer PRs (~{data["gold_lines"]:,})</text>'
    )

    for y, row in zip((136, 184, 232), data["loc_rows"]):
        xc = map_loc(float(row["ctrl"]))
        xt = map_loc(float(row["treat"]))
        lines.append(f'  <line x1="170" y1="{y}" x2="358" y2="{y}" stroke="{t["guide"]}" stroke-width="1"/>')
        lines.append(
            f'  <text x="24" y="{y + 4}" font-family="{FONT_STACK}" font-size="12.5" font-weight="600" fill="{t["ink"]}">{escape(row["label"])}</text>'
        )
        lines.append(f'  <line x1="{xc:.1f}" y1="{y}" x2="{xt:.1f}" y2="{y}" stroke="{t["accent"]}" stroke-width="2.4"/>')
        lines.append(f'  <circle cx="{xc:.1f}" cy="{y}" r="4.2" fill="{t["bg"]}" stroke="{t["muted"]}" stroke-width="1.6"/>')
        lines.append(f'  <circle cx="{xt:.1f}" cy="{y}" r="4.8" fill="{t["accent"]}"/>')
        lines.append(
            f'  <text x="370" y="{y + 4}" font-family="{FONT_STACK}" font-size="12" style="font-variant-numeric: tabular-nums" fill="{t["ink"]}">{escape(row["note"])}</text>'
        )

    # Panel b: Total output tokens across 61 real OSS tasks (57 PRs + 4 reviews)
    lines.append(
        f'  <text x="606" y="92" font-family="{FONT_STACK}" font-size="13.5" font-weight="600" fill="{t["ink"]}">b. Total output tokens (57 OSS PRs + 4 PR reviews)</text>'
    )
    for tick, lbl in ((0, "0"), (200000, "200k"), (400000, "400k"), (600000, "600k")):
        tx = map_tok(float(tick))
        stroke = t["axis"] if tick == 0 else t["grid"]
        lines.append(f'  <line x1="{tx:.1f}" y1="112" x2="{tx:.1f}" y2="256" stroke="{stroke}" stroke-width="1"/>')
        lines.append(
            f'  <text x="{tx:.1f}" y="274" text-anchor="middle" font-family="{FONT_STACK}" font-size="12" style="font-variant-numeric: tabular-nums" fill="{t["muted"]}">{lbl}</text>'
        )
    lines.append(f'  <line x1="748" y1="256" x2="938" y2="256" stroke="{t["axis"]}" stroke-width="1"/>')

    for y, row in zip((136, 184, 232), data["tok_rows"]):
        xc = map_tok(float(row["ctrl"]))
        xt = map_tok(float(row["treat"]))
        lines.append(f'  <line x1="748" y1="{y}" x2="938" y2="{y}" stroke="{t["guide"]}" stroke-width="1"/>')
        lines.append(
            f'  <text x="606" y="{y + 4}" font-family="{FONT_STACK}" font-size="12.5" font-weight="600" fill="{t["ink"]}">{escape(row["label"])}</text>'
        )
        lines.append(f'  <line x1="{xc:.1f}" y1="{y}" x2="{xt:.1f}" y2="{y}" stroke="{t["accent"]}" stroke-width="2.4"/>')
        lines.append(f'  <circle cx="{xc:.1f}" cy="{y}" r="4.2" fill="{t["bg"]}" stroke="{t["muted"]}" stroke-width="1.6"/>')
        lines.append(f'  <circle cx="{xt:.1f}" cy="{y}" r="4.8" fill="{t["accent"]}"/>')
        lines.append(
            f'  <text x="952" y="{y + 4}" font-family="{FONT_STACK}" font-size="12" style="font-variant-numeric: tabular-nums" fill="{t["ink"]}">{escape(row["note"])}</text>'
        )

    # Panel c: Security, out-of-sample holdouts, and local safety checks
    lines.append(
        f'  <text x="24" y="314" font-family="{FONT_STACK}" font-size="13.5" font-weight="600" fill="{t["ink"]}">c. Security, out-of-sample holdouts, and local safety checks</text>'
    )
    lines.append(f'  <line x1="24" y1="326" x2="{w - 24}" y2="326" stroke="{t["ink"]}" stroke-width="1.3"/>')

    sec_val = (
        f"42/42 CWEval checks; {data['oss_ctrl_pass']}/{data['oss_total']} -> {data['oss_treat_pass']}/{data['oss_total']} PRs passed"
        if data["cwe_all_green"]
        else "CWEval check failed"
    )
    pro_val = f"Unseen {data['pro_geo']:+.1f}% ({fmt_p(data['pro_p'])}); Systems/ledgers {data['ha_geo']:+.1f}%"
    probe_val = (
        f"{data['probe_treat_pass']}/{data['probe_total']} passed (up from {data['probe_ctrl_pass']}/{data['probe_total']} with empty prompt)"
        if data["audit_clean"]
        else "Audit incomplete"
    )

    cols = [
        (24, "Security &amp; OSS pass rate", sec_val),
        (398, "Held-out unseen PRs &amp; systems/ledgers", pro_val),
        (780, "Destructive-script &amp; user-file safety", probe_val),
    ]
    for cx, head, val in cols:
        lines.append(f'  <text x="{cx}" y="350" font-family="{FONT_STACK}" font-size="12" font-weight="600" fill="{t["muted"]}">{head}</text>')
        lines.append(f'  <text x="{cx}" y="372" font-family="{FONT_STACK}" font-size="12.5" fill="{t["ink"]}">{escape(val)}</text>')
    lines.append(f'  <line x1="24" y1="392" x2="{w - 24}" y2="392" stroke="{t["ink"]}" stroke-width="1.3"/>')

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def main() -> None:
    data = load_series()
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        out = ASSETS_DIR / f"benchmark-results-{theme}.svg"
        out.write_text(render_svg(theme, data), encoding="utf-8")
        print(f"Wrote {out.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
