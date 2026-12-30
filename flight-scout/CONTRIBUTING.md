# Contributing to Flight Scout (Option A+)

Thank you for helping keep Flight Scout reliable, transparent, and safe for everyday local flight research.

## Core Design Boundaries (Non-Negotiable)

All pull requests and local modifications must preserve the core architectural rules:

1. **Zero API Keys & Zero Paid Endpoints:** Never add external AI calls, paid flight APIs, `.env` credential loaders, or authentication tokens. External network calls in backend Python are limited to keyless CNB/ECB daily exchange-rate feeds and user-initiated browser navigation.
2. **Visible Browser Only (`headless=False`):** Assisted Playwright runs must always keep the browser window visible to the user. Never add `playwright-stealth`, webdriver-flag spoofing, user-agent rotation, proxy pools, or automated CAPTCHA solvers.
3. **Strict Localhost Isolation:** Never bind Uvicorn outside `127.0.0.1`. Preserve `Host`/`Origin` validation, per-process CSRF checks on all mutations, `X-Frame-Options: DENY`, and CSP headers.
4. **Honest Data & Strict `price_scope`:** Never fabricate missing durations, FX rates, baggage tiers, or family totals from `PER_PASSENGER` prices. Unparseable blocks must remain surfaced in reconciliation diagnostics.
5. **XSS-Safe UI:** Keep `static/js/app.js` free of `innerHTML` on untrusted data; use `document.createElement` and `.textContent`.

---

## Development Setup

```bash
cd flight-scout
./kurulum.sh
```

## Running Tests & Syntax Checks

Always run the full offline verification before opening a PR:

```bash
bash -n kurulum.sh && bash -n start.sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m compileall -q app tests run_local_verification.py run_prg_ist_test_search.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -v tests
```

Or using standard-library `unittest`:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -t . -v
```

To run the full diagnostic & live security check (requires `./start.sh` running in another terminal for live HTTP checks):

```bash
.venv/bin/python run_local_verification.py
```

## Adding or Updating a Provider Parser

1. Capture real-world copied text/HTML samples manually (never commit personal booking references, emails, or account cookies).
2. Add pure-function parser logic in `app/services/parsers.py` and keep `uncertain_fields` explicit whenever a field is inferred or missing.
3. Add deterministic offline regression tests and minimal sanitized fixtures under `tests/fixtures/` and `tests/test_parsers.py`.
4. Update `docs/DATA_QUALITY_AND_RANKING.md` if parsing, currency, scope, or ranking behavior changed.

## Release Checklist (Mandatory for Every `vXXX` Release)

Before packaging any new `flight-scout-vXXX.zip` archive:

1. Bump version consistently in `app/__init__.py`, `app/config.py`, `app/diagnostics.py`, `start.sh`, and `static/index.html` (`?v=0.XXX` cache-busters + header badge).
2. Run full offline tests (`pytest` or `python3 -m unittest discover -s tests -t .`), `bash -n`, `py_compile`, and `node --check static/js/app.js`.
3. **Update documentation in the same release (never defer):**
   - **Always:** `docs/CHANGELOG.md`, `docs/PROJECT_STATUS.md`, `docs/TESTING_AND_VALIDATION.md`, `docs/DOCUMENTATION_STATUS.md`, `docs/HANDOVER.md`, and `README.md`.
   - **When affected:** `docs/DATA_QUALITY_AND_RANKING.md`, `docs/FEATURE_STATUS.md`, `docs/KNOWN_ISSUES.md`, `docs/ROADMAP.md`, `docs/USER_GUIDE.md`, `docs/ARCHITECTURE.md`, and `docs/DATA_MODEL.md`.
4. Never write fabricated test counts, unverified live claims, emails, names, tokens, or local user paths into any doc or fixture.
