/* Flight Scout Option A — Pure vanilla JS frontend.
 * SECURITY: Never uses innerHTML with untrusted data. All dynamic content is built
 * with document.createElement + textContent. Allows strictly https:// external links.
 */

(function () {
  "use strict";

  const state = {
    csrfToken: "",
    activeSearch: null,
    defaults: null,
    autoPollTimer: null,
    lastAutoActive: false,
    originalTitle: document.title,
    titleFlashTimer: null,
    lastAlertSignature: "",
    activeDesktopNotif: null,
  };

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (k === "className") node.className = v;
        else if (k === "textContent") node.textContent = v;
        else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
        else if (v !== null && v !== undefined) node.setAttribute(k, String(v));
      }
    }
    if (children) {
      for (const c of children) {
        if (c === null || c === undefined) continue;
        node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
      }
    }
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function safeHttpsUrl(url) {
    try {
      const parsed = new URL(String(url || ""));
      return parsed.protocol === "https:" ? parsed.href : null;
    } catch {
      return null;
    }
  }

  function showBanner(msg, kind = "info") {
    const box = document.getElementById("bannerArea");
    box.className = `banner-area banner-${kind}`;
    box.textContent = msg;
    box.hidden = false;
  }

  function setStatus(text) {
    document.getElementById("statusBadge").textContent = text;
  }

  function updateDesktopAlertsButton() {
    const btn = document.getElementById("enableAlertsBtn");
    if (!btn) return;
    if (!("Notification" in window)) {
      btn.textContent = "Desktop Alerts Unavailable";
      btn.disabled = true;
      return;
    }
    if (Notification.permission === "granted") {
      btn.textContent = "Desktop Alerts: Enabled";
      btn.className = "btn btn-secondary btn-sm";
    } else if (Notification.permission === "denied") {
      btn.textContent = "Desktop Alerts: Blocked in Browser";
      btn.className = "btn btn-secondary btn-sm";
    } else {
      btn.textContent = "Enable Desktop Alerts";
      btn.className = "btn btn-secondary btn-sm";
    }
  }

  async function requestDesktopPermission(showFeedback = false) {
    if (!("Notification" in window)) return;
    if (Notification.permission === "default") {
      try {
        await Notification.requestPermission();
      } catch {
        // ignore
      }
    }
    updateDesktopAlertsButton();
    if (showFeedback) {
      if (Notification.permission === "granted") {
        showBanner("Desktop notifications enabled. You will receive system popups even while browsing inside Chrome.", "ok");
      } else if (Notification.permission === "denied") {
        showBanner("Desktop notifications are blocked by your browser settings; Flight Scout will still show sticky popups, sound chimes, and flashing tab titles.", "warn");
      }
    }
  }

  function stopTitleFlash() {
    if (state.titleFlashTimer) {
      window.clearInterval(state.titleFlashTimer);
      state.titleFlashTimer = null;
    }
    document.title = state.originalTitle;
  }

  function startTitleFlash(alertTitle) {
    stopTitleFlash();
    let showAlert = true;
    document.title = alertTitle;
    state.titleFlashTimer = window.setInterval(() => {
      showAlert = !showAlert;
      document.title = showAlert ? alertTitle : state.originalTitle;
    }, 900);
  }

  function playAlertSound(kind) {
    const chk = document.getElementById("soundAlertsCheck");
    if (chk && !chk.checked) return;
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    try {
      const ctx = new Ctx();
      const notes =
        kind === "captcha" || kind === "failed"
          ? [880, 660, 523.25]
          : kind === "consent"
          ? [587.33, 880]
          : [523.25, 659.25];
      let t = ctx.currentTime + 0.02;
      for (const freq of notes) {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = kind === "captcha" ? "triangle" : "sine";
        osc.frequency.setValueAtTime(freq, t);
        gain.gain.setValueAtTime(0.001, t);
        gain.gain.exponentialRampToValueAtTime(0.16, t + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, t + 0.22);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t);
        osc.stop(t + 0.24);
        t += 0.22;
      }
      window.setTimeout(() => {
        try { ctx.close(); } catch {}
      }, 1500);
    } catch {
      // Ignore Web Audio autoplay blocks cleanly
    }
  }

  function hideStickyNotification() {
    const box = document.getElementById("stickyNotification");
    if (box) box.hidden = true;
    stopTitleFlash();
  }

  function triggerAttentionAlert(kind, title, body, tabPrefix, blockedSource = null, isActive = true) {
    const box = document.getElementById("stickyNotification");
    if (box) {
      box.className = `sticky-notify sticky-notify-${kind}`;
      document.getElementById("stickyNotifyTitle").textContent = title;
      document.getElementById("stickyNotifyBody").textContent = body;
      const canActInBrowser = isActive && (kind === "consent" || kind === "captcha");
      const contBtn = document.getElementById("stickyNotifyContinueBtn");
      const skipProvBtn = document.getElementById("stickyNotifySkipProviderBtn");
      const skipBtn = document.getElementById("stickyNotifySkipBtn");
      contBtn.hidden = !canActInBrowser;
      contBtn.textContent = kind === "captcha" ? "I Solved CAPTCHA — Continue" : "Capture & Continue";
      skipBtn.hidden = !canActInBrowser;
      if (skipProvBtn) {
        skipProvBtn.hidden = !(canActInBrowser && blockedSource);
        skipProvBtn.textContent = blockedSource ? `Skip ${blockedSource} & Continue` : "Skip Provider & Continue";
      }
      box.hidden = false;
    }

    if (kind === "captcha" || kind === "consent" || kind === "failed") {
      startTitleFlash(tabPrefix || title);
    } else {
      stopTitleFlash();
    }

    playAlertSound(kind);

    if ("Notification" in window && Notification.permission === "granted") {
      try {
        if (state.activeDesktopNotif) {
          state.activeDesktopNotif.close();
        }
        const n = new Notification(title, {
          body,
          requireInteraction: kind === "captcha" || kind === "consent" || kind === "failed",
          tag: "flight-scout-auto-run",
        });
        n.onclick = () => {
          try { window.focus(); } catch {}
          const card = document.getElementById("autoRunCard");
          if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
          n.close();
        };
        state.activeDesktopNotif = n;
      } catch {
        // ignore
      }
    }
  }

  async function apiFetch(url, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    if (options.method && options.method !== "GET") {
      headers["X-CSRF-Token"] = state.csrfToken;
    }
    const resp = await fetch(url, Object.assign({}, options, { headers }));
    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = null;
    }
    if (!resp.ok) {
      const detail = (data && data.detail) || `HTTP ${resp.status}`;
      throw new Error(detail);
    }
    return data;
  }

  function switchTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tabName);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `tab-${tabName}`);
    });
    if (tabName === "results") loadRankings();
    if (tabName === "history") loadHistoryAndFx();
  }

  function renderKpis(container, items) {
    clear(container);
    for (const [label, val] of items) {
      container.appendChild(
        el("div", { className: "kpi-box" }, [
          el("div", { className: "kpi-label", textContent: label }),
          el("div", { className: "kpi-val", textContent: String(val) }),
        ])
      );
    }
  }

  function renderSearchDetail(detail) {
    state.activeSearch = detail;
    const covCard = document.getElementById("coverageCard");
    covCard.hidden = false;
    const omitted = Math.max(0, detail.theoretical_combinations - detail.link_represented_combinations);
    renderKpis(document.getElementById("coverageStats"), [
      ["Theoretical Combinations", detail.theoretical_combinations],
      ["Link-Represented Pairs", detail.link_represented_combinations],
      ["Omitted from Batches", omitted],
      ["Manually Researched", detail.manual_researched_combinations],
      ["Total Batches", (detail.batches || []).length],
    ]);

    const container = document.getElementById("batchesContainer");
    clear(container);
    for (const batch of detail.batches || []) {
      const card = el("div", { className: "card" }, [
        el("div", { className: "link-item-header" }, [
          el("h3", { textContent: `${batch.label} — ${batch.covered_combinations} unique date pair(s)` }),
          el("button", {
            type: "button",
            className: "btn btn-secondary btn-sm",
            textContent: "Run Only This Batch",
            onClick: () => startAutoRun(detail.search_id, batch.batch_id, null),
          }),
        ]),
        el("p", { className: "hint", textContent: batch.description }),
      ]);
      for (const lnk of batch.links || []) {
        const href = safeHttpsUrl(lnk.url);
        const item = el("div", { className: "link-item" });
        const header = el("div", { className: "link-item-header" }, [
          el("div", null, [
            el("span", { className: "badge", textContent: lnk.source }),
            el("strong", { textContent: `${detail.origin} -> ${lnk.destination} | ${lnk.departure_date} -> ${lnk.return_date} (${lnk.stay_days}d)` }),
            lnk.opened_or_researched ? el("span", { className: "badge badge-ok", textContent: "Researched" }) : null,
          ]),
          el("div", { className: "actions-row" }, [
            href
              ? el("a", {
                  href,
                  target: "_blank",
                  rel: "noopener noreferrer",
                  className: "btn btn-secondary btn-sm",
                  textContent: "Open",
                  onClick: () => markResearched(lnk.link_id, true),
                })
              : el("span", { className: "badge badge-danger", textContent: "Blocked URL" }),
            el("button", {
              type: "button",
              className: "btn btn-secondary btn-sm",
              textContent: lnk.opened_or_researched ? "Undo Mark" : "Mark Researched",
              onClick: () => markResearched(lnk.link_id, !lnk.opened_or_researched),
            }),
          ]),
        ]);
        item.appendChild(header);
        item.appendChild(
          el("div", {
            className: "link-meta",
            textContent: `Supported: ${lnk.supported_params.join(", ")} | Unsupported: ${lnk.unsupported_params.join(", ")}`,
          })
        );
        item.appendChild(el("div", { className: "link-meta", textContent: lnk.caveat }));
        card.appendChild(item);
      }
      container.appendChild(card);
    }

    // Keep Import defaults synced cleanly
    document.getElementById("importOrigin").value = detail.origin;
    if (detail.destinations && detail.destinations[0]) {
      document.getElementById("importDest").value = detail.destinations[0];
    }
    document.getElementById("rankValuePerHour").value = detail.value_per_hour_czk;
  }

  async function markResearched(linkId, researched) {
    try {
      await apiFetch(`/api/links/${encodeURIComponent(linkId)}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ researched }),
      });
      if (state.activeSearch) {
        const refreshed = await apiFetch(`/api/searches/${encodeURIComponent(state.activeSearch.search_id)}`);
        renderSearchDetail(refreshed);
      }
    } catch (err) {
      showBanner(`Could not update link status: ${err.message}`, "error");
    }
  }

  function findNextUnresearchedLink() {
    if (!state.activeSearch) return null;
    for (const batch of state.activeSearch.batches || []) {
      for (const lnk of batch.links || []) {
        if (!lnk.opened_or_researched && safeHttpsUrl(lnk.url)) return { batch, lnk };
      }
    }
    return null;
  }

  function renderReconciliation(result) {
    const card = document.getElementById("reconciliationCard");
    card.hidden = false;
    const r = result.reconciliation;
    const sum = document.getElementById("reconciliationSummary");
    clear(sum);
    sum.appendChild(
      el("p", {
        textContent: `Source: ${r.source_detected} (${r.input_format}) — ${r.candidate_blocks_detected} candidate block(s) detected, ${r.parsed_offers_count} parsed, ${r.needs_review_count} need review.`,
      })
    );
    for (const w of r.warnings || []) {
      sum.appendChild(el("div", { className: "badge badge-warn", textContent: w }));
    }
    if ((r.unparseable_blocks || []).length > 0) {
      const box = el("div", { className: "review-box" }, [
        el("strong", { textContent: "Unparseable blocks preserved (never dropped):" }),
      ]);
      for (const blk of r.unparseable_blocks) {
        box.appendChild(el("pre", { textContent: blk }));
      }
      sum.appendChild(box);
    }

    const reviewArea = document.getElementById("importedOffersReview");
    clear(reviewArea);
    for (const o of result.offers || []) {
      const box = el("div", { className: o.needs_review ? "review-box" : "link-item" });
      box.appendChild(
        el("strong", {
          textContent: `${o.origin_actual || "?"} -> ${o.destination_actual || "?"} | ${o.outbound_airline} | ${o.price_original ?? "Unknown"} ${o.currency_original || ""} (${o.price_scope})`,
        })
      );
      if ((o.uncertain_fields || []).length > 0) {
        box.appendChild(
          el("div", {
            className: "link-meta",
            textContent: `Needs confirmation: ${o.uncertain_fields.join("; ")}`,
          })
        );
      }
      const scopeSel = el("select", null, [
        el("option", { value: "UNKNOWN", textContent: "UNKNOWN" }),
        el("option", { value: "TOTAL_ITINERARY", textContent: "TOTAL_ITINERARY" }),
        el("option", { value: "PER_PASSENGER", textContent: "PER_PASSENGER" }),
      ]);
      scopeSel.value = o.price_scope || "UNKNOWN";
      const outDur = el("input", { type: "number", placeholder: "Out min", value: o.outbound_duration_min ?? "" });
      const retDur = el("input", { type: "number", placeholder: "Ret min", value: o.return_duration_min ?? "" });
      const laySel = el("select", null, [
        el("option", { value: "UNKNOWN", textContent: "Layover: ?" }),
        el("option", { value: "YES", textContent: "Layover incl." }),
        el("option", { value: "NO", textContent: "Flight only" }),
      ]);
      laySel.value = o.layover_included || "UNKNOWN";
      const saveBtn = el("button", {
        type: "button",
        className: "btn btn-secondary btn-sm",
        textContent: "Confirm Fields",
        onClick: async () => {
          try {
            const payload = {
              price_scope: scopeSel.value,
              layover_included: laySel.value,
            };
            if (outDur.value) payload.outbound_duration_min = Number(outDur.value);
            if (retDur.value) payload.return_duration_min = Number(retDur.value);
            await apiFetch(`/api/offers/${encodeURIComponent(o.offer_id)}`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(payload),
            });
            showBanner("Offer fields updated and rankings recalculated.", "ok");
            saveBtn.textContent = "Saved";
          } catch (err) {
            showBanner(`Update failed: ${err.message}`, "error");
          }
        },
      });
      box.appendChild(el("div", { className: "review-controls" }, [scopeSel, outDur, retDur, laySel, saveBtn]));
      reviewArea.appendChild(box);
    }
  }

  function renderOfferTable(container, rows, extraScore = false) {
    clear(container);
    if (!rows || rows.length === 0) {
      container.appendChild(el("div", { className: "empty-state", textContent: "No eligible offers." }));
      return;
    }
    const headers = ["Route", "Dates", "Airline", "Price (Original)", "CZK", "Duration", "Scope / Source"];
    if (extraScore) headers.push("Score (CZK)");
    const table = el("table", { className: "data-table" });
    const thead = el("thead", null, [
      el("tr", null, headers.map((h) => el("th", { textContent: h }))),
    ]);
    const tbody = el("tbody");
    for (const o of rows) {
      const routeText = `${o.origin_actual || "?"} -> ${o.destination_actual || "?"}`;
      const routeCell = el("td", null, [
        document.createTextNode(routeText + " "),
        o.airport_mismatch ? el("span", { className: "badge badge-warn", textContent: "AIRPORT MISMATCH" }) : null,
      ]);
      const durText = o.total_journey_duration_min ? `${Math.floor(o.total_journey_duration_min / 60)}h ${o.total_journey_duration_min % 60}m` : "Unavailable";
      const fxInfo = o.fx_source ? ` (${o.fx_source} ${o.fx_rate_date})` : "";
      const tr = el("tr", null, [
        routeCell,
        el("td", { textContent: `${o.departure_date || "?"} -> ${o.return_date || "?"}` }),
        el("td", { textContent: `${o.outbound_airline || "Unknown"}` }),
        el("td", { textContent: o.price_original ? `${o.price_original} ${o.currency_original || ""}` : "Unavailable" }),
        el("td", { textContent: o.price_czk ? `${o.price_czk} CZK${fxInfo}` : "Unavailable" }),
        el("td", { textContent: durText }),
        el("td", { textContent: `${o.price_scope} / ${o.source_name}` }),
      ]);
      if (extraScore) tr.appendChild(el("td", { textContent: String(o.balance_score_czk ?? "Unavailable") }));
      tbody.appendChild(tr);
    }
    table.appendChild(thead);
    table.appendChild(tbody);
    container.appendChild(el("div", { className: "table-scroll" }, [table]));
  }

  async function loadRankings() {
    try {
      const vph = Number(document.getElementById("rankValuePerHour").value || 400);
      const data = await apiFetch(`/api/rankings?value_per_hour=${encodeURIComponent(vph)}`);
      const c = data.summary_counts;
      renderKpis(document.getElementById("rankingKpis"), [
        ["Total Offers", c.total_offers],
        ["Cheapest Eligible", c.cheapest_eligible],
        ["Fastest Eligible", c.fastest_eligible],
        ["Best Balance Eligible", c.balance_eligible],
        ["Per-Passenger Only", c.per_passenger_separate],
        ["Needs Review", c.needs_review],
      ]);
      renderOfferTable(document.getElementById("tableCheapest"), data.cheapest);
      renderOfferTable(document.getElementById("tableFastest"), data.fastest);
      renderOfferTable(document.getElementById("tableBalance"), data.best_balance, true);
      renderOfferTable(document.getElementById("tablePerPax"), data.per_passenger_separate);

      const exBox = document.getElementById("tableExclusions");
      clear(exBox);
      if (!data.exclusions.length) {
        exBox.appendChild(el("div", { className: "empty-state", textContent: "No excluded offers." }));
      } else {
        for (const ex of data.exclusions) {
          exBox.appendChild(
            el("div", {
              className: "link-meta",
              textContent: `${ex.route} (${ex.source_name}, ${ex.price_scope}): ${ex.reasons.join(" ")}`,
            })
          );
        }
      }
    } catch (err) {
      showBanner(`Could not load rankings: ${err.message}`, "error");
    }
  }

  async function loadHistoryAndFx() {
    try {
      const [fx, hist] = await Promise.all([apiFetch("/api/fx"), apiFetch("/api/history")]);
      const fxBox = document.getElementById("fxTable");
      clear(fxBox);
      if (!fx.length) {
        fxBox.appendChild(el("div", { className: "empty-state", textContent: "No cached FX rates yet. Click Refresh CNB/ECB Rates or add a manual rate." }));
      } else {
        const t = el("table", { className: "data-table" });
        t.appendChild(el("thead", null, [el("tr", null, ["Currency", "CZK / 1 unit", "Source", "Rate Date", "Fetched"].map((h) => el("th", { textContent: h })))]));
        const tb = el("tbody");
        for (const r of fx) {
          tb.appendChild(el("tr", null, [r.currency, r.czk_per_unit, r.source, r.rate_date, r.fetched_at].map((v) => el("td", { textContent: String(v) }))));
        }
        t.appendChild(tb);
        fxBox.appendChild(el("div", { className: "table-scroll" }, [t]));
      }

      const mBox = document.getElementById("matchesTable");
      clear(mBox);
      if (!hist.matches.length) {
        mBox.appendChild(el("div", { className: "empty-state", textContent: "No import matches recorded yet." }));
      } else {
        for (const m of hist.matches) {
          const badgeClass = m.match_type === "EXACT" ? "badge-ok" : m.match_type === "APPROXIMATE" ? "badge-warn" : "badge";
          mBox.appendChild(
            el("div", { className: "link-item" }, [
              el("span", { className: `badge ${badgeClass}`, textContent: m.match_type }),
              el("strong", { textContent: `Price Delta: ${m.price_delta_czk ?? "N/A"} CZK | Duration Delta: ${m.duration_delta_min ?? "N/A"} min` }),
              el("div", { className: "link-meta", textContent: (m.reasons || []).join(" ") }),
            ])
          );
        }
      }

      const vBox = document.getElementById("verificationsTable");
      clear(vBox);
      if (!hist.source_verifications.length) {
        vBox.appendChild(el("div", { className: "empty-state", textContent: "No real-world source verifications recorded yet." }));
      } else {
        for (const v of hist.source_verifications) {
          vBox.appendChild(
            el("div", {
              className: "link-meta",
              textContent: `${v.source_name} | ${v.capture_date} | ${v.input_format} | parsed=${v.parsed_count} | unresolved=${(v.unresolved_fields || []).join(", ") || "none"}`,
            })
          );
        }
      }
    } catch (err) {
      showBanner(`Could not load history/FX: ${err.message}`, "error");
    }
  }

  async function init() {
    try {
      const boot = await apiFetch("/api/bootstrap");
      state.csrfToken = boot.csrf_token;
      state.defaults = boot.defaults;
      document.getElementById("origin").value = boot.defaults.origin;
      document.getElementById("windowStart").value = boot.defaults.window_start;
      document.getElementById("windowEnd").value = boot.defaults.window_end;
      document.getElementById("importCaptureDate").value = new Date().toISOString().slice(0, 10);
      if (boot.searches && boot.searches.length > 0) {
        const detail = await apiFetch(`/api/searches/${encodeURIComponent(boot.searches[0].search_id)}`);
        renderSearchDetail(detail);
      }
    } catch (err) {
      showBanner(`Failed to initialize local app: ${err.message}`, "error");
    }

    setupAirportAutocomplete("origin", "originSuggestions", false);
    setupAirportAutocomplete("destinations", "destSuggestions", true);

    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.addEventListener("click", () => switchTab(b.dataset.tab));
    });
    document.getElementById("openImportFromSearchBtn").addEventListener("click", () => switchTab("import"));

    document.getElementById("searchForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const dests = document.getElementById("destinations").value.split(",").map((s) => s.trim()).filter(Boolean);
        const ages = document.getElementById("childAges").value.split(",").map((s) => s.trim()).filter(Boolean).map(Number);
        const sources = Array.from(document.querySelectorAll(".source-checks input:checked")).map((cb) => cb.value);
        const payload = {
          origin: document.getElementById("origin").value.trim(),
          destinations: dests,
          window_start: document.getElementById("windowStart").value,
          window_end: document.getElementById("windowEnd").value,
          target_stay_days: Number(document.getElementById("targetStay").value),
          stay_tolerance_days: Number(document.getElementById("stayTolerance").value),
          adults: Number(document.getElementById("adults").value),
          child_ages: ages,
          infants_lap: Number(document.getElementById("infantsLap").value),
          infants_seat: Number(document.getElementById("infantsSeat").value),
          value_per_hour_czk: Number(document.getElementById("valuePerHour").value),
          sources,
        };
        const detail = await apiFetch("/api/searches", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        renderSearchDetail(detail);
        document.getElementById("origin").value = detail.origin;
        document.getElementById("destinations").value = (detail.destinations || []).join(", ");
        setStatus("Search Plan Saved");
        showBanner(`Created ${detail.batches.length} prioritized batch(es) for ${detail.origin} → ${(detail.destinations || []).join(", ")}. Theoretical: ${detail.theoretical_combinations}, Link-represented: ${detail.link_represented_combinations}.`, "ok");
      } catch (err) {
        showBanner(`Search error: ${err.message}`, "error");
      }
    });

    document.getElementById("copyNextBatchBtn").addEventListener("click", async () => {
      const next = findNextUnresearchedLink();
      if (!next) {
        showBanner("All generated links are already marked researched.", "info");
        return;
      }
      const urls = next.batch.links.filter((l) => !l.opened_or_researched && safeHttpsUrl(l.url)).map((l) => l.url);
      await navigator.clipboard.writeText(urls.join("\n"));
      showBanner(`Copied ${urls.length} URL(s) from ${next.batch.label} to clipboard.`, "ok");
    });

    document.getElementById("openNextLinkBtn").addEventListener("click", async () => {
      const next = findNextUnresearchedLink();
      if (!next) {
        showBanner("All generated links are already marked researched.", "info");
        return;
      }
      const href = safeHttpsUrl(next.lnk.url);
      if (!href) return;
      window.open(href, "_blank", "noopener,noreferrer");
      await markResearched(next.lnk.link_id, true);
      showBanner(`Opened ${next.lnk.source}: ${next.lnk.departure_date} -> ${next.lnk.return_date}`, "info");
    });

    document.getElementById("importForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const fileInput = document.getElementById("importFile");
        let res;
        if (fileInput.files && fileInput.files.length > 0) {
          const fd = new FormData();
          fd.append("file", fileInput.files[0]);
          fd.append("input_format", document.getElementById("importFormat").value);
          fd.append("source_name", document.getElementById("importSource").value);
          fd.append("capture_date", document.getElementById("importCaptureDate").value);
          if (state.activeSearch) fd.append("search_id", state.activeSearch.search_id);
          fd.append("origin_default", document.getElementById("importOrigin").value.trim());
          if (document.getElementById("importDest").value.trim()) fd.append("destination_default", document.getElementById("importDest").value.trim());
          if (document.getElementById("importDep").value) fd.append("departure_date_default", document.getElementById("importDep").value);
          if (document.getElementById("importRet").value) fd.append("return_date_default", document.getElementById("importRet").value);
          fd.append("verification_status", document.getElementById("importVerification").value);
          fd.append("record_source_verification", String(document.getElementById("recordSourceVerification").checked));
          res = await apiFetch("/api/imports/upload", { method: "POST", body: fd });
        } else {
          const payload = {
            search_id: state.activeSearch ? state.activeSearch.search_id : null,
            raw_content: document.getElementById("importContent").value,
            input_format: document.getElementById("importFormat").value,
            source_name: document.getElementById("importSource").value,
            capture_date: document.getElementById("importCaptureDate").value,
            origin_default: document.getElementById("importOrigin").value.trim(),
            destination_default: document.getElementById("importDest").value.trim() || null,
            departure_date_default: document.getElementById("importDep").value || null,
            return_date_default: document.getElementById("importRet").value || null,
            verification_status: document.getElementById("importVerification").value,
            record_source_verification: document.getElementById("recordSourceVerification").checked,
          };
          res = await apiFetch("/api/imports", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
        }
        renderReconciliation(res);
        setStatus("Import Completed");
        showBanner(`Imported ${res.reconciliation.parsed_offers_count} offer(s) (${res.reconciliation.needs_review_count} need review).`, res.reconciliation.needs_review_count > 0 ? "warn" : "ok");
      } catch (err) {
        showBanner(`Import failed: ${err.message}`, "error");
      }
    });

    document.getElementById("refreshRankingsBtn").addEventListener("click", loadRankings);
    document.getElementById("refreshFxBtn").addEventListener("click", async () => {
      try {
        const res = await apiFetch("/api/fx/refresh", { method: "POST" });
        const msg = res.source === "UNAVAILABLE"
          ? `FX refresh failed: ${(res.warnings || []).join(" ")}`
          : `FX updated from ${res.source} (${res.count} rates cached).`;
        showBanner(msg, res.source === "UNAVAILABLE" ? "warn" : "ok");
        await loadHistoryAndFx();
      } catch (err) {
        showBanner(`FX refresh error: ${err.message}`, "error");
      }
    });
    document.getElementById("manualFxForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/api/fx/manual", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            currency: document.getElementById("manualFxCur").value.trim(),
            czk_per_unit: document.getElementById("manualFxRate").value.trim(),
          }),
        });
        showBanner("Manual FX rate saved to SQLite cache.", "ok");
        await loadHistoryAndFx();
      } catch (err) {
        showBanner(`Manual FX error: ${err.message}`, "error");
      }
    });
    // --- Visible Playwright Auto-Run controls ---
    updateDesktopAlertsButton();
    document.getElementById("enableAlertsBtn").addEventListener("click", () => requestDesktopPermission(true));
    document.getElementById("stickyNotifyCloseBtn").addEventListener("click", hideStickyNotification);
    document.getElementById("stickyNotifyJumpBtn").addEventListener("click", () => {
      switchTab("search");
      const card = document.getElementById("autoRunCard");
      if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
    });
    async function handleResumeCapture() {
      hideStickyNotification();
      try {
        const st = await apiFetch("/api/auto/resume", { method: "POST" });
        renderAutoStatus(st);
      } catch (err) {
        showBanner(`Could not resume: ${err.message}`, "error");
      }
    }

    async function handleSkipLink() {
      hideStickyNotification();
      try {
        const st = await apiFetch("/api/auto/skip", { method: "POST" });
        renderAutoStatus(st);
      } catch (err) {
        showBanner(`Could not skip: ${err.message}`, "error");
      }
    }

    async function handleSkipProvider() {
      hideStickyNotification();
      try {
        const st = await apiFetch("/api/auto/skip-provider", { method: "POST" });
        renderAutoStatus(st);
      } catch (err) {
        showBanner(`Could not skip provider: ${err.message}`, "error");
      }
    }

    function handleRestartWithoutBlocked() {
      if (!state.activeSearch) {
        showBanner("Create or load a search plan first.", "warn");
        return;
      }
      const skipList = state.lastBlockedSource ? [state.lastBlockedSource] : [];
      startAutoRun(state.activeSearch.search_id, null, null, skipList);
    }

    document.getElementById("stickyNotifyContinueBtn").addEventListener("click", handleResumeCapture);
    document.getElementById("stickyNotifySkipBtn").addEventListener("click", handleSkipLink);
    const stickySkipProvBtn = document.getElementById("stickyNotifySkipProviderBtn");
    if (stickySkipProvBtn) stickySkipProvBtn.addEventListener("click", handleSkipProvider);

    window.addEventListener("focus", () => {
      if (state.titleFlashTimer) stopTitleFlash();
    });

    document.getElementById("autoRunNextBtn").addEventListener("click", () => {
      if (!state.activeSearch) {
        showBanner("Create or load a search plan first.", "warn");
        return;
      }
      startAutoRun(state.activeSearch.search_id, null, null, []);
    });
    document.getElementById("autoResumeBtn").addEventListener("click", handleResumeCapture);
    document.getElementById("autoSkipBtn").addEventListener("click", handleSkipLink);
    const autoSkipProvBtn = document.getElementById("autoSkipProviderBtn");
    if (autoSkipProvBtn) autoSkipProvBtn.addEventListener("click", handleSkipProvider);

    document.getElementById("alertResumeBtn").addEventListener("click", handleResumeCapture);
    document.getElementById("alertSkipLinkBtn").addEventListener("click", handleSkipLink);
    document.getElementById("alertSkipProviderBtn").addEventListener("click", handleSkipProvider);
    document.getElementById("alertResumeWithoutBlockedBtn").addEventListener("click", handleRestartWithoutBlocked);

    document.getElementById("autoStopBtn").addEventListener("click", async () => {
      hideStickyNotification();
      try {
        const st = await apiFetch("/api/auto/stop", { method: "POST" });
        renderAutoStatus(st);
      } catch (err) {
        showBanner(`Could not stop: ${err.message}`, "error");
      }
    });
    document.getElementById("autoViewResultsBtn").addEventListener("click", () => switchTab("results"));

    // --- Browser Account & Login Assistant controls ---
    async function updateLoginStatus() {
      try {
        const res = await apiFetch("/api/browser/login-status");
        const statusEl = document.getElementById("loginBrowserStatusText");
        const closeBtn = document.getElementById("closeLoginBrowserBtn");
        const engineEl = document.getElementById("browserEngineHint");
        if (engineEl && res.browser) {
          engineEl.hidden = false;
          if (res.browser.is_branded) {
            engineEl.textContent = `Detected browser: ${res.browser.name} (${res.browser.path || "system"}) — Google Account & site logins supported without automated test flags.`;
          } else {
            engineEl.textContent = `Detected browser: ${res.browser.name}. Opens without test flags for login, though Google Account sign-in may still reject unbranded Chromium unless Google Chrome is installed (Google Flights searches & cookie consent work even without signing in; Skyscanner, KAYAK, Kiwi & Expedia logins work directly).`;
          }
        }
        if (!statusEl || !closeBtn) return;
        if (res.active) {
          statusEl.hidden = false;
          statusEl.textContent = `Browser Login Active (${res.url || "Opened"}) — Accept cookies / sign in, then click Close Login Browser when done.`;
          closeBtn.hidden = false;
        } else {
          statusEl.hidden = true;
          closeBtn.hidden = true;
        }
      } catch {
        // ignore
      }
    }

    async function openLoginSite(url, label) {
      try {
        await apiFetch("/api/browser/open-login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url }),
        });
        showBanner(`Opened ${label} in persistent browser. Log in once; session cookies will be saved.`, "ok");
        await updateLoginStatus();
      } catch (err) {
        showBanner(`Could not open login browser: ${err.message}`, "error");
      }
    }

    const PROVIDER_LOGIN_URLS = {
      "Google Flights": "https://www.google.com/travel/flights?hl=en",
      "Skyscanner": "https://www.skyscanner.cz",
      "KAYAK": "https://www.kayak.com",
      "Kiwi": "https://www.kiwi.com/en/",
      "Expedia": "https://www.expedia.com/Flights",
    };

    document.getElementById("openLoginAllBtn").addEventListener("click", async () => {
      const selected = Array.from(document.querySelectorAll(".source-checks input:checked"))
        .map((el) => PROVIDER_LOGIN_URLS[el.value])
        .filter(Boolean);
      const urls = selected.length ? selected : Object.values(PROVIDER_LOGIN_URLS);
      try {
        await apiFetch("/api/browser/open-login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: urls[0], urls }),
        });
        showBanner(`Opened ${urls.length} provider tab(s) in 1 browser window. Accept cookies / sign in at your own pace, then close when finished.`, "ok");
        await updateLoginStatus();
      } catch (err) {
        showBanner(`Could not open login browser: ${err.message}`, "error");
      }
    });

    document.getElementById("openLoginGoogleBtn").addEventListener("click", () =>
      openLoginSite("https://www.google.com/travel/flights?hl=en", "Google Flights")
    );
    document.getElementById("openLoginSkyscannerBtn").addEventListener("click", () =>
      openLoginSite("https://www.skyscanner.cz", "Skyscanner")
    );
    document.getElementById("openLoginKayakBtn").addEventListener("click", () =>
      openLoginSite("https://www.kayak.com", "KAYAK")
    );
    document.getElementById("openLoginKiwiBtn").addEventListener("click", () =>
      openLoginSite("https://www.kiwi.com/en/", "Kiwi")
    );
    document.getElementById("openLoginExpediaBtn").addEventListener("click", () =>
      openLoginSite("https://www.expedia.com/Flights", "Expedia")
    );

    document.getElementById("closeLoginBrowserBtn").addEventListener("click", async () => {
      try {
        await apiFetch("/api/browser/close-login", { method: "POST" });
        showBanner("Closed login browser session. Saved cookies will be used for parallel runs.", "ok");
        await updateLoginStatus();
      } catch (err) {
        showBanner(`Could not close login browser: ${err.message}`, "error");
      }
    });

    window.setInterval(updateLoginStatus, 3000);
    updateLoginStatus();

    const termBar = document.getElementById("terminateConfirmBar");
    document.getElementById("terminateAppBtn").addEventListener("click", () => {
      termBar.hidden = false;
    });
    document.getElementById("terminateConfirmCancelBtn").addEventListener("click", () => {
      termBar.hidden = true;
    });
    document.getElementById("terminateConfirmYesBtn").addEventListener("click", async () => {
      const btn = document.getElementById("terminateConfirmYesBtn");
      if (!state.csrfToken) {
        termBar.hidden = true;
        showBanner(
          "Could not reach an active session (likely a stale server process after reinstalling). Run in terminal: pkill -f 'uvicorn app.main:app' && ./start.sh",
          "warn"
        );
        return;
      }
      btn.disabled = true;
      try {
        const res = await apiFetch("/api/shutdown", { method: "POST" });
        if (state.autoPollTimer) {
          window.clearInterval(state.autoPollTimer);
          state.autoPollTimer = null;
        }
        termBar.hidden = true;
        const badge = document.getElementById("statusBadge");
        badge.textContent = "Terminated";
        badge.className = "status-pill status-stopped";
        document.getElementById("terminateAppBtn").disabled = true;
        showBanner(
          `Flight Scout server (PID ${res.pid}) is shutting down cleanly. You can close this tab now and run ./start.sh anytime to start it again.`,
          "ok"
        );
      } catch (err) {
        btn.disabled = false;
        showBanner(`Could not terminate server: ${err.message}`, "error");
      }
    });

    // Check if a background auto-run is already active on load
    apiFetch("/api/auto/status")
      .then((st) => {
        if (st && (st.active || (st.results && st.results.length > 0))) {
          renderAutoStatus(st);
          if (st.active) startAutoPolling();
        }
      })
      .catch(() => {});
  }

  function maybeNotifyTransition(st) {
    if (!st) return;
    const sig = `${st.state}|${st.active ? 1 : 0}|${st.human_reason || ""}|${st.completed_links || 0}|${st.captcha_skipped_links || 0}|${st.failed_links || 0}`;
    if (st.state === "LOADING" || st.state === "STARTING" || st.state === "IDLE") {
      if (state.lastAlertSignature && !state.lastAlertSignature.startsWith("LOADING")) {
        hideStickyNotification();
      }
      state.lastAlertSignature = sig;
      return;
    }
    if (sig === state.lastAlertSignature) return;
    state.lastAlertSignature = sig;

    const blockedSrc = st.blocked_source || (st.current_link && st.current_link.source) || null;
    if (st.state === "STOPPED_CAPTCHA") {
      triggerAttentionAlert(
        "captcha",
        st.active ? "CAPTCHA Paused — Browser Still Open" : "CAPTCHA Detected — Flight Scout Stopped",
        st.human_reason || st.message || "CAPTCHA detected. Skip this provider or solve it in Chrome.",
        "⚠ CAPTCHA PAUSED — Flight Scout",
        blockedSrc,
        Boolean(st.active)
      );
    } else if (st.state === "WAITING_FOR_HUMAN") {
      triggerAttentionAlert(
        "consent",
        "Action Needed in Chrome Window",
        st.human_reason || st.message || "Please accept cookies or finish action in Chrome, then click Capture & Continue.",
        "🍪 ACTION NEEDED — Flight Scout",
        blockedSrc,
        Boolean(st.active)
      );
    } else if (st.state === "COMPLETED" && state.lastAutoActive) {
      triggerAttentionAlert(
        "completed",
        "Auto-Run Finished",
        st.message || `Imported ${st.total_offers_imported || 0} offer(s).`,
        state.originalTitle,
        null,
        false
      );
    } else if (st.state === "FAILED") {
      triggerAttentionAlert(
        "failed",
        "Auto-Run Error",
        st.message || "Browser runner failed.",
        "⚠ ERROR — Flight Scout",
        null,
        false
      );
    }
  }

  function renderAutoStatus(st) {
    const card = document.getElementById("autoRunCard");
    if (!st) return;
    card.hidden = false;
    const badge = document.getElementById("autoRunStateBadge");
    badge.textContent = st.state;
    badge.className = "badge " + (
      st.state === "WAITING_FOR_HUMAN" ? "badge-warn" :
      st.state === "COMPLETED" ? "badge-ok" :
      (st.state === "FAILED" || st.state === "STOPPED_CAPTCHA") ? "badge-danger" : ""
    );

    const blockedSrc = st.blocked_source || (st.current_link && st.current_link.source) || (
      (st.results || []).slice().reverse().find((r) => r.status === "CAPTCHA_STOPPED")?.source
    ) || null;
    if (blockedSrc) state.lastBlockedSource = blockedSrc;

    document.getElementById("autoRunMessage").textContent = st.message || "";
    setStatus(
      st.state === "STOPPED_CAPTCHA" && st.active ? "Paused (CAPTCHA)" :
      st.active ? `Auto-Run: ${st.state}` :
      st.state === "STOPPED_CAPTCHA" ? "Stopped (CAPTCHA)" :
      "Ready (Localhost Only)"
    );

    const alertBox = document.getElementById("autoRunAlert");
    const alertTitle = document.getElementById("autoRunAlertTitle");
    const isHumanPause = st.state === "WAITING_FOR_HUMAN" || st.state === "STOPPED_CAPTCHA";
    if (isHumanPause && (st.human_reason || st.message)) {
      alertBox.hidden = false;
      alertBox.className = st.state === "STOPPED_CAPTCHA" ? "review-box review-box-danger" : "review-box";
      alertTitle.textContent =
        st.state === "STOPPED_CAPTCHA"
          ? (st.active ? "CAPTCHA Detected — Paused (Chrome is Still Open)" : "CAPTCHA / Bot Block Detected — Automation Stopped")
          : "Action needed in the browser window";
      document.getElementById("autoRunAlertReason").textContent = st.human_reason || st.message;

      const alertResumeBtn = document.getElementById("alertResumeBtn");
      const alertSkipProvBtn = document.getElementById("alertSkipProviderBtn");
      const alertSkipLinkBtn = document.getElementById("alertSkipLinkBtn");
      const alertRestartBtn = document.getElementById("alertResumeWithoutBlockedBtn");
      alertResumeBtn.hidden = !st.active;
      alertResumeBtn.textContent = st.state === "STOPPED_CAPTCHA" ? "I Solved CAPTCHA — Continue" : "Capture & Continue";
      alertSkipProvBtn.hidden = !(st.active && blockedSrc);
      alertSkipProvBtn.textContent = blockedSrc ? `Skip ${blockedSrc} & Continue Others` : "Skip Provider & Continue";
      alertSkipLinkBtn.hidden = !st.active;
      alertRestartBtn.hidden = st.active || st.state !== "STOPPED_CAPTCHA";
      alertRestartBtn.textContent = blockedSrc ? `Skip ${blockedSrc} & Run Remaining Links` : "Skip Blocked & Run Remaining Links";
    } else {
      alertBox.hidden = true;
    }

    const doneCount = (st.completed_links || 0) + (st.skipped_links || 0) + (st.failed_links || 0);
    const pct = st.total_links > 0 ? Math.min(100, Math.round((doneCount / st.total_links) * 100)) : 0;
    document.getElementById("autoRunProgressBar").style.width = `${pct}%`;

    renderKpis(document.getElementById("autoRunStats"), [
      ["Progress (All Batches)", `${doneCount} / ${st.total_links || 0}`],
      ["Offers Imported", st.total_offers_imported || 0],
      ["CAPTCHA Stops / Skips", st.captcha_skipped_links || 0],
      ["Other Skip / Failed", `${Math.max(0, (st.skipped_links || 0) - (st.captcha_skipped_links || 0))} / ${st.failed_links || 0}`],
    ]);

    const resumeBtn = document.getElementById("autoResumeBtn");
    const skipProvBtn = document.getElementById("autoSkipProviderBtn");
    resumeBtn.hidden = !(st.active && isHumanPause);
    resumeBtn.textContent = st.state === "STOPPED_CAPTCHA" ? "I Solved CAPTCHA — Continue" : "Capture & Continue";
    if (skipProvBtn) {
      skipProvBtn.hidden = !(st.active && isHumanPause && blockedSrc);
      skipProvBtn.textContent = blockedSrc ? `Skip ${blockedSrc} & Continue` : "Skip Provider & Continue";
    }
    document.getElementById("autoSkipBtn").hidden = !st.active;
    document.getElementById("autoStopBtn").hidden = !st.active;
    document.getElementById("autoViewResultsBtn").hidden = st.active || (st.total_offers_imported || 0) === 0;

    maybeNotifyTransition(st);

    const resArea = document.getElementById("autoRunResults");
    clear(resArea);
    if (st.results && st.results.length > 0) {
      const tbl = el("table", { className: "data-table" }, [
        el("thead", null, [
          el("tr", null, [
            el("th", { textContent: "Source" }),
            el("th", { textContent: "Route / Dates" }),
            el("th", { textContent: "Status" }),
            el("th", { textContent: "Offers" }),
            el("th", { textContent: "Notes" }),
          ]),
        ]),
      ]);
      const tbody = el("tbody");
      for (const r of st.results) {
        tbody.appendChild(
          el("tr", null, [
            el("td", { textContent: r.source || "" }),
            el("td", { textContent: `${r.route || ""} ${r.dates || ""}`.trim() }),
            el("td", { textContent: r.status || "" }),
            el("td", { textContent: String(r.offers_parsed ?? 0) }),
            el("td", { textContent: r.reason || (r.needs_review ? `${r.needs_review} need review` : "OK") }),
          ])
        );
      }
      tbl.appendChild(tbody);
      resArea.appendChild(el("div", { className: "table-scroll" }, [tbl]));
    }
  }

  function startAutoPolling() {
    if (state.autoPollTimer) return;
    state.autoPollTimer = window.setInterval(async () => {
      try {
        const st = await apiFetch("/api/auto/status");
        renderAutoStatus(st);
        if (!st.active) {
          window.clearInterval(state.autoPollTimer);
          state.autoPollTimer = null;
          if (state.lastAutoActive && state.activeSearch) {
            const refreshed = await apiFetch(`/api/searches/${encodeURIComponent(state.activeSearch.search_id)}`);
            renderSearchDetail(refreshed);
          }
          if (st.state === "STOPPED_CAPTCHA") {
            showBanner(st.message || "CAPTCHA detected — Auto-Run stopped immediately.", "error");
          } else if (st.state === "COMPLETED") {
            showBanner(
              `Auto-Run finished: imported ${st.total_offers_imported} offer(s), CAPTCHA count: ${st.captcha_skipped_links || 0}. Click 'View Compare & Rankings'.`,
              "ok"
            );
          } else if (st.state === "FAILED") {
            showBanner(st.message || "Auto-Run failed.", "error");
          }
        }
        state.lastAutoActive = Boolean(st.active);
      } catch {
        // Ignore transient poll errors while server shuts down
      }
    }, 1000);
  }

  function setupAirportAutocomplete(inputId, listId, multiComma) {
    const input = document.getElementById(inputId);
    const list = document.getElementById(listId);
    if (!input || !list) return;
    let timer = null;

    function getActiveToken() {
      const val = input.value || "";
      if (!multiComma) return val.trim();
      const parts = val.split(",");
      return parts[parts.length - 1].trim();
    }

    function applyChoice(iata) {
      if (!multiComma) {
        input.value = iata;
      } else {
        const parts = (input.value || "").split(",").map((s) => s.trim()).filter(Boolean);
        if (parts.length === 0) {
          input.value = iata;
        } else {
          // Replace the last token being typed
          const rawEndsWithComma = (input.value || "").trim().endsWith(",");
          if (rawEndsWithComma) parts.push(iata);
          else parts[parts.length - 1] = iata;
          // Deduplicate while keeping order
          const seen = new Set();
          const uniq = [];
          for (const p of parts) {
            const key = p.toUpperCase();
            if (!seen.has(key)) {
              seen.add(key);
              uniq.push(p);
            }
          }
          input.value = uniq.join(", ");
        }
      }
      list.hidden = true;
      clear(list);
    }

    async function fetchSuggestions() {
      const token = getActiveToken();
      try {
        const data = await apiFetch(`/api/airports?q=${encodeURIComponent(token)}&limit=8`);
        const rows = (data && data.results) || [];
        clear(list);
        if (!rows.length) {
          list.hidden = true;
          return;
        }
        for (const r of rows) {
          const btn = el("button", {
            type: "button",
            className: "suggestion-item",
            role: "option",
            onMouseDown: (ev) => {
              ev.preventDefault();
              applyChoice(r.iata);
            },
          }, [
            el("span", { className: "suggestion-primary", textContent: `${r.iata} — ${r.city}, ${r.country}` }),
            el("span", { className: "suggestion-sub", textContent: r.airport_name }),
          ]);
          list.appendChild(btn);
        }
        list.hidden = false;
      } catch {
        list.hidden = true;
      }
    }

    input.addEventListener("input", () => {
      if (timer) window.clearTimeout(timer);
      timer = window.setTimeout(fetchSuggestions, 120);
    });
    input.addEventListener("focus", fetchSuggestions);
    input.addEventListener("blur", () => {
      window.setTimeout(() => { list.hidden = true; }, 160);
    });
  }

  async function startAutoRun(searchId, batchId, maxLinks, skipSources = []) {
    try {
      await requestDesktopPermission(false);
      hideStickyNotification();
      state.lastAlertSignature = "";
      const pacingEl = document.getElementById("autoRunPacing");
      const pacingMode = pacingEl ? pacingEl.value : "slow";
      const stopChk = document.getElementById("stopOnCaptchaCheck");
      const stopOnCaptcha = stopChk ? Boolean(stopChk.checked) : true;
      const payload = {
        search_id: searchId,
        run_all_batches: !batchId,
        pacing_mode: pacingMode,
        stop_on_captcha: stopOnCaptcha,
      };
      if (batchId) payload.batch_id = batchId;
      if (maxLinks) payload.max_links = maxLinks;
      if (skipSources && skipSources.length > 0) payload.skip_sources = skipSources;
      const st = await apiFetch("/api/auto/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      state.lastAutoActive = true;
      renderAutoStatus(st);
      startAutoPolling();
      const skipNote = skipSources && skipSources.length ? `, skipping ${skipSources.join(", ")}` : "";
      showBanner(
        `Visible browser started across ${st.total_links} link(s) with slow per-site pacing (${Math.round(st.delay_min_s || 90)}–${Math.round(st.delay_max_s || 180)}s/provider${stopOnCaptcha ? ", pauses on CAPTCHA" : ""}${skipNote}).`,
        "info"
      );
    } catch (err) {
      showBanner(`Auto-Run could not start: ${err.message}`, "error");
    }
  }

  init();
})();
