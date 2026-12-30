# Flight Scout — Documentation Status & Inventory

> **Last verified:** `2026-12-29`
> **Documentation baseline version:** `0.110`
> **Structure model:** SUNavigator-inspired separation of status, product, architecture, data, quality, security, operations, testing, decisions, user docs, handover, and inventory.

---

## 1. Canonical Documentation (`flight-scout/docs/`)

| Document | Status | Last Verified | Source of Truth / Primary Code Areas | Notes / Gaps |
| :--- | :---: | :---: | :--- | :--- |
| [`PROJECT_STATUS.md`](PROJECT_STATUS.md) | `Current` | `2026-12-29` | `app/__init__.py`, `v0.110` tests + `v0.109` Mint evidence | Entry point for humans & AI sessions (`0.110`) |
| [`PRODUCT_SPEC.md`](PRODUCT_SPEC.md) | `Current` | `2026-12-27` | `app/config.py`, `app/main.py`, `v0.103` scope | FR/NFR, cost policy, deferred items |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | `Current` | `2026-12-28` | `app/main.py`, `app/config.py`, `app/services/auto_runner.py` | Includes `/api/explorer`, `/api/rankings/ai-prompt`, `/api/rankings/export` |
| [`DATA_MODEL.md`](DATA_MODEL.md) | `Current` | `2026-12-27` | `app/db.py`, `app/models.py` | Exact 8 tables, 4 indexes, ER diagram (schema unchanged through `0.110`) |
| [`DATA_QUALITY_AND_RANKING.md`](DATA_QUALITY_AND_RANKING.md) | `Current` | `2026-12-29` | `app/services/{parsers,fx,ranking,matching,airports,export_report}.py` | Updated for `v0.107`–`v0.110` fixes & provider snapshot |
| [`DECISIONS.md`](DECISIONS.md) | `Current` | `2026-12-28` | Codebase + verified `v0.103`–`v0.104` records | 13 ADRs (`ADR-001`–`ADR-013`) |
| [`FEATURE_STATUS.md`](FEATURE_STATUS.md) | `Current` | `2026-12-29` | All `tests/*.py`, `v0.109` Mint PDF, `v0.110` offline | Strict evidence-based status labels (`0.110`) |
| [`USER_GUIDE.md`](USER_GUIDE.md) | `Current` | `2026-12-29` | `static/index.html`, `static/js/app.js`, `docs/images/*.png` | Updated for `v0.110`, Tab 5 Explorer, AI Prompt/HTML export & compact print |
| [`OPERATOR_GUIDE.md`](OPERATOR_GUIDE.md) | `Current` | `2026-12-27` | `kurulum.sh`, `start.sh`, `run_full_diagnostics.sh`, `app/config.py` | Setup, backup/restore, upgrades, recovery |
| [`TESTING_AND_VALIDATION.md`](TESTING_AND_VALIDATION.md) | `Current` | `2026-12-29` | `tests/*.py` (`110`), offline probes & `v0.109` Check A–J | Separates offline `v0.110`, Mint `v0.109`, and live checks |
| [`SECURITY_AND_PRIVACY.md`](SECURITY_AND_PRIVACY.md) | `Current` | `2026-12-27` | `app/main.py`, `app/utils/security.py`, `app/reporting/reporter.py` | Controls, network inventory, redaction, limitations |
| [`ROADMAP.md`](ROADMAP.md) | `Current` | `2026-12-29` | `KNOWN_ISSUES.md`, `v0.110` stabilization | Tracks `v0.110` Mint verification + Wave 2/3 |
| [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md) | `Current` | `2026-12-29` | Code audit + `v0.109` Mint + `v0.110` fixes | Tracks `KI-001`–`KI-015` |
| [`CHANGELOG.md`](CHANGELOG.md) | `Current` | `2026-12-29` | `app/db.py`, `tests/test_v10{1..9}*`, `test_v110*`, diagnostics | Evidence-backed only (`0.100`–`0.110`) |
| [`HANDOVER.md`](HANDOVER.md) | `Current` | `2026-12-29` | Canonical docs suite | Reading order & mandatory `vXXX` release checklist (`0.110`) |
| [`DOCUMENTATION_STATUS.md`](DOCUMENTATION_STATUS.md) | `Current` | `2026-12-29` | `flight-scout/docs/` inventory | This inventory & maintenance guide |
| [`images/README.md`](images/README.md) | `Current` | `2026-12-27` | `flight-scout/docs/images/` (5 verified `v0.103` PNGs) | Maps captured vs `TODO` screenshots |

