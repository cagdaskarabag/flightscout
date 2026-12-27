# Flight Scout — Known Issues & Discrepancies

> **Version covered:** `0.103`
> **Last verified:** `2026-12-27`
> **Policy:** All defects and code/doc discrepancies discovered during this documentation audit are **recorded here honestly** — application code was intentionally **NOT** modified during the documentation task.

---

## Active Issues Register

| ID | Severity | Area | Status | Version Seen | Summary |
| :--- | :---: | :--- | :--- | :---: | :--- |
| [KI-001](#ki-001-kiwi-live-capture-returns-0-offers) | High | Provider / Parser | Open | `0.103` | Kiwi returned `0` offers (`NEEDS_REVIEW`) on `5/5` live `PRG → IST` links |
| [KI-002](#ki-002-round-trip-wording-treated-as-total_itinerary) | High | Parser / Scope | Open | `0.103` | `_parse_price_scope()` maps `"round trip"` / `"roundtrip"` / `"zpáteční"` to `TOTAL_ITINERARY` |
| [KI-003](#ki-003-expedia-bare-symbol-inferred-as-usd) | Medium | Parser / Currency | Open | `0.103` | `_match_price_token()` infers bare `$` as `"USD"` specifically on Expedia |
| [KI-004](#ki-004-cheapest_eligible-missing-currency-quality-gate-parity) | Medium | Ranking | Open | `0.103` | `cheapest_eligible` omits `has_valid_currency` & `quality_level != "UNVERIFIED"` checks |
| [KI-005](#ki-005-cli-top-cheapest-summary-omits-flight-distinguishers) | Low | CLI Reporting | Open | `0.103` | `run_prg_ist_test_search.py` omits `Out:/Ret:` times, stops, durations, flight numbers |
| [KI-006](#ki-006-smart-import-default-date-inputs-clipped) | Low | UI / CSS | Open | `0.103` | Narrow `Default Depart / Return` date inputs clip placeholder (`mm/dd/y...`) |
| [KI-007](#ki-007-skyscanner-frequent-live-captcha-challenges) | Medium | Provider / External | External constraint | `0.102`–`0.103` | Skyscanner blocks live automated runs frequently (expected anti-bot behavior) |
| [KI-008](#ki-008-high-needs_review-rate-on-live-kayak-expedia) | Medium | Parser / Provider | Open | `0.103` | Live `PRG → IST`: `65/65` KAYAK link 1 and `15/16` Expedia rows flagged `needs_review` |
| [KI-009](#ki-009-stale-references-in-readmemd-pre-existing-lowercase-docs) | Low | Documentation | Known | `0.103` | `README.md:177` omits `test_v103_acceptance`; legacy `docs/api-reference.md` & lowercase docs reflect older versions |
| [KI-010](#ki-010-python_multipart-deprecation-warning-in-pytest) | Low | Dependencies | Open | `0.103` | 1 `PendingDeprecationWarning` from `python_multipart` during `pytest` |
| [KI-011](#ki-011-open-ux-observations-from-v0101-static-audit) | Low | UI / UX | Partially open | `0.101`–`0.103` | Several items from `UX_OBSERVATIONS.md` remain open (inline-style UX-20 is fixed) |

---

### KI-001: Kiwi Live Capture Returns `0` Offers
- **Severity:** High | **Area:** `app/services/auto_runner.py`, `app/services/parsers.py`
- **Evidence:** Real-world `v0.103` `PRG → IST` Auto-Run summary (`2026-12-27`): all `5/5` Kiwi links returned `offers=0 | NEEDS_REVIEW | OK`.
- **Impact:** Kiwi offers do not contribute to live comparison rankings unless imported manually.
- **Workaround:** Open the generated Kiwi search link manually and check or paste results in **Tab 2: Smart Import**.

### KI-002: `"round trip"` Wording Treated as `TOTAL_ITINERARY`
- **Severity:** High | **Area:** `app/services/parsers.py:286` (`_parse_price_scope`)
- **Description:** Keyword list includes `"round trip"`, `"roundtrip"`, and `"zpáteční"` alongside `"total"` / `"for all"` / `"celkem"`. Trip type alone does **not** prove whether a multi-passenger quote is family total vs per-person.
- **Impact:** Could misclassify ambiguous round-trip quotes as `TOTAL_ITINERARY`, allowing them into official ranking tables.
- **Workaround:** Inspect `price_scope` carefully in **Import Reconciliation** or confirm against the provider page before booking.

### KI-003: Expedia Bare `$` Symbol Inferred as `USD`
- **Severity:** Medium | **Area:** `app/services/parsers.py:163-165` (`_match_price_token`)
- **Description:** When `source_name == "Expedia"`, bare `$` is inferred as `"USD"` (with an `uncertain_fields` warning note). On KAYAK and other providers, bare `$` remains `None` (ambiguous USD/CAD/AUD).
- **Impact:** Inconsistent currency inference across providers; wrong FX conversion if a non-US dollar locale is ever captured.
- **Workaround:** Verify the `uncertain_fields` note and currency displayed on the actual Expedia link.

### KI-004: `cheapest_eligible` Missing Currency & Quality Gate Parity
- **Severity:** Medium | **Area:** `app/services/ranking.py:661-665, 699-700`
- **Description:** `cheapest_eligible` only checks `has_total_czk` (`price_scope == TOTAL_ITINERARY`, `price_czk is not None`, `not airport_mismatch`). Unlike `fastest_eligible` and `best_balance`, it does **not** explicitly check `has_valid_currency` or `quality_level != "UNVERIFIED"`.
- **Impact:** An `UNVERIFIED` offer with a converted `price_czk` could appear in **Cheapest** while being rejected from **Fastest** and **Best Balance**.
- **Workaround:** Check the `Verified` / `Partial` / `Unverified` badge in the **Quality / Scope** column of **Cheapest**.

### KI-005: CLI `Top Cheapest` Summary Omits Flight Distinguishers
- **Severity:** Low | **Area:** `run_prg_ist_test_search.py:185-205`
- **Description:** Prints only source, airline, dates, and `price_czk`, omitting `Out:/Ret:` leg times, stops, durations, and flight numbers.
- **Impact:** Two distinct flights sharing the same date and price appear identical in terminal output (confirmed by user question comparing two `7276.00 CZK` Turkish Airlines rows).
- **Workaround:** Inspect full itinerary details in Tab 3 (**Compare & Rankings**) or click **Search Link**.

### KI-006: Smart Import Default Date Inputs Clipped
- **Severity:** Low | **Area:** `static/css/` / `static/index.html`
- **Evidence:** Directly visible in [`images/02-smart-import-v0103.png`](images/02-smart-import-v0103.png) (`Default Depart / Return` displays `mm/dd/y...`).
- **Impact:** Cosmetic usability annoyance when manually entering fallback dates.
- **Workaround:** Click the calendar icon or use keyboard arrows to enter dates.

### KI-007: Skyscanner Frequent Live CAPTCHA Challenges
- **Severity:** Medium | **Area:** External anti-bot wall (`skyscanner.cz`)
- **Evidence:** Live `v0.103` `PRG → IST`: link 1 hit `Verification / CAPTCHA page detected`; links 2–5 were cleanly auto-skipped via cooldown.
- **Impact:** Reduced live Skyscanner coverage during unattended runs.
- **Workaround:** Keep pacing on `slow` (`90–180s`), disable VPN if active, solve manually when paused, or let provider cooldown skip it. **Never add bypass tools.**

### KI-008: High `needs_review` Rate on Live KAYAK & Expedia
- **Severity:** Medium | **Area:** `app/services/parsers.py`
- **Evidence:** Live `v0.103` `PRG → IST`: KAYAK link 1 saved `65` offers (`65 need review`); Expedia links saved `16` (`15 need review`) and `13` (`12 need review`).
- **Impact:** Many live offers end up excluded from **Fastest** / **Best Balance** (`needs_review=134` out of `176` unique).
- **Workaround:** Review key candidates inline in Tab 2 **Import Reconciliation** or verify on the provider page.

### KI-009: Stale References in `README.md` & Pre-Existing Lowercase Docs
- **Severity:** Low | **Area:** `README.md:177`, `docs/api-reference.md`, older lowercase docs in `docs/`
- **Description:** `README.md` test list omits `test_v103_acceptance`; legacy `api-reference.md` lacks `v0.102`/`v0.103` query params on `GET /api/rankings`; older lowercase docs mention `58` tests instead of `73`.
- **Impact:** Readers opening legacy files instead of canonical uppercase docs may see outdated counts.
- **Workaround:** Follow [`DOCUMENTATION_STATUS.md`](DOCUMENTATION_STATUS.md) and start from [`PROJECT_STATUS.md`](PROJECT_STATUS.md).

### KI-010: `python_multipart` Deprecation Warning in `pytest`
- **Severity:** Low | **Area:** `requirements.txt` (`python-multipart==0.0.20`)
- **Evidence:** Linux Mint 22.3 diagnostics Check D (`2026-12-27`): `pytest exit=0 (73 passed, 1 warning in 11.24s)`.
- **Impact:** Harmless log warning; no test failures.

### KI-011: Open UX Observations from `v0.101` Static Audit
- **Severity:** Low | **Area:** `static/index.html`, `static/js/app.js`
- **Reference:** [`UX_OBSERVATIONS.md`](UX_OBSERVATIONS.md) (24 items logged in `v0.101`).
- **Resolved since `v0.101`:** UX-20 inline styles removed in `v0.102` (strict `style-src 'self'` CSP verified in Check J).
- **Still open examples:** Infant lap/seat visual labels, `"2 stop"` pluralization, `STOPPED_CAPTCHA` label used for both paused and stopped states, duplicate action buttons across inline alert/card/floating popup.

---

## Resolved Issues (Historical Confirmation)
- **Resolved in `v0.103`:** Misleading same-run inline historical price deltas (`-4,468 CZK`, `+2,177 CZK`, `-8,954 CZK`) eliminated by `autorun_run_id` + 9-rule guards + 6h/same-UTC-date legacy fallback.
- **Resolved in `v0.103`:** `PER_PASSENGER` and single-leg durations entering **Fastest** blocked (`fastest_eligible=0` verified honestly when none qualify).
- **Resolved in `v0.103`:** `FlightOffer` dataclass field ordering bug (moved `autorun_run_id: Optional[str] = None` to end of `FlightOffer`).
- **Resolved in `v0.102`:** Inline style CSP violations fixed (strict `style-src 'self'` verified with `0` errors in Check J).
