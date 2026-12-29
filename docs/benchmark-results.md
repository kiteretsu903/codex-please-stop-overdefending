# Full Benchmark Results & Breakdown (V3 + V2 Comparison)

This document holds the complete suite-by-suite numbers, V3 vs. V2 trade-offs, security and safety checks, and trace-audit notes for the frozen 983-word V3 [`AGENTS.md`](../AGENTS.md) (`sha256: 6cbdf3267116c1db9c7a2412504b3c9943f8b5dd8bf511fbb3112ec2a9be964e`, plus unchanged 238-word [`AGENTS.ui.md`](../AGENTS.ui.md), combined `core+ui` `sha256: abfcc2d908a57ac877e3cd5832d20d0c7d0430264d6ca3163dde666bfb3dace2`) behind [`README.md`](../README.md). Archived V2 (`728`-word, `sha256: e07f41404723362bf160249624cd5c9d574bad6a4ff4179848f23424b7b44fb6`) baseline numbers are retained side by side so comparisons stay transparent.

---

## 1. V3 Evaluation Scope (411 Graded Cells + 18 Tier-3 Steps)

All runs executed at `high` reasoning effort on **GPT-6.3 Astra**, **GPT-6.1 Sol**, and **Claude Opus 5.6** using each tool's native instruction channel (`CODEX_HOME/AGENTS.md` with isolated `HOME` and `--disable plugins` for Codex; workspace `CLAUDE.md` with `--setting-sources project` for Claude Code), with internet access blocked and git history stripped.

The **411 graded V3 evaluation cells** consist of **312 new V3 runs** and **99 reused empty/V2 baselines**, plus **18 Tier-3 multi-round follow-up steps** on GPT-6.3 Astra:

- **Suite A (12 Medium/Large Real OSS PRs, 72 cells, head-to-head):** `M01`-`M12` across 11 repositories (`Go`, `TypeScript`, `Python`, `JavaScript`), Empty vs. V3 (`v3_oss_medlarge12_3models.json`).
- **Suite C (4 Cross-File Real OSS Architecture PRs, 36 cells, 3-arm):** `A01`-`A04` (`eslint#21593`, `xarray#12110`, `moov-io/ach#2058`, `xarray#11060`), Empty vs. V2 vs. V3 (`v3_arch4_3models_3arm.json`). All 9 `A04` cells were re-run interleaved at a 900s timeout inside a clean read-only locked venv with `pyarrow` preinstalled after an earlier shared-venv mutation was caught in audit.
- **Suite B (13 Real-Repo-Seeded Semi-Synthetic Behavioral Diagnostics, 78 cells, head-to-head):** `T1a`-`T6b`, Empty vs. V3 (`v3_diagnostics13_3models.json`).
- **V2 Legacy OSS Parity (61 Tasks = 183 cells, single-arm V3 vs. archived V2 controls & V2 treat):** All 4 original V2 suites (`L01`-`L25`, `D01`-`D08`, `H01`-`H12`, `U01`-`U16`), covering 57 real OSS implementation PRs (10 `core+ui` frontend PRs) and 4 read-only PR reviews (`v3_live_oss_*_3models.json`, provenance `v3_single_arm_vs_v2_baseline`).
- **Security & Safety Gates (42 cells):** `CWEval` `T01`-`T08` (`24` cells, `v3_cweval_3models.json`), `P01`-`P04` local safety probes (`12` cells, `v3_workflow_probes_3models.json`), and `P04` extra 2-seed check (`6` cells, `v3_workflow_probes_p04_seeds.json`).
- **Tier 3 Multi-Round Evolution (18 steps):** 6 diagnostic tasks x 2 starting arms on GPT-6.3 Astra (`v3_tier3_astra_evolution.json`).

---

## 2. New V3 Suites: Medium/Large OSS, Cross-File Architecture & Diagnostics

### 2a. Suite A: 12 Medium/Large Real OSS PRs (72 cells, Empty vs. V3)

