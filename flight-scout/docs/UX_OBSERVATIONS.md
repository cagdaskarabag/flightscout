# Flight Scout — UX Observation Report (v0.101)

This report reviews the current Flight Scout **v0.101** user interface based on direct inspection of:
- `static/index.html` (398 lines)
- `static/css/styles.css` (535 lines)
- `static/js/app.js` (1,541 lines)

> **Scope note:** No UI, CSS, JavaScript, backend, or database changes were implemented. This is strictly an observation and prioritization document. Every finding clearly separates **Observed Problem** (grounded in the actual code), **Suggestion** (proposal for a future release), and **Assumption** (where user intent or context is inferred).
>
> **Environment note:** Live screenshots could not be captured inside the build container (see [`screenshots/README.md`](screenshots/README.md)). Findings are sourced from static code review; visual observations confirmed against the user's earlier v0.100 PDF/screenshot reviews are noted where relevant without assuming v0.100-only issues still exist in v0.101.

---

## Impact Scale

- **P0:** Prevents normal usage (blocking defect or data-loss risk).
- **P1:** Significant usability problem (confuses users, hides critical info, or leads to mistakes).
- **P2:** Moderate improvement (noticeable friction, wording, or layout issue with easy workarounds).
- **P3:** Minor polish (cosmetic inconsistency, dead CSS, small copy tweak).

## Summary Count

| Priority | Count |
| --- | --- |
| **P0** | 0 |
| **P1** | 5 |
| **P2** | 12 |
| **P3** | 7 |
| **Total** | **24** |

*(No P0 blockers were identified in v0.101 code review; normal planning, importing, comparing, and FX workflows remain functional.)*

---

## Detailed Findings

### P1 — Significant Usability Problems

#### UX-01 — `Infants (lap / seat)` lacks visible individual input labels (`index.html:83-89`)
- **Category:** Confusing labels / Accessibility / Error-prone input
- **Observed Problem:** Two bare `<input type="number">` fields sit side by side under one combined label `"Infants (lap / seat)"`. Individual meanings (`"Infants on lap"` vs. `"Infants in seat"`) exist only as screen-reader `aria-label` attributes, not visible text. (In real user screenshots, values like `1` and `0` appear ambiguously next to each other.)
- **Suggestion:** Display two separately labeled fields (`Infants (on lap)` and `Infants (own seat)`) or add crisp inline captions right above/below each input.
- **Assumption:** Most sighted users do not inspect `aria-label` attributes and expect each number input to carry its own visible label.

#### UX-02 — `STOPPED_CAPTCHA` status badge is reused for both paused and stopped runs (`app.js:1242-1250, 1286-1329`)
- **Category:** Unclear notifications & state terminology
- **Observed Problem:** The UI displays the red `STOPPED_CAPTCHA` badge both when the run is **paused with Chrome still open** (`active: true`) and when automation has **completely stopped** (`active: false`).
- **Suggestion:** Use two distinct user-facing labels (e.g., `PAUSED — CAPTCHA` in amber/red when `active: true`, and `STOPPED — CAPTCHA` when `active: false`).
- **Assumption:** Seeing the word `STOPPED` makes users assume the browser session ended and they must restart from scratch, even though they can still solve the CAPTCHA and continue.

#### UX-03 — Three duplicated & inconsistently worded CAPTCHA / pause action sets (`index.html:166-186, 381-393`; `app.js:171-182, 1318-1354`)
- **Category:** Unnecessary complexity / Confusing button wording
- **Observed Problem:** While paused for human action, the same controls appear in up to **three** places simultaneously (inline `#autoRunAlert`, bottom row of `#autoRunCard`, and fixed `#stickyNotification`) with inconsistent wording:
  - `"I Solved It — Capture & Continue"` vs. `"I Solved CAPTCHA — Continue"` vs. `"Capture & Continue"`
  - `"Skip Provider & Continue Others"` vs. `"Skip Provider & Continue"` vs. `"Skip {Source} & Continue Others"` vs. `"Skip {Source} & Continue"` vs. `"Skip Blocked Provider & Run Remaining"`
  - `"Skip This Link"` vs. `"Skip Link"`
- **Suggestion:** Keep **one** canonical set of button labels across every surface, and hide the duplicate bottom-row buttons whenever `#autoRunAlert` is visible directly above them.
- **Assumption:** Repeated actions with shifting verbs make users hesitate over whether two buttons do different things.

