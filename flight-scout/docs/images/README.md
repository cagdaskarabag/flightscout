# Documentation Image Assets (`flight-scout/docs/images/`)

> **Policy:** Only **real, verified screenshots** from actual Flight Scout `v0.103` executions are stored here. No synthetic mockups or fabricated captures are included.
> **Last verified:** `2026-12-27`

## Captured & Verified Screenshots (`v0.103`)

| File | Tab / State | Source & Context |
| :--- | :--- | :--- |
| [`01-search-v0103.png`](01-search-v0103.png) | **1. Search & Link Batches** | Captured by autonomous QA Check J (`2026-12-27T00:16:48Z`) on an isolated ephemeral `v0.103` server (Google Chrome, 0 console/page errors, strict CSP). |
| [`02-smart-import-v0103.png`](02-smart-import-v0103.png) | **2. Smart Import** | Autonomous QA Check J (`2026-12-27`). Note: visibly confirms narrow `Default Depart / Return` date input clipping (`mm/dd/y...`). |
| [`03-compare-rankings-v0103.png`](03-compare-rankings-v0103.png) | **3. Compare & Rankings** | Autonomous QA Check J (`2026-12-27`). Shows `No comparable price history` on a fresh single-offer DB, `Verified` badge, and clean `TOTAL_ITINERARY` layout. |
| [`04-history-fx-v0103.png`](04-history-fx-v0103.png) | **4. History & Sources** | Autonomous QA Check J (`2026-12-27`). Shows empty fresh DB state (no FX rates or matches yet). |
| [`05-autorun-loading-v0103.png`](05-autorun-loading-v0103.png) | **1. Search — Active Auto-Run (`LOADING`)** | Real Linux Mint 22.3 `v0.103` user screenshot (`PRG → LAS, SIN`, 100 links, `2 adults, child age 6, 1 lap infant, 1 seat infant`, `1000 CZK/h`, `Desktop Alerts: Disabled`). Contains no personal emails, tokens, or browser bookmarks. |

## Missing Screenshots (`TODO / NOT CAPTURED`)

| Missing Target File | Why Missing | How to Capture Safely |
| :--- | :--- | :--- |
| `06-captcha-pause-v0103.png` | CAPTCHAs are never triggered artificially. | Take a manual OS screenshot during a real `STOPPED_CAPTCHA` pause in Chrome + Flight Scout UI. |
| `07-fx-and-history-populated-v0103.png` | Check J runs on a fresh isolated temp DB with 0 FX/history rows. | Open Tab 4 on a running instance after clicking **Refresh CNB/ECB Rates** and importing ≥2 sessions. |
| `08-import-reconciliation-review-v0103.png` | Check J does not capture post-paste Reconciliation state. | Paste a sample block with missing scope/duration in Tab 2, click **Parse & Import Offers**, capture the review panel. |
| `09-exclusions-explained-populated-v0103.png` | Fresh Check J DB contains 1 clean offer with 0 exclusions. | Open Tab 3 on a real multi-provider search showing `PER_PASSENGER` and `Exclusions Explained`. |
| `10-diagnostics-html-report-v0103.png` | `FULL_DIAGNOSTIC_REPORT.pdf` exists separately outside `docs/images/`. | Open `~/.local/share/flight-scout/reports/diagnostics/<latest>/FULL_DIAGNOSTIC_REPORT.html` in Chrome and capture. |

*(Legacy reference note: [`../screenshots/README.md`](../screenshots/README.md) documents an older `v0.101` capture check where no browser binary existed in that container.)*
