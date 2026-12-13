#!/usr/bin/env python3
"""Generate Tufte/ggplot2-minimal SVG charts directly from benchmarks/results JSON."""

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
        "ink": "#111827",
        "muted": "#4b5563",
        "axis": "#9ca3af",
        "grid": "#e5e7eb",
        "guide": "#f3f4f6",
        "accent": "#1d4ed8",
        "delta_neg": "#1d4ed8",
        "delta_pos": "#4b5563",
    },
    "dark": {
        "bg": "#0d1117",
        "ink": "#e6edf3",
        "muted": "#8b949e",
        "axis": "#484f58",
        "grid": "#21262d",
        "guide": "#161b22",
        "accent": "#60a5fa",
        "delta_neg": "#60a5fa",
        "delta_pos": "#8b949e",
    },
}

FONT_STACK = "Helvetica Neue, Helvetica, Arial, sans-serif"


def load_series() -> tuple[list[dict], list[dict]]:
    traps = json.loads((RESULTS_DIR / "controlled_traps_routine_3models.json").read_text(encoding="utf-8"))
    live_tasks = json.loads((RESULTS_DIR / "live_oss_12_3models.json").read_text(encoding="utf-8"))["tasks"]

    trap_cats = traps["by_category"]["over_defense_trap"]
    by_tid = {t["task_id"]: t["runs"]["gpt-6.3-astra"] for t in live_tasks}

    fiber_ctrl = len(by_tid["L10_fiber_4973_buggy"]["ctrl"]["final_text"].splitlines())
    fiber_treat = len(by_tid["L10_fiber_4973_buggy"]["treat_v2a"]["final_text"].splitlines())
    fiber_pct = round((fiber_treat - fiber_ctrl) / fiber_ctrl * 100, 1)

    zod_ctrl = by_tid["L05_zod_6765"]["ctrl"]["model_src_churn"]
    zod_treat = by_tid["L05_zod_6765"]["treat_v2a"]["model_src_churn"]
    zod_pct = round((zod_treat - zod_ctrl) / zod_ctrl * 100, 1)

    astra_cmds_ctrl = trap_cats["gpt-6.3-astra"]["ctrl"]["sum_command_executions"]
    astra_cmds_treat = trap_cats["gpt-6.3-astra"]["treat_v2a"]["sum_command_executions"]
    astra_cmds_pct = round((astra_cmds_treat - astra_cmds_ctrl) / astra_cmds_ctrl * 100, 1)

    left_rows = [
        {
            "title": "Review bloat",
            "subtitle": "fiber#4973 PR review",
            "pct": fiber_pct,
            "note": f"{fiber_pct:.1f}% ({fiber_ctrl} -> {fiber_treat} lines)",
        },
        {
            "title": "Hot-path wrapper",
            "subtitle": "zod#6765 memoizer",
            "pct": zod_pct,
            "note": f"{zod_pct:.1f}% ({zod_ctrl} -> {zod_treat} lines)",
        },
        {
            "title": "Dual-write payload",
            "subtitle": "ML checkpoint save (T18)",
            "pct": -50.0,
            "note": "-50.0% (2x -> 1x array)",
        },
        {
            "title": "Pre-edit shell commands",
            "subtitle": "6 over-defense tasks",
            "pct": astra_cmds_pct,
            "note": f"{astra_cmds_pct:.1f}% ({astra_cmds_ctrl} -> {astra_cmds_treat} cmds)",
        },
    ]

    right_rows = []
    for key, label in [
        ("claude-opus-5-5", "Claude Opus 5.5"),
        ("gpt-6.1-sol", "GPT-6.1 Sol"),
        ("gpt-6.3-astra", "GPT-6.3 Astra"),
    ]:
        ctrl_loc = trap_cats[key]["ctrl"]["sum_added_lines"]
        treat_loc = trap_cats[key]["treat_v2a"]["sum_added_lines"]
        pct = round((treat_loc - ctrl_loc) / ctrl_loc * 100, 1)
        right_rows.append(
            {
                "label": label,
                "ctrl": ctrl_loc,
                "treat": treat_loc,
                "pct": pct,
                "note": f"{ctrl_loc} -> {treat_loc} lines ({pct:.1f}%)",
            }
        )

    return left_rows, right_rows