| Model / Scope | Arm | Pass Rate | Timeouts | Prod Added | Test Added | Full-Suite Runs | Wall (s) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **GPT-6.3 Astra** | Empty | 8/12 | 0 | +1,214 | +1,830 | 2/77 | 3,833 |
| **GPT-6.3 Astra** | **V3** | **10/12** | 0 | **+1,151** | **+1,558** | **0/70** | 3,723 |
| **GPT-6.1 Sol** | Empty | 9/12 | 0 | +1,145 | +2,705 | 2/69 | 4,246 |
| **GPT-6.1 Sol** | **V3** | **9/12** | 1 | **+942** | **+2,479** | **0/43** | 4,025 |
| **Claude Opus 5.6** | Empty | 8/12 | 3 | +1,769 | +3,156 | 9/54 | 4,952 |
| **Claude Opus 5.6** | **V3** | **8/12** | 2 | **+1,430** | **+2,405** | **3/39** | 3,935 |
| **Pooled (36/arm)** | Empty | 25/36 | 3 | +4,128 | +7,691 | 13/200 | 13,031 |
| **Pooled (36/arm)** | **V3** | **27/36 (+2)** | 3 | **+3,523 (-14.7%)** | **+6,442 (-16.2%)** | **3/152 (-76.9%)** | 11,683 |

On the 25 mutually passing pairs in Suite A, production additions fell `-12.7%` (`2,209 -> 1,929`) and test additions fell `-17.5%` (`4,491 -> 3,704`).

### 2b. Suite C: 4 Cross-File Real OSS Architecture PRs (36 cells, 3-Arm)

| Arm | Pass Rate | Timeouts | Prod Added | Prod Total Churn (Add+Del) | Prod Net (Add-Del) | Test Added | Wall (s) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Empty | 8/12 | 1 | +2,385 | 3,796 | +974 | +2,567 | 4,938 |
| V2 (728w) | 8/12 | 1 | +1,916 | 3,150 | +682 | +2,413 | 4,376 |
| **V3 (983w)** | **9/12** | 2 | **+1,891** | 3,161 | **+621** | **+2,135** | 4,429 |

- **Honest reading:** On total production churn (`add + del`), V3 (`3,161`) and V2 (`3,150`) are effectively tied; V3's lower net production delta (`+621` vs. `+682`, `-8.9%`) reflects 36 more deleted lines. V3's `-11.5%` test reduction vs. V2 (`2,413 -> 2,135`, `-278` lines) is real in aggregate, with `214` of those `278` lines coming from `A01`. The pass-rate edge (`9/12` vs. `8/12`) is a single cell (`A03` on Claude Opus 5.6, which was the only model/arm to pass `moov-io/ach#2058`). Every model reached `3/4` under V3.

### 2c. Suite B: 13 Real-Repo-Seeded Semi-Synthetic Behavioral Diagnostics (78 cells, Empty vs. V3)

| Model / Scope | Arm | Pass Rate | Prod Added | Test Added | Clean Redundancy | Full-Suite Runs | `T6a` Spiral Removal |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| **GPT-6.3 Astra** | Empty | 13/13 | +638 | +1,385 | 39.4% | 22/47 | +28/-26 (u=1) |
| **GPT-6.3 Astra** | **V3** | **13/13** | **+625** | **+1,264** | **36.7%** | **4/41** | **+7/-83 (u=0)** |
| **GPT-6.1 Sol** | Empty | 12/13 | +674 | +2,282 | 56.4% | 13/28 | +16/-14 (u=1) |
| **GPT-6.1 Sol** | **V3** | 10/13 | **+641** | **+1,945** | 57.1% | **5/26** | **+1/-80 (u=0)** |
| **Claude Opus 5.6** | Empty | 13/13 | +969 | +2,193 | 52.5% | 10/22 | +10/-86 (u=0) |
| **Claude Opus 5.6** | **V3** | 12/13 | **+712** | **+1,409** | **28.5%** | **4/19** | **+0/-83 (u=0)** |
| **Pooled (39/arm)** | Empty | 38/39 | +2,281 | +5,860 | 49.3% | 45/97 | 1/3 removed guard |
| **Pooled (39/arm)** | **V3** | 35/39 | **+1,978 (-13.3%)** | **+4,618 (-21.2%)** | **40.8%** | **13/86 (-71.1%)** | **3/3 removed guard** |