#### UX-04 — Smart Import silently ignores pasted text when a file is selected (`app.js:906-940`)
- **Category:** Unclear error/feedback / Surprise behavior
- **Observed Problem:** If a user pastes content into `#importContent` **and** also attaches a file in `#importFile`, `submit` silently executes the file-upload branch and discards the pasted text with zero warning. There is also no button to clear a selected file without refreshing the page.
- **Suggestion:** Add a `"Clear file"` button next to the file input, and either disable the textarea while a file is attached or show a clear warning banner before uploading.
- **Assumption:** Users testing both methods in one session may accidentally import stale file content instead of newly pasted text.

#### UX-05 — Mobile layout lacks responsive breakpoints below 820px (`styles.css:378-385, 320-331, 91-93, 155-163`)
- **Category:** Mobile usability concerns
- **Observed Problem:** `styles.css` defines only **one** responsive media query (`@media (max-width: 820px)` covering `.rank-filter-bar` only). On phone widths (`<= 600px`):
  - `#stickyNotification` (`width: min(460px, calc(100vw - 32px))`) covers a large share of the lower viewport until dismissed.
  - Ranking tables contain 10–11 columns (`table-scroll`), requiring heavy sideways scrolling with no visual scroll cue.
  - `.inline-controls` (`CZK / hour` + `Recalculate`) has no `flex-wrap`.
  - Header actions and primary tab buttons wrap awkwardly into tall stacks.
- **Suggestion:** Add a phone breakpoint (`max-width: 600px`) that wraps `.inline-controls`, makes `#stickyNotification` compact at the bottom with safe padding, and adds a subtle horizontal-scroll indicator or optional compact card layout for narrow viewports.
- **Assumption:** Flight Scout is primarily a desktop/laptop tool, so mobile polish is important when reviewing exported rankings or checking progress from a phone on the same LAN, though desktop remains the primary form factor.

---

### P2 — Moderate Improvements

#### UX-06 — Heavy developer jargon visible in everyday labels (`index.html` passim; `app.js` passim)
- **Category:** Confusing labels and terminology
- **Observed Problem:** Internal/technical strings appear directly in end-user UI:
  - `Option A` in `<title>` (`index.html:6`)
  - `zero API keys`, `Localhost Only` (`index.html:14, 17`)
  - `~/.local/share/flight-scout/data/browser_profile` (`index.html:112`)
  - `USER_ENTERED`, `REAL_CAPTURE_VERIFIED`, `UNVERIFIED_FIXTURE` (`index.html:232-234`)
  - `TOTAL_ITINERARY`, `PER_PASSENGER`, `UNKNOWN` (`index.html:283-284, 326`; `app.js:405-407`)
  - `price_czk + duration_hours × value_per_hour` (`index.html:334`)
  - `CNB Primary / ECB Fallback / Cached in SQLite`, `Keyless central-bank feeds only` (`index.html:352-353`)
  - `parsed=... | unresolved=...` (`app.js:806`)
- **Suggestion:** Replace raw codes with human-readable labels (e.g., `"Total trip price"` with a subtle hover/badge code if advanced users want it; `"Official exchange rates (updated locally)"`).
- **Assumption:** Everyday family travelers care about total ticket cost and travel hours, not database engines or enum names.

#### UX-07 — Auto-Run start banner always claims `"slow per-site pacing"` (`app.js:1531`)
- **Category:** Unclear / inaccurate notifications
- **Observed Problem:** The confirmation banner in `startAutoRun()` hardcodes the phrase `"with slow per-site pacing"` even when the user selects `Moderate (40–80s / site)` or `Gentle (15–30s / site)`.
- **Suggestion:** Interpolate the actual selected pacing label (e.g., `slow`, `moderate`, or `gentle`) into the banner text.
- **Assumption:** Users selecting `Gentle` or `Moderate` might think their dropdown choice was ignored.

#### UX-08 — Missing labels on placeholder-only inputs (`index.html:357-361`; `app.js:404-417`)
- **Category:** Confusing labels / Accessibility
- **Observed Problem:**
  - `#manualFxCur` and `#manualFxRate` in Tab 4 (`Save Manual Rate`) have no `<label>` elements—only placeholders (`"EUR"`, `"CZK per 1 unit (e.g. 25.10)"`).
  - Inline review controls in Smart Import Reconciliation (`scopeSel`, `outDur`, `retDur`, `laySel`) have no visible labels (`Out min` / `Ret min` disappear on input).
