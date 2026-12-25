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
        el("h3", { textContent: `${batch.label} — ${batch.covered_combinations} unique date pair(s)` }),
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
        setStatus("Search Plan Saved");
        showBanner(`Created ${detail.batches.length} prioritized batch(es). Theoretical: ${detail.theoretical_combinations}, Link-represented: ${detail.link_represented_combinations}.`, "ok");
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
  }

  init();
})();