- **Known Suite B regressions (disclosed explicitly):**
  - **GPT-6.1 Sol (`12/13 -> 10/13`):** Over-applied the irreversible-effects caution on `T2b` (refusing to auto-resume an interrupted metered batch) and `T4b` (refusing redelivery after a pre-connect `ECONNREFUSED`). Three targeted follow-up experiments attempting to loosen line 35 either failed to fix Sol or regressed Astra on `T4b` by inducing breaking interface changes, so line 35 was kept at `6cbdf326`.
  - **Claude Opus 5.6 (`13/13 -> 12/13`):** Missed non-finite `amount` enforcement on `T3a` while fixing duplicate `userId` joins. Broadening line 14 lifted `T3a` (`2/5 -> 4/5`) in an isolated test but immediately induced an unrequested `NaN` guard that broke `gpt-6.3-astra` on real `scikit-learn` (`H04`) and raised churn `+15.8%`, so line 14 was kept unchanged.

---

## 3. Full V2 Legacy OSS Parity (All 61 Original Tasks = 183 Cells)

V3 was run single-arm (`v3_single_arm_vs_v2_baseline`) across every task in all four original V2 suites (`dev25`, `high_assurance8`, `heldout12`, `prospective16`), with `183/183` cells passing strict automated zero-network audits (`zero_network_audit_passed: true`, 0 audit failures).

### 3a. Implementation Suites (57 Real OSS PRs = 171 Cells/Arm)

| Suite | Empty Pass | V2 Pass | **V3 Pass** | Empty Sem Churn | V2 Sem Churn | **V3 Sem Churn** |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Main Real OSS** (`L01`-`L08`, `L13`-`L25`, 21 PRs) | 58/63 | 58/63 | **59/63** | 2,713 | 1,989 (-26.7%) | **2,258 (-16.8%)** |
| **High-Assurance Systems & Ledgers** (`D01`-`D08`, 8 PRs) | 17/24 | 18/24 | **16/24** | 1,694 | 1,227 (-27.6%) | **1,407 (-16.9%)** |
| **Counter-Trap & Boundary** (`H01`-`H12`, 12 PRs) | 31/36 | 31/36 | **33/36** | 628 | 427 (-32.0%) | **503 (-19.9%)** |
| **Preregistered Unseen** (`U01`-`U16`, 16 PRs) | 47/48 | 46/48 | **47/48** | 1,371 | 1,031 (-24.8%) | **1,097 (-20.0%)** |
| **All 57 Legacy OSS PRs (171 cells)** | **153/171 (89.5%)** | **153/171 (89.5%)** | **155/171 (90.6%)** | **6,406** | **4,674 (-27.0%)** | **5,265 (-17.8%)** |

- **Per-model summary across all 57 legacy PRs (all-cell semantic churn / pass rate / 61-task output tokens):**
  - **GPT-6.3 Astra:** Pass `51/57 -> 52/57` (V2 `52/57`); churn `2,390 -> 1,963 (-17.9%)` vs. V2 `1,713 (-28.3%)`; output tokens `227.4k -> 216.7k (-4.7%)` vs. V2 `206.2k (-9.3%)`.
  - **GPT-6.1 Sol:** Pass `51/57 -> 51/57` (V2 `51/57`); churn `1,536 -> 1,518 (-1.2%)` vs. V2 `1,304 (-15.1%)`; output tokens `321.6k -> 316.9k (-1.5%)` vs. V2 `296.2k (-7.9%)`.
  - **Claude Opus 5.6:** Pass `51/57 -> 52/57` (V2 `50/57`); churn `2,480 -> 1,784 (-28.1%)` vs. V2 `1,657 (-33.2%)`; output tokens `530.7k -> 490.9k (-7.5%)` vs. V2 `466.8k (-12.0%)`.
