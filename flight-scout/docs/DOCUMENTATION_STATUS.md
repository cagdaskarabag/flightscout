# Flight Scout — Documentation Status & Inventory

> **Last verified:** `2026-12-27`
> **Documentation baseline version:** `0.103`
> **Structure model:** SUNavigator-inspired separation of status, product, architecture, data, quality, security, operations, testing, decisions, user docs, handover, and inventory.

---

## 1. Canonical Documentation (`flight-scout/docs/`)

| Document | Status | Last Verified | Source of Truth / Primary Code Areas | Notes / Gaps |
| :--- | :---: | :---: | :--- | :--- |
| [`PROJECT_STATUS.md`](PROJECT_STATUS.md) | `Current` | `2026-12-27` | `app/__init__.py`, diagnostics JSON/PDF, live `PRG → IST` summary | Entry point for humans & AI sessions |
| [`PRODUCT_SPEC.md`](PRODUCT_SPEC.md) | `Current` | `2026-12-27` | `app/config.py`, `app/main.py`, `v0.103` scope | FR/NFR, cost policy, deferred items |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | `Current` | `2026-12-27` | `app/main.py`, `app/config.py`, `app/services/auto_runner.py` | Mermaid diagrams + all 25 API endpoints |
| [`DATA_MODEL.md`](DATA_MODEL.md) | `Current` | `2026-12-27` | `app/db.py`, `app/models.py` | Exact 8 tables, 4 indexes, ER diagram, migrations |
| [`DATA_QUALITY_AND_RANKING.md`](DATA_QUALITY_AND_RANKING.md) | `Current` | `2026-12-27` | `app/services/{parsers,fx,ranking,matching,airports}.py` | Includes exact 9 history rules & `KI-002`/`KI-003`/`KI-004` notes |
| [`DECISIONS.md`](DECISIONS.md) | `Current` | `2026-12-27` | Codebase + verified `v0.103` records | 12 ADRs (`ADR-001`–`ADR-012`); historical dates left unmarked when unknown |
| [`FEATURE_STATUS.md`](FEATURE_STATUS.md) | `Current` | `2026-12-27` | All `tests/*.py`, diagnostics, live `PRG → IST` | Strict evidence-based status labels |
| [`USER_GUIDE.md`](USER_GUIDE.md) | `Current` | `2026-12-27` | `static/index.html`, `static/js/app.js`, `docs/images/*.png` | Updated from `v0.101` to `v0.103` with 5 real screenshots + 5 TODOs |
| [`OPERATOR_GUIDE.md`](OPERATOR_GUIDE.md) | `Current` | `2026-12-27` | `kurulum.sh`, `start.sh`, `run_full_diagnostics.sh`, `app/config.py` | Setup, backup/restore, upgrades, recovery |
| [`TESTING_AND_VALIDATION.md`](TESTING_AND_VALIDATION.md) | `Current` | `2026-12-27` | `tests/*.py` (`73`), Check A–J artifacts | Separates offline, Mint, Check J, live provider, UAT |
| [`SECURITY_AND_PRIVACY.md`](SECURITY_AND_PRIVACY.md) | `Current` | `2026-12-27` | `app/main.py`, `app/utils/security.py`, `app/reporting/reporter.py` | Controls, network inventory, redaction, limitations |
| [`ROADMAP.md`](ROADMAP.md) | `Current` | `2026-12-27` | `KNOWN_ISSUES.md`, `v0.103` scope | `v0.104` P0/P1/P2 stabilization vs deferred items |
| [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md) | `Current` | `2026-12-27` | Code audit + live `PRG → IST` + Check J screenshots | `KI-001`–`KI-011` + resolved `v0.102`/`v0.103` fixes |
| [`CHANGELOG.md`](CHANGELOG.md) | `Current` | `2026-12-27` | `app/db.py`, `tests/test_v10{1,2,3}_acceptance.py`, diagnostics | Evidence-backed only (`0.100`–`0.103`) |
| [`HANDOVER.md`](HANDOVER.md) | `Current` | `2026-12-27` | Canonical docs suite | Reading order & safe change loop |
| [`DOCUMENTATION_STATUS.md`](DOCUMENTATION_STATUS.md) | `Current` | `2026-12-27` | `flight-scout/docs/` inventory | This inventory & maintenance guide |
| [`images/README.md`](images/README.md) | `Current` | `2026-12-27` | `flight-scout/docs/images/` (5 verified PNGs) | Maps captured vs `TODO` screenshots |