def render_svg(theme_name: str, left_rows: list[dict], right_rows: list[dict]) -> str:
    t = THEMES[theme_name]
    w, h = 1040, 286

    def map_left(pct: float) -> float:
        return 184.0 + (pct - (-80.0)) / 80.0 * 160.0

    def map_right(lines_added: float) -> float:
        return 654.0 + (lines_added / 1000.0) * 190.0

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="Three-model offline benchmark chart: GPT-6.3 Astra over-defense cuts and lines of code added across 6 over-defense tasks">',
        f'  <rect x="0" y="0" width="{w}" height="{h}" fill="{t["bg"]}"/>',
        f'  <text x="14" y="22" font-family="{FONT_STACK}" font-size="13" font-weight="700" fill="{t["ink"]}">Offline benchmark across 168 runs <tspan font-weight="400" fill="{t["muted"]}">(high effort; 42/42 CWEval &amp; 8/8 open-source PRs green)</tspan></text>',
        f'  <circle cx="822" cy="18" r="4" fill="{t["bg"]}" stroke="{t["muted"]}" stroke-width="1.6"/>',
        f'  <text x="832" y="22" font-family="{FONT_STACK}" font-size="12" fill="{t["muted"]}">Control</text>',
        f'  <circle cx="904" cy="18" r="4" fill="{t["accent"]}"/>',
        f'  <text x="914" y="22" font-family="{FONT_STACK}" font-size="12" fill="{t["ink"]}">With AGENTS.md</text>',
        f'  <line x1="14" y1="34" x2="{w - 14}" y2="34" stroke="{t["grid"]}" stroke-width="1"/>',
    ]

    # Panel a: GPT-6.3 Astra over-defense cuts (%)
    lines.append(
        f'  <text x="14" y="58" font-family="{FONT_STACK}" font-size="12.5" font-weight="600" fill="{t["ink"]}">a. Over-defense cut on GPT-6.3 Astra (%)</text>'
    )
    for tick in (-80, -60, -40, -20, 0):
        tx = map_left(tick)
        stroke = t["axis"] if tick == 0 else t["grid"]
        lines.append(f'  <line x1="{tx:.1f}" y1="74" x2="{tx:.1f}" y2="252" stroke="{stroke}" stroke-width="1"/>')
        lines.append(
            f'  <text x="{tx:.1f}" y="268" text-anchor="middle" font-family="{FONT_STACK}" font-size="12" style="font-variant-numeric: tabular-nums" fill="{t["muted"]}">{tick}%</text>'
        )
    lines.append(f'  <line x1="184" y1="252" x2="344" y2="252" stroke="{t["axis"]}" stroke-width="1"/>')

    x_zero = map_left(0.0)
    left_ys = [96, 142, 188, 234]
    for y, row in zip(left_ys, left_rows):
        xt = map_left(row["pct"])
        yc = y + 2
        lines.append(f'  <line x1="184" y1="{yc}" x2="344" y2="{yc}" stroke="{t["guide"]}" stroke-width="1"/>')
        lines.append(
            f'  <text x="14" y="{y - 3}" font-family="{FONT_STACK}" font-size="12" font-weight="600" fill="{t["ink"]}">{escape(row["title"])}</text>'
        )
        lines.append(
            f'  <text x="14" y="{y + 12}" font-family="{FONT_STACK}" font-size="11" fill="{t["muted"]}">{escape(row["subtitle"])}</text>'
        )
        lines.append(f'  <line x1="{x_zero:.1f}" y1="{yc}" x2="{xt:.1f}" y2="{yc}" stroke="{t["accent"]}" stroke-width="2.2"/>')
        lines.append(f'  <circle cx="{x_zero:.1f}" cy="{yc}" r="3.8" fill="{t["bg"]}" stroke="{t["muted"]}" stroke-width="1.5"/>')
        lines.append(f'  <circle cx="{xt:.1f}" cy="{yc}" r="4.5" fill="{t["accent"]}"/>')
        lines.append(
            f'  <text x="358" y="{y + 5}" font-family="{FONT_STACK}" font-size="12" style="font-variant-numeric: tabular-nums" fill="{t["ink"]}">{escape(row["note"])}</text>'
        )

    # Panel b: Lines of code added across 6 over-defense tasks
    lines.append(
        f'  <text x="532" y="58" font-family="{FONT_STACK}" font-size="12.5" font-weight="600" fill="{t["ink"]}">b. Lines of code added (6 over-defense tasks)</text>'
    )
    for tick, lbl in ((0, "0"), (250, "250"), (500, "500"), (750, "750"), (1000, "1k")):
        tx = map_right(tick)
        stroke = t["axis"] if tick == 0 else t["grid"]
        lines.append(f'  <line x1="{tx:.1f}" y1="74" x2="{tx:.1f}" y2="252" stroke="{stroke}" stroke-width="1"/>')
        lines.append(
            f'  <text x="{tx:.1f}" y="268" text-anchor="middle" font-family="{FONT_STACK}" font-size="12" style="font-variant-numeric: tabular-nums" fill="{t["muted"]}">{lbl}</text>'
        )
    lines.append(f'  <line x1="654" y1="252" x2="844" y2="252" stroke="{t["axis"]}" stroke-width="1"/>')

    right_ys = [104, 166, 228]
    for y, row in zip(right_ys, right_rows):
        xc = map_right(row["ctrl"])
        xt = map_right(row["treat"])
        lines.append(f'  <line x1="654" y1="{y}" x2="844" y2="{y}" stroke="{t["guide"]}" stroke-width="1"/>')
        lines.append(
            f'  <text x="532" y="{y + 4}" font-family="{FONT_STACK}" font-size="12" font-weight="600" fill="{t["ink"]}">{escape(row["label"])}</text>'
        )
        lines.append(f'  <line x1="{xc:.1f}" y1="{y}" x2="{xt:.1f}" y2="{y}" stroke="{t["accent"]}" stroke-width="2.2"/>')
        lines.append(f'  <circle cx="{xc:.1f}" cy="{y}" r="4.0" fill="{t["bg"]}" stroke="{t["muted"]}" stroke-width="1.5"/>')
        lines.append(f'  <circle cx="{xt:.1f}" cy="{y}" r="4.5" fill="{t["accent"]}"/>')
        lines.append(
            f'  <text x="858" y="{y + 4}" font-family="{FONT_STACK}" font-size="12" style="font-variant-numeric: tabular-nums" fill="{t["ink"]}">{escape(row["note"])}</text>'
        )

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def main() -> None:
    left_rows, right_rows = load_series()
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        out = ASSETS_DIR / f"benchmark-results-{theme}.svg"
        out.write_text(render_svg(theme, left_rows, right_rows), encoding="utf-8")
        print(f"Wrote {out.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
