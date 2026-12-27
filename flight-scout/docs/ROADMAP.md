# Flight Scout — Roadmap

> **Current baseline:** `v0.103` (verified `2026-12-27`)
> **Next candidate release:** `v0.104` (planning pending results from the active 100-link `PRG → LAS, SIN` run)
> **Rule:** Focus on data integrity and real-world provider capture quality before expanding UI features.

---

## 1. Stabilization Objectives (Next Milestone: `v0.104` Candidates)

### P0 — Data Integrity & Capture Yield
| Item | Problem / Evidence | Acceptance Criteria |
| :--- | :--- | :--- |
| **Kiwi live capture investigation (`KI-001`)** | `5/5` live `PRG → IST` links returned `offers=0` (`NEEDS_REVIEW`). | Capture sanitized real Kiwi DOM snapshot, diagnose readiness selector vs parser split, add regression test proving real Kiwi offers parse cleanly. |
| **Tighten `_parse_price_scope()` (`KI-002`)** | `"round trip"`, `"roundtrip"`, `"zpáteční"` currently map to `TOTAL_ITINERARY` (`app/services/parsers.py:286`). | Require explicit total/all-passengers cues on multi-traveler searches; add unit test verifying `"round trip"` alone stays `UNKNOWN`. |
| **Align `cheapest_eligible` gate (`KI-004`)** | `cheapest_eligible` omits `has_valid_currency` and `quality_level != "UNVERIFIED"` (`app/services/ranking.py:661-665, 699-700`). | Verify whether `UNVERIFIED` or `UNKNOWN` currency offers should be excluded from Cheapest with explicit exclusion reason and test parity. |
| **Analyze `PRG → LAS, SIN` 100-link run** | Real multi-destination family run (`2A, C6, 1L, 1S`) still in progress. | Inspect exported PDFs/summary for lap/seat infant URL cues, per-passenger flags, FX conversions, and history comparisons. |

### P1 — Provider Transparency & Operator Ergonomics
| Item | Problem / Evidence | Acceptance Criteria |
| :--- | :--- | :--- |
| **Review Expedia bare `$` heuristic (`KI-003`)** | Bare `$` inferred as `USD` on Expedia (`app/services/parsers.py:163-165`). | Confirm locale detection (`expedia.com` vs `.ca`/`.com.au`) or consistently mark bare `$` ambiguous unless ISO code/locale verified. |
| **Reduce KAYAK / Expedia `needs_review` noise** | Live `PRG → IST` produced `65/65` review rows on KAYAK link 1 and `15/16` on Expedia. | Inspect redacted reconciliation excerpts, refine noise/price/scope/duration regexes using real fixtures. |
| **Disambiguate CLI `Top Cheapest` output (`KI-005`)** | `run_prg_ist_test_search.py:185-205` omits leg times, stops, durations, and flight numbers. | Include `Out:/Ret:` times, stops, durations, and flight numbers so same-date/same-price flights are clearly distinguishable. |
| **Expand Check J diagnostic screenshots** | Check J only renders a fresh 1-offer DB. | Add optional populated fixture mode capturing Reconciliation, populated FX/History, and `Exclusions Explained`. |

### P2 — Minor UX & Maintenance Hygiene
| Item | Problem / Evidence | Acceptance Criteria |
| :--- | :--- | :--- |
| **Widen Smart Import date inputs (`KI-006`)** | `Default Depart / Return` boxes clip `mm/dd/y...` in `02-smart-import-v0103.png`. | Give date inputs comfortable `min-width` inside CSS while preserving strict CSP (`style-src 'self'`). |
| **Address remaining `UX_OBSERVATIONS.md` items** | `v0.101` static audit logged 24 items (UX-20 inline styles already fixed in `v0.102`). | Triage visible infant lap/seat labels, `Show All` print guidance, `STOPPED_CAPTCHA` paused vs stopped label clarity, and `"2 stop"` pluralization. |
| **Sync `README.md` & `docs/api-reference.md`** | `README.md:177` omits `test_v103_acceptance`; legacy `api-reference.md` lacks `v0.102`/`v0.103` query params. | Update or archive legacy references once code docs move forward. |
| **Upgrade / quiet `python-multipart` warning** | `pytest` reports 1 `PendingDeprecationWarning` on Linux Mint 22.3. | Verify compatibility on next dependency maintenance bump. |

---

## 2. Planned Later vs. Deferred Features

### Deferred (Explicitly NOT in `v0.103` Scope)
- **History / Data Explorer Tab** — Searchable, sortable historical price chart & CSV export view across all stored captures.
- **AI Decision Assistant** — Explicitly deferred (and remember: no LLM API calls or paid keys unless user explicitly changes cost policy).
- **UI Language Selection** — English / Turkish / Czech UI toggle (multilingual parser stays active regardless).
- **Contextual Tooltips / Guided Glossary** — Hover/focus plain-language explanations for `Pax`, `TOTAL_ITINERARY`, `CZK/hour`, etc.

### Permanently Out of Scope
- Headless stealth scraping, CAPTCHA solving services, proxy rotation, or private API sniffing.
- Paid flight/GDS APIs requiring API keys or subscriptions.
- Multi-user cloud hosting or automatic airline ticket purchasing.

---

## 3. Dependencies Before `v0.104` Coding Begins
1. Completion and review of the active 100-link `PRG → LAS, SIN` Auto-Run PDFs/diagnostics.
2. Real sanitized HTML/text excerpts for Kiwi (`0`-offer link), Expedia (`needs_review`), and KAYAK (`needs_review`).
3. Explicit user prioritization of `KI-001` through `KI-006`.
