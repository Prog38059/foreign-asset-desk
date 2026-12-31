/* ForeignAssetDesk — Local Office UI (Zero external dependencies, LAN-HTTP safe) */
(() => {
  "use strict";

  const state = {
    view: "dashboard",
    cases: [],
    enums: { tx_types: [], plan_buckets: [], currencies: [], assessment_years: ["2026-27", "2027-28"] },
    settings: null,
    activePayload: null,
    a3ViewMode: "grouped", // "grouped" | "lotwise"
    a2PeakMode: "incl",    // "incl" | "excl"
    lastCopyMsg: "",
    copyTimers: new WeakMap(),
  };

  // Safe HTML escaping (zero XSS risk from broker statements or names)
  function esc(v) {
    return String(v ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function inr(v, decimals = 2) {
    if (v === null || v === undefined || v === "") return "—";
    const n = Number(v);
    if (!Number.isFinite(n)) return esc(v);
    return "₹" + n.toLocaleString("en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  }

  function numFmt(v, d = 2) {
    if (v === null || v === undefined || v === "") return "—";
    const n = Number(v);
    if (!Number.isFinite(n)) return esc(v);
    return n.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
  }

  function toast(msg, isError = false) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.toggle("error", isError);
    el.classList.add("show");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.remove("show"), 3200);
  }

  async function api(url, opts = {}) {
    const resp = await fetch(url, opts);
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`;
      try {
        const j = await resp.json();
        detail = j.detail || JSON.stringify(j);
      } catch {
        detail = await resp.text();
      }
      throw new Error(detail);
    }
    const ct = resp.headers.get("content-type") || "";
    return ct.includes("application/json") ? resp.json() : resp;
  }

  // MWG Copy Button with HTTP-LAN legacyCopy fallback (staff PCs use http://192.168.x.x:8050)
  function legacyCopy(text) {
    const prev = document.activeElement;
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;inset-block-start:0;opacity:0";
    document.body.append(ta);
    ta.select();
    try {
      return document.execCommand("copy");
    } finally {
      ta.remove();
      prev?.focus({ preventScroll: true });
    }
  }

  async function copyText(button, text) {
    if (!text) return;
    let ok = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        ok = true;
      } else {
        ok = legacyCopy(text);
      }
    } catch {
      ok = legacyCopy(text);
    }
    const tip = button.nextElementSibling;
    clearTimeout(state.copyTimers.get(button));
    button.removeAttribute("data-copied");
    button.removeAttribute("data-failed");
    let msg = ok ? "Copied" : "Copy failed";
    if (msg === state.lastCopyMsg) msg += "\u00A0";
    state.lastCopyMsg = msg;
    if (tip) {
      tip.textContent = "";
      void button.offsetWidth;
      button.setAttribute(ok ? "data-copied" : "data-failed", "");
      requestAnimationFrame(() => (tip.textContent = msg));
    }
    toast(ok ? "Copied to clipboard — paste into Winman!" : "Copy failed — use manual selection", !ok);
    state.copyTimers.set(
      button,
      setTimeout(() => {
        button.removeAttribute("data-copied");
        button.removeAttribute("data-failed");
        if (tip) tip.textContent = "";
      }, 2200)
    );
  }

  // Copy button HTML helper
  function copyBtnHtml(key, label, disabled = false) {
    return `<span class="copy-wrap">
      <button type="button" class="btn btn-sm copy-button" data-copy-key="${esc(key)}" ${disabled ? "disabled" : ""}>${esc(label)}</button>
      <span class="copy-tip" role="status"></span>
    </span>`;
  }

  // Dialog helper resetting returnValue on close (MWG pattern)
  document.querySelectorAll("dialog").forEach((dlg) => {
    dlg.addEventListener("close", () => { dlg.returnValue = ""; });
  });

  // View navigation
  function showView(viewName) {
    state.view = viewName;
    ["dashboard", "case", "settings", "guide"].forEach((v) => {
      document.getElementById(`view-${v}`).hidden = v !== viewName;
    });
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      if (btn.dataset.nav === viewName) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
  }

  // Tabs (MWG pattern: hidden=until-found, beforematch sync, single-row keyboard arrows)
  function selectTab(tabKey) {
    const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
    tabs.forEach((btn) => {
      const sel = btn.dataset.tab === tabKey;
      btn.setAttribute("aria-selected", sel ? "true" : "false");
      btn.setAttribute("tabindex", sel ? "0" : "-1");
      if (sel) btn.scrollIntoView({ block: "nearest", inline: "nearest" });
      const panel = document.getElementById(`panel-${btn.dataset.tab}`);
      if (sel) {
        panel.removeAttribute("hidden");
        panel.setAttribute("tabindex", "0");
      } else {
        panel.setAttribute("hidden", "until-found");
        panel.removeAttribute("tabindex");
      }
    });
  }

  document.querySelector(".tablist").addEventListener("click", (e) => {
    const btn = e.target.closest('[role="tab"]');
    if (btn) selectTab(btn.dataset.tab);
  });
  document.querySelector(".tablist").addEventListener("keydown", (e) => {
    const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
    const idx = tabs.indexOf(document.activeElement);
    if (idx < 0) return;
    let next = -1;
    if (e.key === "ArrowRight") next = (idx + 1) % tabs.length;
    if (e.key === "ArrowLeft") next = (idx - 1 + tabs.length) % tabs.length;
    if (e.key === "Home") next = 0;
    if (e.key === "End") next = tabs.length - 1;
    if (next >= 0) {
      e.preventDefault();
      tabs[next].focus();
      selectTab(tabs[next].dataset.tab);
    }
  });
  document.querySelectorAll('[role="tabpanel"]').forEach((panel) => {
    panel.addEventListener("beforematch", () => {
      const key = panel.id.replace("panel-", "");
      selectTab(key);
    });
  });

  // Load initial enums + settings + cases
  async function bootstrap() {
    const [enums, settings, health] = await Promise.all([
      api("/api/meta/enums"),
      api("/api/settings"),
      api("/api/health"),
    ]);
    state.enums = enums;
    state.settings = settings;
    populateAySelects(enums.assessment_years);
    populateStaffDatalist(settings);
    fillSettingsForm(settings);
    await loadCases();
    if (!health.pdf_renderer_available) {
      toast("Headless Chrome/Edge not detected — Audit HTML still works.", true);
    }
  }

  function populateAySelects(ays) {
    ["ncAy", "rfToAy"].forEach((id) => {
      const sel = document.getElementById(id);
      sel.innerHTML = ays.map((ay) => `<option value="${esc(ay)}">${esc(ay)}</option>`).join("");
    });
    const fay = document.getElementById("filterAy");
    fay.innerHTML = `<option value="">All AYs</option>` + ays.map((ay) => `<option value="${esc(ay)}">${esc(ay)}</option>`).join("");
  }

  function populateStaffDatalist(settings) {
    const names = [...(settings.staff_names || []), ...(settings.partner_names || [])];
    if (settings.proprietor_name) names.push(settings.proprietor_name);
    const uniq = [...new Set(names.filter(Boolean))];
    document.getElementById("staffDatalist").innerHTML = uniq.map((n) => `<option value="${esc(n)}"></option>`).join("");
  }

  async function loadCases() {
    const res = await api("/api/cases");
    state.cases = res.cases || [];
    renderDashboard();
  }

  function renderDashboard() {
    const q = document.getElementById("searchCases").value.trim().toLowerCase();
    const ayF = document.getElementById("filterAy").value;
    const stF = document.getElementById("filterStatus").value;
    const filtered = state.cases.filter((c) => {
      if (ayF && c.assessment_year !== ayF) return false;
      if (stF && c.status !== stF) return false;
      if (q) {
        const hay = `${c.client_id} ${c.client_label} ${c.issuer_name} ${c.account_number} ${c.wp_ref}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const total = state.cases.length;
    const locked = state.cases.filter((c) => c.status === "LOCKED").length;
    const draft = total - locked;
    const ays = new Set(state.cases.map((c) => c.assessment_year)).size;
    document.getElementById("dashKpis").innerHTML = `
      <div class="kpi"><div class="kpi-label">Total Client-Year Files</div><div class="kpi-val">${total}</div><div class="kpi-sub">${ays} Assessment Year(s)</div></div>
      <div class="kpi green"><div class="kpi-label">Finalized &amp; Locked</div><div class="kpi-val">${locked}</div><div class="kpi-sub">Protected from accidental edits</div></div>
      <div class="kpi amber"><div class="kpi-label">Draft / In Review</div><div class="kpi-val">${draft}</div><div class="kpi-sub">Ready for checks or entry</div></div>
      <div class="kpi"><div class="kpi-label">FAST-DS 2026 Deadline</div><div class="kpi-val" style="font-size:16px;">31-Jan-2027</div><div class="kpi-sub">Verify CBDT notification</div></div>
    `;

    const tbody = document.getElementById("casesTbody");
    if (!filtered.length) {
      tbody.innerHTML = `<tr><td colspan="8" style="text-align:center; padding:1.6rem; color:var(--muted);">No client-year files yet. Click <strong>+ New Client-Year</strong> to upload a Morgan Stanley PDF or Generic Excel template.</td></tr>`;
      return;
    }
    tbody.innerHTML = filtered
      .map(
        (c) => `<tr>
          <td><strong>${esc(c.client_label)}</strong><br><span style="font-size:11px;color:var(--subtle);">${esc(c.client_id)}</span></td>
          <td>${esc(c.assessment_year)}</td>
          <td>${esc(c.wp_ref || "—")}</td>
          <td>${esc(c.issuer_name || "")}<br><span style="font-size:11px;color:var(--subtle);">${esc(c.custodian_name || "")} · ${esc(c.account_number || "")}</span></td>
          <td><span class="pill ${c.status === "LOCKED" ? "locked" : "draft"}">${esc(c.status)} v${esc(c.version)}</span></td>
          <td style="font-size:12px;">${esc(c.prepared_by || "—")} / ${esc(c.reviewed_by || "—")}</td>
          <td style="font-size:12px; color:var(--muted);">${esc((c.updated_at || "").slice(0, 16).replace("T", " "))}</td>
          <td><button type="button" class="btn btn-primary btn-sm open-case-btn" data-cid="${esc(c.client_id)}" data-ay="${esc(c.assessment_year)}">Open</button></td>
        </tr>`
      )
      .join("");
  }

  async function openCase(clientId, ay) {
    try {
      const payload = await api(`/api/cases/${encodeURIComponent(clientId)}/${encodeURIComponent(ay)}`);
      state.activePayload = payload;
      renderCaseWorkspace();
      showView("case");
      selectTab("recon");
    } catch (err) {
      toast(err.message, true);
    }
  }

  function renderCaseWorkspace() {
    const p = state.activePayload;
    if (!p) return;
    const cf = p.case;
    const ent = cf.data.entity;
    const locked = cf.status === "LOCKED";
    const passed = p.reconciliation.all_passed;

    document.getElementById("caseTitle").textContent = `${cf.client_label} — AY ${cf.assessment_year}`;
    const sp = document.getElementById("caseStatusPill");
    sp.textContent = cf.status;
    sp.className = `pill ${locked ? "locked" : "draft"}`;
    document.getElementById("caseVersionPill").textContent = `v${cf.version}`;

    document.getElementById("caseMetaLine").innerHTML = `
      <span><strong>ID:</strong> ${esc(cf.client_id)}</span> ·
      <span><strong>WP Ref:</strong> ${esc(cf.wp_ref || "N/A")}</span> ·
      <span><strong>Issuer:</strong> ${esc(ent.issuer_name)} (${esc(ent.issuer_country)}, ${esc(ent.ticker)}/${esc(ent.exchange)})</span> ·
      <span><strong>Custodian:</strong> ${esc(ent.custodian_name)} (${esc(ent.account_number)})</span> ·
      <span><strong>CCY:</strong> ${esc(ent.quote_currency)}</span> ·
      <span><strong>Act:</strong> ${esc(cf.governing_act)}</span>
    `;

    // Sync editable header controls
    document.getElementById("inpPreparedBy").value = cf.prepared_by || "";
    document.getElementById("inpReviewedBy").value = cf.reviewed_by || "";
    document.getElementById("inpResStatus").value = cf.residential_status || "ROR";
    document.getElementById("inpAvgTaxRate").value = cf.average_tax_rate_pct ?? "";
    document.getElementById("inpOtherAssets").value = cf.other_foreign_movable_assets_inr ?? "0";
    document.getElementById("chkPeakFloor").checked = !!cf.use_exact_peak_floor_sale;
    document.getElementById("chkPrevWd").checked = !!cf.use_prev_weekday_for_rule115_if_sat;

    ["inpPreparedBy", "inpReviewedBy", "inpResStatus", "inpAvgTaxRate", "inpOtherAssets", "chkPeakFloor", "chkPrevWd", "saveCaseBtn"].forEach((id) => {
      document.getElementById(id).disabled = locked;
    });
    const lt = document.getElementById("lockToggleBtn");
    if (locked) {
      lt.textContent = "Unlock (Reason Required)";
      lt.className = "btn btn-danger btn-sm";
      lt.disabled = false;
    } else {
      lt.textContent = "Finalize & Lock";
      lt.className = "btn btn-success btn-sm";
      lt.disabled = !passed;
    }
    ["exportExcelBtn", "exportHtmlBtn", "exportPdfBtn"].forEach((id) => {
      document.getElementById(id).disabled = !passed;
    });

    // Top alert strip
    const alertDiv = document.getElementById("caseBannerAlert");
    if (locked) {
      alertDiv.innerHTML = `<div class="callout pass"><strong>File Finalized &amp; Locked.</strong> Read-only protection is active so colleagues cannot alter numbers by mistake. Click <strong>Unlock</strong> (requires logged reason) to edit.</div>`;
    } else if (!passed) {
      alertDiv.innerHTML = `<div class="callout fail"><strong>Exports &amp; Lock Blocked:</strong> One or more Hard Reconciliation Gates failed. Fix the mismatch in Tab 6 (Transactions) before filing or copying to Winman.</div>`;
    } else if (cf.residential_status !== "ROR") {
      alertDiv.innerHTML = `<div class="callout info"><strong>Status ${esc(cf.residential_status)}:</strong> Mandatory Schedule FA applies only to ROR residents (4th Proviso to s. 139(1)). Verify residential status before filing.</div>`;
    } else {
      alertDiv.innerHTML = "";
    }

    renderReconTab(p);
    renderA3Tab(p);
    renderA2Tab(p);
    renderCgTab(p);
    renderFastdsTab(p);
    renderTxTab(p);
  }

  function renderReconTab(p) {
    const comp = p.computation;
    const gates = p.reconciliation.gates;
    const gateRows = gates
      .map(
        (g) => `<tr>
          <td><strong>${esc(g.code)}</strong></td>
          <td>${esc(g.title)}<br><span style="font-size:11px;color:var(--subtle);">${esc(g.detail)}</span></td>
          <td><span class="pill ${g.passed ? "pass" : "fail"}">${g.passed ? "PASS" : "FAIL"}</span></td>
          <td class="num">${esc(g.expected)}</td>
          <td class="num">${esc(g.actual)}</td>
          <td style="font-family:var(--mono);font-size:12px;">${esc(g.diff)}</td>
        </tr>`
      )
      .join("");

    const kpis = comp
      ? `<div class="kpi-grid">
          <div class="kpi green"><div class="kpi-label">Table A3 Initial</div><div class="kpi-val">${inr(comp.a3_init_inr)}</div><div class="kpi-sub">${comp.a3_grouped.length} rows / ${comp.a3_lots.length} lots</div></div>
          <div class="kpi"><div class="kpi-label">Table A3 Peak (Winman)</div><div class="kpi-val">${inr(comp.a3_peak_winman_inr)}</div><div class="kpi-sub">Rounded total: ${inr(comp.a3_peak_winman_rounded, 0)}</div></div>
          <div class="kpi"><div class="kpi-label">Table A3 Closing</div><div class="kpi-val">${inr(comp.a3_close_inr)}</div><div class="kpi-sub">${esc(comp.held_units)} sh held 31-Dec</div></div>
          <div class="kpi"><div class="kpi-label">Net CG (Rule 115)</div><div class="kpi-val">${inr(comp.total_cg_gain_inr)}</div><div class="kpi-sub">${comp.ltcg_lots_count} LTCG / ${comp.stcg_lots_count} STCG lots</div></div>
        </div>`
      : "";

    const warnHtml =
      comp && comp.warnings.length
        ? `<div class="callout warn"><strong>Review Notices (${comp.warnings.length}):</strong><ul style="margin:0.35rem 0 0 1.2rem;padding:0;">${comp.warnings
            .map((w) => `<li>${esc(w)}</li>`)
            .join("")}</ul></div>`
        : "";

    const fxHtml = comp
      ? `<div class="callout info"><strong>Cross-Schedule FX Check:</strong> Table A3 Sale Proceeds (${inr(comp.a3_sale_inr)}, exact-date SBI TTBR) &minus; Schedule CG FVC (${inr(Number(comp.ltcg_fvc_inr) + Number(comp.stcg_fvc_inr))}, Rule 115 preceding month-end) = <strong>${inr(comp.cross_schedule_fx_diff)}</strong>. Purely statutory FX methodology — not an error.</div>`
      : "";

    const errHtml = p.compute_error ? `<div class="callout fail">${esc(p.compute_error)}</div>` : "";

    document.getElementById("body-recon").innerHTML = `
      ${kpis}
      ${errHtml}
      <div tabindex="0" role="region" aria-label="Reconciliation Gates" class="table-wrapper">
        <table>
          <thead><tr><th>Gate</th><th>Reconciliation Check</th><th>Status</th><th class="num">Expected</th><th class="num">Actual</th><th>Difference</th></tr></thead>
          <tbody>${gateRows}</tbody>
        </table>
      </div>
      <div style="margin-top:0.85rem;">${fxHtml}${warnHtml}</div>
    `;
  }

  function renderA3Tab(p) {
    const comp = p.computation;
    const body = document.getElementById("body-a3");
    if (!comp) {
      body.innerHTML = `<div class="callout fail">Fix failing Reconciliation Gates first to view Schedule FA Table A3.</div>`;
      return;
    }
    const useFloor = p.case.use_exact_peak_floor_sale;
    const isGrp = state.a3ViewMode === "grouped";
    const controls = `
      <div class="btn-row" style="justify-content:space-between; margin-bottom:0.75rem;">
        <div class="btn-row">
          <button type="button" class="btn btn-sm ${isGrp ? "btn-primary" : ""}" id="btnA3Grp">Winman Grouped (${comp.a3_grouped.length} rows)</button>
          <button type="button" class="btn btn-sm ${!isGrp ? "btn-primary" : ""}" id="btnA3Lot">Lot-wise Audit (${comp.a3_lots.length} lots)</button>
        </div>
        <div class="btn-row">
          ${copyBtnHtml("a3_tsv", "Copy for Winman (A3 — Data Rows)")}
          ${copyBtnHtml("a3_tsv_with_header", "Copy with Headers")}
        </div>
      </div>
    `;

    if (isGrp) {
      const rows = comp.a3_grouped
        .map((g) => {
          const pk = useFloor ? g.peak_inr_winman : g.peak_inr;
          return `<tr>
            <td>${esc(g.acq_date)}</td>
            <td><span class="pill ${g.status === "SOLD" ? "warn" : "info"}">${esc(g.status)}</span></td>
            <td style="font-size:11px;color:var(--muted);">${esc(g.plans.join(", "))}</td>
            <td class="num">${numFmt(g.units, 6)}</td>
            <td class="num">${inr(g.init_inr, 0)}</td>
            <td class="num">${inr(pk, 0)}</td>
            <td class="num">${inr(g.closing_inr, 0)}</td>
            <td class="num">${inr(g.div_inr, 0)}</td>
            <td class="num">${inr(g.sale_inr, 0)}</td>
            <td>${esc(g.peak_date)}</td>
          </tr>`;
        })
        .join("");
      body.innerHTML = `${controls}
        <div tabindex="0" role="region" aria-label="Schedule FA Table A3 Grouped" class="table-wrapper">
          <table>
            <thead><tr><th>Acq Date</th><th>Status</th><th>Plans</th><th class="num">Units</th><th class="num">Initial (₹)</th><th class="num">Peak (₹)</th><th class="num">Closing (₹)</th><th class="num">Gross Div (₹)</th><th class="num">Sale Proc. (₹)</th><th>Peak Date</th></tr></thead>
            <tbody>
              ${rows}
              <tr class="tot-row"><td colspan="3">TOTAL (${comp.a3_grouped.length} rows)</td><td class="num">${numFmt(Number(comp.sold_units) + Number(comp.held_units), 6)}</td><td class="num">${inr(comp.a3_init_inr, 2)}</td><td class="num">${inr(useFloor ? comp.a3_peak_winman_inr : comp.a3_peak_inr, 2)}</td><td class="num">${inr(comp.a3_close_inr, 2)}</td><td class="num">${inr(comp.a3_div_inr, 2)}</td><td class="num">${inr(comp.a3_sale_inr, 2)}</td><td></td></tr>
            </tbody>
          </table>
        </div>`;
    } else {
      const ccy = p.case.data.entity.quote_currency;
      const rows = comp.a3_lots
        .map(
          (x) => `<tr>
            <td>${esc(x.lot_id)}</td>
            <td>${esc(x.acq_date)}</td>
            <td>${esc(x.status)}</td>
            <td>${esc(x.plan_bucket)}</td>
            <td class="num">${numFmt(x.units, 6)}</td>
            <td class="num">${numFmt(x.cost_bv_ccy, 2)}</td>
            <td class="num">${numFmt(x.sbi_acq_rate, 2)}</td>
            <td class="num">${inr(x.init_inr)}</td>
            <td class="num">${inr(x.peak_inr)}</td>
            <td class="num">${inr(x.closing_inr)}</td>
            <td class="num">${inr(x.div_inr)}</td>
            <td class="num">${inr(x.sale_inr)}</td>
          </tr>`
        )
        .join("");
      body.innerHTML = `${controls}
        <div tabindex="0" role="region" aria-label="Schedule FA Table A3 Lots" class="table-wrapper">
          <table>
            <thead><tr><th>Lot</th><th>Acq Date</th><th>Status</th><th>Bucket</th><th class="num">Units</th><th class="num">Cost (${esc(ccy)})</th><th class="num">SBI Rate</th><th class="num">Initial (₹)</th><th class="num">Peak (₹)</th><th class="num">Closing (₹)</th><th class="num">Div (₹)</th><th class="num">Sale (₹)</th></tr></thead>
            <tbody>${rows}</tbody>
          </table>
        </div>`;
    }
    body.querySelector("#btnA3Grp").addEventListener("click", () => { state.a3ViewMode = "grouped"; renderA3Tab(p); });
    body.querySelector("#btnA3Lot").addEventListener("click", () => { state.a3ViewMode = "lotwise"; renderA3Tab(p); });
  }

  function renderA2Tab(p) {
    const comp = p.computation;
    const body = document.getElementById("body-a2");
    if (!comp) {
      body.innerHTML = `<div class="callout fail">Fix failing Reconciliation Gates first to view Schedule FA Table A2.</div>`;
      return;
    }
    const a2 = comp.a2;
    const ccy = p.case.data.entity.quote_currency;
    const incl = state.a2PeakMode === "incl";
    const evRows = a2.events
      .map(
        (ev) => `<tr>
          <td>${esc(ev.tx_date)}</td>
          <td>${esc(ev.flow_type)}</td>
          <td>${esc(ev.description)}</td>
          <td class="num">${numFmt(ev.cash_flow_ccy, 2)}</td>
          <td class="num">${numFmt(ev.running_ccy, 2)}</td>
          <td class="num">${numFmt(ev.sbi_rate, 2)}</td>
          <td class="num">${inr(ev.running_inr)}</td>
        </tr>`
      )
      .join("");
    body.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi"><div class="kpi-label">Opening Cash (${esc(ccy)})</div><div class="kpi-val">${numFmt(a2.opening_cash_ccy, 2)}</div><div class="kpi-sub">${inr(a2.opening_cash_inr)}</div></div>
        <div class="kpi ${incl ? "amber" : ""}"><div class="kpi-label">Peak Incl. Wire</div><div class="kpi-val">${numFmt(a2.peak_cash_incl_wire_ccy, 2)}</div><div class="kpi-sub">${esc(a2.peak_cash_incl_wire_date)} · ${inr(a2.peak_cash_incl_wire_inr)}</div></div>
        <div class="kpi ${!incl ? "amber" : ""}"><div class="kpi-label">Peak Excl. Wire</div><div class="kpi-val">${numFmt(a2.peak_cash_excl_wire_ccy, 2)}</div><div class="kpi-sub">${esc(a2.peak_cash_excl_wire_date)} · ${inr(a2.peak_cash_excl_wire_inr)}</div></div>
        <div class="kpi green"><div class="kpi-label">Closing Cash (${esc(ccy)})</div><div class="kpi-val">${numFmt(a2.closing_cash_ccy, 2)}</div><div class="kpi-sub">${inr(a2.closing_cash_inr)}</div></div>
      </div>
      <div class="btn-row" style="justify-content:space-between; margin-bottom:0.75rem;">
        <div class="btn-row">
          <button type="button" class="btn btn-sm ${incl ? "btn-primary" : ""}" id="btnA2Incl">Use Peak Incl. Wire</button>
          <button type="button" class="btn btn-sm ${!incl ? "btn-primary" : ""}" id="btnA2Excl">Use Peak Excl. Wire</button>
        </div>
        ${copyBtnHtml(incl ? "a2_tsv" : "a2_tsv_excl_wire", "Copy 2-Row Table A2 for Winman")}
      </div>
      <div tabindex="0" role="region" aria-label="Custodial Cash Ledger" class="table-wrapper">
        <table>
          <thead><tr><th>Date</th><th>Type</th><th>Description</th><th class="num">Flow (${esc(ccy)})</th><th class="num">Running (${esc(ccy)})</th><th class="num">SBI Rate</th><th class="num">Running (₹)</th></tr></thead>
          <tbody>${evRows}</tbody>
        </table>
      </div>
    `;
    body.querySelector("#btnA2Incl").addEventListener("click", () => { state.a2PeakMode = "incl"; renderA2Tab(p); });
    body.querySelector("#btnA2Excl").addEventListener("click", () => { state.a2PeakMode = "excl"; renderA2Tab(p); });
  }

  function renderCgTab(p) {
    const comp = p.computation;
    const body = document.getElementById("body-cg");
    if (!comp) {
      body.innerHTML = `<div class="callout fail">Fix failing Reconciliation Gates first to view Schedule CG / OS / FTC.</div>`;
      return;
    }
    const cgSum = p.winman.cg_summary;
    const quirkWarn = cgSum.stcg.warning ? `<div class="callout warn"><strong>Winman Alert Note:</strong> ${esc(cgSum.stcg.warning)}</div>` : "";
    const cgRows = comp.cg_lots
      .map(
        (x) => `<tr class="${[729, 730, 731].includes(x.holding_days) ? "highlight-quirk" : ""}">
          <td>${esc(x.acq_date)}</td>
          <td>${esc(x.sale_date)}</td>
          <td>${esc(x.plan_bucket)}</td>
          <td class="num">${esc(x.holding_days)}</td>
          <td><span class="pill ${x.classification === "LTCG" ? "pass" : "warn"}">${esc(x.classification)}</span></td>
          <td class="num">${numFmt(x.units, 6)}</td>
          <td class="num">${numFmt(x.r115_acq_rate, 2)}</td>
          <td class="num">${inr(x.cost_inr)}</td>
          <td class="num">${numFmt(x.r115_sale_rate, 2)}</td>
          <td class="num">${inr(x.sale_inr)}</td>
          <td class="num">${inr(x.gain_inr)}</td>
        </tr>`
      )
      .join("");
    const divRows = comp.dividends_all
      .map(
        (d) => `<tr>
          <td>${esc(d.pay_date)}</td>
          <td>${esc(d.ex_div_date || "—")}</td>
          <td class="num">${numFmt(d.gross_ccy, 2)}</td>
          <td class="num">${numFmt(d.wht_ccy, 2)}</td>
          <td class="num">${numFmt(d.exact_sbi_rate, 2)}</td>
          <td class="num">${inr(d.gross_fa_inr)}</td>
          <td class="num">${numFmt(d.r115_rate, 2)}</td>
          <td class="num">${inr(d.gross_r115_inr)}</td>
          <td class="num">${inr(d.wht_r115_inr)}</td>
          <td>${d.in_cy_fa ? "CY " : ""}${d.in_fy_os ? "FY" : ""}</td>
        </tr>`
      )
      .join("");

    body.innerHTML = `
      <div class="two-col" style="margin-bottom:0.85rem;">
        <div class="card" style="margin:0;">
          <h3 style="margin:0 0 0.4rem;font-size:14px;color:var(--navy);">LTCG (&gt; 24m, s. 112(1)(a) 12.5% no indexation)</h3>
          <div style="font-size:12px;color:var(--muted);margin-bottom:0.5rem;">${esc(cgSum.ltcg.winman_path)}</div>
          <div class="kpi-grid" style="margin:0;">
            <div class="kpi green"><div class="kpi-label">FVC (${cgSum.ltcg.lots} lots)</div><div class="kpi-val">${inr(comp.ltcg_fvc_inr, 0)}</div></div>
            <div class="kpi"><div class="kpi-label">Cost</div><div class="kpi-val">${inr(comp.ltcg_cost_inr, 0)}</div></div>
            <div class="kpi"><div class="kpi-label">Gain</div><div class="kpi-val">${inr(comp.ltcg_gain_inr, 0)}</div></div>
          </div>
        </div>
        <div class="card" style="margin:0;">
          <h3 style="margin:0 0 0.4rem;font-size:14px;color:var(--navy);">STCG (&le; 24m, Slab Rate, NOT s. 111A)</h3>
          <div style="font-size:12px;color:var(--muted);margin-bottom:0.5rem;">${esc(cgSum.stcg.winman_path)}</div>
          <div class="kpi-grid" style="margin:0;">
            <div class="kpi amber"><div class="kpi-label">FVC (${cgSum.stcg.lots} lots)</div><div class="kpi-val">${inr(comp.stcg_fvc_inr, 0)}</div></div>
            <div class="kpi"><div class="kpi-label">Cost</div><div class="kpi-val">${inr(comp.stcg_cost_inr, 0)}</div></div>
            <div class="kpi"><div class="kpi-label">Gain</div><div class="kpi-val">${inr(comp.stcg_gain_inr, 0)}</div></div>
          </div>
        </div>
      </div>
      ${quirkWarn}
      <h3 style="margin:0.8rem 0 0.45rem;font-size:14px;color:var(--navy);">Schedule OS &amp; Form 67 Relief u/s 90 (Rule 128(5))</h3>
      <div class="kpi-grid">
        <div class="kpi"><div class="kpi-label">FY Gross Dividend</div><div class="kpi-val">${inr(comp.fy_os_gross_inr)}</div><div class="kpi-sub">${numFmt(comp.fy_os_gross_ccy, 2)}</div></div>
        <div class="kpi"><div class="kpi-label">Foreign WHT Paid</div><div class="kpi-val">${inr(comp.fy_os_wht_inr)}</div><div class="kpi-sub">${numFmt(comp.fy_os_wht_ccy, 2)}</div></div>
        <div class="kpi"><div class="kpi-label">Tax Payable in India</div><div class="kpi-val">${comp.ftc_tax_payable_india_inr !== null ? inr(comp.ftc_tax_payable_india_inr, 0) : "Enter %"}</div><div class="kpi-sub">Set Avg Tax Rate % above &amp; Save</div></div>
        <div class="kpi green"><div class="kpi-label">FTC Relief Claimed</div><div class="kpi-val">${comp.ftc_relief_inr !== null ? inr(comp.ftc_relief_inr, 0) : "Enter %"}</div><div class="kpi-sub">${copyBtnHtml("ftc_tsv", "Copy Form 67 Row")}</div></div>
      </div>
      <div tabindex="0" role="region" aria-label="Dividends Cross-Walk" class="table-wrapper" style="margin-bottom:1rem;">
        <table>
          <thead><tr><th>Pay Date</th><th>Ex-Div</th><th class="num">Gross</th><th class="num">WHT</th><th class="num">Exact SBI</th><th class="num">FA (₹)</th><th class="num">R115 Rate</th><th class="num">OS (₹)</th><th class="num">WHT (₹)</th><th>Period</th></tr></thead>
          <tbody>${divRows}</tbody>
        </table>
      </div>
      <h3 style="margin:0.8rem 0 0.45rem;font-size:14px;color:var(--navy);">Lot-wise Capital Gains (${comp.cg_lots.length} Sold Lots — Yellow = 729–731 day boundary!)</h3>
      <div tabindex="0" role="region" aria-label="Capital Gains Lots" class="table-wrapper">
        <table>
          <thead><tr><th>Acq Date</th><th>Sale Date</th><th>Bucket</th><th class="num">Days</th><th>Class</th><th class="num">Units</th><th class="num">R115 Acq</th><th class="num">Cost (₹)</th><th class="num">R115 Sale</th><th class="num">FVC (₹)</th><th class="num">Gain (₹)</th></tr></thead>
          <tbody>${cgRows}</tbody>
        </table>
      </div>
    `;
  }

  function renderFastdsTab(p) {
    const fd = p.fastds;
    const body = document.getElementById("body-fastds");
    if (!fd) {
      body.innerHTML = `<div class="callout info">FAST-DS 2026 valuation snapshot applies specifically to AY 2026–27 (31-Mar-2026 snapshot).</div>`;
      return;
    }
    body.innerHTML = `
      <div class="callout warn">
        <strong>Extended Deadline: ${esc(fd.deadline)}</strong> — ${esc(fd.deadline_note)}
      </div>
      <div class="kpi-grid">
        <div class="kpi"><div class="kpi-label">Valuation Date</div><div class="kpi-val">${esc(fd.valuation_date)}</div><div class="kpi-sub">FBIL Rate: ₹${numFmt(fd.fx_rate_used, 4)} / ${esc(fd.currency)}</div></div>
        <div class="kpi"><div class="kpi-label">Units Held (${esc(fd.valuation_date)})</div><div class="kpi-val">${numFmt(fd.units_on_val_date, 6)}</div><div class="kpi-sub">Close: ${esc(fd.currency)} ${numFmt(fd.market_price_ccy, 2)}</div></div>
        <div class="kpi"><div class="kpi-label">This Account Value</div><div class="kpi-val">${inr(fd.total_inr)}</div><div class="kpi-sub">MV ${numFmt(fd.market_value_ccy, 2)} + Cash ${numFmt(fd.cash_on_val_date_ccy, 2)}</div></div>
        <div class="kpi ${fd.bma_20l_relief_applies ? "green" : "red"}"><div class="kpi-label">BMA ₹20L Relief</div><div class="kpi-val">${fd.bma_20l_relief_applies ? "APPLIES" : "EXCEEDS"}</div><div class="kpi-sub">Agg: ${inr(fd.aggregate_movable_assets_inr)}</div></div>
      </div>
      <div class="callout info"><strong>Category:</strong> ${esc(fd.category_hint)}<br>${esc(fd.note)}</div>
      <p style="font-size:12.5px;color:var(--muted);">Tip: Update <strong>Other Foreign Movable (₹)</strong> in the header strip above and click <strong>Save Changes</strong> to re-test the ₹20 Lakh threshold across all overseas accounts.</p>
    `;
  }

  function renderTxTab(p) {
    const cf = p.case;
    const locked = cf.status === "LOCKED";
    const txs = cf.data.transactions || [];
    const txRows = txs
      .map(
        (t, i) => `<tr>
          <td>${esc(t.tx_id)}</td>
          <td><input class="cell-inp" type="date" data-tx-i="${i}" data-f="tx_date" value="${esc(t.tx_date)}" ${locked ? "disabled" : ""}></td>
          <td><select class="cell-inp" data-tx-i="${i}" data-f="tx_type" ${locked ? "disabled" : ""}>${state.enums.tx_types.map((tt) => `<option value="${esc(tt)}" ${tt === t.tx_type ? "selected" : ""}>${esc(tt)}</option>`).join("")}</select></td>
          <td><select class="cell-inp" data-tx-i="${i}" data-f="plan_bucket" ${locked ? "disabled" : ""}>${state.enums.plan_buckets.map((bk) => `<option value="${esc(bk)}" ${bk === t.plan_bucket ? "selected" : ""}>${esc(bk)}</option>`).join("")}</select></td>
          <td><input class="cell-inp" style="text-align:right;" data-tx-i="${i}" data-f="units" value="${esc(t.units)}" ${locked ? "disabled" : ""}></td>
          <td><input class="cell-inp" style="text-align:right;" data-tx-i="${i}" data-f="unit_price" value="${esc(t.unit_price)}" ${locked ? "disabled" : ""}></td>
          <td><input class="cell-inp" style="text-align:right;" data-tx-i="${i}" data-f="cash_amount" value="${esc(t.cash_amount)}" ${locked ? "disabled" : ""}></td>
          <td><input class="cell-inp" style="text-align:right;" data-tx-i="${i}" data-f="book_value" value="${esc(t.book_value)}" ${locked ? "disabled" : ""}></td>
          <td><button type="button" class="btn btn-danger btn-sm del-tx-btn" data-tx-i="${i}" ${locked ? "disabled" : ""}>Del</button></td>
        </tr>`
      )
      .join("");

    const auditRows = (cf.audit_log || [])
      .slice()
      .reverse()
      .map(
        (a) => `<tr>
          <td>${esc((a.timestamp || "").slice(0, 19).replace("T", " "))}</td>
          <td><strong>${esc(a.action)}</strong></td>
          <td>${esc(a.actor || "—")}</td>
          <td>${esc(a.reason || "—")}</td>
        </tr>`
      )
      .join("");

    document.getElementById("body-tx").innerHTML = `
      <div class="btn-row" style="justify-content:space-between; margin-bottom:0.65rem;">
        <strong>Transactions (${txs.length}) — click Save Changes above to re-run all 5 Gates</strong>
        <button type="button" class="btn btn-sm" id="addTxRowBtn" ${locked ? "disabled" : ""}>+ Add Transaction Row</button>
      </div>
      <div tabindex="0" role="region" aria-label="Editable Transactions" class="table-wrapper" style="margin-bottom:1rem;">
        <table>
          <thead><tr><th>ID</th><th>Date</th><th>Type</th><th>Bucket</th><th class="num">Units</th><th class="num">Price</th><th class="num">Cash Flow</th><th class="num">Book Value</th><th></th></tr></thead>
          <tbody>${txRows}</tbody>
        </table>
      </div>
      <div class="field" style="margin:0.85rem 0 1rem;">
        <label for="inpReviewerNotes"><strong>Reviewer Notes / Special Observations</strong> (optional — prints in Audit Working Paper PDF Section 6)</label>
        <textarea id="inpReviewerNotes" rows="3" placeholder="e.g. Form 16 Part B verified for employer match perquisite; NR4 certificate received..." ${locked ? "disabled" : ""}>${esc(cf.reviewer_notes || "")}</textarea>
      </div>
      <h3 style="margin:0.8rem 0 0.45rem;font-size:14px;color:var(--navy);">Audit Trail (Immutable Log)</h3>
      <div tabindex="0" role="region" aria-label="Audit Log" class="table-wrapper">
        <table>
          <thead><tr><th>Timestamp</th><th>Action</th><th>Actor</th><th>Reason</th></tr></thead>
          <tbody>${auditRows}</tbody>
        </table>
      </div>
    `;

    document.getElementById("body-tx").querySelectorAll("[data-tx-i][data-f]").forEach((el) => {
      el.addEventListener("change", () => {
        const i = Number(el.dataset.txI);
        cf.data.transactions[i][el.dataset.f] = el.value;
      });
    });
    document.getElementById("body-tx").querySelectorAll(".del-tx-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        cf.data.transactions.splice(Number(btn.dataset.txI), 1);
        renderTxTab(p);
      });
    });
    document.getElementById("addTxRowBtn").addEventListener("click", () => {
      cf.data.transactions.push({
        tx_id: `M${Date.now().toString().slice(-4)}`,
        tx_date: new Date().toISOString().slice(0, 10),
        tx_type: "BUY",
        plan_bucket: "GENERAL",
        units: "0",
        unit_price: "0",
        cash_amount: "0",
        book_value: "0",
      });
      renderTxTab(p);
    });
  }

  // Global copy button handler
  document.addEventListener("click", (e) => {
    const copyBtn = e.target.closest("[data-copy-key]");
    if (copyBtn && state.activePayload && state.activePayload.winman) {
      copyText(copyBtn, state.activePayload.winman[copyBtn.dataset.copyKey] || "");
      return;
    }
    const openBtn = e.target.closest(".open-case-btn");
    if (openBtn) {
      openCase(openBtn.dataset.cid, openBtn.dataset.ay);
      return;
    }
    const zoomBtn = e.target.closest("[data-zoom-src]");
    if (zoomBtn) {
      document.getElementById("lbImg").src = zoomBtn.dataset.zoomSrc;
      document.getElementById("lbImg").alt = zoomBtn.dataset.zoomCap || "Screenshot";
      document.getElementById("lbCaption").textContent = zoomBtn.dataset.zoomCap || "Screenshot";
      document.getElementById("dlgLightbox").showModal();
    }
  });
  document.getElementById("closeLightboxBtn").addEventListener("click", () => {
    document.getElementById("dlgLightbox").close();
  });

  // Top navigation
  document.getElementById("brandHomeBtn").addEventListener("click", () => { showView("dashboard"); loadCases(); });
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      showView(btn.dataset.nav);
      if (btn.dataset.nav === "dashboard") loadCases();
    });
  });
  document.getElementById("backToDashBtn").addEventListener("click", () => { showView("dashboard"); loadCases(); });
  document.getElementById("searchCases").addEventListener("input", renderDashboard);
  document.getElementById("filterAy").addEventListener("change", renderDashboard);
  document.getElementById("filterStatus").addEventListener("change", renderDashboard);
  document.getElementById("refreshDashBtn").addEventListener("click", loadCases);

  // Case actions
  document.getElementById("saveCaseBtn").addEventListener("click", async () => {
    const p = state.activePayload;
    if (!p) return;
    const cf = p.case;
    try {
      const updated = await api(`/api/cases/${encodeURIComponent(cf.client_id)}/${encodeURIComponent(cf.assessment_year)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_version: cf.version,
          actor: document.getElementById("inpPreparedBy").value.trim(),
          prepared_by: document.getElementById("inpPreparedBy").value.trim(),
          reviewed_by: document.getElementById("inpReviewedBy").value.trim(),
          residential_status: document.getElementById("inpResStatus").value,
          average_tax_rate_pct: document.getElementById("inpAvgTaxRate").value.trim(),
          other_foreign_movable_assets_inr: document.getElementById("inpOtherAssets").value.trim() || "0",
          use_exact_peak_floor_sale: document.getElementById("chkPeakFloor").checked,
          use_prev_weekday_for_rule115_if_sat: document.getElementById("chkPrevWd").checked,
          reviewer_notes: document.getElementById("inpReviewerNotes") ? document.getElementById("inpReviewerNotes").value : (cf.reviewer_notes || ""),
          transactions: cf.data.transactions,
        }),
      });
      state.activePayload = updated;
      renderCaseWorkspace();
      toast(`Saved v${updated.case.version} — gates & calculations refreshed.`);
    } catch (err) {
      toast(err.message, true);
    }
  });

  document.getElementById("lockToggleBtn").addEventListener("click", async () => {
    const p = state.activePayload;
    if (!p) return;
    const cf = p.case;
    if (cf.status === "LOCKED") {
      document.getElementById("ulActor").value = cf.reviewed_by || cf.prepared_by || "";
      document.getElementById("ulReason").value = "";
      document.getElementById("dlgUnlock").showModal();
      return;
    }
    try {
      const actor = document.getElementById("inpReviewedBy").value.trim() || document.getElementById("inpPreparedBy").value.trim();
      const locked = await api(`/api/cases/${encodeURIComponent(cf.client_id)}/${encodeURIComponent(cf.assessment_year)}/lock`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ actor }),
      });
      state.activePayload = locked;
      renderCaseWorkspace();
      toast("Case Finalized & Locked (rates frozen for audit).");
    } catch (err) {
      toast(err.message, true);
    }
  });

  document.getElementById("cancelUnlockBtn").addEventListener("click", () => document.getElementById("dlgUnlock").close());
  document.getElementById("formUnlock").addEventListener("submit", async (e) => {
    e.preventDefault();
    const cf = state.activePayload.case;
    try {
      const unlocked = await api(`/api/cases/${encodeURIComponent(cf.client_id)}/${encodeURIComponent(cf.assessment_year)}/unlock`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          actor: document.getElementById("ulActor").value.trim(),
          reason: document.getElementById("ulReason").value.trim(),
        }),
      });
      document.getElementById("dlgUnlock").close();
      state.activePayload = unlocked;
      renderCaseWorkspace();
      toast("Case unlocked & reason logged.");
    } catch (err) {
      toast(err.message, true);
    }
  });

  // Roll forward
  document.getElementById("rollForwardBtn").addEventListener("click", () => {
    document.getElementById("rfActor").value = state.activePayload.case.prepared_by || "";
    document.getElementById("rfToAy").value = "2027-28";
    document.getElementById("dlgRoll").showModal();
  });
  document.getElementById("cancelRollBtn").addEventListener("click", () => document.getElementById("dlgRoll").close());
  document.getElementById("formRoll").addEventListener("submit", async (e) => {
    e.preventDefault();
    const cf = state.activePayload.case;
    try {
      const rolled = await api(`/api/cases/${encodeURIComponent(cf.client_id)}/${encodeURIComponent(cf.assessment_year)}/roll-forward`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          to_ay: document.getElementById("rfToAy").value,
          actor: document.getElementById("rfActor").value.trim(),
        }),
      });
      document.getElementById("dlgRoll").close();
      state.activePayload = rolled;
      renderCaseWorkspace();
      toast(`Created AY ${rolled.case.assessment_year} with open lots only!`);
    } catch (err) {
      toast(err.message, true);
    }
  });

  // Sync FX / OHLC
  document.getElementById("syncRatesBtn").addEventListener("click", async () => {
    const cf = state.activePayload.case;
    try {
      toast("Syncing public SBI & OHLC data...");
      const res = await api(`/api/cases/${encodeURIComponent(cf.client_id)}/${encodeURIComponent(cf.assessment_year)}/sync-rates`, { method: "POST" });
      state.activePayload = res;
      renderCaseWorkspace();
      const st = res.sync_status || {};
      const errs = [st.sbi_error, st.ohlc_error].filter(Boolean);
      if (errs.length) {
        toast(`Sync partial/failed (kept existing cache): ${errs.join(" | ")}`, true);
      } else {
        const oks = [st.sbi, st.ohlc].filter(Boolean).join(" · ");
        toast(`Fresh rates downloaded (${oks || "done"}).`);
      }
    } catch (err) {
      toast(err.message, true);
    }
  });

  // Exports
  function exportUrl(kind) {
    const cf = state.activePayload.case;
    return `/api/cases/${encodeURIComponent(cf.client_id)}/${encodeURIComponent(cf.assessment_year)}/export/${kind}`;
  }
  document.getElementById("exportExcelBtn").addEventListener("click", () => { window.location.href = exportUrl("excel"); });
  document.getElementById("exportHtmlBtn").addEventListener("click", () => { window.open(exportUrl("html"), "_blank", "noopener"); });
  document.getElementById("exportPdfBtn").addEventListener("click", () => { window.location.href = exportUrl("pdf"); });
  document.getElementById("exportZipBtn").addEventListener("click", () => { window.location.href = exportUrl("bundle"); });

  // New Case Modal
  document.getElementById("openNewCaseBtn").addEventListener("click", () => {
    document.getElementById("ncError").hidden = true;
    document.getElementById("formNewCase").reset();
    document.getElementById("dlgNewCase").showModal();
  });
  ["closeNewCaseBtn", "cancelNewCaseBtn"].forEach((id) => {
    document.getElementById(id).addEventListener("click", () => document.getElementById("dlgNewCase").close());
  });
  document.getElementById("formNewCase").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = document.getElementById("ncError");
    errEl.hidden = true;
    const file = document.getElementById("ncFile").files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("client_id", document.getElementById("ncClientId").value.trim());
    fd.append("client_label", document.getElementById("ncClientLabel").value.trim());
    fd.append("assessment_year", document.getElementById("ncAy").value);
    fd.append("adapter", document.getElementById("ncAdapter").value);
    fd.append("prepared_by", document.getElementById("ncPreparedBy").value.trim());
    fd.append("ticker_override", document.getElementById("ncTicker").value.trim());
    const btn = document.getElementById("submitNewCaseBtn");
    btn.disabled = true;
    try {
      const payload = await api("/api/cases/upload", { method: "POST", body: fd });
      document.getElementById("dlgNewCase").close();
      state.activePayload = payload;
      renderCaseWorkspace();
      showView("case");
      selectTab("recon");
      toast(`Created ${payload.case.client_label} (AY ${payload.case.assessment_year}).`);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.hidden = false;
    } finally {
      btn.disabled = false;
    }
  });

  // Import Bundle Modal
  document.getElementById("openImportBundleBtn").addEventListener("click", () => {
    document.getElementById("ibError").hidden = true;
    document.getElementById("formImport").reset();
    document.getElementById("dlgImport").showModal();
  });
  document.getElementById("cancelImportBtn").addEventListener("click", () => document.getElementById("dlgImport").close());
  document.getElementById("formImport").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = document.getElementById("ibError");
    errEl.hidden = true;
    const file = document.getElementById("ibFile").files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("overwrite", document.getElementById("ibOverwrite").checked ? "true" : "false");
    try {
      const payload = await api("/api/cases/import-bundle", { method: "POST", body: fd });
      document.getElementById("dlgImport").close();
      state.activePayload = payload;
      renderCaseWorkspace();
      showView("case");
      toast("Bundle checksum verified & restored.");
    } catch (err) {
      errEl.textContent = err.message;
      errEl.hidden = false;
    }
  });

  // Settings
  function fillSettingsForm(bs) {
    document.getElementById("setShowBranding").checked = !!bs.show_ca_branding;
    document.getElementById("setPracticeType").value = bs.practice_type || "PROPRIETORSHIP";
    document.getElementById("setAutoWp").checked = bs.auto_wp_ref !== false;
    document.getElementById("setShowUdin").checked = bs.show_udin_line !== false;
    document.getElementById("setIncludeLegalSop").checked = bs.include_legal_sop !== false;
    document.getElementById("setWpPrefix").value = bs.wp_prefix || "FA";
    document.getElementById("setFirmName").value = bs.firm_name || "";
    document.getElementById("setFrn").value = bs.frn || "";
    document.getElementById("setPropName").value = bs.proprietor_name || "";
    document.getElementById("setMemNo").value = bs.membership_no || "";
    document.getElementById("setAddress").value = bs.address || "";
    document.getElementById("setPartners").value = (bs.partner_names || []).join(", ");
    document.getElementById("setStaff").value = (bs.staff_names || []).join(", ");
  }

  document.getElementById("saveSettingsBtn").addEventListener("click", async () => {
    const splitCsv = (id) => document.getElementById(id).value.split(",").map((s) => s.trim()).filter(Boolean);
    const body = {
      show_ca_branding: document.getElementById("setShowBranding").checked,
      practice_type: document.getElementById("setPracticeType").value,
      auto_wp_ref: document.getElementById("setAutoWp").checked,
      show_udin_line: document.getElementById("setShowUdin").checked,
      include_legal_sop: document.getElementById("setIncludeLegalSop").checked,
      wp_prefix: document.getElementById("setWpPrefix").value.trim() || "FA",
      firm_name: document.getElementById("setFirmName").value.trim(),
      frn: document.getElementById("setFrn").value.trim(),
      proprietor_name: document.getElementById("setPropName").value.trim(),
      membership_no: document.getElementById("setMemNo").value.trim(),
      address: document.getElementById("setAddress").value.trim(),
      partner_names: splitCsv("setPartners"),
      staff_names: splitCsv("setStaff"),
      logo_filename: state.settings?.logo_filename || "",
    };
    try {
      const saved = await api("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      state.settings = saved;
      populateStaffDatalist(saved);
      toast("Office Settings & Branding toggles saved.");
    } catch (err) {
      toast(err.message, true);
    }
  });

  bootstrap().catch((err) => toast(`Startup error: ${err.message}`, true));
})();
