# Flight Scout Screenshots Directory

This directory holds real, unedited PNG screenshots captured from a running Flight Scout instance for [`../USER_GUIDE.md`](../USER_GUIDE.md).

No mockups, redraws, or synthetic images are ever placed here.

## Current Capture Status

- **Generated:** 2026-12-26 (machine-readable manifest: [`capture_report.json`](capture_report.json))
- **Captured in this environment:** `0 / 10`
- **Reason:** In the build container where these docs were created, Flight Scout was not running on `http://127.0.0.1:8000` (that port belongs to an unrelated sandbox service returning `HTTP 401`), and no Chrome/Chromium or Playwright binary was installed. Per the strict non-interference policy, no secondary browser was launched and no fake screenshots were created.

## Target Screenshot Checklist

| Filename | Screen / Section | Status | Capture Notes |
| --- | --- | --- | --- |
| `01-main-screen.png` | Main screen (header, status pill, 4 tabs, initial Tab 1 view) | NOT CAPTURED | Requires live Flight Scout tab |
| `02-search-configuration.png` | Tab 1 — Plan Round-Trip Search form | NOT CAPTURED | Requires live Flight Scout tab |
| `03-login-assistant-and-coverage.png` | Tab 1 — Login Assistant & Coverage Summary | NOT CAPTURED | Coverage Summary appears after at least one search plan exists |
| `04-search-batches-and-progress.png` | Tab 1 — Search batches & Visible Browser Auto-Run progress | NOT CAPTURED | Auto-Run card appears only when running or after a run |
| `05-captcha-guidance.png` | Tab 1 — CAPTCHA pause alert & guidance | NOT CAPTURED | Capture only if a CAPTCHA appears naturally; never trigger one |
| `06-smart-import.png` | Tab 2 — Smart Import form (& Reconciliation if populated) | NOT CAPTURED | Requires Tab 2 view |
| `07-compare-overview-and-filters.png` | Tab 3 — Compare & Rankings filters, status strip, KPIs | NOT CAPTURED | Requires Tab 3 view |
| `08-compare-rankings-tables.png` | Tab 3 — Cheapest, Fastest, Best Balance tables | NOT CAPTURED | Requires Tab 3 view with imported offers |
| `09-exclusions-and-data-quality.png` | Tab 3 — Exclusions Explained summary & details | NOT CAPTURED | Requires Tab 3 view |
| `10-fx-and-history.png` | Tab 4 — FX Rates, Matches & Source Verifications | NOT CAPTURED | Requires Tab 4 view |

## How to Capture Real Screenshots Safely on Your Machine

Run the independent, read-only script without touching your database or interrupting your browser:

```bash
# 1) Check connectivity only (read-only, writes no files)
python3 scripts/generate_user_documentation.py --only-check

# 2) Write a read-only availability report (no browser launched)
python3 scripts/generate_user_documentation.py
```

If you already have a Chromium/Chrome browser open with a **localhost-only** remote-debugging port (for example `http://127.0.0.1:9222`) and `playwright` installed in your Python environment, you can attach read-only without launching a new browser:

```bash
# Capture only what is visible on the currently open tab
python3 scripts/generate_user_documentation.py --cdp-url http://127.0.0.1:9222

# Also allow safe UI tab switching (tabs 1–4) and restore your original tab afterward
python3 scripts/generate_user_documentation.py --cdp-url http://127.0.0.1:9222 --allow-tab-switch
```

> **Note:** Do **not** restart an active flight-collecting Chromium session just to enable a debugging port. You can also take manual OS screenshots of the Flight Scout browser tab using the filenames above.

## Privacy & Safety Checklist Before Sharing Screenshots

- Confirm no email addresses, account avatars, or signed-in provider tabs are visible.
- Confirm no cookies, browser profile secrets, or authorization tokens appear in the capture.
- Confirm `capture_report.json` has been reviewed (the script automatically redacts CSRF tokens, emails, and query tokens).
