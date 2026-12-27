# Localhost HTTP API Reference

Flight Scout exposes its REST API strictly on `http://127.0.0.1:8000` (OpenAPI/Swagger docs are served locally at `http://127.0.0.1:8000/api/docs`).

## Middleware Requirements

1. **Host Check:** `Host` header must be in `{127.0.0.1:8000, localhost:8000, 127.0.0.1, localhost}`, otherwise HTTP `403`.
2. **Origin Check:** If `Origin` header is present, it must match `http://127.0.0.1:8000` or `http://localhost:8000`, otherwise HTTP `403`.
3. **CSRF Protection:** All `POST`, `PUT`, `PATCH`, and `DELETE` requests require `X-CSRF-Token: <csrf_token>` obtained from `GET /api/bootstrap`, otherwise HTTP `403`.

---

## Endpoints Overview

### Bootstrap & Reference

| Method & Path | Purpose | Notes |
| :--- | :--- | :--- |
| `GET /` | Serve Web SPA (`static/index.html`) | Includes CSP, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`. |
| `GET /api/bootstrap` | Return CSRF token, defaults, recent searches, cached FX rates, source verifications, `auto_status`, and `system_resources`. | Call first from CLI or UI scripts. |
| `GET /api/airports?q=&limit=8` | Search cities/airports & rank primary hubs first | `limit` bounded `[1, 20]`. |

### Searches & Deep-Link Batches

| Method & Path | Purpose | Payload / Params |
| :--- | :--- | :--- |
| `POST /api/searches` | Resolve airports, compute theoretical/link-represented coverage, generate batches | `{origin, destinations[], window_start, window_end, target_stay_days, stay_tolerance_days, adults, child_ages[], infants_lap, infants_seat, value_per_hour_czk, sources[], notes}` |
| `GET /api/searches` | List recent searches | Up to 20 most recent searches. |
| `GET /api/searches/{search_id}` | Get search detail + ordered batches + link items | Returns `404` if missing. |
| `POST /api/links/{link_id}/status` | Mark or unmark a deep-link item as researched | `{researched: bool}` -> updates `manual_researched_combinations`. |

### Smart Import & Offer Review

| Method & Path | Purpose | Payload / Params |
| :--- | :--- | :--- |
| `POST /api/imports` | Parse pasted text/HTML/CSV/JSON + run FX & history matching | `{search_id?, raw_content, input_format, source_name, capture_date?, origin_default, destination_default?, departure_date_default?, return_date_default?, passenger_signature, verification_status, record_source_verification}` (2 MiB max -> `413`). |
| `POST /api/imports/upload` | Multipart file upload (`file` + form fields) | Accepts `.txt`, `.html`, `.htm`, `.csv`, `.json` up to 2 MiB. |
| `PATCH /api/offers/{offer_id}` | Confirm/correct parsed fields & recompute `needs_review` | Allows `price_scope`, `price_original`, `currency_original`, airlines, durations, `layover_included`, stops, `baggage_info`, `fare_conditions`, actual airports, dates. |

### Rankings, History & FX

| Method & Path | Purpose | Payload / Params |
| :--- | :--- | :--- |
| `GET /api/rankings` | Compute Cheapest, Fastest, Best Balance & Exclusions | Optional `?search_id=...&value_per_hour=400` (`0..10000`). |
| `GET /api/history` | Fetch recent import batches, matches, source verifications, and `offers_count` | Read-only. |
| `GET /api/fx` | List cached SQLite FX rates | Sorted by currency code. |
| `POST /api/fx/refresh` | Fetch live CNB (primary) or ECB (fallback) rates & cache in SQLite | `{}` -> `{source, count, warnings, rates}`. |
| `POST /api/fx/manual` | Save manual CZK exchange rate override | `{currency, czk_per_unit, rate_date?}`. |

### Visible Browser Auto-Run & Login Assistant

| Method & Path | Purpose | Payload / Params |
| :--- | :--- | :--- |
| `GET /api/auto/status` | Poll current runner state, progress counts, alerts & `system_resources` | Non-blocking poll endpoint. |
| `POST /api/auto/start` | Launch visible 1-window × ≤3-tab browser run | `{search_id, batch_id?, run_all_batches, max_links?, auto_skip_captcha, stop_on_captcha, pacing_mode: "slow"\|"moderate"\|"gentle", skip_sources[]}` (`409` if already running). |
| `POST /api/auto/resume` | Resume after human solved CAPTCHA/cookies (`WAITING_FOR_HUMAN` / `STOPPED_CAPTCHA`) | `{}` |
| `POST /api/auto/skip-provider` | Skip the blocked provider & unpause remaining providers | `{}` |
| `POST /api/auto/skip` | Skip only the current paused link | `{}` |
| `POST /api/auto/stop` | Stop Auto-Run & close automated browser cleanly | `{}` |
| `GET /api/browser/login-status` | Check if Login Assistant window is active & which browser binary was detected | Read-only. |
| `POST /api/browser/open-login` | Open plain non-automated Chrome/Chromium tabs sharing `~/.local/share/flight-scout/data/browser_profile` | `{url?, urls?}` (HTTPS-only validated). |
| `POST /api/browser/close-login` | Terminate Login Assistant browser & wait for `SingletonLock` release | `{}` |
| `POST /api/shutdown` | Stop browser runners, remove matching PID file & terminate server (`SIGTERM`) | Triggered by **Terminate Flight Scout** in UI. |