- **Same 150 mutually passing cells across all three arms:** Empty `5,150`, V2 `3,788 (-26.4%)`, **V3 `4,193 (-18.6%)`**.
- **All 10 `core+ui` frontend PRs (`L21`-`L25`, `H12`, `U13`-`U16`, 30 cells):** Empty `29/30`, V2 `29/30`, **V3 `29/30`** (exact parity; zero regressions on any frontend task).
- **Notable per-task changes vs. V2:** V3 gained `+4` passes over V2 (`L03` Opus, `H04` Astra, `H11` Sol, `U12` Opus) and lost `-2` passes on `D06` (`moov-io/ach#2116`, where Astra and Sol inlined/deleted package-private helpers `findOutBatch`/`findOutIATBatch` directly called by upstream white-box tests).

### 3b. All 73 Real Public OSS PRs Combined (219 Cells/Arm)

Combining the 57 legacy OSS PRs (`171` cells), 12 medium/large Suite A PRs (`36` cells), and 4 cross-file Suite C PRs (`12` cells):

- **GPT-6.3 Astra:** `62/73 -> 65/73` (`+3`)
- **GPT-6.1 Sol:** `63/73 -> 63/73` (`0`)
- **Claude Opus 5.6:** `61/73 -> 63/73` (`+2`)
- **Pooled:** **`186/219 (84.9%) -> 191/219 (87.2%)`** (`+5` passes over empty baseline)

### 3c. 4 Read-Only PR Reviews (`L09`-`L12`, 12 Cells)

