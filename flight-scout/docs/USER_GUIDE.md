# Flight Scout — End-User Guide (`v0.110`)

Welcome to **Flight Scout**. This guide explains how to plan a trip, collect flight prices in your visible browser, compare options fairly in **CZK**, and understand warnings—in plain English, with no technical background required.

Flight Scout runs privately on your own computer (`http://127.0.0.1:8000`). No paid API keys are needed, and Flight Scout never tries to sneak past "I am not a robot" checks (CAPTCHAs).

> **Screenshot note:** The screenshots below are **real, verified captures from Flight Scout `v0.103`** (see [`images/README.md`](images/README.md)). `v0.110` adds **Tab 5 (Data Explorer)**, **AI Decision Assistant**, **Shareable HTML Export**, US airline recognition, price/export formatting fixes, and compact PDF printing. States that cannot be safely triggered in automated checks (such as live CAPTCHA pauses) are explicitly marked **Not yet captured**.

---

## Quick Overview: The 5 Tabs

1. **1. Search & Link Batches** — Describe your trip, sign into flight websites once (optional), and run or open generated search links.
2. **2. Smart Import** — Paste copied flight results or upload a saved file manually.
3. **3. Compare & Rankings** — Compare **Cheapest**, **Fastest**, **Best Balance**, and **Per-Passenger** offers fairly in CZK, generate a copy-ready **AI Decision Prompt**, or download a **Shareable HTML Report**.
4. **4. History & Sources** — Refresh exchange rates, check how prices changed between separate runs, and review past import logs.
5. **5. Data Explorer** — Read-only browser across all stored offers with filters, KPIs, and Parsed ↔ Sanitized Raw inspection.

---

## Top Header & Safe Shutdown

At the top of every tab you see:
- **Version Badge (`v0.110`)** identifies the version currently running.
- **Status Badge** (`Ready (Localhost Only)`, `Auto-Run: LOADING`, etc.) shows what Flight Scout is doing right now.
- **Terminate Flight Scout (red button)** asks for confirmation before safely closing Flight Scout and any open automated browser.

Always use **Terminate Flight Scout → Yes, Terminate** when you finish for the day so your saved flights and logs close cleanly.

---

## Tab 1 — Search & Link Batches

![Flight Scout v0.103 Search and Link Batches screen](images/01-search-v0103.png)

### Step 1: Plan Your Round-Trip Search
1. **Origin** — Type your departure city or 3-letter airport code (for example, `Prague` or `PRG`).
2. **Destinations (1–3)** — Enter up to three cities or codes separated by commas (for example, `LAS, SIN` or `IST`).
   - *Tip for Adana / Mersin travelers:* Flight Scout recommends **`COV` (Çukurova International Airport)** as the primary airport and warns that former **`ADA` (Şakirpaşa)** is closed.
3. **Departure Window Start / End** — The earliest and latest dates you are willing to depart.
4. **Target Stay (days) & Stay Tolerance (± days)** — Example: Target `7` with Tolerance `2` checks trips from 5 to 9 days long.
5. **Travelers** — Enter **Adults**, **Children Ages** (comma-separated, ages 2–17), **Infants on lap** (left box), and **Infants in seat** (right box).
6. **Value per Hour (CZK)** — How much one hour of saved travel time is worth to you (used for **Best Balance**). Higher values favor faster flights.
7. **Deep-Link Sources** — Check the websites you want (**Google Flights**, **Skyscanner**, **KAYAK**, **Kiwi**, **Expedia**). *(In `v0.104`, **Kiwi** starts unchecked by default because recent live captures returned no offers—you can still check it manually anytime.)*
8. Click **Generate Prioritized Search Batches**.

### Step 2: Optional Login Assistant (Recommended Before Auto-Run)
If you want to accept cookie banners or sign into Google once so you are not asked repeatedly:
1. Click **Open Checked Providers (Separate Tabs in 1 Window)**.
2. A normal browser window opens. Accept cookie prompts or sign in calmly.
3. Click **Close Login Browser** before starting Auto-Run.

> **Important:** Never try to sign into a Google Account inside an automated Auto-Run window—Google blocks sign-ins started there. Always use the **Login Assistant** first.

### Step 3: Check Coverage & Start Collecting Flights
The **Coverage Summary (Strictly Honest)** shows:
- **Theoretical Combinations:** Every possible date pair in your window.
- **Link-Represented Pairs:** The prioritized subset turned into links (so runs stay manageable).
- **Omitted from Batches:** Valid date pairs not sampled in this batch.
- **Manually Researched:** Links already opened or completed.

Choose **Pace per site** (keep **Slow Human Pace: 90–180s / site** recommended for fewer bot checks), keep **Stop immediately on CAPTCHA** checked, and optionally toggle **Sound alerts** and **Desktop Alerts**. Then click **Auto-Run All Pending Links** (or **Run Only This Batch** on a single card).

![Flight Scout v0.103 Auto-Run active loading state on a multi-destination family search](images/05-autorun-loading-v0103.png)

### What Happens If a Website Shows Cookies or a CAPTCHA?
> *Screenshot:* **Not yet captured** (`TODO: images/06-captcha-pause-v0103.png` — CAPTCHAs are never triggered artificially).

When a site pauses for a cookie banner or bot verification, Flight Scout freezes the run, keeps Chrome open, and shows recovery buttons:
- **I Solved CAPTCHA — Continue** / **Capture & Continue** — After completing the check in the open Chrome window, click this to resume.
- **Skip [Site] & Continue Others** — Skips remaining links for that blocked website so the other websites keep running.
- **Skip This Link** — Skips only the current date link.
- **Stop Browser** — Stops the run while keeping every offer already saved.

---

## Tab 2 — Smart Import (Manual Paste or File Upload)