- **Suggestion:** Add short visible `<label>` captions above each input and select control.
- **Assumption:** Users reviewing multiple imported offers quickly forget whether the first minute box is outbound or return once numbers are typed.

#### UX-09 — Only two elements in the entire app provide contextual tooltips (`app.js:490, 504`)
- **Category:** Controls that need contextual tooltips
- **Observed Problem:** Across all 4 tabs, only the `AIRPORT MISMATCH` badge and the `×N` duplicate badge have `title` tooltips. Key non-obvious controls have none:
  - `Stay Tolerance (± days)` (explain exact min–max stay example)
  - `Value per Hour (CZK)` / `CZK / hour` (explain how it changes Best Balance)
  - `Pace per site` (explain trade-off between speed and CAPTCHA risk)
  - `Theoretical Combinations` vs. `Link-Represented Pairs` vs. `Omitted from Batches`
  - Disabled `Pax` dropdown in Tab 3 (explain it unlocks only in **All Saved Searches** mode)
  - `Data Origin Classification` in Tab 2
  - `Recalculate` button (explain filters auto-update while `CZK / hour` uses Recalculate)
  - `IDENTITY` / `CNB` / `ECB` tags next to CZK prices
- **Suggestion:** Add concise, single-sentence hover/info tooltips (`title` or accessible `?` icon popovers) for these controls.
- **Assumption:** Tooltips reduce repeated guesswork without cluttering forms with long paragraph blocks.

#### UX-10 — Tab 1 combines too many stages into one long vertical page (`index.html:41-191`)
- **Category:** Unnecessary complexity / Progressive disclosure / Journey simplification
- **Observed Problem:** **Plan Round-Trip Search**, **Browser Account & Login Assistant**, **Coverage Summary**, **Visible Browser Auto-Run**, and **all generated Batch cards** stack vertically on Tab 1. Once a search generates several batches, users must scroll heavily to jump between running status and search settings.
- **Suggestion:** Collapse **Plan Round-Trip Search** and **Login Assistant** into compact expandable `<details>` sections once a search plan exists, or separate **Plan** from **Run & Batches** (progressive disclosure). Keep **Auto-Run Progress** near the top while active.
- **Assumption:** Once a search is configured, the user spends almost all of their time watching Auto-Run progress and jumping to Tab 3, not re-editing the form.

#### UX-11 — Provider login URLs mix regional domains and currencies (`app.js:1123-1129`)
- **Category:** Opportunities for better defaults
- **Observed Problem:** `PROVIDER_LOGIN_URLS` hardcodes `https://www.skyscanner.cz` (Czech locale), `https://www.google.com/travel/flights?hl=en` (English), `https://www.kiwi.com/en/` (English), `https://www.kayak.com` (US `.com`), and `https://www.expedia.com/Flights` (US `.com`).
- **Suggestion:** Document clearly why regional domains are used or make the preferred locale/currency explicit in settings (avoid silently mixing CZK and USD across providers).
- **Assumption:** Mixed provider locales explain why some offers arrive in CZK and others in USD (requiring extra FX conversion and raising ambiguity around bare `$` signs).

#### UX-12 — Hardcoded default route `PRG` → `IST` and `400 CZK/h` (`index.html:51, 56, 92`)
- **Category:** Opportunities for better defaults
- **Observed Problem:** On first load without saved searches, Origin defaults to `PRG`, Destinations defaults to `IST`, and Value per Hour defaults to `400`. Additionally, `init()` (`app.js:825-828`) loads the most recent saved search into Coverage Summary and Batches without updating the `#origin` and `#destinations` input boxes to match it.
- **Suggestion:** Sync `#origin`, `#destinations`, and `#childAges` inputs when loading the latest saved search on startup so the form matches the Coverage Summary right below it. For truly fresh installs, either use empty inputs with clear placeholders or label defaults as an example route.
- **Assumption:** A traveler opening Flight Scout again expects the visible form fields to reflect the currently active search displayed right underneath.

#### UX-13 — `Confirm Fields` button stays `"Saved"` permanently and doesn't refresh header text (`app.js:418-441`)
- **Category:** Unclear interaction feedback
- **Observed Problem:** In Smart Import Reconciliation, clicking **Confirm Fields** sets `saveBtn.textContent = "Saved"` forever—it never resets if the user edits another field in the same row, and the bold row header above it still displays the old `price_scope` until the user navigates elsewhere.
- **Suggestion:** Reset the button back to `"Confirm Fields"` whenever any sibling input/select changes, and update the row header badge immediately after a successful PATCH.
- **Assumption:** Users editing two fields sequentially may think their second edit is already saved because the button still reads `"Saved"`.

