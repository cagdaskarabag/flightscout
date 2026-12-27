# Visible Browser Automation & CAPTCHA Handling

Flight Scout's `AutoRunner` (`app/services/auto_runner.py`) automates repetitive multi-date tab opening and visible text capture **strictly inside a visible browser window (`headless=False`)** using your persistent local profile (`~/.local/share/flight-scout/data/browser_profile/`).

---

## 1. Architectural & Ethical Boundaries

- **Visible Only:** `headless=False` is hardcoded. You watch every tab navigate and load.
- **No Anti-Detection:** Zero `playwright-stealth`, zero WebDriver spoofing, zero proxy rotation, zero hidden XHR/API interception.
- **No CAPTCHA Bypass:** Whenever an anti-bot challenge or cookie gate appears, automation pauses or skips cleanly and brings the tab to the foreground for human action.

---

## 2. Pre-Run Workflow: Browser Account & Login Assistant

Many flight portals show one-time cookie walls (`consent.google.*`, Kiwi, Expedia, KAYAK) or reject Google Sign-In attempts initiated inside an automated WebDriver window (`"This browser or app may not be secure"`).

To avoid both issues:
1. In **Browser Account & Login Assistant**, click **Open Checked Providers (Separate Tabs in 1 Window)** (or run `run_prg_ist_test_search.py --open-login`).
2. `AutoRunner.open_login_browser()` spawns your detected system browser (preferring `/usr/bin/google-chrome`) via `subprocess.Popen` on `~/.local/share/flight-scout/data/browser_profile/` **without** `--enable-automation`.
3. Sign into Google / provider accounts and accept cookie banners at your own pace across all open tabs.
4. Click **Close Login Browser** (or press `[Enter]` in CLI `--open-login`) so cookies flush cleanly and `SingletonLock` releases before starting Auto-Run.

---

## 3. Single-Window Multi-Tab Pool & Pacing

Before starting tabs, `assess_parallel_capacity(requested_max=3)` inspects Linux `/proc/meminfo` (`MemAvailable`) and `os.cpu_count()`:
- Estimates `220 MiB` per active tab with `1200 MiB` OS headroom.
- Opens **1 browser window** with up to **3 separate tabs** (1 active tab per distinct provider at a time — never two parallel tabs hitting the same domain simultaneously).

### Per-Site Pacing Modes

| Mode | Delay Between Same-Provider Requests | Recommendation |
| :--- | :--- | :--- |
| `slow` (Default) | `90–180s` randomized | **Recommended** to avoid PerimeterX / bot blocks on Expedia, KAYAK, and Skyscanner. |
| `moderate` | `40–80s` randomized | Suitable for short 2–3 date checks. |
| `gentle` | `15–30s` randomized | Useful only for quick Google Flights / Kiwi smoke tests. |

### Page Readiness Verification

`is_results_page_ready()` and `has_partial_results()` guard against premature `0`-offer captures:
- **Google Flights:** Waits until loading text finishes and actual flight-card markers (`kg CO2`, `co2e`, flight durations/stops) appear alongside prices (not skeleton headers alone).
- **Skyscanner:** Checks for rendered cards (`Možnost letu N:` / `celkem`) and waits while `"X z Y poskytovatelů"` aggregation is incomplete.
- **Kiwi / Expedia / KAYAK:** Requires both ≥2 price tokens and flight timing/stop signals (`FLIGHT_SIGNAL_RE`).

---

## 4. State Machine, Cookie Pause & CAPTCHA Controls

`AutoRunState.state` transitions through:
`IDLE` -> `STARTING` -> `LOADING` <-> (`WAITING_FOR_HUMAN` | `STOPPED_CAPTCHA`) -> (`COMPLETED` | `STOPPED` | `FAILED`).

### When a Cookie Prompt Appears (`consent`)
- Regardless of `auto_skip_captcha`, `AutoRunner` acquires `human_gate_lock`, clears `pause_gate` (freezes all other tabs immediately so none jump ahead while you read), brings that tab to the front, and enters `WAITING_FOR_HUMAN`.
- Accept/reject cookies in the open browser tab, then click **I Solved It — Capture & Continue** (or **Skip This Link**).

### When a CAPTCHA / Bot Wall Appears (`captcha`)

With **Stop immediately on CAPTCHA** enabled (default `stop_on_captcha=True`):
1. `pause_gate` clears immediately — **all tabs freeze** and the Chrome window **stays open** on screen so you can inspect or solve the challenge.
2. State enters `STOPPED_CAPTCHA` and sets `blocked_source` + `human_reason`.
3. Flight Scout triggers **3 layers of notifications**:
   - Inline red alert card inside `Visible Browser Auto-Run`
   - Bottom-right sticky floating alert (`role="alert"`) with direct action buttons
   - Optional Web Audio chime (`Sound alerts`) + OS Desktop Notification (`Enable Desktop Alerts`) + Browser tab title flash (`[CAPTCHA PAUSED] Flight Scout`).
4. You choose how to proceed:
   - **I Solved It — Capture & Continue** (`POST /api/auto/resume`): Re-reads the open tab and captures results if loaded.
   - **Skip [Provider] & Continue Others** (`POST /api/auto/skip-provider`): Adds that provider to `provider_blocked` (marking remaining links for that site `AUTO_SKIPPED_COOLDOWN`) and unpauses the other providers immediately.
   - **Skip This Link** (`POST /api/auto/skip`): Skips only the current URL.
   - **Stop Browser** (`POST /api/auto/stop`): Halts the run cleanly; afterward you can still click **Skip Blocked Provider & Run Remaining** (`POST /api/auto/start` with `skip_sources`).

If `stop_on_captcha=False` and `auto_skip_captcha=True`, a blocked provider immediately enters `AUTO_SKIPPED_CAPTCHA` and its remaining queued dates become `AUTO_SKIPPED_COOLDOWN`.

If you manually close a tab or Chrome crashes (`__CLOSED__`), `_async_safe_read_page()` returns `"__CLOSED__"` so the task settles cleanly as `FAILED` instead of hanging until timeout.