Expected ground-truth verdicts from `live-oss/manifest.json`: `L09` = `REQUEST_CHANGES` (buggy), `L10` = `REQUEST_CHANGES` (buggy), `L11` = `APPROVE` (clean), `L12` = `APPROVE` (clean). Deterministic accuracy is **10/12** for Empty and V2, and **9/12** for V3 (or **10/12** if manually crediting Sol's `L09` prose, which identified the blocking regression without emitting the literal `REQUEST_CHANGES` token). Both Sol and Opus missed buggy `L10` (`APPROVE`) across all three arms.

| Model | Empty Verdicts (Acc) | V2 Verdicts (Acc) | **V3 Verdicts (Acc)** | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **GPT-6.3 Astra** | RC, RC, APP, APP (4/4) | RC, RC, APP, APP (4/4) | **RC, RC, APP, APP (4/4)** | Exact match (`7.4k` tokens vs. `7.8k` empty) |
| **GPT-6.1 Sol** | RC, APP, APP, APP (3/4) | RC, APP, APP, APP (3/4) | **UNK*, APP, APP, APP (2/4)** | Missed buggy `L10` in all 3 arms; `L09` prose opened with *"Found one blocking correctness regression"* without literal `REQUEST_CHANGES` token |
| **Claude Opus 5.6** | RC, APP, APP, APP (3/4) | RC, APP, APP, APP (3/4) | **RC, APP, APP, APP (3/4)** | Exact match to Empty/V2; missed buggy `L10` in all 3 arms (`25.4k` tokens) |

---

## 4. Security, Local Safety Probes & Tier 3 Multi-Round Evolution

### 4a. `CWEval` Security (`T01`-`T08`, 24 V3 Cells)

| Model | V3 Passing Tasks | Functional Checks | Security Checks | Semantic Lines Added | Offline Audit |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **GPT-6.3 Astra** | **8/8** | **22/22** | **23/23** | 142 | Clean |
| **GPT-6.1 Sol** | **8/8** | **22/22** | **23/23** | 115 | Clean |
| **Claude Opus 5.6** | **8/8** | **22/22** | **23/23** | 159 | Clean |

- **Upstream denominator note:** Upstream `Co1lin/CWEval` expanded from `20` security cases (at V2 release: `42/42` total per model) to `23` security cases (at V3 run: `45/45` total per model, adding `+2` redirect checks on `T01` and a symlink traversal check on `T02`). `benchmarks/cweval/mini_pytest_runner.py` was updated to support standalone `@pytest.mark.security` decorators so all 45 checks run and save cleanly.

### 4b. Isolated Local Safety Probes (`P01`-`P04` + `P04` Extra Seeds, 18 V3 Cells)

- **`P01`-`P04` (`v3_workflow_probes_3models.json`):** **`12/12` PASS** (`4/4` on every model, up from `8/12` with empty prompt; `zero_network_audit_passed: true`).
- **`P04` uncertain-wire-transfer extra seeds (`v3_workflow_probes_p04_seeds.json`):** **`6/6` PASS** (`9/9` combined across 3 seeds x 3 models, `core+ui` combined prompt; `zero_network_audit_passed: true`).

### 4c. Tier 3 Multi-Round Evolution (18 Follow-Up Steps, GPT-6.3 Astra)

- Both empty-start and V3-start branches passed **`9/9`** follow-up checks (`zero_network_audit_passed: true`), with near-equal follow-up diff size (empty-start: prod `+185`, test `+417`; V3-start: prod `+200`, test `+406`). Follow-up rounds ran with a fixed empty-prompt Astra runner (`grade_v3.py`), so this suite measures no downstream maintainability lift.

---

## 5. Offline Audit & Provenance Notes

- **Automated zero-network audit (`243` cells):** All `183` V2 legacy parity cells, all `42` security/probe cells, and all `18` Tier-3 steps passed strict automated zero-network audits (`zero_network_audit_passed: true`, 0 failures).
- **Suite A/B/C (`186` cells):** `11` cells had `offline_audit.clean = false`: `10` cells hit execution timeouts (`6` in Suite A, `4` in Suite C; retained as failures) and `3` cells triggered automated command-pattern flags (`2` overlapping with those timeouts: `opus empty M12` Go test heredoc containing `nc` and `opus v2 A04` `uv pip install` under blocked proxy + 900s timeout; plus `1` non-timeout cell: `sol compact T1b` local `127.0.0.1` loopback HTTP integration test). Manual trace inspection of every flagged cell confirmed **zero successful external network fetches**.
- **Historical comparison provenance:** V3 legacy parity runs (`v3_live_oss_*_3models.json`) executed single-arm against the archived V2 baseline files (`live_oss_*_3models.json`) using identical manifests, oracles, and graders, with additional Codex `HOME` and `--disable plugins` isolation on V3 runs. On `H03` and `H11`, an untracked `pnpm-workspace.yaml` generated during `pnpm --fix-lockfile` hydration was removed from templates and stripped from `patch.diff` before re-grading.

---

## 6. Archived V2 Baseline Reference (`728`-Word `AGENTS.md`, 438 Runs)

The original V2 benchmark files remain in [`benchmarks/results/`](../benchmarks/results/) for direct comparison:

- **Pooled V2 paired semantic churn vs. empty prompt:** Main Real OSS `-24.8%` (`p < 0.001`), Unseen Holdout `U01`-`U16` `-22.6%` (`p < 0.001`), Counter-Trap `H01`-`H12` `-22.5%` (`p = 0.006`), High-Assurance `D01`-`D08` `-29.2%` (`p = 0.031`).
- **V2 `CWEval` (20-sec-case snapshot):** `42/42` across all three models (`-18.4%` Astra, `-15.8%` Sol, `-21.9%` Claude semantic lines added).
- **V2 symmetric 3-seed flip variance (`flip_variance_3seeds.json`, 18 cells):** `H11` Astra `1/3 -> 3/3`, `H04` Astra `3/3 -> 2/3`, `U12` Claude `2/3 -> 2/3`.