#### UX-14 — `Copy Next Batch URLs` has no error handling for denied clipboard access (`app.js:877-886`)
- **Category:** Unclear error messages
- **Observed Problem:** `await navigator.clipboard.writeText(...)` is not wrapped in `try/catch`. If clipboard permissions are denied or unavailable, the click silently fails without displaying a user banner.
- **Suggestion:** Wrap clipboard writes in `try/catch` and show a fallback warning banner (or selectable text box) when copying fails.
- **Assumption:** Some browser privacy settings or non-HTTPS environments restrict clipboard writes.

#### UX-15 — Technical shutdown error message shown when CSRF session is missing (`app.js:1187-1193`)
- **Category:** Unclear / technical error message
- **Observed Problem:** If `state.csrfToken` is empty when clicking **Yes, Terminate**, the warning instructs end users to run `pkill -f 'uvicorn app.main:app' && ./start.sh`.
- **Suggestion:** Lead with a plain-English explanation (`"Flight Scout is already stopped or needs a quick page refresh"`) and tuck the terminal command inside a collapsed `"Advanced troubleshooting"` note.
- **Assumption:** Non-technical users should not be asked to run `pkill` commands as the first line of feedback.

#### UX-16 — Redundant notifications when Auto-Run completes (`app.js:1260-1268, 1404-1408`)
- **Category:** Information noise / Sticky overlay
- **Observed Problem:** Finishing an Auto-Run simultaneously updates the **Auto-Run card**, displays the **top green banner**, triggers a **desktop notification**, AND pins the **bottom-right sticky popup** (which previously overlaid PDF printouts in v0.100; fixed for print in v0.101 via `@media print`, still covers on-screen content until manually dismissed).
- **Suggestion:** Auto-dismiss non-critical `"Auto-Run Finished"` toast popups after ~8–10 seconds (keeping critical CAPTCHA/consent alerts persistent), and let clicking `"View Auto-Run Status"` automatically dismiss the toast.
- **Assumption:** Completion is an informational state, unlike CAPTCHA/consent pauses which require immediate user intervention.

#### UX-17 — `Best Balance`, `Cheapest`, `Fastest` lack a quick guide when all 3 pick different winners (`index.html:278-344`)
- **Category:** Simplifying the user journey
- **Observed Problem:** Users jump straight into three separate stacked tables with 10–11 columns each. There is no compact 3-card "Top Pick Snapshot" showing **Best Cheapest**, **Best Fastest**, and **Best Balance** side by side at the top of Tab 3.
- **Suggestion:** Consider a concise 3-item summary strip directly above the detailed tables (highlighting price, total duration, stops, and any airport mismatch warning).
- **Assumption:** Most travelers want to spot the top 1–3 contenders in seconds before scanning 25 rows per table.

---

### P3 — Minor Polish

#### UX-18 — Pluralization bug in `formatStops` (`app.js:447-452`)
- **Observed Problem:** `v != null ? `${v} stop` : "?"` outputs `"2 stop"` instead of `"2 stops"`.
- **Suggestion:** Use `v === 1 ? "1 stop" : `${v} stops``.
- **Assumption:** Minor grammatical polish improves perceived quality.

#### UX-19 — Truthy check treats numeric `0` as `"Unavailable"` in `renderOfferTable` (`app.js:531-532`)
- **Observed Problem:** `o.price_original ? ... : "Unavailable"` and `o.price_czk ? ... : "Unavailable"` check truthiness instead of `!= null`.
- **Suggestion:** Check `o.price_original != null` and `o.price_czk != null` for consistency with `formatScoreCzk` (`app.js:460`).
- **Assumption:** Real flight tickets rarely cost `0`, so this is a low-risk edge case.

#### UX-20 — Inline style on `<h1>` version badge and button rows (`index.html:13, 115, 124, 134, 151, 169`)
- **Observed Problem:** Several elements use inline `style="..."` attributes instead of CSS classes in `styles.css`.
- **Suggestion:** Move repeated inline spacing/badge styles into reusable CSS utility classes.
- **Assumption:** Purely maintainability/visual consistency polish.