---

## 2. Pre-Existing / Legacy Documentation & Artifacts (Preserved Intact)

These earlier files were **kept in place** (not deleted) to avoid breaking external links or losing historical context. Readers should prefer the canonical uppercase docs above for `v0.110`.

| Path | Status | Reason / Discrepancy |
| :--- | :---: | :--- |
| [`architecture.md`](architecture.md) | `Historical` | Superseded by [`ARCHITECTURE.md`](ARCHITECTURE.md) and [`DATA_MODEL.md`](DATA_MODEL.md); omits `v0.102`/`v0.103` columns & `autorun_run_id`. |
| [`api-reference.md`](api-reference.md) | `Needs Review` | Missing `v0.102`–`v0.106` endpoints/params; see [`ARCHITECTURE.md`](ARCHITECTURE.md) §6. |
| [`automation-and-captcha.md`](automation-and-captcha.md) | `Historical` | Good narrative context; canonical state machine & `autorun_run_id` now live in [`ARCHITECTURE.md`](ARCHITECTURE.md). |
| [`providers-and-smart-import.md`](providers-and-smart-import.md) | `Historical` | Superseded by [`DATA_QUALITY_AND_RANKING.md`](DATA_QUALITY_AND_RANKING.md). |
| [`ranking-fx-and-history.md`](ranking-fx-and-history.md) | `Historical` | Outdated `Fastest` and history matching rules; superseded by [`DATA_QUALITY_AND_RANKING.md`](DATA_QUALITY_AND_RANKING.md). |
| [`security-and-troubleshooting.md`](security-and-troubleshooting.md) | `Historical` | Split cleanly into [`SECURITY_AND_PRIVACY.md`](SECURITY_AND_PRIVACY.md) and [`OPERATOR_GUIDE.md`](OPERATOR_GUIDE.md); lacks strict `style-src 'self'` update. |
| [`setup-and-cli.md`](setup-and-cli.md) | `Historical` | Lists `58` tests instead of `110`; superseded by [`OPERATOR_GUIDE.md`](OPERATOR_GUIDE.md). |
| [`UX_OBSERVATIONS.md`](UX_OBSERVATIONS.md) | `Historical` | Valuable `v0.101` 24-item static UX audit; note `UX-20` (inline styles) was fixed in `v0.102`. |
| [`screenshots/README.md`](screenshots/README.md) | `Historical` | `v0.101` container report where no browser binary existed; see [`images/README.md`](images/README.md) for verified `v0.103` PNGs. |
| [`screenshots/capture_report.json`](screenshots/capture_report.json) | `Generated` | Machine-generated output from `v0.101` capture check. |
| `../README.md` | `Current` | Updated to `v0.110` (`2026-12-29`) with canonical doc links, `110` tests, and `flight-scout-v0.110.zip` upgrade note. |
| `../CONTRIBUTING.md` | `Current` | Updated `2026-12-29` with mandatory `vXXX` release documentation checklist. |

---

## 3. Maintenance Rules (Mandatory for Every `vXXX` Release)

1. **Mandatory `vXXX` Release Sync:** Every time a new version `vXXX` is cut (before packaging the ZIP), update all affected docs in the same turn:
   - Always update: `CHANGELOG.md`, `PROJECT_STATUS.md`, `TESTING_AND_VALIDATION.md`, `DOCUMENTATION_STATUS.md`, `HANDOVER.md`, `../README.md`.
   - When changed: `DATA_MODEL.md` (schema), `ARCHITECTURE.md` (API/modules), `DATA_QUALITY_AND_RANKING.md` (parser/FX/ranking/export), `FEATURE_STATUS.md`, `KNOWN_ISSUES.md`, `ROADMAP.md`, `USER_GUIDE.md`.
2. **Single Authoritative Home:** Do not duplicate full schema tables or ranking rules across multiple docs—update the canonical file and link to it.
3. **Zero Fabrication Rule:** Never write unverified test counts, synthetic screenshots, invented release dates, or personal paths (`/home/<user>`, emails, cookies, tokens) into any doc.
4. **Keep `DOCUMENTATION_STATUS.md` Accurate:** Update `Last Verified` dates only for documents actually re-checked against current code/evidence.