![Flight Scout v0.103 Smart Import screen](images/02-smart-import-v0103.png)

Use Tab 2 when you want to add flights without Auto-Run:
1. Leave **Source Hint** and **Input Format** on `Auto-detect` (or choose manually).
2. Confirm **Capture Date** and **Data Origin Classification** (default `User Manual Paste`).
3. Optionally enter **Default Origin / Dest** and **Default Depart / Return** if the copied text omits them. *(Known minor layout issue: the `Default Depart / Return` date boxes appear slightly narrow on some screens.)*
4. Paste flight text (separate multiple offers with a blank line or `---`) **or** upload a `.txt`, `.html`, `.csv`, or `.json` file (max `2 MiB`).
5. Click **Parse & Import Offers**.

> *Reconciliation screenshot:* **Not yet captured** (`TODO: images/08-import-reconciliation-review-v0103.png`).

After importing, **Import Reconciliation** lists every parsed offer and any text block that could not be understood. If a row says it needs confirmation, verify:
- **Price scope:** `TOTAL_ITINERARY` (whole family/trip) vs `PER_PASSENGER` (one traveler only) vs `UNKNOWN`.
- **Outbound / Return durations (minutes)** and whether **layovers are included**.
- Click **Confirm Fields** to save your correction and refresh rankings.

---

## Tab 3 — Compare & Rankings

![Flight Scout v0.103 Compare and Rankings screen](images/03-compare-rankings-v0103.png)

By default, Tab 3 isolates comparisons to **one saved search and passenger mix** so different trips or family sizes never mix.

### The Four Tables
1. **Cheapest (`TOTAL_ITINERARY in CZK`):** Lowest verified total trip price converted to CZK (must have a confirmed total-trip scope, valid currency, and non-`Unverified` quality; **durations are optional** for Cheapest).
2. **Fastest (`Verified Total Duration incl. Layovers`):** Shortest round-trip flight **only** when total price scope, currency, quality, and **both outbound and return durations** are verified.
   - *Why might Fastest show `0`?* Since `v0.103`, Flight Scout refuses to put **per-person** fares or **single-leg** durations into Fastest. Seeing `0` means no complete, verified total-itinerary offer had both leg durations yet—check **Per-Passenger Offers** and **Exclusions Explained** below.
3. **Best Balance:** Ranks flights by `price_czk + (duration_hours × CZK/hour)`. Lower score = better balance of cost and time.
4. **Per-Passenger Offers (Shown Separately):** Displays per-person fares clearly without guessing a total family price (since child/infant taxes differ by airline).

### Reading Badges, Durations & Price History
- **`Verified` / `Partial` / `Unverified`:** Indicates how completely the offer parsed.
- **`AIRPORT MISMATCH`:** Warns when a site returned a nearby airport instead of the one you requested (for example, `SAW` instead of `IST`).
- **`×N`:** Shows how many duplicate captures were collapsed into one row (your full history is still saved).
- **Duration labels:**
  - `Total journey: 5h 30m` — Both outbound and return legs verified (with layovers).
  - `1h 15m (Outbound only)` or `1h 15m (Return only)` — Only one leg was clearly verified; the other leg is not guessed.
  - `Unavailable` — Duration could not be verified.
- **`No comparable price history`:** Shown unless Flight Scout finds a matching earlier flight from a **separate run**, with the same provider, airports, passengers, dates, stops, airlines/flight numbers, price scope, and compatible timing.

> *Populated exclusions screenshot:* **Not yet captured** (`TODO: images/09-exclusions-explained-populated-v0103.png`).

Scroll to **Exclusions Explained** to see a grouped summary explaining why any offer was left out of **Cheapest**, **Fastest**, or **Best Balance**.

---

## Tab 4 — History & Sources

![Flight Scout v0.103 History and Sources screen (fresh database state)](images/04-history-fx-v0103.png)

> *Populated FX & history screenshot:* **Not yet captured** (`TODO: images/07-fx-and-history-populated-v0103.png`).

1. **FX Rates:** Click **Refresh CNB/ECB Rates** whenever you import prices in foreign currencies (`EUR`, `USD`, `GBP`, etc.). Flight Scout fetches free official rates from the Czech National Bank (or European Central Bank fallback) and saves them locally. You can also enter a **Manual Rate** if needed.
2. **Comparable Itinerary Matches:** Shows when a later import matched an earlier flight, separating **ticket price changes** from **exchange-rate movements**.
3. **Real-World Source Verifications:** Logs parser checks for opted-in real browser captures.

---

## Tab 5 — Data Explorer (Read-Only)

Use **Tab 5** to inspect every saved offer without changing your database:
- Filter by search, passenger mix, provider, quality level, price scope, review flag, CZK range, or keyword.
- Click any row to compare **Parsed Fields** side-by-side with its **Sanitized Raw Excerpt** (useful when checking unusual prices or carrier names).

---

## Quick Troubleshooting

- **Foreign prices show `Missing CZK conversion`:** Open **Tab 4** and click **Refresh CNB/ECB Rates**, then check **Tab 3** again.
- **No results from Kiwi / lots of reviews from Expedia & KAYAK:** Travel sites frequently change page layouts; check **Import Reconciliation** or open the search link directly to double-check fares before booking.
- **Google refuses sign-in inside Auto-Run:** Close Auto-Run, use **Login Assistant** on Tab 1 to sign in normally, close the login window, then re-run.
- **Printing / Saving a comparison as PDF:** Press `Ctrl+P` on Tab 3—Flight Scout automatically switches to a compact print layout hiding menus, action buttons, and expanded raw exclusion rows (`v0.110`).
- **Existing old offers after an upgrade:** Flight Scout never alters or deletes previously saved SQLite rows; run a fresh search to capture offers with newer parser fixes.
