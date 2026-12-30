# Flight Scout — Roadmap

> **Current baseline:** `v0.110` — `JFK → LAS` stabilization (cross-line/overlap `10 CZK` fix, US carriers, export durations/clock times, compact print CSS; offline-tested `110/110`, live Linux Mint re-check pending)
> **Completed & live-verified in `v0.109`:** `PASS=15, FAIL=0, WARN=0, SKIP=0`, `106/106 pytest`, `PRG → IST` `428` offers (Expedia `125`), AI Prompt & Shareable HTML Export live.
> **Next waves:** Wave 2 (`F-05` UX simplification + `F-04` contextual tooltips + serious user testing); Wave 3 (`F-03` EN/CS i18n + `F-06` updated screenshots, if needed).
> **Rule:** Keep core safety/honesty gates intact across all feature waves; **update canonical `docs/` on every `vXXX` release.**

---

## 1. Stabilization Objectives (Finish `v0.110` Live Check Before Wave 2)

### P0 — Live Verification & Capture Yield
| Item | Problem / Evidence | Acceptance Criteria |
| :--- | :--- | :--- |
| **Live `v0.110` validation on Linux Mint** | `v0.110` passed `110/110` offline tests, not yet live Diagnostics A–J. | Install `flight-scout-v0.110.zip`, run `./run_full_diagnostics.sh`, and run a fresh `JFK → LAS` search confirming zero new `10 CZK` rows, US carriers, clean AI Prompt/HTML export, and compact PDF printing. |
| **Expedia / KAYAK `needs_review` tuning (`KI-008`)** | Expedia yield improved (`5 → 45 → 125` on `PRG→IST`), but KAYAK still flags many rows `needs_review`. | Inspect redacted Tab 5 excerpts if review rates block usable rankings. |
| **Analyze `JFK → LAS` & family runs** | Real `v0.109` `JFK → LAS` confirmed cross-provider price agreement (`~255–267 USD`). | Verify fresh `v0.110` `JFK → LAS` output (old SQLite rows preserved until re-run). |

### P1 — Provider Transparency & Operator Ergonomics
| Item | Problem / Evidence | Acceptance Criteria |
| :--- | :--- | :--- |
| **Reduce KAYAK / Expedia `needs_review` noise** | Live `PRG → IST` produced `65/65` review rows on KAYAK link 1 and `15/16` on Expedia. | Inspect redacted reconciliation excerpts, refine noise/price/scope/duration regexes using real fixtures. |
| **Disambiguate CLI `Top Cheapest` output (`KI-005`)** | `run_prg_ist_test_search.py` omits leg times, stops, durations, and flight numbers. | Include `Out:/Ret:` times, stops, durations, and flight numbers so same-date/same-price flights are clearly distinguishable. |
| **Expand Check J diagnostic screenshots** | Check J only renders a fresh 1-offer DB. | Add optional populated fixture mode capturing Reconciliation, populated FX/History, and `Exclusions Explained`. |

### P2 — Minor UX & Maintenance Hygiene
| Item | Problem / Evidence | Acceptance Criteria |
| :--- | :--- | :--- |
| **Verify widened Smart Import date inputs (`KI-006`)** | Fixed offline in `v0.105` via `.date-pair-field` CSS (`style-src 'self'`). | Confirm `Default Depart / Return` placeholders display unclipped in `v0.105` Check J screenshot. |
| **Address remaining `UX_OBSERVATIONS.md` items** | `v0.101` static audit logged 24 items (`UX-20` fixed in `v0.102`, `KI-006` fixed offline in `v0.105`). | Triage visible infant lap/seat labels, `Show All` print guidance, `STOPPED_CAPTCHA` paused vs stopped label clarity, and `"2 stop"` pluralization. |
| **Update/archive legacy `docs/api-reference.md`** | `README.md` synced to `v0.105`; legacy `api-reference.md` lacks `v0.102`/`v0.103` query params. | Archive or update legacy reference once endpoints next change. |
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

## 3. Before Starting New Feature Work
1. Live Linux Mint `v0.105` Diagnostics A–J PDF (confirming `PASS=15` and `KI-006` Check J screenshot).
2. Fresh `A -> B` search test on `v0.105` + `spot_check.py --cheapest-eligible --total 10` confirming clean new captures.
3. Optional user decision on whether to inspect/archive pre-`v0.105` noise rows already in SQLite.
