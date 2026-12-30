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
    rankingsExpanded: {},
    selectedRankSearchId: "",
    autoActionPending: false,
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

  const DESKTOP_ALERTS_KEY = "flight_scout_desktop_alerts_enabled";

  function isDesktopAlertsEnabled() {
    try {
      const saved = window.localStorage.getItem(DESKTOP_ALERTS_KEY);
      if (saved === "false") return false;
      if (saved === "true") return true;
    } catch {
      // ignore storage errors
    }
    return true;
  }

  function setDesktopAlertsEnabled(enabled) {
    try {
      window.localStorage.setItem(DESKTOP_ALERTS_KEY, enabled ? "true" : "false");
    } catch {
      // ignore storage errors
    }
  }

  function updateDesktopAlertsButton() {
    const btn = document.getElementById("enableAlertsBtn");
    if (!btn) return;
    if (!("Notification" in window)) {
      btn.textContent = "Desktop Alerts Unavailable";
      btn.disabled = true;
      return;
    }
    btn.disabled = false;
    if (Notification.permission === "granted") {
      const on = isDesktopAlertsEnabled();
      btn.textContent = on ? "Desktop Alerts: Enabled" : "Desktop Alerts: Disabled";
      btn.className = on ? "btn btn-secondary btn-sm" : "btn btn-secondary btn-sm";
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      btn.title = on
        ? "Click to mute Flight Scout desktop popup notifications (browser permission remains granted)."
        : "Click to re-enable Flight Scout desktop popup notifications.";
    } else if (Notification.permission === "denied") {
      btn.textContent = "Desktop Alerts: Blocked in Browser";
      btn.className = "btn btn-secondary btn-sm";
      btn.setAttribute("aria-pressed", "false");
      btn.title = "Blocked in browser site settings. Click for instructions.";
    } else {
      btn.textContent = "Enable Desktop Alerts";
      btn.className = "btn btn-secondary btn-sm";
      btn.setAttribute("aria-pressed", "false");
      btn.title = "Request browser notification permission for Flight Scout alerts.";
    }
  }

  async function toggleDesktopAlerts() {
    if (!("Notification" in window)) return;
    if (Notification.permission === "granted") {
      const next = !isDesktopAlertsEnabled();
      setDesktopAlertsEnabled(next);
      updateDesktopAlertsButton();
      if (next) {
        showBanner("Desktop Alerts enabled for Flight Scout.", "ok");
      } else {
        showBanner("Desktop Alerts disabled for Flight Scout (muted in this app; browser permission remains granted). Sticky popups and sound alerts remain separate.", "info");
      }
      return;
    }
    if (Notification.permission === "denied") {
      updateDesktopAlertsButton();
      showBanner("Desktop notifications are blocked in your browser site settings. Allow notifications for localhost in Chrome site settings to enable them.", "warn");
      return;
    }
    try {
      await Notification.requestPermission();
    } catch {
      // ignore
    }
    if (Notification.permission === "granted") {
      setDesktopAlertsEnabled(true);
      showBanner("Desktop notifications enabled. You can click the button again anytime to mute them.", "ok");
    } else if (Notification.permission === "denied") {
      showBanner("Desktop notifications are blocked by your browser settings; Flight Scout will still show sticky popups, sound chimes, and flashing tab titles.", "warn");
    }
    updateDesktopAlertsButton();
  }

  function updateAirportGuidanceNote() {
    const note = document.getElementById("airportGuidanceNote");
    if (!note) return;
    const orig = (document.getElementById("origin")?.value || "").trim();
    const dest = (document.getElementById("destinations")?.value || "").trim();
    const combined = `${orig} ${dest}`.toLowerCase();
    const hitAdana = /\b(ada|cov)\b/.test(combined) || combined.includes("adana") || combined.includes("cukurova") || combined.includes("çukurova");
    if (hitAdana) {
      note.textContent = "Adana flights may use Çukurova International Airport (COV). Verify the selected airport before starting the search.";
      note.hidden = false;
    } else {
      note.textContent = "";
      note.hidden = true;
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

    if ("Notification" in window && isDesktopAlertsEnabled() && Notification.permission === "granted") {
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
    if (tabName === "explorer") loadExplorer(false);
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
    if (detail.value_per_hour_czk != null && Number.isFinite(Number(detail.value_per_hour_czk))) {
      document.getElementById("rankValuePerHour").value = detail.value_per_hour_czk;
    }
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
      const qLevel = o.quality_level || (o.needs_review ? "UNVERIFIED" : "VERIFIED");
      const qBadgeClass = qLevel === "VERIFIED" ? "badge-ok" : qLevel === "PARTIALLY_VERIFIED" ? "badge" : "badge-warn";
      const qLabel = qLevel === "VERIFIED" ? "Verified" : qLevel === "PARTIALLY_VERIFIED" ? "Partial" : "Unverified";
      box.appendChild(
        el("div", null, [
          el("span", { className: `badge ${qBadgeClass}`, textContent: qLabel }),
          el("strong", {
            textContent: `${o.origin_actual || "?"} -> ${o.destination_actual || "?"} | ${o.outbound_airline} | ${o.price_original ?? "Unknown"} ${o.currency_original || ""} (${o.price_scope})`,
          }),
        ])
      );
      if ((o.quality_reasons || []).length > 0) {
        box.appendChild(
          el("div", {
            className: "link-meta",
            textContent: `Quality notes: ${o.quality_reasons.join("; ")}`,
          })
        );
      }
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

  function formatStops(outStops, retStops) {
    const fmt = (v) => (v === 0 ? "Direct" : v != null ? `${v} stop` : "?");
    if (outStops == null && retStops == null) return "—";
    if (retStops == null) return fmt(outStops);
    return `${fmt(outStops)} / ${fmt(retStops)}`;
  }

  function formatPaxShort(sig) {
    if (!sig || sig === "Unknown") return "Unknown";
    return sig;
  }

  function formatScoreCzk(score) {
    if (score == null || Number.isNaN(Number(score))) return "Unavailable";
    return Math.round(Number(score)).toLocaleString("en-US");
  }

  function renderOfferTable(container, rows, extraScore = false, tableKey = "default") {
    clear(container);
    if (!rows || rows.length === 0) {
      container.appendChild(el("div", { className: "empty-state", textContent: "No eligible offers." }));
      return;
    }
    const LIMIT = 25;
    const isExpanded = Boolean(state.rankingsExpanded[tableKey]);
    const visibleRows = isExpanded ? rows : rows.slice(0, LIMIT);

    const headers = [
      "Route",
      "Dates",
      "Airline",
      "Pax",
      "Stops",
      "Price (Original)",
      "CZK / History",
      "Duration",
      "Quality / Scope",
      "Source / Captured",
    ];
    if (extraScore) headers.push("Score (CZK)");
    headers.push("URL");

    const table = el("table", { className: "data-table table-compact" });
    const thead = el("thead", null, [
      el("tr", null, headers.map((h) => el("th", { textContent: h }))),
    ]);
    const tbody = el("tbody");
    for (const o of visibleRows) {
      const routeText = `${o.origin_actual || "?"} → ${o.destination_actual || "?"}`;
      const routeChildren = [document.createTextNode(routeText)];
      if (o.airport_mismatch) {
        routeChildren.push(document.createTextNode(" "));
        routeChildren.push(el("span", {
          className: "badge badge-warn",
          title: o.airport_mismatch_reason || "Airport mismatch detected",
          textContent: "AIRPORT MISMATCH",
        }));
      }
      const routeCell = el("td", { className: "nowrap-cell" }, routeChildren);
      const datesCell = el("td", {
        className: "nowrap-cell",
        textContent: `${o.departure_date || "?"} → ${o.return_date || "?"}`,
      });
      const fmtMin = (m) => `${Math.floor(m / 60)}h ${m % 60}m`;
      const outMin = Number(o.outbound_duration_min);
      const retMin = Number(o.return_duration_min);
      const totMin = Number(o.total_journey_duration_min);
      let durText = "Unavailable";
      let durSub = "";
      if (outMin > 0 && retMin > 0 && totMin > 0) {
        durText = fmtMin(totMin);
      } else if (outMin > 0 && !(retMin > 0)) {
        durText = `${fmtMin(outMin)} (Outbound only)`;
      } else if (retMin > 0 && !(outMin > 0)) {
        durText = `${fmtMin(retMin)} (Return only)`;
      } else if (totMin > 0) {
        durText = fmtMin(totMin);
        durSub = "Leg breakdown unavailable";
      }
      const fxInfo = o.fx_source ? ` (${o.fx_source} ${o.fx_rate_date})` : "";

      const hist = o.price_history || {};
      const histClass = hist.direction === "down" ? "hist-down" : hist.direction === "up" ? "hist-up" : "hist-none";
      const histText = hist.has_history ? (hist.note || "History available") : (hist.note || "No comparable price history");
      const czkCell = el("td", null, [
        document.createTextNode(o.price_czk ? `${Math.round(Number(o.price_czk)).toLocaleString("en-US")} CZK${fxInfo}` : "Unavailable"),
        el("span", {
          className: `table-submeta ${histClass}`,
          title: hist.price_change_note || hist.previous_search_label || "",
          textContent: histText,
        }),
      ]);

      const qLevel = o.quality_level || (o.needs_review ? "UNVERIFIED" : "VERIFIED");
      const qBadgeClass = qLevel === "VERIFIED" ? "badge-ok" : qLevel === "PARTIALLY_VERIFIED" ? "badge" : "badge-warn";
      const qLabel = qLevel === "VERIFIED" ? "Verified" : qLevel === "PARTIALLY_VERIFIED" ? "Partial" : "Unverified";
      const qReasonsTitle = (o.quality_reasons || []).join("; ") || "All key fields verified";
      const dupBadge = o.duplicate_count && o.duplicate_count > 1
        ? el("span", { className: "badge", title: `${o.duplicate_count} identical captures collapsed in ranking view (raw history preserved)`, textContent: `×${o.duplicate_count}` })
        : null;
      const qualityCell = el("td", null, [
        el("span", { className: `badge ${qBadgeClass}`, title: qReasonsTitle, textContent: qLabel }),
        dupBadge,
        el("span", { className: "table-submeta", textContent: o.price_scope || "UNKNOWN" }),
      ]);

      const capDate = o.capture_date || (o.imported_at ? String(o.imported_at).slice(0, 10) : "—");
      const searchMeta = o.search_label || o.search_id || "Manual import";
      const sourceCell = el("td", null, [
        document.createTextNode(o.source_name || "Unknown"),
        el("span", { className: "table-submeta", title: searchMeta, textContent: `Captured ${capDate}` }),
      ]);

      const safeUrl = safeHttpsUrl(o.source_url);
      const urlType = o.source_url_type || (safeUrl ? "SEARCH_URL" : "NONE");
      const urlTypeLabel = urlType === "DIRECT_URL" ? "Offer Link" : urlType === "SEARCH_URL" ? "Search Link" : "Unavailable";
      const urlCell = el("td", { className: "nowrap-cell" }, [
        safeUrl
          ? el("a", {
              className: "url-link",
              href: safeUrl,
              target: "_blank",
              rel: "noopener noreferrer",
              title: urlTypeLabel,
              textContent: urlTypeLabel,
            })
          : el("span", { className: "table-submeta", textContent: "Unavailable" }),
      ]);

      const airlineNodes = [document.createTextNode(`${o.outbound_airline || "Unknown"}`)];
      if (o.outbound_times_display) {
        airlineNodes.push(el("span", { className: "table-submeta", textContent: `Out: ${o.outbound_times_display}` }));
      }
      if (o.return_times_display) {
        airlineNodes.push(el("span", { className: "table-submeta", textContent: `Ret: ${o.return_times_display}` }));
      }
      const fnList = [].concat(o.outbound_flight_numbers || [], o.return_flight_numbers || []).filter(Boolean);
      if (fnList.length > 0) {
        airlineNodes.push(el("span", { className: "table-submeta", textContent: fnList.join(" · ") }));
      }
      const airlineCell = el("td", null, airlineNodes);
      const durNodes = [document.createTextNode(durText)];
      if (durSub) durNodes.push(el("span", { className: "table-submeta", textContent: durSub }));
      const durCell = el("td", { className: "nowrap-cell" }, durNodes);

      const tr = el("tr", null, [
        routeCell,
        datesCell,
        airlineCell,
        el("td", { className: "nowrap-cell", textContent: formatPaxShort(o.passenger_signature) }),
        el("td", { className: "nowrap-cell", textContent: formatStops(o.outbound_stops, o.return_stops) }),
        el("td", { className: "nowrap-cell", textContent: o.price_original ? `${o.price_original} ${o.currency_original || ""}` : "Unavailable" }),
        czkCell,
        durCell,
        qualityCell,
        sourceCell,
      ]);
      if (extraScore) tr.appendChild(el("td", { className: "nowrap-cell", textContent: formatScoreCzk(o.balance_score_czk) }));
      tr.appendChild(urlCell);
      tbody.appendChild(tr);
    }
    table.appendChild(thead);
    table.appendChild(tbody);
    container.appendChild(el("div", { className: "table-scroll" }, [table]));

    if (rows.length > LIMIT) {
      const toggleBtn = el("button", {
        type: "button",
        className: "btn btn-secondary btn-sm",
        textContent: isExpanded ? `Show Top ${LIMIT}` : `Show All (${rows.length})`,
        onClick: () => {
          state.rankingsExpanded[tableKey] = !isExpanded;
          renderOfferTable(container, rows, extraScore, tableKey);
        },
      });
      container.appendChild(el("div", { className: "show-more-row" }, [
        el("span", {
          textContent: isExpanded
            ? `Showing all ${rows.length} unique offers.`
            : `Showing top ${LIMIT} of ${rows.length} unique offers.`,
        }),
        toggleBtn,
      ]));
    }
  }

  function populateSelect(selectEl, options, selectedValue) {
    clear(selectEl);
    for (const opt of options) {
      const node = el("option", { value: opt.value, textContent: opt.label });
      if (opt.value === selectedValue) node.selected = true;
      selectEl.appendChild(node);
    }
  }

  function validateVphInput() {
    const inp = document.getElementById("rankValuePerHour");
    const errEl = document.getElementById("rankVphError");
    const raw = (inp.value || "").trim();
    if (raw === "") {
      errEl.textContent = "Please enter a CZK / hour value between 0 and 10000.";
      errEl.hidden = false;
      return null;
    }
    const num = Number(raw);
    if (!Number.isFinite(num) || num < 0 || num > 10000) {
      errEl.textContent = "CZK / hour must be a valid number between 0 and 10000.";
      errEl.hidden = false;
      return null;
    }
    errEl.hidden = true;
    errEl.textContent = "";
    return num;
  }

  function renderExclusionsSection(exBox, data) {
    clear(exBox);
    const summary = data.exclusions_summary || [];
    const rawList = data.exclusions || [];
    if (!rawList.length && !summary.length) {
      exBox.appendChild(el("div", { className: "empty-state", textContent: "No excluded offers." }));
      return;
    }

    if (summary.length) {
      const tbl = el("table", { className: "data-table table-compact" });
      tbl.appendChild(el("thead", null, [
        el("tr", null, ["Source", "Route", "Scope", "Reason", "Count"].map((h) => el("th", { textContent: h }))),
      ]));
      const tb = el("tbody");
      for (const row of summary) {
        tb.appendChild(el("tr", null, [
          el("td", { className: "nowrap-cell", textContent: row.source_name }),
          el("td", { className: "nowrap-cell", textContent: row.route }),
          el("td", { className: "nowrap-cell", textContent: row.price_scope }),
          el("td", { textContent: row.reason }),
          el("td", { className: "nowrap-cell", textContent: String(row.count) }),
        ]));
      }
      tbl.appendChild(tb);
      exBox.appendChild(el("div", { className: "table-scroll" }, [tbl]));
    }

    if (rawList.length) {
      const details = el("details", { className: "exclusions-details" });
      details.appendChild(el("summary", { textContent: `Show individual exclusion rows (${rawList.length})` }));
      const rawWrap = el("div", { className: "exclusions-raw-list" });
      const cap = 200;
      for (const ex of rawList.slice(0, cap)) {
        rawWrap.appendChild(
          el("div", {
            className: "link-meta",
            textContent: `${ex.route} (${ex.source_name}, ${ex.price_scope}): ${(ex.reasons || []).join(" ")}`,
          })
        );
      }
      if (rawList.length > cap) {
        rawWrap.appendChild(el("div", {
          className: "empty-state",
          textContent: `Showing first ${cap} of ${rawList.length} individual rows. See grouped summary table above.`,
        }));
      }
      details.appendChild(rawWrap);
      exBox.appendChild(details);
    }
  }

  async function loadRankings() {
    const vph = validateVphInput();
    if (vph === null) return;

    const btn = document.getElementById("refreshRankingsBtn");
    const searchSel = document.getElementById("rankSearchFilter");
    const destSel = document.getElementById("rankDestinationFilter");
    const routeSel = document.getElementById("rankRouteFilter");
    const sourceSel = document.getElementById("rankSourceFilter");
    const paxSel = document.getElementById("rankPaxFilter");
    const metaBox = document.getElementById("rankMetaStatus");

    const origBtnText = btn.textContent || "Recalculate";
    btn.disabled = true;
    clear(btn);
    btn.appendChild(el("span", { className: "spinner-inline", "aria-hidden": "true" }));
    btn.appendChild(document.createTextNode("Recalculating..."));

    try {
      const params = new URLSearchParams();
      params.set("value_per_hour", String(vph));
      const chosenSearch = searchSel.value || state.selectedRankSearchId || (state.activeSearch ? state.activeSearch.search_id : "");
      if (chosenSearch === "__ALL__") {
        params.set("include_all", "true");
      } else if (chosenSearch === "__DEST__") {
        // Cross-search destination lookup (pax-isolated by backend)
      } else if (chosenSearch) {
        params.set("search_id", chosenSearch);
      }
      if (destSel && destSel.value) params.set("destination", destSel.value);
      if (routeSel.value) params.set("route", routeSel.value);
      if (sourceSel.value) params.set("source", sourceSel.value);
      if ((chosenSearch === "__ALL__" || chosenSearch === "__DEST__") && paxSel.value) {
        params.set("pax_signature", paxSel.value);
      }

      const data = await apiFetch(`/api/rankings?${params.toString()}`);
      const fm = data.filter_meta || {};

      // Populate Search scope dropdown (default is ALWAYS latest/selected search, NEVER All!)
      const searchOptions = (fm.available_searches || []).map((s) => ({
        value: s.search_id,
        label: s.label,
      }));
      searchOptions.push({ value: "__DEST__", label: "Cross-Search by Destination (Pax-Isolated)" });
      searchOptions.push({ value: "__ALL__", label: "All Saved Searches (Mixed Pax/Dates)" });
      const activeSearchVal = fm.include_all
        ? "__ALL__"
        : (fm.selected_search_id || (fm.destination_filter ? "__DEST__" : "__ALL__"));
      state.selectedRankSearchId = activeSearchVal;
      populateSelect(searchSel, searchOptions, activeSearchVal);

      if (destSel) {
        populateSelect(
          destSel,
          [{ value: "", label: "All destinations" }, ...(fm.available_destinations || []).map((d) => ({ value: d, label: d }))],
          fm.destination_filter || ""
        );
      }
      populateSelect(
        routeSel,
        [{ value: "", label: "All routes in scope" }, ...(fm.available_routes || []).map((r) => ({ value: r, label: r }))],
        fm.route_filter || ""
      );
      populateSelect(
        sourceSel,
        [{ value: "", label: "All sources" }, ...(fm.available_sources || []).map((s) => ({ value: s, label: s }))],
        fm.source_filter || ""
      );
      if (fm.include_all || (!fm.selected_search_id && fm.destination_filter)) {
        paxSel.disabled = false;
        const defaultPaxLabel = fm.include_all
          ? "All passenger mixes"
          : `Default (${fm.expected_pax_signature || "Matched"})`;
        populateSelect(
          paxSel,
          [{ value: "", label: defaultPaxLabel }, ...(fm.available_pax_signatures || []).map((p) => ({ value: p, label: p }))],
          fm.pax_filter || ""
        );
      } else {
        paxSel.disabled = true;
        populateSelect(paxSel, [{ value: "", label: fm.expected_pax_signature || "Matched to search" }], "");
      }

      const c = data.summary_counts;
      const dedup = data.dedup_summary || { raw_count: c.total_offers, unique_count: c.total_offers, duplicates_collapsed: 0 };
      const calcTime = fm.calculated_at ? new Date(fm.calculated_at).toLocaleTimeString() : new Date().toLocaleTimeString();

      clear(metaBox);
      metaBox.appendChild(el("span", { textContent: `Last calculated: ${calcTime}` }));
      metaBox.appendChild(el("span", { textContent: `CZK/hour used: ${vph}` }));
      metaBox.appendChild(el("span", { textContent: `Scope: ${fm.search_label || "Selected search"}` }));
      if (dedup.duplicates_collapsed > 0) {
        metaBox.appendChild(el("span", {
          textContent: `Deduplicated: ${dedup.raw_count} raw → ${dedup.unique_count} unique (${dedup.duplicates_collapsed} collapsed)`,
        }));
      }
      if (fm.pax_mismatch_excluded > 0) {
        metaBox.appendChild(el("span", {
          className: "badge badge-warn",
          textContent: `Excluded ${fm.pax_mismatch_excluded} mismatched Pax row(s)`,
        }));
      }
      metaBox.hidden = false;

      renderKpis(document.getElementById("rankingKpis"), [
        ["Unique Offers", c.total_offers],
        ["Duplicates Collapsed", dedup.duplicates_collapsed],
        ["Cheapest Eligible", c.cheapest_eligible],
        ["Fastest Eligible", c.fastest_eligible],
        ["Best Balance Eligible", c.balance_eligible],
        ["Per-Passenger Only", c.per_passenger_separate],
        ["Needs Review", c.needs_review],
      ]);
      renderOfferTable(document.getElementById("tableCheapest"), data.cheapest, false, "cheapest");
      renderOfferTable(document.getElementById("tableFastest"), data.fastest, false, "fastest");
      renderOfferTable(document.getElementById("tableBalance"), data.best_balance, true, "balance");
      renderOfferTable(document.getElementById("tablePerPax"), data.per_passenger_separate, false, "perpax");
      renderExclusionsSection(document.getElementById("tableExclusions"), data);
    } catch (err) {
      showBanner(`Could not load rankings: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
      clear(btn);
      btn.textContent = origBtnText;
    }
  }

  function buildActiveRankingParams() {
    const vph = validateVphInput();
    if (vph === null) return null;
    const searchSel = document.getElementById("rankSearchFilter");
    const destSel = document.getElementById("rankDestinationFilter");
    const routeSel = document.getElementById("rankRouteFilter");
    const sourceSel = document.getElementById("rankSourceFilter");
    const paxSel = document.getElementById("rankPaxFilter");
    const params = new URLSearchParams();
    params.set("value_per_hour", String(vph));
    const chosenSearch = searchSel.value || state.selectedRankSearchId || (state.activeSearch ? state.activeSearch.search_id : "");
    if (chosenSearch === "__ALL__") {
      params.set("include_all", "true");
    } else if (chosenSearch && chosenSearch !== "__DEST__") {
      params.set("search_id", chosenSearch);
    }
    if (destSel && destSel.value) params.set("destination", destSel.value);
    if (routeSel.value) params.set("route", routeSel.value);
    if (sourceSel.value) params.set("source", sourceSel.value);
    if ((chosenSearch === "__ALL__" || chosenSearch === "__DEST__") && paxSel.value) {
      params.set("pax_signature", paxSel.value);
    }
    return params;
  }

  function setInlineStatus(elNode, text, kind = "") {
    if (!elNode) return;
    elNode.textContent = text;
    elNode.className = kind === "error"
      ? "hint inline-status-error"
      : (kind === "ok" ? "hint inline-status-ok" : "hint");
  }

  async function generateAiPrompt() {
    const prefsEl = document.getElementById("aiAssistantPrefs");
    const outEl = document.getElementById("aiPromptOutput");
    const statusEl = document.getElementById("aiPromptStatus");
    const copyBtn = document.getElementById("copyAiPromptBtn");
    const genBtn = document.getElementById("generateAiPromptBtn");
    const params = buildActiveRankingParams();
    if (!params) {
      const vphErr = document.getElementById("rankVphError");
      const msg = (vphErr && vphErr.textContent) || "Check CZK / hour value at the top of this tab (0–10000).";
      setInlineStatus(statusEl, msg, "error");
      return;
    }
    if (prefsEl && prefsEl.value.trim()) params.set("preferences", prefsEl.value.trim());
    genBtn.disabled = true;
    setInlineStatus(statusEl, "Generating prompt...");
    try {
      const data = await apiFetch(`/api/rankings/ai-prompt?${params.toString()}`);
      outEl.value = data.prompt || "";
      copyBtn.disabled = !outEl.value;
      setInlineStatus(
        statusEl,
        outEl.value
          ? `Ready (${data.char_count || outEl.value.length} chars) — click Copy Prompt and paste into ChatGPT or Gemini.`
          : "No prompt text returned.",
        outEl.value ? "ok" : "error"
      );
    } catch (err) {
      setInlineStatus(statusEl, `Could not generate AI prompt: ${err.message}`, "error");
      showBanner(`Could not generate AI prompt: ${err.message}`, "error");
    } finally {
      genBtn.disabled = false;
    }
  }

  async function exportShareableHtml() {
    const btn = document.getElementById("exportHtmlReportBtn");
    const statusEl = document.getElementById("exportHtmlStatus");
    const params = buildActiveRankingParams();
    if (!params) {
      const vphErr = document.getElementById("rankVphError");
      const msg = (vphErr && vphErr.textContent) || "Check CZK / hour value at the top of this tab (0–10000).";
      setInlineStatus(statusEl, msg, "error");
      return;
    }
    const prefsEl = document.getElementById("aiAssistantPrefs");
    if (prefsEl && prefsEl.value.trim()) params.set("note", prefsEl.value.trim());
    if (btn) btn.disabled = true;
    setInlineStatus(statusEl, "Preparing HTML report...");
    try {
      const resp = await fetch(`/api/rankings/export?${params.toString()}`, { method: "GET" });
      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try {
          const errJson = await resp.json();
          if (errJson && errJson.detail) detail = errJson.detail;
        } catch {
          // keep HTTP status fallback
        }
        throw new Error(detail);
      }
      const htmlText = await resp.text();
      const filename = `flight-scout-report-${new Date().toISOString().slice(0, 10)}.html`;
      const blob = new Blob([htmlText], { type: "text/html;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = el("a", { href: url, download: filename });
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
      setInlineStatus(statusEl, `Downloaded ${filename}.`, "ok");
      showBanner(`Downloaded read-only shareable HTML report (${filename}).`, "ok");
    } catch (err) {
      setInlineStatus(statusEl, `Export failed: ${err.message}`, "error");
      showBanner(`Could not export HTML report: ${err.message}`, "error");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  const explorerState = { offset: 0, limit: 50, total: 0, selectedId: null };

  function renderExplorerInspector(item) {
    const card = document.getElementById("explorerInspectorCard");
    const title = document.getElementById("expInspectorTitle");
    const body = document.getElementById("expInspectorBody");
    if (!card || !body) return;
    explorerState.selectedId = item.offer_id;
    title.textContent = `Offer Inspector — ${item.offer_id} (Read-Only)`;
    clear(body);

    const dl = el("dl", { className: "inspector-dl" });
    const fields = [
      ["Search", item.search_label || item.search_id || "—"],
      ["Provider / Status", `${item.source_name} (${item.verification_status || "—"})`],
      ["Captured", `${item.capture_date || "—"} / ${item.imported_at || "—"}`],
      ["Auto-Run ID", item.autorun_run_id || "—"],
      ["Route (Actual)", `${item.origin_actual || "?"} → ${item.destination_actual || "?"} (req: ${item.origin_requested || "?"} → ${item.destination_requested || "?"})`],
      ["Airport Mismatch", item.airport_mismatch ? `YES — ${item.airport_mismatch_reason || ""}` : "No"],
      ["Dates", `${item.departure_date || "?"} → ${item.return_date || "?"}`],
      ["Passengers", item.passenger_signature || "—"],
      ["Price (Original)", `${item.price_original != null ? item.price_original : "?"} ${item.currency_original || "UNKNOWN"}`],
      ["Price Scope", item.price_scope || "UNKNOWN"],
      ["Price (CZK)", item.price_czk != null ? `${item.price_czk} CZK (${item.fx_source || ""} ${item.fx_rate_date || ""} rate=${item.fx_rate_used || ""})` : "Unavailable"],
      ["Airlines", `${item.outbound_airline || "Unknown"} / ${item.return_airline || "Unknown"}`],
      ["Stops", formatStops(item.outbound_stops, item.return_stops)],
      ["Durations (min)", `Out=${item.outbound_duration_min ?? "?"} | Ret=${item.return_duration_min ?? "?"} | Total=${item.total_journey_duration_min ?? "?"} (layover=${item.layover_included || "UNKNOWN"})`],
      ["Baggage", item.baggage_info || "UNKNOWN"],
      ["Quality Level", `${item.quality_level || "UNVERIFIED"} (needs_review=${item.needs_review ? "true" : "false"})`],
      ["Quality Reasons", (item.quality_reasons || []).join("; ") || "none"],
      ["Uncertain Fields", (item.uncertain_fields || []).join("; ") || "none"],
      ["URL Type", item.source_url_type || "NONE"],
    ];
    for (const [k, v] of fields) {
      dl.appendChild(el("dt", { textContent: k }));
      dl.appendChild(el("dd", { textContent: String(v) }));
    }
    const safeUrl = safeHttpsUrl(item.source_url);
    if (safeUrl) {
      dl.appendChild(el("dt", { textContent: "Source Link" }));
      dl.appendChild(el("dd", {}, [el("a", { href: safeUrl, target: "_blank", rel: "noopener noreferrer", className: "url-link", textContent: "Open Source URL" })]));
    }

    const leftPanel = el("div", { className: "inspector-panel" }, [
      el("h4", { textContent: "Parsed Offer Fields" }),
      dl,
    ]);
    const rightPanel = el("div", { className: "inspector-panel" }, [
      el("h4", { textContent: "Sanitized Raw Captured Excerpt" }),
      el("pre", { className: "raw-excerpt-box", textContent: item.raw_excerpt || "(No raw excerpt stored.)" }),
    ]);
    body.appendChild(leftPanel);
    body.appendChild(rightPanel);
    card.hidden = false;
    card.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function loadExplorer(resetOffset = false) {
    if (resetOffset) explorerState.offset = 0;
    const errBox = document.getElementById("expError");
    const minVal = document.getElementById("expMinCzk").value.trim();
    const maxVal = document.getElementById("expMaxCzk").value.trim();
    if (minVal && maxVal && Number(minVal) > Number(maxVal)) {
      errBox.textContent = "Min Price (CZK) cannot exceed Max Price (CZK).";
      errBox.hidden = false;
      return;
    }
    errBox.hidden = true;

    const params = new URLSearchParams();
    params.set("limit", String(explorerState.limit));
    params.set("offset", String(explorerState.offset));
    const searchSel = document.getElementById("expSearchFilter");
    const paxSel = document.getElementById("expPaxFilter");
    const srcSel = document.getElementById("expSourceFilter");
    const qualSel = document.getElementById("expQualityFilter");
    const scopeSel = document.getElementById("expScopeFilter");
    const revSel = document.getElementById("expReviewFilter");
    const qInput = document.getElementById("expQuery");

    if (searchSel.value) params.set("search_id", searchSel.value);
    if (paxSel.value) params.set("pax_signature", paxSel.value);
    if (srcSel.value) params.set("source", srcSel.value);
    if (qualSel.value) params.set("quality_level", qualSel.value);
    if (scopeSel.value) params.set("price_scope", scopeSel.value);
    if (revSel.value) params.set("needs_review", revSel.value);
    if (minVal) params.set("min_czk", minVal);
    if (maxVal) params.set("max_czk", maxVal);
    if (qInput.value.trim()) params.set("q", qInput.value.trim());

    try {
      const data = await apiFetch(`/api/explorer?${params.toString()}`);
      const fo = data.filter_options || {};
      populateSelect(
        searchSel,
        [{ value: "", label: "All saved searches" }, ...(fo.searches || []).map((s) => ({ value: s.search_id, label: s.label }))],
        searchSel.value
      );
      populateSelect(
        paxSel,
        [{ value: "", label: "All passenger mixes" }, ...(fo.pax_signatures || []).map((p) => ({ value: p, label: p }))],
        paxSel.value
      );
      populateSelect(
        srcSel,
        [{ value: "", label: "All providers" }, ...(fo.sources || []).map((s) => ({ value: s, label: s }))],
        srcSel.value
      );
      populateSelect(
        qualSel,
        [{ value: "", label: "All quality levels" }, ...(fo.quality_levels || []).map((q) => ({ value: q, label: q }))],
        qualSel.value
      );
      populateSelect(
        scopeSel,
        [{ value: "", label: "All scopes" }, ...(fo.price_scopes || []).map((s) => ({ value: s, label: s }))],
        scopeSel.value
      );

      const s = data.summary || {};
      const byQ = s.by_quality || {};
      const bySc = s.by_scope || {};
      renderKpis(document.getElementById("explorerKpis"), [
        ["Matching Offers", s.total_matching || 0],
        ["Needs Review", s.needs_review_count || 0],
        ["VERIFIED", byQ.VERIFIED || 0],
        ["PARTIALLY_VERIFIED", byQ.PARTIALLY_VERIFIED || 0],
        ["UNVERIFIED", byQ.UNVERIFIED || 0],
        ["UNKNOWN Scope", bySc.UNKNOWN || 0],
      ]);

      explorerState.total = data.total_matching || 0;
      const start = explorerState.total === 0 ? 0 : explorerState.offset + 1;
      const end = Math.min(explorerState.offset + (data.items || []).length, explorerState.total);
      document.getElementById("expPageInfo").textContent = `Showing ${start}–${end} of ${explorerState.total}`;
      document.getElementById("expPrevBtn").disabled = explorerState.offset <= 0;
      document.getElementById("expNextBtn").disabled = explorerState.offset + explorerState.limit >= explorerState.total;

      const box = document.getElementById("explorerTable");
      clear(box);
      const items = data.items || [];
      if (items.length === 0) {
        box.appendChild(el("p", { className: "hint", textContent: "No offers match the current filters." }));
        return;
      }
      const tbody = el("tbody");
      for (const item of items) {
        const qLevel = String(item.quality_level || "UNVERIFIED").toUpperCase();
        const qBadgeCls = qLevel === "VERIFIED" ? "badge-ok" : (qLevel === "PARTIALLY_VERIFIED" ? "badge" : "badge-warn");
        const inspectBtn = el("button", { type: "button", className: "btn btn-secondary btn-sm", textContent: "Inspect" });
        inspectBtn.addEventListener("click", () => renderExplorerInspector(item));
        const tr = el("tr", { className: explorerState.selectedId === item.offer_id ? "explorer-row-selected" : "" }, [
          el("td", {}, [
            el("strong", { textContent: `${item.origin_actual || "?"} → ${item.destination_actual || "?"}` }),
            el("span", { className: "table-submeta", textContent: `${item.departure_date || "?"} → ${item.return_date || "?"}` }),
          ]),
          el("td", {}, [
            document.createTextNode(item.source_name || "?"),
            el("span", { className: "table-submeta", textContent: item.capture_date || "" }),
          ]),
          el("td", { textContent: item.passenger_signature || "—" }),
          el("td", { textContent: item.outbound_airline || "Unknown" }),
          el("td", { className: "nowrap-cell" }, [
            document.createTextNode(`${item.price_original != null ? item.price_original : "?"} ${item.currency_original || "?"}`),
            el("span", { className: "table-submeta", textContent: item.price_czk != null ? `${item.price_czk} CZK` : "No CZK" }),
          ]),
          el("td", {}, [
            el("span", { className: `badge ${qBadgeCls}`, textContent: qLevel }),
            el("span", { className: "table-submeta", textContent: item.price_scope || "UNKNOWN" }),
          ]),
          el("td", { textContent: item.needs_review ? "Yes" : "No" }),
          el("td", {}, [inspectBtn]),
        ]);
        tbody.appendChild(tr);
      }
      box.appendChild(el("div", { className: "table-scroll" }, [
        el("table", { className: "data-table table-compact" }, [
          el("thead", {}, [el("tr", {}, ["Route / Dates", "Source / Date", "Pax", "Airline", "Price / CZK", "Quality / Scope", "Review", "Action"].map((h) => el("th", { textContent: h })))]),
          tbody,
        ]),
      ]));
    } catch (err) {
      errBox.textContent = `Could not load Data Explorer: ${err.message}`;
      errBox.hidden = false;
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
          const nativePart = m.original_price_delta != null && m.currency_original
            ? `Native: ${m.original_price_delta} ${m.currency_original} | `
            : "";
          const fxTag = m.fx_changed === true ? " [FX changed]" : "";
          const detailParts = [];
          if (m.price_change_note) detailParts.push(m.price_change_note);
          if (m.reasons && m.reasons.length) detailParts.push(m.reasons.join(" "));
          mBox.appendChild(
            el("div", { className: "link-item" }, [
              el("span", { className: `badge ${badgeClass}`, textContent: m.match_type }),
              el("strong", { textContent: `${nativePart}CZK Delta: ${m.price_delta_czk ?? "N/A"} CZK${fxTag} | Duration Delta: ${m.duration_delta_min ?? "N/A"} min` }),
              el("div", { className: "link-meta", textContent: detailParts.join(" ") }),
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
    updateAirportGuidanceNote();
    for (const fieldId of ["origin", "destinations"]) {
      const fEl = document.getElementById(fieldId);
      if (fEl) {
        fEl.addEventListener("input", updateAirportGuidanceNote);
        fEl.addEventListener("change", updateAirportGuidanceNote);
        fEl.addEventListener("blur", updateAirportGuidanceNote);
      }
    }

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
        state.selectedRankSearchId = detail.search_id;
        document.getElementById("origin").value = detail.origin;
        document.getElementById("destinations").value = (detail.destinations || []).join(", ");
        updateAirportGuidanceNote();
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
    document.getElementById("rankSearchFilter").addEventListener("change", () => {
      state.selectedRankSearchId = document.getElementById("rankSearchFilter").value;
      const destEl = document.getElementById("rankDestinationFilter");
      if (destEl && state.selectedRankSearchId !== "__DEST__" && state.selectedRankSearchId !== "__ALL__") {
        destEl.value = "";
      }
      document.getElementById("rankRouteFilter").value = "";
      document.getElementById("rankSourceFilter").value = "";
      document.getElementById("rankPaxFilter").value = "";
      state.rankingsExpanded = {};
      loadRankings();
    });
    const rankDestEl = document.getElementById("rankDestinationFilter");
    if (rankDestEl) {
      rankDestEl.addEventListener("change", () => {
        const chosenDest = rankDestEl.value;
        const searchEl = document.getElementById("rankSearchFilter");
        if (chosenDest) {
          if (searchEl && searchEl.value !== "__ALL__") {
            state.selectedRankSearchId = "__DEST__";
            if (Array.from(searchEl.options).some((opt) => opt.value === "__DEST__")) {
              searchEl.value = "__DEST__";
            }
          }
        } else if (state.selectedRankSearchId === "__DEST__") {
          state.selectedRankSearchId = state.activeSearch ? state.activeSearch.search_id : "";
          if (searchEl) searchEl.value = state.selectedRankSearchId;
        }
        document.getElementById("rankRouteFilter").value = "";
        document.getElementById("rankSourceFilter").value = "";
        document.getElementById("rankPaxFilter").value = "";
        state.rankingsExpanded = {};
        loadRankings();
      });
    }
    document.getElementById("rankRouteFilter").addEventListener("change", loadRankings);
    document.getElementById("rankSourceFilter").addEventListener("change", loadRankings);
    document.getElementById("rankPaxFilter").addEventListener("change", loadRankings);
    document.getElementById("rankValuePerHour").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        loadRankings();
      }
    });
    document.getElementById("generateAiPromptBtn").addEventListener("click", generateAiPrompt);
    document.getElementById("copyAiPromptBtn").addEventListener("click", async () => {
      const outEl = document.getElementById("aiPromptOutput");
      const statusEl = document.getElementById("aiPromptStatus");
      if (!outEl.value) {
        setInlineStatus(statusEl, "Generate the prompt first.", "error");
        return;
      }
      try {
        await navigator.clipboard.writeText(outEl.value);
        setInlineStatus(statusEl, "Copied prompt to clipboard.", "ok");
      } catch (_) {
        outEl.focus();
        outEl.select();
        let copied = false;
        try {
          copied = Boolean(document.execCommand && document.execCommand("copy"));
        } catch {
          copied = false;
        }
        if (copied) {
          setInlineStatus(statusEl, "Copied prompt to clipboard.", "ok");
        } else {
          setInlineStatus(statusEl, "Selected prompt text — press Ctrl+C to copy.");
        }
      }
    });
    document.getElementById("exportHtmlReportBtn").addEventListener("click", exportShareableHtml);

    document.getElementById("explorerFilterForm").addEventListener("submit", (e) => {
      e.preventDefault();
      loadExplorer(true);
    });
    document.getElementById("expResetBtn").addEventListener("click", () => {
      document.getElementById("expSearchFilter").value = "";
      document.getElementById("expPaxFilter").value = "";
      document.getElementById("expSourceFilter").value = "";
      document.getElementById("expQualityFilter").value = "";
      document.getElementById("expScopeFilter").value = "";
      document.getElementById("expReviewFilter").value = "";
      document.getElementById("expMinCzk").value = "";
      document.getElementById("expMaxCzk").value = "";
      document.getElementById("expQuery").value = "";
      loadExplorer(true);
    });
    document.getElementById("expPrevBtn").addEventListener("click", () => {
      explorerState.offset = Math.max(0, explorerState.offset - explorerState.limit);
      loadExplorer(false);
    });
    document.getElementById("expNextBtn").addEventListener("click", () => {
      if (explorerState.offset + explorerState.limit < explorerState.total) {
        explorerState.offset += explorerState.limit;
        loadExplorer(false);
      }
    });
    document.getElementById("expInspectorCloseBtn").addEventListener("click", () => {
      document.getElementById("explorerInspectorCard").hidden = true;
      explorerState.selectedId = null;
    });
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
    document.getElementById("enableAlertsBtn").addEventListener("click", toggleDesktopAlerts);
    document.getElementById("stickyNotifyCloseBtn").addEventListener("click", hideStickyNotification);
    document.getElementById("stickyNotifyJumpBtn").addEventListener("click", () => {
      switchTab("search");
      const card = document.getElementById("autoRunCard");
      if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
    });

    const AUTO_ACTION_BUTTON_IDS = [
      "autoResumeBtn",
      "autoSkipBtn",
      "autoSkipProviderBtn",
      "autoStopBtn",
      "alertResumeBtn",
      "alertSkipLinkBtn",
      "alertSkipProviderBtn",
      "stickyNotifyContinueBtn",
      "stickyNotifySkipBtn",
      "stickyNotifySkipProviderBtn",
    ];

    function setAutoControlsDisabled(disabled) {
      state.autoActionPending = Boolean(disabled);
      for (const id of AUTO_ACTION_BUTTON_IDS) {
        const node = document.getElementById(id);
        if (node) node.disabled = Boolean(disabled);
      }
    }

    async function runAutoAction(endpoint, errorPrefix, hideAlert = true) {
      if (state.autoActionPending) return;
      setAutoControlsDisabled(true);
      if (hideAlert) hideStickyNotification();
      try {
        const st = await apiFetch(endpoint, { method: "POST" });
        renderAutoStatus(st);
      } catch (err) {
        showBanner(`${errorPrefix}: ${err.message}`, "error");
      } finally {
        setAutoControlsDisabled(false);
      }
    }

    async function handleResumeCapture() {
      await runAutoAction("/api/auto/resume", "Could not resume", true);
    }

    async function handleSkipLink() {
      await runAutoAction("/api/auto/skip", "Could not skip", true);
    }

    async function handleSkipProvider() {
      await runAutoAction("/api/auto/skip-provider", "Could not skip provider", true);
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
      await runAutoAction("/api/auto/stop", "Could not stop", true);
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
    const curLinkId = (st.current_link && st.current_link.link_id) || "";
    const sig = `${st.state}|${st.active ? 1 : 0}|${st.blocked_source || ""}|${curLinkId}|${st.human_reason || ""}|${st.completed_links || 0}|${st.captcha_skipped_links || 0}|${st.failed_links || 0}`;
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

    const blockedSrc = st.blocked_source || (
      st.state === "STOPPED_CAPTCHA" && st.current_link && st.current_link.source
    ) || (
      (st.results || []).slice().reverse().find((r) => r.status === "CAPTCHA_STOPPED")?.source
    ) || null;
    if (blockedSrc) {
      state.lastBlockedSource = blockedSrc;
    } else if (st.state === "LOADING" || st.state === "STARTING" || st.state === "COMPLETED" || st.state === "STOPPED") {
      state.lastBlockedSource = null;
    }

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
    document.getElementById("autoRunProgressBar").value = pct;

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