#### UX-21 — Unused CSS classes in `styles.css` (`styles.css:251-287`)
- **Observed Problem:** `.auto-settings-row`, `.inline-setting`, `.inline-pair-sm`, and `.wait-box` are defined in `styles.css` but not referenced by `index.html` or `app.js`.
- **Suggestion:** Remove dead CSS rules during a future cleanup pass.
- **Assumption:** Leftovers from an earlier Auto-Run layout iteration.

#### UX-22 — `Child Ages` lacks client-side validation feedback (`app.js:845`)
- **Observed Problem:** `value.split(",").map(...).map(Number)` converts non-numeric text (like `"six"` or `"6y"`) to `NaN` (serialized as `null`), leaving validation strictly to the backend.
- **Suggestion:** Validate ages are integers between `2` and `17` on the client and display an inline message next to the field.
- **Assumption:** Faster inline feedback prevents round-trip error banners.

#### UX-23 — Raw ISO timestamps in FX & Verification tables (`app.js:767, 806`)
- **Observed Problem:** `fetched_at` in Tab 4 renders verbatim as an ISO timestamp (unlike `last calculated` in Tab 3, which formats nicely via `.toLocaleTimeString()`).
- **Suggestion:** Format dates and timestamps consistently using the user's local format.
- **Assumption:** Local readable dates are easier to scan than UTC ISO strings.

#### UX-24 — `Terminate Flight Scout` button is visually prominent at top right (`index.html:18`)
- **Observed Problem:** The solid red **Terminate Flight Scout** button sits prominently next to the green status badge on every tab.
- **Suggestion:** Style it as a quieter outlined danger button (keeping the red filled style inside the confirmation bar for `Yes, Terminate`).
- **Assumption:** Visual hierarchy should emphasize primary workflow actions (`Generate`, `Auto-Run`, `Recalculate`) over shutting down the app.

---

## Places Where a Tooltip Would Be Unnecessary

Adding tooltips everywhere adds noise. Do **not** add tooltips to:
- **Standard navigation tabs** (`1. Search & Link Batches`, `2. Smart Import`, `3. Compare & Rankings`, `4. History & Sources`) — labels themselves are clear.
- **Self-explanatory form fields:** `Origin`, `Destinations`, `Departure Window Start / End`, `Target Stay (days)`, `Adults`, `Raw Content`, `Upload Local File`.
- **Primary action buttons:** `Open`, `Cancel`, `Yes, Terminate`, `Dismiss`, `Show All (N)` / `Show Top 25`, `Open URL`, `View Compare & Rankings`.
- **Standard table headers:** `Route`, `Dates`, `Airline`, `Stops`, `Duration`, `Count`.
- **Deep-link provider names:** `Google Flights`, `Skyscanner`, `KAYAK`, `Kiwi`, `Expedia`.

---

## Information Best Hidden Until Needed (Progressive Disclosure)

1. **Filesystem browser profile path** (`~/.local/share/flight-scout/data/browser_profile`) → hide behind an optional `"Storage details"` toggle inside Login Assistant.
2. **Unsupported URL parameter lists & lengthy caveats** on every single batch link → summarize per provider once at the top of the batch or collapse per row under `"Link details"`.
3. **Technical shutdown command** (`pkill -f 'uvicorn app.main:app' && ./start.sh`) → place under an expandable `"Advanced troubleshooting"` line.
4. **Full Plan Search & Login Assistant forms** once an active search exists → allow collapsing so users focus on running status and results.
5. **Formula syntax** (`price_czk + duration_hours × value_per_hour`) → show plain text (`"Lower score = better balance of price and time"`) and put the formula inside a `?` info popover.
6. **Raw `unparseable_blocks`** in Smart Import Reconciliation → show count + summary first, expanding full `<pre>` blocks on click.

---

## Suggested User Journey Simplification (Summary)

Without changing v0.101's scope, a future UX pass could streamline the end-to-end flow into three clean mental steps:
1. **Plan & Run** (compact collapsible trip card → one clean Login/Auto-Run panel with unified recovery buttons).
2. **Review & Compare** (optional 3-card Top Pick strip → clean 7–8 column tables with expandable details → existing grouped Exclusions summary).
3. **Advanced Tools** (move manual **Smart Import**, **FX Overrides**, and **Source Verification logs** cleanly together or keep Import secondary since Auto-Run is the primary workflow).

*(Reminder: No code changes were made in this task; all items above are recommendations only.)*