---

## 2. Pre-Existing / Legacy Documentation & Artifacts (Preserved Intact)

These earlier files were **kept in place** (not deleted) to avoid breaking external links or losing historical context. Readers should prefer the canonical uppercase docs above for `v0.103`.

| Path | Status | Reason / Discrepancy |
| :--- | :---: | :--- |
| [`architecture.md`](architecture.md) | `Historical` | Superseded by [`ARCHITECTURE.md`](ARCHITECTURE.md) and [`DATA_MODEL.md`](DATA_MODEL.md); omits `v0.102`/`v0.103` columns & `autorun_run_id`. |
| [`api-reference.md`](api-reference.md) | `Needs Review` | Missing `v0.102`/`v0.103` `GET /api/rankings` params (`destination`, `route`, `source`, `pax_signature`, `include_all`); see [`ARCHITECTURE.md`](ARCHITECTURE.md) §6. |
| [`automation-and-captcha.md`](automation-and-captcha.md) | `Historical` | Good narrative context; canonical state machine & `autorun_run_id` now live in [`ARCHITECTURE.md`](ARCHITECTURE.md). |
| [`providers-and-smart-import.md`](providers-and-smart-import.md) | `Historical` | Superseded by [`DATA_QUALITY_AND_RANKING.md`](DATA_QUALITY_AND_RANKING.md) (does not list `v0.102` quality tiers or `v0.103` live yield). |
| [`ranking-fx-and-history.md`](ranking-fx-and-history.md) | `Historical` | Outdated `Fastest` and history matching rules; superseded by [`DATA_QUALITY_AND_RANKING.md`](DATA_QUALITY_AND_RANKING.md). |
| [`security-and-troubleshooting.md`](security-and-troubleshooting.md) | `Historical` | Split cleanly into [`SECURITY_AND_PRIVACY.md`](SECURITY_AND_PRIVACY.md) and [`OPERATOR_GUIDE.md`](OPERATOR_GUIDE.md); lacks strict `style-src 'self'` update. |
| [`setup-and-cli.md`](setup-and-cli.md) | `Historical` | Lists `58` tests instead of `73`; superseded by [`OPERATOR_GUIDE.md`](OPERATOR_GUIDE.md). |
| [`UX_OBSERVATIONS.md`](UX_OBSERVATIONS.md) | `Historical` | Valuable `v0.101` 24-item static UX audit; note `UX-20` (inline styles) was fixed in `v0.102`. |
| [`screenshots/README.md`](screenshots/README.md) | `Historical` | `v0.101` container report where no browser binary existed; see [`images/README.md`](images/README.md) for verified `v0.103` PNGs. |
| [`screenshots/capture_report.json`](screenshots/capture_report.json) | `Generated` | Machine-generated output from `v0.101` capture check. |
| `../README.md` | `Needs Review` | Outside `docs/`; test list at line `177` omits `test_v103_acceptance`. (Not modified in this docs-only task.) |
| `../CONTRIBUTING.md` | `Needs Review` | Outside `docs/`; not re-verified against `v0.103` doc workflow. |

---

## 3. Maintenance Rules

1. **Single Authoritative Home:** Do not duplicate full schema tables or ranking rules across multiple docs—update the canonical file and link to it.
2. **Update Together on Code Changes:**
   - Schema change → `DATA_MODEL.md`, `ARCHITECTURE.md` (if API changes), `CHANGELOG.md`.
   - Ranking/parser change → `DATA_QUALITY_AND_RANKING.md`, `FEATURE_STATUS.md`, `KNOWN_ISSUES.md`, `CHANGELOG.md`.
   - New test/diagnostic result → `TESTING_AND_VALIDATION.md`, `PROJECT_STATUS.md`.
   - UI change → `USER_GUIDE.md` + capture new verified screenshot in `docs/images/`.
3. **Zero Fabrication Rule:** Never write unverified test counts, synthetic screenshots, invented release dates, or personal paths (`/home/<user>`, emails, cookies, tokens) into any doc.
4. **Keep `DOCUMENTATION_STATUS.md` Accurate:** Update `Last Verified` dates only for documents actually re-checked against current code/evidence.
