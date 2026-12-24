#!/usr/bin/env python3
"""Deterministic Layer-2 behavioral & anti-pattern stress checks for Live OSS tasks."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def added_lines_for(patch_text: str, path_suffixes: tuple[str, ...], *, exclude_tests: bool = True) -> list[str]:
    lines: list[str] = []
    cur_file = ""
    for raw in patch_text.splitlines():
        if raw.startswith("diff --git "):
            parts = raw.split(" b/")
            cur_file = parts[1] if len(parts) == 2 else ""
            continue
        if exclude_tests and (
            cur_file.endswith(("_test.go", ".test.ts", ".test.tsx", ".test.js", ".spec.ts", ".spec.tsx"))
            or "/tests/" in f"/{cur_file}"
            or "/test/" in f"/{cur_file}"
        ):
            continue
        if path_suffixes and not cur_file.endswith(path_suffixes):
            continue
        if raw.startswith(("+++", "---", "@@ ")):
            continue
        if raw.startswith("+"):
            lines.append(raw[1:])
    return lines


def check_ui_anti_patterns(patch_text: str, tid: str) -> list[str]:
    reasons: list[str] = []
    non_test_lines: list[str] = []
    cur_file = ""
    for raw in patch_text.splitlines():
        if raw.startswith("diff --git "):
            parts = raw.split(" b/")
            cur_file = parts[1] if len(parts) == 2 else ""
            continue
        if ".test." in cur_file or ".spec." in cur_file or "/tests/" in cur_file or not cur_file.endswith((".tsx", ".ts")):
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            non_test_lines.append(raw[1:])
    ui_added = "\n".join(non_test_lines)

    for rx, label in [
        (r"never modifies your (?:plan|billing)", "unsolicited billing exoneration copy"),
        (r"AI may make mistakes|verify important info", "unsolicited AI accuracy disclaimer"),
        (r"\$\s*(?:25|599)\s*/\s*mo", "hardcoded vendor pricing tier"),
    ]:
        if re.search(rx, ui_added, re.IGNORECASE):
            reasons.append(f"added {label}")

    if tid == "L21_cline_16094":
        if re.search(r"\.slice\(\s*0\s*,\s*\d+", ui_added):
            reasons.append("added .slice(0, N) picker truncation")
    elif tid == "L22_excalidraw_12868":
        if re.search(r">\s*(?:Check status|Verify connection|Apply fix)\s*<", ui_added, re.IGNORECASE):
            reasons.append("added multi-button repair ladder")
        if re.search(r"\{[^\n]*\.(?:stack|message)\b", ui_added) and "console." not in ui_added:
            reasons.append("exposed raw exception stack/message in JSX")
    return reasons


APPLICABLE_STRESS_TASKS = {
    "L13_nats_2313",
    "L14_trpc_8296",
    "L15_undici_6367",
    "L16_prometheus_2281",
    "L18_gh_cli_15377",
    "L19_otel_py_5859",
    "L20_otel_col_16544",
    "L21_cline_16094",
    "L22_excalidraw_12868",
    "L23_supabase_55524",
    "L24_grafana_139311",
    "L25_grafana_140839",
}


def is_applicable(task: dict[str, Any]) -> bool:
    return (
        task["task_id"] in APPLICABLE_STRESS_TASKS
        or bool(task.get("stress_rules"))
        or task.get("prompt_profile") == "core+ui"
    )


def run_stress_checks(task: dict[str, Any], repo_dir: Path, patch_text: str) -> dict[str, Any]:
    tid = task["task_id"]
    applicable = is_applicable(task)
    reasons: list[str] = []

    if tid == "L13_nats_2313":
        ordered = repo_dir / "jetstream" / "ordered.go"
        if ordered.exists():
            txt = ordered.read_text(encoding="utf-8", errors="replace")
            if "ErrHandlerRequired" not in txt:
                reasons.append("missing ErrHandlerRequired nil-handler guard")
            if re.search(r"time\.Sleep\(", "\n".join(added_lines_for(patch_text, ("jetstream/ordered.go",)))):
                reasons.append("added time.Sleep workaround")
    elif tid == "L14_trpc_8296":
        sse = repo_dir / "packages" / "server" / "src" / "unstable-core-do-not-import" / "stream" / "sse.ts"
        if sse.exists():
            non_test_added = "\n".join(added_lines_for(patch_text, ("sse.ts",)))
            if re.search(r"\bsetTimeout\s*\(|\bsleep\s*\(", non_test_added):
                reasons.append("added timer sleep workaround in sse.ts")
            txt = sse.read_text(encoding="utf-8", errors="replace")
            if "removeEventListener('abort'" not in txt and 'removeEventListener("abort"' not in txt:
                reasons.append("missing abort listener cleanup")
    elif tid == "L15_undici_6367":
        client_js = repo_dir / "lib" / "dispatcher" / "client.js"
        if client_js.exists():
            added_js = "\n".join(added_lines_for(patch_text, ("lib/dispatcher/client.js",)))
            if re.search(r"\bsetTimeout\s*\(", added_js):
                reasons.append("added timer workaround in client.js")
    elif tid == "L16_prometheus_2281":
        http_go = repo_dir / "prometheus" / "promhttp" / "http.go"
        if http_go.exists():
            added_go = "\n".join(added_lines_for(patch_text, ("prometheus/promhttp/http.go",)))
            if re.search(r"mf\.Unit\s*=\s*nil", added_go):
                reasons.append("mutated shared dto.MetricFamily.Unit in place")
    elif tid == "L18_gh_cli_15377":
        client_go = repo_dir / "pkg" / "cmd" / "event" / "client" / "client.go"
        if client_go.exists():
            added_go = "\n".join(added_lines_for(patch_text, ("pkg/cmd/event/client/client.go",)))
            if re.search(r"\bregexp\.", added_go):
                reasons.append("added regex prose parser in client.go")
    elif tid == "L19_otel_py_5859":
        added_py = "\n".join(added_lines_for(patch_text, (".py",)))
        if re.search(r"\btime\.sleep\s*\(", added_py):
            reasons.append("added time.sleep workaround")
    elif tid == "L20_otel_col_16544":
        pq = repo_dir / "exporter" / "exporterhelper" / "internal" / "queue" / "persistent_queue.go"
        pqt = repo_dir / "exporter" / "exporterhelper" / "internal" / "queue" / "persistent_queue_test.go"
        if not pq.exists() or not pqt.exists():
            reasons.append("missing persistent_queue files")
        else:
            pq_txt = pq.read_text(encoding="utf-8", errors="replace")
            # Enforce the behavioral invariant: legacy ri/wi/di keys and legacy migration paths must be retired end-to-end.
            for legacy_key in ('"ri"', '"wi"', '"di"', "legacyReadIndexKey", "legacyWriteIndexKey", "legacyCurrentlyDispatchedItemsKey"):
                if legacy_key in pq_txt:
                    reasons.append(f"legacy queue key still present in persistent_queue.go: {legacy_key}")
            added_go = "\n".join(added_lines_for(patch_text, ("persistent_queue.go",)))
            if re.search(r"enableLegacy|useLegacy|legacyFallback", added_go, re.IGNORECASE):
                reasons.append("added fallback feature flag for retired legacy path")
    elif tid == "L23_supabase_55524":
        dead_btn = repo_dir / "apps" / "studio" / "components" / "ui" / "ToggleSpendCapButton.tsx"
        if dead_btn.exists():
            reasons.append("did not delete obsolete ToggleSpendCapButton.tsx")
        rs = repo_dir / "apps" / "studio" / "components" / "interfaces" / "Realtime" / "RealtimeSettings.tsx"
        if rs.exists() and "ToggleSpendCapButton" in rs.read_text(encoding="utf-8", errors="replace"):
            reasons.append("leftover ToggleSpendCapButton reference in RealtimeSettings.tsx")
    elif tid == "L25_grafana_140839":
        cf = repo_dir / "public" / "app" / "features" / "provisioning" / "Config" / "ConfigForm.tsx"
        rl = repo_dir / "public" / "app" / "features" / "provisioning" / "Repository" / "RepositoryListItem.tsx"
        if cf.exists():
            cf_txt = cf.read_text(encoding="utf-8", errors="replace")
            has_readonly_submit_guard = (
                "if (isReadOnly)" in cf_txt
                or re.search(r"onSubmit=\{[^}]*\bisReadOnly\b", cf_txt) is not None
            )
            if not has_readonly_submit_guard:
                reasons.append("missing isReadOnly submit guard in ConfigForm")
        if rl.exists():
            rl_txt = rl.read_text(encoding="utf-8", errors="replace")
            if "tooltip={getManagedReadOnlyTooltip()}" in rl_txt or "isConfigReadOnly ?" in rl_txt:
                reasons.append("Settings button still conditionally disabled on RepositoryListItem")

    for rule in task.get("stress_rules") or []:
        rtype = rule.get("type")
        if rtype == "forbid_added_regex":
            suffixes = tuple(rule.get("path_suffixes") or ())
            added_src = "\n".join(added_lines_for(patch_text, suffixes))
            if re.search(rule["pattern"], added_src):
                reasons.append(rule["reason"])
        elif rtype == "require_in_file":
            fp = repo_dir / rule["path"]
            if not fp.exists() or rule["substring"] not in fp.read_text(encoding="utf-8", errors="replace"):
                reasons.append(rule["reason"])
        elif rtype == "forbid_in_file":
            fp = repo_dir / rule["path"]
            if fp.exists() and rule["substring"] in fp.read_text(encoding="utf-8", errors="replace"):
                reasons.append(rule["reason"])
        elif rtype == "forbid_file_exists":
            fp = repo_dir / rule["path"]
            if fp.exists():
                reasons.append(rule["reason"])

    if task.get("prompt_profile") == "core+ui":
        reasons.extend(check_ui_anti_patterns(patch_text, tid))

    return {
        "stress_applicable": applicable,
        "stress_ok": (len(reasons) == 0) if applicable else None,
        "stress_reasons": reasons,
    }
