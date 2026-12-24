(() => {
  "use strict";

  const state = {
    section: "dashboard",
    summary: { has_dataset: false },
    dashSettings: { sparsity: 70, iqr: 1.5 },
    explorerN: 10,
    dashTab: "missing",
    explorerTab: "schema",
    cleanTab: "markers",
    edaTab: "desc",
    prepTab: "preview",
    vizType: "Histogram",
    openNavSection: "dashboard",
    hasRenderedChart: false,
    filterMeta: [],
    activeFilters: {},
    lastPrepResult: null,
  };

  const $ = (id) => document.getElementById(id);
  const esc = (v) =>
    String(v ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  function fmt(v) {
    if (v === null || v === undefined || v === "") return "—";
    if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString() : Number(v.toFixed(4)).toLocaleString();
    return String(v);
  }

  function setLoading(on) {
    $("loading-bar").classList.toggle("hidden", !on);
  }

  function toast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    $("toast-container").appendChild(el);
    setTimeout(() => el.remove(), 3800);
  }

  async function api(url, opts = {}) {
    setLoading(true);
    try {
      const res = await fetch(url, opts);
      const isJson = (res.headers.get("content-type") || "").includes("application/json");
      const data = isJson ? await res.json() : await res.text();
      if (!res.ok) {
        const msg = isJson && data.error ? data.error : `Request failed (${res.status})`;
        throw new Error(msg);
      }
      return data;
    } finally {
      setLoading(false);
    }
  }

  function postJson(url, body) {
    return api(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
  }

  function renderTable(payload, emptyMsg = "No records to display.") {
    if (!payload || !payload.columns || payload.columns.length === 0 || payload.rows.length === 0) {
      return `<div class="alert alert-info">${esc(emptyMsg)}</div>`;
    }
    const ths = payload.columns.map((c) => `<th>${esc(c)}</th>`).join("");
    const trs = payload.rows
      .map(
        (r) =>
          `<tr>${r
            .map((cell) => {
              const txt = cell === null || cell === undefined ? "" : String(cell);
              return `<td title="${esc(txt)}">${esc(txt)}</td>`;
            })
            .join("")}</tr>`
      )
      .join("");
    const note = payload.truncated
      ? `<div class="table-note">Showing first ${payload.rows.length.toLocaleString()} of ${payload.total_rows.toLocaleString()} rows.</div>`
      : `<div class="table-note">${payload.total_rows.toLocaleString()} row(s).</div>`;
    return `<div class="table-wrap"><table class="data-table"><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table></div>${note}`;
  }

  function kpiCard(label, value, delta = "", tone = "") {
    const toneCls = tone ? ` tone-${tone}` : "";
    return `<div class="kpi-card${toneCls}">
      <div class="kpi-label">${esc(label)}</div>
      <div class="kpi-value">${esc(value)}</div>
      ${delta ? `<div class="kpi-delta">${esc(delta)}</div>` : ""}
    </div>`;
  }

  function pageHeader(title, subtitle = "", badgeText = "", badgeTone = "info") {
    return `<div class="page-header">
      <div>
        <h1 class="page-title">${esc(title)}</h1>
        ${subtitle ? `<p class="page-subtitle">${esc(subtitle)}</p>` : ""}
      </div>
      ${badgeText ? `<span class="badge badge-${esc(badgeTone)}">${esc(badgeText)}</span>` : ""}
    </div>`;
  }

  function selectOptions(arr, selected = []) {
    const set = new Set(Array.isArray(selected) ? selected : [selected]);
    return (arr || [])
      .map((v) => `<option value="${esc(v)}" ${set.has(v) ? "selected" : ""}>${esc(v)}</option>`)
      .join("");
  }

  function getMulti(el) {
    return el ? Array.from(el.selectedOptions).map((o) => o.value) : [];
  }

  let _msEnhancing = false;
  function enhanceMultiSelects(root = document) {
    if (_msEnhancing || !root) return;
    _msEnhancing = true;
    try {
      const selects = root.querySelectorAll("select[multiple]:not([data-ms-enhanced])");
      selects.forEach((sel) => {
        sel.setAttribute("data-ms-enhanced", "1");
        sel.classList.add("ms-native-hidden");

        const opts = Array.from(sel.options);
        const widget = document.createElement("div");
        widget.className = "ms-widget";

        const toolbar = document.createElement("div");
        toolbar.className = "ms-toolbar";

        let searchInput = null;
        if (opts.length >= 6) {
          searchInput = document.createElement("input");
          searchInput.type = "text";
          searchInput.className = "ms-search";
          searchInput.placeholder = "Filter...";
          searchInput.setAttribute("aria-label", "Filter options");
          toolbar.appendChild(searchInput);
        }

        const countBadge = document.createElement("span");
        countBadge.className = "ms-count";

        const actions = document.createElement("div");
        actions.className = "ms-actions";

        const btnAll = document.createElement("button");
        btnAll.type = "button";
        btnAll.className = "ms-mini-btn";
        btnAll.textContent = "All";

        const btnClear = document.createElement("button");
        btnClear.type = "button";
        btnClear.className = "ms-mini-btn";
        btnClear.textContent = "Clear";

        actions.appendChild(btnAll);
        actions.appendChild(btnClear);
        toolbar.appendChild(countBadge);
        toolbar.appendChild(actions);

        const list = document.createElement("div");
        list.className = "ms-list";

        const items = [];
        const updateCount = () => {
          const n = Array.from(sel.selectedOptions).length;
          countBadge.textContent = `${n} selected`;
        };

        if (opts.length === 0) {
          const empty = document.createElement("div");
          empty.className = "ms-empty";
          empty.textContent = "No options available";
          list.appendChild(empty);
        } else {
          opts.forEach((opt) => {
            const row = document.createElement("button");
            row.type = "button";
            row.className = "ms-item" + (opt.selected ? " is-selected" : "");
            row.setAttribute("aria-pressed", String(opt.selected));
            row.title = opt.textContent || opt.value;

            const span = document.createElement("span");
            span.className = "ms-item-label";
            span.textContent = opt.textContent || opt.value;

            row.addEventListener("click", () => {
              const next = !opt.selected;
              opt.selected = next;
              row.classList.toggle("is-selected", next);
              row.setAttribute("aria-pressed", String(next));
              updateCount();
              sel.dispatchEvent(new Event("change", { bubbles: true }));
            });

            row.appendChild(span);
            list.appendChild(row);
            items.push({ opt, row, text: (opt.textContent || opt.value).toLowerCase() });
          });
        }

        const emptySearch = document.createElement("div");
        emptySearch.className = "ms-empty";
        emptySearch.style.display = "none";
        emptySearch.textContent = "No matches";
        list.appendChild(emptySearch);

        if (searchInput) {
          searchInput.addEventListener("input", () => {
            const q = searchInput.value.trim().toLowerCase();
            let visible = 0;
            items.forEach((it) => {
              const match = !q || it.text.includes(q);
              it.row.classList.toggle("ms-hidden", !match);
              if (match) visible++;
            });
            emptySearch.style.display = items.length > 0 && visible === 0 ? "block" : "none";
          });
        }

        btnAll.addEventListener("click", () => {
          let changed = false;
          items.forEach((it) => {
            if (!it.row.classList.contains("ms-hidden") && !it.opt.selected) {
              it.opt.selected = true;
              it.row.classList.add("is-selected");
              it.row.setAttribute("aria-pressed", "true");
              changed = true;
            }
          });
          if (changed) {
            updateCount();
            sel.dispatchEvent(new Event("change", { bubbles: true }));
          }
        });

        btnClear.addEventListener("click", () => {
          let changed = false;
          items.forEach((it) => {
            if (it.opt.selected) {
              it.opt.selected = false;
              it.row.classList.remove("is-selected");
              it.row.setAttribute("aria-pressed", "false");
              changed = true;
            }
          });
          if (changed) {
            updateCount();
            sel.dispatchEvent(new Event("change", { bubbles: true }));
          }
        });

        updateCount();
        widget.appendChild(toolbar);
        widget.appendChild(list);
        sel.insertAdjacentElement("afterend", widget);
      });
    } finally {
      _msEnhancing = false;
    }
  }

  function updateSidebar() {
    const s = state.summary;
    const chip = $("dataset-chip");
    const ctrl = $("pipeline-controls");
    const sheetWrap = $("sheet-selector-wrap");

    if (!s.has_dataset) {
      chip.classList.add("hidden");
      ctrl.classList.add("hidden");
      sheetWrap.classList.add("hidden");
      return;
    }

    chip.classList.remove("hidden");
    ctrl.classList.remove("hidden");
    $("chip-filename").textContent = s.meta?.filename || "dataset";
    $("chip-filename").title = s.meta?.filename || "";
    $("chip-meta").textContent = `${s.rows.toLocaleString()} rows × ${s.cols.toLocaleString()} cols`;

    const sheets = s.meta?.sheet_names || [];
    if (sheets.length > 1) {
      sheetWrap.classList.remove("hidden");
      $("sheet-selector").innerHTML = selectOptions(sheets, s.meta?.sheet_name);
    } else {
      sheetWrap.classList.add("hidden");
    }

    $("btn-undo").disabled = !(s.undo_count > 0);
    $("btn-reset").disabled = !(s.cleaning_steps > 0 || s.has_preprocessed);
    $("sidebar-stats").textContent = `Steps: ${s.cleaning_steps} · Charts: ${s.saved_charts.length} · ML: ${
      s.has_preprocessed ? "Ready" : "Not run"
    }`;
  }

  function getPlotlyThemePatch() {
    const dark = document.documentElement.dataset.theme === "dark";
    const text = dark ? "#e2e8f0" : "#0f172a";
    const muted = dark ? "#94a3b8" : "#475569";
    const grid = dark ? "rgba(148, 163, 184, 0.14)" : "rgba(15, 23, 42, 0.08)";
    const zero = dark ? "rgba(148, 163, 184, 0.28)" : "rgba(15, 23, 42, 0.18)";
    return {
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      "font.color": muted,
      "title.font.color": text,
      "xaxis.gridcolor": grid,
      "xaxis.zerolinecolor": zero,
      "xaxis.tickfont.color": muted,
      "xaxis.title.font.color": text,
      "yaxis.gridcolor": grid,
      "yaxis.zerolinecolor": zero,
      "yaxis.tickfont.color": muted,
      "yaxis.title.font.color": text,
      "legend.font.color": muted,
    };
  }

  function applyPlotlyTheme(elId = "vz-stage") {
    const el = $(elId);
    if (!el || !el.data || typeof Plotly === "undefined") return;
    try {
      Plotly.relayout(el, getPlotlyThemePatch());
    } catch {
      // Ignore if plot is not yet initialized
    }
  }

  function syncThemeUI() {
    const isDark = document.documentElement.dataset.theme === "dark";
    const icon = $("theme-icon");
    const label = $("theme-label");
    if (icon) icon.textContent = isDark ? "☀" : "☾";
    if (label) label.textContent = isDark ? "Switch to Light Mode" : "Switch to Dark Mode";
  }

  function renderWelcome(title) {
    $("view-root").innerHTML = `
      ${pageHeader(title, "", "Awaiting Dataset", "neutral")}
      <div class="empty-state">
        <div class="empty-state-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
            <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path>
            <polyline points="17 8 12 3 7 8"></polyline>
            <line x1="12" y1="3" x2="12" y2="15"></line>
          </svg>
        </div>
        <h3>No Dataset Loaded Yet</h3>
      </div>
      <div class="kpi-grid cols-4">
        ${kpiCard("1. Auto Quality", "0–100 Score", "", "info")}
        ${kpiCard("2. Safe Cleaning", "Undo & Audit", "", "success")}
        ${kpiCard("3. Rich EDA", "7 Chart Types", "", "info")}
        ${kpiCard("4. Export Ready", "PDF · HTML · ZIP", "", "success")}
      </div>
    `;
  }

  const SECTION_SUBS = {
    dashboard: {
      stateKey: "dashTab",
      items: [
        ["missing", "Missing Breakdown"],
        ["dups", "Duplicates & IDs"],
        ["text", "Text Formatting"],
        ["numtext", "Numeric-as-Text"],
        ["sparse", "High-Sparsity Rows"],
        ["multi", "Multi-Select Cols"],
        ["outliers", "IQR Outliers"],
      ],
    },
    explorer: {
      stateKey: "explorerTab",
      items: [
        ["schema", "Column Overview"],
        ["preview", "Head / Tail Preview"],
        ["stats", "Descriptive Statistics"],
        ["filter", "Interactive Filtering"],
      ],
    },
    cleaning: {
      stateKey: "cleanTab",
      items: [
        ["markers", "Missing Markers"],
        ["text", "Text Normalization"],
        ["types", "Data Types"],
        ["dups", "Duplicates"],
        ["missing", "Missing Values"],
        ["outliers", "Outliers & Range"],
        ["log", "Audit Log"],
      ],
    },
    eda: {
      stateKey: "edaTab",
      items: [
        ["desc", "Descriptive Stats"],
        ["freq", "Frequency Distributions"],
        ["groupby", "Group-by & Aggregation"],
        ["corr", "Correlation Analysis"],
        ["rel", "Relationship Analysis"],
      ],
    },
    visualization: {
      stateKey: "vizType",
      items: [
        ["Histogram", "Histogram"],
        ["Bar Chart", "Bar Chart"],
        ["Pie Chart", "Pie Chart"],
        ["Box Plot", "Box Plot"],
        ["Scatter Plot", "Scatter Plot"],
        ["Line Chart", "Line Chart"],
        ["Correlation Heatmap", "Correlation Heatmap"],
      ],
    },
    preprocessing: {
      stateKey: "prepTab",
      items: [
        ["preview", "Before vs After Preview"],
        ["stats", "Scaling Verification"],
        ["maps", "Label Mappings"],
      ],
    },
  };

  function buildSidebarAccordion() {
    const nav = $("sidebar-nav");
    if (!nav) return;
    const buttons = Array.from(nav.querySelectorAll(":scope > .nav-item"));
    buttons.forEach((btn) => {
      const sec = btn.dataset.section;
      const cfg = SECTION_SUBS[sec];
      const group = document.createElement("div");
      group.className = "nav-group";
      group.dataset.section = sec;

      btn.replaceWith(group);
      group.appendChild(btn);

      if (cfg && cfg.items.length) {
        const chev = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        chev.setAttribute("class", "nav-chevron");
        chev.setAttribute("viewBox", "0 0 24 24");
        chev.setAttribute("fill", "none");
        chev.setAttribute("stroke", "currentColor");
        chev.setAttribute("stroke-width", "2.2");
        chev.setAttribute("stroke-linecap", "round");
        chev.setAttribute("stroke-linejoin", "round");
        chev.setAttribute("aria-hidden", "true");
        chev.innerHTML = `<polyline points="9 18 15 12 9 6"></polyline>`;
        btn.appendChild(chev);

        const subWrap = document.createElement("div");
        subWrap.className = "nav-sub-wrap";
        const subInner = document.createElement("div");
        subInner.className = "nav-sub-inner";
        const subList = document.createElement("div");
        subList.className = "nav-sub-list";

        cfg.items.forEach(([id, label]) => {
          const sb = document.createElement("button");
          sb.type = "button";
          sb.className = "nav-sub-item";
          sb.dataset.section = sec;
          sb.dataset.sub = id;
          sb.textContent = label;
          sb.onclick = () => {
            state.section = sec;
            state.openNavSection = sec;
            state[cfg.stateKey] = id;
            renderActiveSection();
          };
          subList.appendChild(sb);
        });

        subInner.appendChild(subList);
        subWrap.appendChild(subInner);
        group.appendChild(subWrap);
      }

      btn.onclick = () => {
        const hasSubs = Boolean(cfg && cfg.items.length);
        if (state.section === sec && hasSubs) {
          // Toggle expand/collapse when clicking the active parent section
          state.openNavSection = state.openNavSection === sec ? null : sec;
          syncSidebarNav();
          return;
        }
        state.section = sec;
        state.openNavSection = hasSubs ? sec : null;
        renderActiveSection();
      };
    });
  }

  function syncSidebarNav() {
    document.querySelectorAll(".nav-group").forEach((g) => {
      const sec = g.dataset.section;
      const isOpen = state.openNavSection === sec && Boolean(SECTION_SUBS[sec]);
      g.classList.toggle("open", isOpen);
      const btn = g.querySelector(":scope > .nav-item");
      if (btn) {
        btn.classList.toggle("active", sec === state.section);
        if (SECTION_SUBS[sec]) btn.setAttribute("aria-expanded", String(isOpen));
      }
    });
    document.querySelectorAll(".nav-sub-item").forEach((sb) => {
      const sec = sb.dataset.section;
      const cfg = SECTION_SUBS[sec];
      const isActive = sec === state.section && cfg && state[cfg.stateKey] === sb.dataset.sub;
      sb.classList.toggle("active", Boolean(isActive));
    });
  }

  function renderActiveSection() {
    syncSidebarNav();
    const labels = {
      dashboard: "Dashboard",
      explorer: "Data Explorer",
      cleaning: "Data Cleaning",
      eda: "Exploratory Data Analysis",
      visualization: "Visualization",
      preprocessing: "Data Preprocessing",
      export: "Export & Download",
    };
    if (!state.summary.has_dataset) {
      renderWelcome(labels[state.section] || "Dashboard");
      return;
    }
    const handlers = {
      dashboard: renderDashboard,
      explorer: renderExplorer,
      cleaning: renderCleaning,
      eda: renderEda,
      visualization: renderVisualization,
      preprocessing: renderPreprocessing,
      export: renderExport,
    };
    (handlers[state.section] || renderDashboard)();
  }

  // =========================================================================
  // Section 1: Dashboard
  // =========================================================================
  async function renderDashboard() {
    try {
      const data = await api(`/api/dashboard?sparsity=${state.dashSettings.sparsity}&iqr=${state.dashSettings.iqr}`);
      const k = data.kpis;
      const scoreTone = k.quality_score >= 85 ? "success" : k.quality_score >= 65 ? "warning" : "danger";
      const rowDelta = k.rows - k.raw_rows;
      const colDelta = k.cols - k.raw_cols;

      const sevTone = { High: "danger", Medium: "warning", Low: "info", Info: "neutral", Clean: "success" };
      const issuesHtml = data.issues_summary
        .map(
          (i) => `<div class="issue-row">
            <div>
              <div class="issue-title"><span class="badge badge-${sevTone[i.severity] || "neutral"}">${esc(i.severity)}</span> ${esc(i.category)}</div>
              <p class="issue-desc">${esc(i.description)}</p>
            </div>
            <div class="issue-count">${esc(i.count_label)}</div>
          </div>`
        )
        .join("");

      const tabContents = {
        missing: `<div class="two-col">
            <div><h3>Missing Breakdown by Column</h3>${renderTable(data.missing_per_column, "Zero missing cells or placeholder markers.")}</div>
            <div>
              <h3>Quality Score Breakdown</h3>
              ${renderTable({
                columns: ["Component", "Points"],
                rows: Object.entries(data.score_breakdown),
                total_rows: Object.keys(data.score_breakdown).length,
                truncated: false,
              })}
              ${
                Object.keys(data.placeholder_counts || {}).length
                  ? `<h3 style="margin-top:1rem;">Detected Placeholder Tokens</h3>` +
                    renderTable({
                      columns: ["Token", "Occurrences"],
                      rows: Object.entries(data.placeholder_counts),
                      total_rows: Object.keys(data.placeholder_counts).length,
                      truncated: false,
                    })
                  : ""
              }
            </div>
          </div>`,
        dups: `<div class="kpi-grid cols-3">${kpiCard("Exact Duplicate Rows", k.duplicate_rows.toLocaleString(), "", k.duplicate_rows ? "warning" : "success")}${kpiCard("ID Alert Columns", k.id_alerts.toLocaleString())}</div>${renderTable(data.id_duplicates, "No ID duplicate or suffix patterns detected.")}`,
        text: renderTable(data.text_issues, "No whitespace or mixed-casing inconsistencies detected."),
        numtext: renderTable(data.polluted_numeric, "No polluted numeric-as-text columns detected."),
        sparse: `<div class="alert alert-info"><strong>${data.high_sparsity_count.toLocaleString()}</strong> row(s) exceed ${state.dashSettings.sparsity}% missing values.</div>${renderTable(data.high_sparsity_sample, "No high-sparsity rows detected.")}`,
        multi: renderTable(data.multiselect, "No multi-select delimited columns detected."),
        outliers: renderTable(data.outliers, "No numeric IQR outliers detected at current multiplier."),
        negatives: `<div class="alert ${data.negative_values_count ? "alert-warning" : "alert-success"}">${
          data.negative_values_count
            ? `<strong>${data.negative_values_count.toLocaleString()}</strong> negative value(s) detected. IQR alone may miss them when the lower bound is below 0. Use <strong>Data Cleaning → Outliers &amp; Range</strong> to handle them.`
            : "Zero negative values detected in numeric columns."
        }</div>${renderTable(data.negatives, "No negative numeric values detected.")}`,
      };

      const tabs = [
        ["missing", "Missing Breakdown"],
        ["dups", "Duplicates & IDs"],
        ["text", "Text Formatting"],
        ["numtext", "Numeric-as-Text"],
        ["sparse", "High-Sparsity Rows"],
        ["multi", "Multi-Select Cols"],
        ["outliers", "IQR Outliers"],
        ["negatives", `Negative Values${data.negative_values_count ? ` (${data.negative_values_count.toLocaleString()})` : ""}`],
      ];

      $("view-root").innerHTML = `
        ${pageHeader("Dashboard", "", `${state.summary.cleaning_steps} step(s)`, state.summary.cleaning_steps ? "success" : "info")}
        <div class="panel">
          <div class="form-grid cols-3" style="margin-bottom:0;align-items:end;">
            <div class="field">
              <label class="field-label">High-Sparsity Threshold (%): <strong id="lbl-sp">${state.dashSettings.sparsity}</strong>%</label>
              <input id="dash-sp" type="range" min="30" max="95" step="5" value="${state.dashSettings.sparsity}" />
            </div>
            <div class="field">
              <label class="field-label">IQR Multiplier: <strong id="lbl-iqr">${state.dashSettings.iqr}</strong>×</label>
              <input id="dash-iqr" type="range" min="1.0" max="3.0" step="0.1" value="${state.dashSettings.iqr}" />
            </div>
            <div><button id="btn-dash-apply" class="btn btn-primary btn-sm">Rescan Quality</button></div>
          </div>
        </div>
        <div class="kpi-grid cols-6">
          ${kpiCard("Total Rows", k.rows.toLocaleString(), rowDelta ? `${rowDelta > 0 ? "+" : ""}${rowDelta.toLocaleString()} vs raw` : "Matches raw", "info")}
          ${kpiCard("Total Columns", k.cols.toLocaleString(), colDelta ? `${colDelta > 0 ? "+" : ""}${colDelta} vs raw` : state.summary.meta?.file_type || "", "info")}
          ${kpiCard("Missing Cells", `${k.missing_pct}%`, `${k.true_empty_cells.toLocaleString()} empty · ${k.placeholder_cells.toLocaleString()} markers`, k.missing_pct >= 15 ? "danger" : k.missing_pct > 0 ? "warning" : "success")}
          ${kpiCard("Duplicate Rows", k.duplicate_rows.toLocaleString(), `${k.id_alerts} ID alert(s)`, k.duplicate_rows ? "warning" : "success")}
          ${kpiCard("Num / Cat Cols", `${k.num_count} / ${k.cat_count}`, k.dt_count ? `${k.dt_count} Date col(s)` : "Strict dtypes")}
          ${kpiCard("Quality Score", `${k.quality_score.toFixed(0)}/100`, "Auto-computed health", scoreTone)}
        </div>
        <div class="panel"><h3>Automatic Data Quality Report</h3>${issuesHtml}</div>
        <div class="tabs">${tabs.map(([id, lbl]) => `<button class="tab-btn ${state.dashTab === id ? "active" : ""}" data-tab="${id}">${lbl}</button>`).join("")}</div>
        <div class="panel">${tabContents[state.dashTab]}</div>
      `;

      $("dash-sp").oninput = (e) => ($("lbl-sp").textContent = e.target.value);
      $("dash-iqr").oninput = (e) => ($("lbl-iqr").textContent = e.target.value);
      $("btn-dash-apply").onclick = () => {
        state.dashSettings.sparsity = Number($("dash-sp").value);
        state.dashSettings.iqr = Number($("dash-iqr").value);
        renderDashboard();
      };
      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.onclick = () => {
          state.dashTab = b.dataset.tab;
          syncSidebarNav();
          renderDashboard();
        };
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // =========================================================================
  // Section 2: Data Explorer
  // =========================================================================
  async function renderExplorer() {
    try {
      const data = await api(`/api/explorer?n=${state.explorerN}`);
      state.filterMeta = data.filter_meta || [];

      const tabs = [
        ["schema", "Column Overview"],
        ["preview", "Head / Tail Preview"],
        ["stats", "Descriptive Statistics"],
        ["filter", "Interactive Filtering"],
      ];

      let body = "";
      if (state.explorerTab === "schema") {
        body = `${renderTable(data.overview)}
          <div class="two-col" style="margin-top:1rem;">
            <div><h3>Numerical Columns (${data.numeric_cols.length})</h3><p>${data.numeric_cols.map((c) => `<span class="badge badge-info" style="margin:2px;">${esc(c)}</span>`).join("") || "None"}</p></div>
            <div><h3>Categorical / Text Columns (${data.categorical_cols.length})</h3><p>${data.categorical_cols.map((c) => `<span class="badge badge-neutral" style="margin:2px;">${esc(c)}</span>`).join("") || "None"}</p></div>
          </div>`;
      } else if (state.explorerTab === "preview") {
        body = `<div class="btn-row" style="margin-bottom:0.85rem;">
            <label class="field-label">Rows (N):</label>
            <input id="exp-n" type="number" class="input" style="width:90px;" min="5" max="100" value="${state.explorerN}" />
            <button id="btn-exp-n" class="btn btn-primary btn-sm">Update</button>
          </div>
          <h3>First ${state.explorerN} Rows (Head)</h3>${renderTable(data.head)}
          <h3 style="margin-top:1.1rem;">Last ${state.explorerN} Rows (Tail)</h3>${renderTable(data.tail)}`;
      } else if (state.explorerTab === "stats") {
        body = `<h3>Numeric Descriptive Statistics</h3>${renderTable(data.descriptive, "No numeric columns available.")}
          <h3 style="margin-top:1.1rem;">Categorical Summary</h3>${renderTable(data.categorical_summary, "No categorical columns available.")}`;
      } else {
        const chosenCols = Object.keys(state.activeFilters);
        const filterControls = state.filterMeta
          .filter((fm) => chosenCols.includes(fm.column))
          .map((fm) => {
            const cur = state.activeFilters[fm.column] || {};
            if (fm.kind === "numeric") {
              return `<div class="field"><label class="field-label">${esc(fm.column)} (numeric range: ${fm.min} – ${fm.max})</label>
                <div class="btn-row">
                  <input class="input flt-num-min" data-col="${esc(fm.column)}" type="number" step="any" placeholder="Min" value="${esc(cur.min ?? "")}" style="width:120px;" />
                  <input class="input flt-num-max" data-col="${esc(fm.column)}" type="number" step="any" placeholder="Max" value="${esc(cur.max ?? "")}" style="width:120px;" />
                </div></div>`;
            }
            if (fm.kind === "date") {
              return `<div class="field"><label class="field-label">${esc(fm.column)} (date range)</label>
                <div class="btn-row">
                  <input class="input flt-dt-min" data-col="${esc(fm.column)}" type="date" value="${esc(cur.min ?? "")}" style="width:155px;" />
                  <input class="input flt-dt-max" data-col="${esc(fm.column)}" type="date" value="${esc(cur.max ?? "")}" style="width:155px;" />
                </div></div>`;
            }
            if (fm.kind === "categorical") {
              return `<div class="field"><label class="field-label">${esc(fm.column)} (multiselect)</label>
                <select class="input flt-cat" data-col="${esc(fm.column)}" multiple>${selectOptions(fm.options, cur.values || [])}</select></div>`;
            }
            return `<div class="field"><label class="field-label">${esc(fm.column)} (keyword search)</label>
              <input class="input flt-txt" data-col="${esc(fm.column)}" type="text" placeholder="Contains..." value="${esc(cur.keyword ?? "")}" /></div>`;
          })
          .join("");

        body = `<div class="field" style="margin-bottom:0.9rem;">
            <label class="field-label">Select columns to filter on (Ctrl/Cmd+Click for multiple)</label>
            <select id="flt-col-picker" class="input" multiple>${selectOptions(state.filterMeta.map((f) => f.column), chosenCols)}</select>
          </div>
          <div class="btn-row" style="margin-bottom:0.9rem;">
            <button id="btn-flt-setup" class="btn btn-sm">Build Filter Controls</button>
            <button id="btn-flt-apply" class="btn btn-primary btn-sm">Apply Filters</button>
            <button id="btn-flt-clear" class="btn btn-sm">Clear Filters</button>
            <button id="btn-flt-dl" class="btn btn-sm">Download Filtered CSV</button>
          </div>
          ${filterControls ? `<div class="form-grid cols-2">${filterControls}</div>` : `<div class="alert alert-info">Pick one or more columns above and click <strong>Build Filter Controls</strong>.</div>`}
          <div id="flt-result"></div>`;
      }

      $("view-root").innerHTML = `
        ${pageHeader("Data Explorer", "", data.meta?.file_type || "DATA", "info")}
        <div class="kpi-grid cols-4">
          ${kpiCard("Dimensions", `${data.rows.toLocaleString()} × ${data.cols.toLocaleString()}`, "Rows × Columns", "info")}
          ${kpiCard("Memory Usage", data.memory_readable, `File: ${data.meta?.file_size_readable || "—"}`)}
          ${kpiCard("Source Format", data.meta?.encoding || "Excel Native", data.meta?.delimiter ? `Delimiter '${data.meta.delimiter}'` : `Sheet: ${data.meta?.sheet_name || "—"}`)}
          ${kpiCard("Numeric / Cat", `${data.numeric_cols.length} / ${data.categorical_cols.length}`, "Strict dtypes")}
        </div>
        <div class="tabs">${tabs.map(([id, lbl]) => `<button class="tab-btn ${state.explorerTab === id ? "active" : ""}" data-tab="${id}">${lbl}</button>`).join("")}</div>
        <div class="panel">${body}</div>
      `;

      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.onclick = () => {
          state.explorerTab = b.dataset.tab;
          syncSidebarNav();
          renderExplorer();
        };
      });

      if ($("btn-exp-n")) {
        $("btn-exp-n").onclick = () => {
          state.explorerN = Math.max(5, Math.min(100, Number($("exp-n").value) || 10));
          renderExplorer();
        };
      }

      if ($("btn-flt-setup")) {
        $("btn-flt-setup").onclick = () => {
          const picked = getMulti($("flt-col-picker"));
          const next = {};
          picked.forEach((c) => {
            const fm = state.filterMeta.find((x) => x.column === c);
            next[c] = state.activeFilters[c] || { type: fm.kind };
          });
          state.activeFilters = next;
          renderExplorer();
        };
        const collectFilters = () => {
          document.querySelectorAll(".flt-num-min").forEach((el) => {
            state.activeFilters[el.dataset.col] = { ...(state.activeFilters[el.dataset.col] || {}), type: "numeric", min: el.value };
          });
          document.querySelectorAll(".flt-num-max").forEach((el) => {
            state.activeFilters[el.dataset.col] = { ...(state.activeFilters[el.dataset.col] || {}), type: "numeric", max: el.value };
          });
          document.querySelectorAll(".flt-dt-min").forEach((el) => {
            state.activeFilters[el.dataset.col] = { ...(state.activeFilters[el.dataset.col] || {}), type: "date", min: el.value };
          });
          document.querySelectorAll(".flt-dt-max").forEach((el) => {
            state.activeFilters[el.dataset.col] = { ...(state.activeFilters[el.dataset.col] || {}), type: "date", max: el.value };
          });
          document.querySelectorAll(".flt-cat").forEach((el) => {
            state.activeFilters[el.dataset.col] = { type: "categorical", values: getMulti(el) };
          });
          document.querySelectorAll(".flt-txt").forEach((el) => {
            state.activeFilters[el.dataset.col] = { type: "text", keyword: el.value };
          });
          return state.activeFilters;
        };
        const runFilter = async () => {
          try {
            const res = await postJson("/api/explorer/filter", { filters: collectFilters() });
            $("flt-result").innerHTML = `<div class="alert alert-success">Matched <strong>${res.matched_rows.toLocaleString()}</strong> of ${res.total_rows.toLocaleString()} rows (${res.pct}%).</div>${renderTable(res.preview)}`;
          } catch (err) {
            toast(err.message, "error");
          }
        };
        $("btn-flt-apply").onclick = runFilter;
        $("btn-flt-clear").onclick = () => {
          state.activeFilters = {};
          renderExplorer();
        };
        $("btn-flt-dl").onclick = async () => {
          try {
            const res = await fetch("/api/explorer/filter/download", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ filters: collectFilters() }),
            });
            if (!res.ok) throw new Error("Failed to download filtered CSV.");
            const blob = await res.blob();
            const a = document.createElement("a");
            a.href = URL.createObjectURL(blob);
            a.download = "filtered_dataset.csv";
            a.click();
          } catch (err) {
            toast(err.message, "error");
          }
        };
        if (Object.keys(state.activeFilters).length) runFilter();
      }
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // =========================================================================
  // Section 3: Data Cleaning
  // =========================================================================
  async function renderCleaning() {
    try {
      const logData = await api("/api/clean/log");
      const s = state.summary;

      const tabs = [
        ["markers", "Missing Markers"],
        ["text", "Text Normalization"],
        ["types", "Data Types"],
        ["dups", "Duplicates"],
        ["missing", "Missing Values"],
        ["outliers", "Outliers & Range"],
        ["log", "Audit Log"],
      ];

      let body = "";
      if (state.cleanTab === "markers") {
        body = `<div class="field"><label class="field-label">Placeholder tokens</label>
            <textarea id="cl-tokens">${esc((s.missing_tokens || []).join(", "))}</textarea></div>
          <div class="field" style="margin-top:0.75rem;"><label class="field-label">Target text columns</label>
            <select id="cl-marker-cols" multiple>${selectOptions(s.text_cols, s.text_cols)}</select></div>
          <label class="check-row" style="margin:0.75rem 0;"><input id="cl-empty" type="checkbox" checked /> Convert blank strings to NaN</label>
          <button id="btn-cl-markers" class="btn btn-primary" ${!s.text_cols.length ? "disabled" : ""}>Standardize Missing Markers</button>`;
      } else if (state.cleanTab === "text") {
        body = `<div class="form-grid cols-2">
            <div class="field"><label class="field-label">Select text columns</label>
              <select id="cl-txt-cols" multiple>${selectOptions(s.text_cols, s.text_cols.slice(0, 3))}</select></div>
            <div class="field"><label class="field-label">Casing standardization</label>
              <select id="cl-case-mode">
                <option value="canonical">Canonical Mode (most frequent)</option>
                <option value="lower">Lowercase</option>
                <option value="title">Title Case</option>
                <option value="upper">Uppercase</option>
                <option value="none">Keep Original</option>
              </select>
              <label class="check-row" style="margin-top:0.65rem;"><input id="cl-trim" type="checkbox" checked /> Trim &amp; collapse extra whitespace</label>
            </div>
          </div>
          <button id="btn-cl-text" class="btn btn-primary" ${!s.text_cols.length ? "disabled" : ""}>Apply Text Normalization</button>`;
      } else if (state.cleanTab === "types") {
        body = `${s.numeric_as_text_cols.length ? `<div class="alert alert-info">Auto-detected Numeric-as-Text: <strong>${s.numeric_as_text_cols.map(esc).join(", ")}</strong></div>` : ""}
          <div class="form-grid cols-2">
            <div class="field"><label class="field-label">Column(s) to convert</label>
              <select id="cl-type-cols" multiple>${selectOptions(s.columns, s.numeric_as_text_cols.slice(0, 1))}</select></div>
            <div class="field"><label class="field-label">Target data type</label>
              <select id="cl-type-target">
                <option value="numeric">numeric</option>
                <option value="datetime">datetime</option>
                <option value="categorical">categorical</option>
                <option value="string">string</option>
              </select>
              <label class="check-row" style="margin-top:0.65rem;"><input id="cl-strip-dec" type="checkbox" checked /> Strip commas, spaces &amp; currency symbols</label>
            </div>
          </div>
          <div class="btn-row">
            <button id="btn-cl-type-prev" class="btn">Preview Invalid Values</button>
            <button id="btn-cl-type-apply" class="btn btn-primary">Convert Selected Column(s)</button>
          </div>
          <div id="cl-type-preview" style="margin-top:0.9rem;"></div>`;
      } else if (state.cleanTab === "dups") {
        const idOpts = [...s.id_cols, ...s.columns.filter((c) => !s.id_cols.includes(c))];
        body = `<div class="form-grid cols-3">
            <div class="field"><label class="field-label">Duplicate Mode</label>
              <select id="cl-dup-mode">
                <option value="exact">Exact full-row duplicates</option>
                <option value="id_column">ID / Key column duplicates</option>
                <option value="subset">Subset-column duplicates</option>
              </select></div>
            <div class="field"><label class="field-label">Keep</label>
              <select id="cl-dup-keep"><option value="first">first</option><option value="last">last</option></select></div>
            <div class="field"><label class="field-label">ID Column</label>
              <select id="cl-dup-id">${selectOptions(idOpts, idOpts[0])}</select></div>
          </div>
          <div class="form-grid cols-2">
            <div class="field"><label class="field-label">Subset Columns</label>
              <select id="cl-dup-sub" multiple>${selectOptions(s.columns, [])}</select></div>
            <div class="field">
              <label class="check-row" style="margin-top:1.35rem;"><input id="cl-dup-strip" type="checkbox" checked /> Strip duplicate suffixes</label>
              <input id="cl-dup-regex" class="input" style="margin-top:0.45rem;" value="(_DUP|-DUP|_DUPLICATE|-DUPLICATE|_COPY|-COPY)$" />
            </div>
          </div>
          <div class="btn-row">
            <button id="btn-cl-dup-prev" class="btn">Preview Duplicates</button>
            <button id="btn-cl-dup-rem" class="btn btn-primary">Remove Matched Duplicates</button>
          </div>
          <div id="cl-dup-result" style="margin-top:0.9rem;"></div>`;
      } else if (state.cleanTab === "missing") {
        const naTable = logData.missing_summary.length
          ? renderTable({
              columns: ["Column", "Missing Count", "Missing %", "Dtype"],
              rows: logData.missing_summary.map((r) => [r.column, r.missing_count, r.missing_pct, r.dtype]),
              total_rows: logData.missing_summary.length,
              truncated: false,
            })
          : `<div class="alert alert-success">Zero true NaN values remain in the dataset.</div>`;
        body = `${naTable}
          <div class="form-grid cols-2" style="margin-top:1rem;">
            <div class="field"><label class="field-label">Strategy</label>
              <select id="cl-miss-strat">
                <option value="drop_rows_threshold">Drop rows exceeding missing-% threshold</option>
                <option value="drop_cols_threshold">Drop columns exceeding missing-% threshold</option>
                <option value="drop_rows_any">Drop rows with NaN in selected columns</option>
                <option value="impute_mean">Impute Numeric: Mean</option>
                <option value="impute_median">Impute Numeric: Median</option>
                <option value="impute_mode">Impute Mode (Numeric or Cat)</option>
                <option value="impute_missing_label">Impute Categorical: 'Missing'</option>
                <option value="impute_custom">Impute Custom Value</option>
              </select></div>
            <div class="field"><label class="field-label">Target Columns</label>
              <select id="cl-miss-cols" multiple>${selectOptions(s.columns, [])}</select></div>
          </div>
          <div class="form-grid cols-2">
            <div class="field"><label class="field-label">Missingness Threshold (%)</label>
              <input id="cl-miss-thresh" class="input" type="number" min="5" max="95" value="70" /></div>
            <div class="field"><label class="field-label">Custom Value</label>
              <input id="cl-miss-custom" class="input" type="text" value="0" /></div>
          </div>
          <button id="btn-cl-miss" class="btn btn-primary">Apply Missing Value Strategy</button>`;
      } else if (state.cleanTab === "outliers") {
        const pendingNumText = s.numeric_as_text_cols.length
          ? `<div class="alert alert-warning"><strong>${s.numeric_as_text_cols.length}</strong> numeric column(s) are currently stored as text (<strong>${s.numeric_as_text_cols.map(esc).join(", ")}</strong>). Convert them in the <strong>Data Types</strong> tab first to clean their outliers here.</div>`
          : "";
        if (!s.numeric_cols.length) {
          body = `${pendingNumText}<div class="alert alert-info">No strict numeric columns available yet.</div>`;
        } else {
          const negSummary = logData.negative_summary || [];
          const negColsDefault = negSummary.map((r) => r.column);
          const negSection = negSummary.length
            ? `${renderTable({
                columns: ["Column", "Negative Count", "Negative %", "Min Value", "Samples"],
                rows: negSummary.map((r) => [r.column, r.negative_count, r.negative_pct, r.min_value, r.samples]),
                total_rows: negSummary.length,
                truncated: false,
              })}
              <div class="form-grid cols-2" style="margin-top:0.85rem;">
                <div class="field"><label class="field-label">Column(s) to fix negatives</label>
                  <select id="cl-neg-cols" multiple>${selectOptions(s.numeric_cols, negColsDefault)}</select></div>
                <div class="field"><label class="field-label">Action for values &lt; 0</label>
                  <select id="cl-neg-act">
                    <option value="set_nan">Replace with NaN (then impute Median)</option>
                    <option value="remove">Remove rows with negative values</option>
                    <option value="zero">Replace negative values with 0</option>
                    <option value="abs">Convert to absolute value (abs)</option>
                  </select></div>
              </div>
              <button id="btn-cl-neg" class="btn btn-primary">Apply Negative Value Fix</button>`
            : `<div class="alert alert-success">Zero negative values found in strict numeric columns.</div>`;

          body = `${pendingNumText}<h3>IQR Outlier Detection &amp; Handling</h3>
            <div class="form-grid cols-3">
              <div class="field"><label class="field-label">Numeric column(s)</label>
                <select id="cl-out-cols" multiple>${selectOptions(s.numeric_cols, s.numeric_cols.slice(0, 1))}</select></div>
              <div class="field"><label class="field-label">IQR Multiplier</label>
                <input id="cl-out-mult" class="input" type="number" step="0.1" min="1.0" max="3.5" value="1.5" /></div>
              <div class="field"><label class="field-label">Action</label>
                <select id="cl-out-act">
                  <option value="flag">Flag only</option>
                  <option value="cap">Cap / Winsorize to bounds</option>
                  <option value="remove">Remove outlier rows</option>
                </select></div>
            </div>
            <div class="btn-row">
              <button id="btn-cl-out-prev" class="btn">Inspect IQR Bounds</button>
              <button id="btn-cl-out-apply" class="btn btn-primary">Apply IQR Action</button>
            </div>
            <div id="cl-out-preview" style="margin-top:0.9rem;"></div>
            <hr style="border:none;border-top:1px solid var(--border);margin:1.35rem 0;" />
            <h3>Negative Values Handling (&lt; 0)</h3>
            ${negSection}
            <hr style="border:none;border-top:1px solid var(--border);margin:1.35rem 0;" />
            <h3>Valid Min / Max Range Filter</h3>
            <div class="form-grid cols-4">
              <div class="field"><label class="field-label">Column(s)</label><select id="cl-rng-cols" multiple>${selectOptions(s.numeric_cols, s.numeric_cols.slice(0, 1))}</select></div>
              <div class="field"><label class="field-label">Min Valid</label><input id="cl-rng-min" class="input" type="number" step="any" placeholder="e.g. 0" /></div>
              <div class="field"><label class="field-label">Max Valid</label><input id="cl-rng-max" class="input" type="number" step="any" placeholder="e.g. 1000" /></div>
              <div class="field"><label class="field-label">Action</label><select id="cl-rng-act"><option value="remove">remove</option><option value="cap">cap</option><option value="set_nan">set_nan</option></select></div>
            </div>
            <button id="btn-cl-rng" class="btn btn-primary">Apply Valid Range Filter</button>`;
        }
      } else {
        const logRows = (logData.log || []).map((e, idx) => [idx + 1, e.timestamp, e.action, e.columns, e.metric_note, e.details]);
        body = renderTable(
          { columns: ["#", "Time", "Action", "Columns", "Impact", "Details"], rows: logRows, total_rows: logRows.length, truncated: false },
          "No cleaning operations applied yet."
        );
      }

      $("view-root").innerHTML = `
        ${pageHeader("Data Cleaning", "", `${logData.log.length} fix(es) applied`, logData.log.length ? "success" : "warning")}
        <div class="kpi-grid cols-4">
          ${kpiCard("Rows (Raw → Current)", `${logData.raw_rows.toLocaleString()} → ${logData.cur_rows.toLocaleString()}`, `${logData.cur_rows - logData.raw_rows >= 0 ? "+" : ""}${(logData.cur_rows - logData.raw_rows).toLocaleString()} rows`)}
          ${kpiCard("Cols (Raw → Current)", `${logData.raw_cols.toLocaleString()} → ${logData.cur_cols.toLocaleString()}`, `${logData.cur_cols - logData.raw_cols >= 0 ? "+" : ""}${logData.cur_cols - logData.raw_cols} cols`)}
          ${kpiCard("NaN % (Raw → Current)", `${logData.raw_na_pct}% → ${logData.cur_na_pct}%`, `${logData.cur_na_cells.toLocaleString()} current NaNs`)}
          ${kpiCard("Exact Duplicates", logData.cur_duplicates.toLocaleString(), `Undo stack: ${logData.undo_count}`)}
        </div>
        <div class="tabs">${tabs.map(([id, lbl]) => `<button class="tab-btn ${state.cleanTab === id ? "active" : ""}" data-tab="${id}">${lbl}</button>`).join("")}</div>
        <div class="panel">${body}</div>
      `;

      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.onclick = () => {
          state.cleanTab = b.dataset.tab;
          syncSidebarNav();
          renderCleaning();
        };
      });

      const commit = async (url, payload) => {
        try {
          const res = await postJson(url, payload);
          state.summary = res.state;
          updateSidebar();
          toast(res.message, "success");
          renderCleaning();
        } catch (err) {
          toast(err.message, "error");
        }
      };

      if ($("btn-cl-markers"))
        $("btn-cl-markers").onclick = () =>
          commit("/api/clean/markers", {
            tokens: $("cl-tokens").value.split(",").map((t) => t.trim()).filter(Boolean),
            columns: getMulti($("cl-marker-cols")),
            convert_empty_strings: $("cl-empty").checked,
          });
      if ($("btn-cl-text"))
        $("btn-cl-text").onclick = () =>
          commit("/api/clean/text", {
            columns: getMulti($("cl-txt-cols")),
            case_mode: $("cl-case-mode").value,
            trim_whitespace: $("cl-trim").checked,
          });
      if ($("btn-cl-type-prev")) {
        $("btn-cl-type-prev").onclick = async () => {
          try {
            const res = await postJson("/api/clean/types/preview", {
              columns: getMulti($("cl-type-cols")),
              target_type: $("cl-type-target").value,
              strip_decorations: $("cl-strip-dec").checked,
            });
            $("cl-type-preview").innerHTML = renderTable({
              columns: ["Column", "Current Dtype", "Valid After", "New NaN/NaT", "Existing NaN", "Sample Invalid"],
              rows: res.preview.map((p) => [p.column, p.current_dtype, p.valid_after, p.new_na_count, p.existing_na, (p.sample_invalid || []).join(", ") || "—"]),
              total_rows: res.preview.length,
              truncated: false,
            });
          } catch (err) {
            toast(err.message, "error");
          }
        };
        $("btn-cl-type-apply").onclick = () =>
          commit("/api/clean/types/apply", {
            columns: getMulti($("cl-type-cols")),
            target_type: $("cl-type-target").value,
            strip_decorations: $("cl-strip-dec").checked,
          });
      }
      if ($("btn-cl-dup-prev")) {
        const dupPayload = () => ({
          mode: $("cl-dup-mode").value,
          keep: $("cl-dup-keep").value,
          id_col: $("cl-dup-id").value,
          subset_cols: getMulti($("cl-dup-sub")),
          strip_suffix: $("cl-dup-strip").checked,
          suffix_regex: $("cl-dup-regex").value,
        });
        $("btn-cl-dup-prev").onclick = async () => {
          try {
            const res = await postJson("/api/clean/duplicates/preview", dupPayload());
            const warns = (res.warnings || []).length
              ? `<div class="alert alert-warning">High missingness warning: ${esc(res.warnings.join("; "))}</div>`
              : "";
            $("cl-dup-result").innerHTML = `${warns}<div class="alert alert-info">Matched <strong>${res.duplicate_count.toLocaleString()}</strong> duplicate row(s) (${esc(res.label)}).</div>${renderTable(res.sample, "No duplicates matched.")}`;
          } catch (err) {
            toast(err.message, "error");
          }
        };
        $("btn-cl-dup-rem").onclick = () => commit("/api/clean/duplicates/remove", dupPayload());
      }
      if ($("btn-cl-miss"))
        $("btn-cl-miss").onclick = () =>
          commit("/api/clean/missing", {
            strategy: $("cl-miss-strat").value,
            columns: getMulti($("cl-miss-cols")),
            threshold_pct: Number($("cl-miss-thresh").value) || 70,
            custom_value: $("cl-miss-custom").value,
          });
      if ($("btn-cl-out-prev")) {
        $("btn-cl-out-prev").onclick = async () => {
          try {
            const res = await postJson("/api/clean/outliers/preview", {
              columns: getMulti($("cl-out-cols")),
              multiplier: Number($("cl-out-mult").value) || 1.5,
            });
            $("cl-out-preview").innerHTML = renderTable(
              {
                columns: ["Column", "Q1", "Q3", "IQR", "Lower", "Upper", "Outliers", "Outlier %", "Samples"],
                rows: res.stats.map((r) => [r.column, r.q1, r.q3, r.iqr, r.lower, r.upper, r.outlier_count, r.outlier_pct, (r.sample_outliers || []).join(", ") || "—"]),
                total_rows: res.stats.length,
                truncated: false,
              },
              "No valid numeric IQR stats for selected columns."
            );
          } catch (err) {
            toast(err.message, "error");
          }
        };
        $("btn-cl-out-apply").onclick = () =>
          commit("/api/clean/outliers/apply", {
            columns: getMulti($("cl-out-cols")),
            multiplier: Number($("cl-out-mult").value) || 1.5,
            action: $("cl-out-act").value,
          });
        if ($("btn-cl-neg")) {
          $("btn-cl-neg").onclick = () =>
            commit("/api/clean/negatives", {
              columns: getMulti($("cl-neg-cols")),
              action: $("cl-neg-act").value,
            });
        }
        $("btn-cl-rng").onclick = () =>
          commit("/api/clean/range", {
            columns: getMulti($("cl-rng-cols")),
            min_val: $("cl-rng-min").value,
            max_val: $("cl-rng-max").value,
            action: $("cl-rng-act").value,
          });
      }
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // =========================================================================
  // Section 4: EDA
  // =========================================================================
  async function renderEda() {
    const s = state.summary;
    const tabs = [
      ["desc", "Descriptive Stats"],
      ["freq", "Frequency Distributions"],
      ["groupby", "Group-by & Aggregation"],
      ["corr", "Correlation Analysis"],
      ["rel", "Relationship Analysis"],
    ];

    let body = "";
    if (state.edaTab === "desc") {
      body = `<div id="eda-desc-box">Loading...</div>`;
    } else if (state.edaTab === "freq") {
      body = !s.categorical_cols.length
        ? `<div class="alert alert-info">No categorical columns available.</div>`
        : `<div class="form-grid cols-3" style="align-items:end;">
            <div class="field"><label class="field-label">Categorical Column</label><select id="eda-freq-col">${selectOptions(s.categorical_cols, s.categorical_cols[0])}</select></div>
            <div class="field"><label class="check-row"><input id="eda-freq-split" type="checkbox" /> Split &amp; Explode Delimited Values</label></div>
            <div class="field"><label class="field-label">Delimiter</label><input id="eda-freq-delim" class="input" value=";" /></div>
          </div>
          <button id="btn-eda-freq" class="btn btn-primary btn-sm">Compute Frequency Distribution</button>
          <div id="eda-freq-box" style="margin-top:0.9rem;"></div>`;
    } else if (state.edaTab === "groupby") {
      body = `<div class="form-grid cols-3">
          <div class="field"><label class="field-label">Group By (1–3 cols)</label><select id="eda-grp-cols" multiple>${selectOptions(s.columns, s.categorical_cols.slice(0, 1))}</select></div>
          <div class="field"><label class="field-label">Target Column(s)</label><select id="eda-tgt-cols" multiple>${selectOptions(s.columns, s.numeric_cols.slice(0, 2))}</select></div>
          <div class="field"><label class="field-label">Aggregation Functions</label><select id="eda-agg-fn" multiple>${selectOptions(["count", "mean", "median", "sum", "min", "max", "std"], s.numeric_cols.length ? ["count", "mean", "median"] : ["count"])}</select>
            <label class="field-label" style="margin-top:0.45rem;">Min Group Size (n ≥ k)</label>
            <input id="eda-min-n" class="input" type="number" min="1" value="1" />
          </div>
        </div>
        <button id="btn-eda-grp" class="btn btn-primary btn-sm">Run Group-by Aggregation</button>
        <div id="eda-grp-box" style="margin-top:0.9rem;"></div>`;
    } else if (state.edaTab === "corr") {
      body = s.numeric_cols.length < 2
        ? `<div class="alert alert-info">Correlation analysis requires at least 2 numeric columns.</div>`
        : `<div class="btn-row" style="margin-bottom:0.9rem;">
            <select id="eda-corr-method" class="input" style="width:160px;"><option value="pearson">Pearson</option><option value="spearman">Spearman</option></select>
            <button id="btn-eda-corr" class="btn btn-primary btn-sm">Compute Correlations</button>
          </div>
          <div id="eda-corr-box"></div>`;
    } else {
      body = `<div class="form-grid cols-2">
          <div class="field"><label class="field-label">Column X</label><select id="eda-rel-x">${selectOptions(s.columns, s.columns[0])}</select></div>
          <div class="field"><label class="field-label">Column Y</label><select id="eda-rel-y">${selectOptions(s.columns, s.columns[1] || s.columns[0])}</select></div>
        </div>
        <button id="btn-eda-rel" class="btn btn-primary btn-sm">Analyze Relationship</button>
        <div id="eda-rel-box" style="margin-top:0.9rem;"></div>`;
    }

    $("view-root").innerHTML = `
      ${pageHeader("Exploratory Data Analysis", "", `${s.rows.toLocaleString()} rows`, "info")}
      <div class="tabs">${tabs.map(([id, lbl]) => `<button class="tab-btn ${state.edaTab === id ? "active" : ""}" data-tab="${id}">${lbl}</button>`).join("")}</div>
      <div class="panel">${body}</div>
    `;

    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.onclick = () => {
        state.edaTab = b.dataset.tab;
        syncSidebarNav();
        renderEda();
      };
    });

    if (state.edaTab === "desc") {
      try {
        const res = await api("/api/eda/descriptive");
        $("eda-desc-box").innerHTML = renderTable(res.table, "No numeric columns available.");
      } catch (err) {
        $("eda-desc-box").innerHTML = `<div class="alert alert-warning">${esc(err.message)}</div>`;
      }
    }
    if ($("btn-eda-freq")) {
      const syncDelim = () => {
        const c = $("eda-freq-col").value;
        const isMulti = (s.multiselect_cols || []).includes(c);
        $("eda-freq-split").checked = isMulti;
        if (isMulti) $("eda-freq-delim").value = s.multiselect_delims[c] || ";";
      };
      $("eda-freq-col").onchange = syncDelim;
      syncDelim();
      $("btn-eda-freq").onclick = async () => {
        try {
          const res = await postJson("/api/eda/frequency", {
            column: $("eda-freq-col").value,
            split_delimited: $("eda-freq-split").checked,
            delimiter: $("eda-freq-delim").value || ";",
          });
          $("eda-freq-box").innerHTML = `<div class="kpi-grid cols-3">${kpiCard("Unique Values", res.meta.unique_values.toLocaleString())}${kpiCard(res.meta.split_mode ? "Total Mentions" : "Non-Null Count", res.meta.total_mentions.toLocaleString())}${kpiCard("Non-Null Rows", res.meta.non_null_rows.toLocaleString())}</div>${renderTable(res.table)}`;
        } catch (err) {
          toast(err.message, "error");
        }
      };
      $("btn-eda-freq").click();
    }
    if ($("btn-eda-grp")) {
      $("btn-eda-grp").onclick = async () => {
        try {
          const res = await postJson("/api/eda/groupby", {
            group_cols: getMulti($("eda-grp-cols")),
            target_cols: getMulti($("eda-tgt-cols")),
            agg_funcs: getMulti($("eda-agg-fn")),
            min_group_size: Number($("eda-min-n").value) || 1,
          });
          $("eda-grp-box").innerHTML = renderTable(res.table, "No groups match the minimum size filter.");
        } catch (err) {
          toast(err.message, "error");
        }
      };
    }
    if ($("btn-eda-corr")) {
      const loadCorr = async () => {
        try {
          const res = await api(`/api/eda/correlations?method=${$("eda-corr-method").value}`);
          $("eda-corr-box").innerHTML = `<h3>Strongest Correlated Pairs</h3>${renderTable(res.top_pairs, "Not enough variance for correlations.")}
            <h3 style="margin-top:1.1rem;">Correlation Matrix</h3>${renderTable(res.matrix, "No matrix available.")}`;
        } catch (err) {
          toast(err.message, "error");
        }
      };
      $("btn-eda-corr").onclick = loadCorr;
      loadCorr();
    }
    if ($("btn-eda-rel")) {
      $("btn-eda-rel").onclick = async () => {
        try {
          const res = await postJson("/api/eda/relationship", { col_x: $("eda-rel-x").value, col_y: $("eda-rel-y").value });
          if (res.kind === "numeric_numeric") {
            $("eda-rel-box").innerHTML = res.error
              ? `<div class="alert alert-warning">${esc(res.error)}</div>`
              : `<div class="kpi-grid cols-4">${kpiCard("Pearson r", fmt(res.pearson_r), `p = ${fmt(res.pearson_p)}`)}${kpiCard("Spearman ρ", fmt(res.spearman_r), `p = ${fmt(res.spearman_p)}`)}${kpiCard("Strength", res.strength)}${kpiCard("Paired Rows", fmt(res.n))}</div>${renderTable(res.summary_df)}`;
          } else if (res.kind === "categorical_numeric") {
            $("eda-rel-box").innerHTML = `<div class="kpi-grid cols-3">${kpiCard("Valid Rows", fmt(res.n))}${res.anova_p !== null ? kpiCard("ANOVA F", fmt(res.anova_f), `p = ${fmt(res.anova_p)}`) : ""}</div>${renderTable(res.summary_df)}`;
          } else {
            $("eda-rel-box").innerHTML = `${res.chi2_p !== null ? `<div class="alert alert-info">Chi-Square (χ²): <strong>${fmt(res.chi2)}</strong> (dof=${res.dof}, p=${fmt(res.chi2_p)})</div>` : ""}
              <h3>Counts</h3>${renderTable(res.counts_df)}
              <h3 style="margin-top:1rem;">Row %</h3>${renderTable(res.row_pct_df)}
              <h3 style="margin-top:1rem;">Column %</h3>${renderTable(res.col_pct_df)}`;
          }
        } catch (err) {
          toast(err.message, "error");
        }
      };
    }
  }

  // =========================================================================
  // Section 5: Visualization Studio
  // =========================================================================
  function renderVisualization() {
    const s = state.summary;
    const types = ["Histogram", "Bar Chart", "Pie Chart", "Box Plot", "Scatter Plot", "Line Chart", "Correlation Heatmap"];
    const noneOpt = `<option value="">None</option>`;

    let controls = "";
    const t = state.vizType;
    if (t === "Histogram") {
      controls = !s.numeric_cols.length
        ? `<div class="alert alert-warning">Histogram requires at least one numeric column.</div>`
        : `<div class="form-grid cols-3">
            <div class="field"><label class="field-label">Numeric Column</label><select id="vz-num">${selectOptions(s.numeric_cols, s.numeric_cols[0])}</select></div>
            <div class="field"><label class="field-label">Bins</label><input id="vz-bins" class="input" type="number" min="5" max="100" value="30" /></div>
            <div class="field"><label class="field-label">Color Group</label><select id="vz-color">${noneOpt}${selectOptions(s.categorical_cols)}</select></div>
          </div>`;
    } else if (t === "Bar Chart") {
      controls = !s.categorical_cols.length
        ? `<div class="alert alert-warning">Bar Chart requires at least one categorical column.</div>`
        : `<div class="form-grid cols-4">
            <div class="field"><label class="field-label">Category Column</label><select id="vz-cat">${selectOptions(s.categorical_cols, s.categorical_cols[0])}</select></div>
            <div class="field"><label class="field-label">Aggregation</label><select id="vz-agg">${selectOptions(["count", "mean", "sum", "median", "max", "min"], "count")}</select></div>
            <div class="field"><label class="field-label">Numeric Metric</label><select id="vz-metric">${noneOpt}${selectOptions(s.numeric_cols)}</select></div>
            <div class="field"><label class="field-label">Top N</label><input id="vz-topn" class="input" type="number" min="3" max="30" value="15" /></div>
          </div>
          <div class="btn-row" style="margin-bottom:0.8rem;">
            <label class="check-row"><input id="vz-split" type="checkbox" /> Split Delimited Values</label>
            <input id="vz-delim" class="input" style="width:70px;" value=";" />
          </div>`;
    } else if (t === "Pie Chart") {
      controls = !s.categorical_cols.length
        ? `<div class="alert alert-warning">Pie Chart requires at least one categorical column.</div>`
        : `<div class="form-grid cols-4">
            <div class="field"><label class="field-label">Category Column</label><select id="vz-cat">${selectOptions(s.categorical_cols, s.categorical_cols[0])}</select></div>
            <div class="field"><label class="field-label">Mode</label><select id="vz-agg">${selectOptions(["count", "sum", "mean"], "count")}</select></div>
            <div class="field"><label class="field-label">Numeric Metric</label><select id="vz-metric">${noneOpt}${selectOptions(s.numeric_cols)}</select></div>
            <div class="field"><label class="field-label">Top N (+ Other)</label><input id="vz-topn" class="input" type="number" min="2" max="15" value="8" /></div>
          </div>`;
    } else if (t === "Box Plot") {
      controls = !s.numeric_cols.length
        ? `<div class="alert alert-warning">Box Plot requires at least one numeric column.</div>`
        : `<div class="form-grid cols-2">
            <div class="field"><label class="field-label">Numeric Column</label><select id="vz-num">${selectOptions(s.numeric_cols, s.numeric_cols[0])}</select></div>
            <div class="field"><label class="field-label">Group By (optional)</label><select id="vz-grp">${noneOpt}${selectOptions(s.categorical_cols)}</select></div>
          </div>`;
    } else if (t === "Scatter Plot") {
      controls = s.numeric_cols.length < 2
        ? `<div class="alert alert-warning">Scatter Plot requires at least 2 numeric columns.</div>`
        : `<div class="form-grid cols-4">
            <div class="field"><label class="field-label">X Axis</label><select id="vz-x">${selectOptions(s.numeric_cols, s.numeric_cols[0])}</select></div>
            <div class="field"><label class="field-label">Y Axis</label><select id="vz-y">${selectOptions(s.numeric_cols, s.numeric_cols[1])}</select></div>
            <div class="field"><label class="field-label">Color</label><select id="vz-color">${noneOpt}${selectOptions(s.columns)}</select></div>
            <div class="field"><label class="field-label">Size</label><select id="vz-size">${noneOpt}${selectOptions(s.numeric_cols)}</select></div>
          </div>`;
    } else if (t === "Line Chart") {
      controls = !s.numeric_cols.length
        ? `<div class="alert alert-warning">Line Chart requires at least one numeric Y column.</div>`
        : `<div class="form-grid cols-4">
            <div class="field"><label class="field-label">X Axis (ordered)</label><select id="vz-x">${selectOptions(s.columns, s.datetime_cols[0] || s.columns[0])}</select></div>
            <div class="field"><label class="field-label">Y Axis (numeric)</label><select id="vz-y">${selectOptions(s.numeric_cols, s.numeric_cols[0])}</select></div>
            <div class="field"><label class="field-label">Aggregation</label><select id="vz-agg">${selectOptions(["mean", "sum", "median", "count", "none"], "mean")}</select></div>
            <div class="field"><label class="field-label">Color Group</label><select id="vz-color">${noneOpt}${selectOptions(s.categorical_cols)}</select></div>
          </div>`;
    } else {
      controls = s.numeric_cols.length < 2
        ? `<div class="alert alert-warning">Correlation Heatmap requires at least 2 numeric columns.</div>`
        : `<div class="form-grid cols-2">
            <div class="field"><label class="field-label">Numeric Columns</label><select id="vz-hm-cols" multiple>${selectOptions(s.numeric_cols, s.numeric_cols.slice(0, 12))}</select></div>
            <div class="field"><label class="field-label">Method</label><select id="vz-method"><option value="pearson">pearson</option><option value="spearman">spearman</option></select></div>
          </div>`;
    }

    const savedHtml = (s.saved_charts || []).length
      ? `<div class="panel"><h3>Saved Charts (${s.saved_charts.length})</h3>
          <div class="saved-charts-grid">${s.saved_charts
            .map(
              (c) => `<div class="saved-chart-card">
                <div style="display:flex;justify-content:space-between;align-items:center;"><strong>${esc(c.title)}</strong><span class="badge badge-info">${esc(c.type)}</span></div>
                <img src="/api/viz/saved/${encodeURIComponent(c.id)}/png" alt="${esc(c.title)}" />
                <div class="btn-row">
                  <a class="btn btn-sm" href="/api/viz/saved/${encodeURIComponent(c.id)}/png?download=1">Download PNG</a>
                  <button class="btn btn-danger btn-sm btn-del-chart" data-id="${esc(c.id)}">Remove</button>
                </div>
              </div>`
            )
            .join("")}</div></div>`
      : "";

    $("view-root").innerHTML = `
      ${pageHeader("Visualization Studio", "", `${(s.saved_charts || []).length} saved`, (s.saved_charts || []).length ? "success" : "neutral")}
      <div class="panel">
        <div class="field" style="max-width:300px;margin-bottom:0.9rem;">
          <label class="field-label">Chart Type</label>
          <select id="vz-type">${selectOptions(types, state.vizType)}</select>
        </div>
        ${controls}
        <div class="btn-row">
          <button id="btn-vz-render" class="btn btn-primary">Render Chart</button>
          <button id="btn-vz-save" class="btn" disabled>Save Chart to Report</button>
          <a id="lnk-vz-png" class="btn hidden" href="/api/viz/last/png">Download PNG</a>
          <a id="lnk-vz-html" class="btn hidden" href="/api/viz/last/html">Download Interactive HTML</a>
        </div>
      </div>
      <div id="vz-stage" class="chart-stage"></div>
      ${savedHtml}
    `;

    $("vz-type").onchange = (e) => {
      state.vizType = e.target.value;
      syncSidebarNav();
      renderVisualization();
    };
    $("btn-vz-render").onclick = async () => {
      const payload = { chart_type: state.vizType };
      if (state.vizType === "Histogram") {
        if (!$("vz-num")) return;
        payload.num_col = $("vz-num").value;
        payload.bins = Number($("vz-bins").value) || 30;
        payload.color_col = $("vz-color").value || null;
      } else if (state.vizType === "Bar Chart") {
        if (!$("vz-cat")) return;
        payload.cat_col = $("vz-cat").value;
        payload.agg_func = $("vz-agg").value;
        payload.metric_col = $("vz-metric").value || null;
        payload.top_n = Number($("vz-topn").value) || 15;
        payload.split_delimited = $("vz-split").checked;
        payload.delimiter = $("vz-delim").value || ";";
      } else if (state.vizType === "Pie Chart") {
        if (!$("vz-cat")) return;
        payload.cat_col = $("vz-cat").value;
        payload.agg_func = $("vz-agg").value;
        payload.metric_col = $("vz-metric").value || null;
        payload.top_n = Number($("vz-topn").value) || 8;
      } else if (state.vizType === "Box Plot") {
        if (!$("vz-num")) return;
        payload.num_col = $("vz-num").value;
        payload.group_col = $("vz-grp").value || null;
      } else if (state.vizType === "Scatter Plot") {
        if (!$("vz-x")) return;
        payload.x_col = $("vz-x").value;
        payload.y_col = $("vz-y").value;
        payload.color_col = $("vz-color").value || null;
        payload.size_col = $("vz-size").value || null;
      } else if (state.vizType === "Line Chart") {
        if (!$("vz-x")) return;
        payload.x_col = $("vz-x").value;
        payload.y_col = $("vz-y").value;
        payload.agg_func = $("vz-agg").value;
        payload.color_col = $("vz-color").value || null;
      } else {
        if (!$("vz-hm-cols")) return;
        payload.numeric_cols = getMulti($("vz-hm-cols"));
        payload.method = $("vz-method").value;
      }

      try {
        const res = await postJson("/api/viz/render", payload);
        $("vz-stage").innerHTML = "";
        await Plotly.newPlot("vz-stage", res.plotly.data, res.plotly.layout, { responsive: true });
        applyPlotlyTheme("vz-stage");
        $("btn-vz-save").disabled = false;
        $("lnk-vz-png").classList.remove("hidden");
        $("lnk-vz-html").classList.remove("hidden");
        toast(`Rendered: ${res.meta.title}`, "success");
      } catch (err) {
        toast(err.message, "error");
      }
    };
    $("btn-vz-save").onclick = async () => {
      try {
        const res = await postJson("/api/viz/save", {});
        state.summary = res.state;
        updateSidebar();
        toast(res.message, "success");
        renderVisualization();
      } catch (err) {
        toast(err.message, "error");
      }
    };
    document.querySelectorAll(".btn-del-chart").forEach((b) => {
      b.onclick = async () => {
        try {
          const res = await api(`/api/viz/saved/${encodeURIComponent(b.dataset.id)}`, { method: "DELETE" });
          state.summary = res.state;
          updateSidebar();
          toast("Chart removed.", "info");
          renderVisualization();
        } catch (err) {
          toast(err.message, "error");
        }
      };
    });
  }

  // =========================================================================
  // Section 6: Data Preprocessing
  // =========================================================================
  async function renderPreprocessing() {
    try {
      const sug = await api("/api/preprocess/suggestions");
      const s = state.summary;
      const exclDefault = sug.suggested_exclusions || [];
      const remNum = s.numeric_cols.filter((c) => !exclDefault.includes(c));
      const remCat = s.categorical_cols.filter((c) => !exclDefault.includes(c));

      let outputHtml = "";
      if (state.lastPrepResult && s.has_preprocessed) {
        const r = state.lastPrepResult;
        const ps = r.pipeline_summary;
        const warns = [
          ...(r.high_cardinality_warnings || []).map((w) => `High cardinality on '${w.column}' (${w.unique_count} unique values)`),
          ...(r.scaling_warnings || []),
        ];
        const mapHtml = Object.keys(r.label_mappings || {}).length
          ? Object.entries(r.label_mappings)
              .map(([c, m]) => `<h3>Mapping: ${esc(c)}</h3><pre class="code-box">${esc(JSON.stringify(m, null, 2))}</pre>`)
              .join("")
          : `<div class="alert alert-info">No columns were label-encoded.</div>`;
        outputHtml = `
          <div class="kpi-grid cols-4" style="margin-top:1.1rem;">
            ${kpiCard("Shape Before", `${r.shape_before[0].toLocaleString()} × ${r.shape_before[1].toLocaleString()}`)}
            ${kpiCard("Shape After", `${r.shape_after[0].toLocaleString()} × ${r.shape_after[1].toLocaleString()}`, `${r.shape_after[1] - r.shape_before[1] >= 0 ? "+" : ""}${r.shape_after[1] - r.shape_before[1]} cols`, "info")}
            ${kpiCard("Encoded", `${ps.label_encoded_count} LE · ${ps.onehot_created_count} OHE`)}
            ${kpiCard("Missing Left", `${ps.missing_remaining}`, `${ps.standard_scaled_count} Std · ${ps.minmax_scaled_count} MinMax`, ps.missing_remaining === 0 ? "success" : "warning")}
          </div>
          ${warns.length ? `<div class="alert alert-warning">${warns.map(esc).join("<br/>")}</div>` : ""}
          <div class="panel">
            <div class="tabs">
              <button class="tab-btn ${state.prepTab === "preview" ? "active" : ""}" data-ptab="preview">Before vs After Preview</button>
              <button class="tab-btn ${state.prepTab === "stats" ? "active" : ""}" data-ptab="stats">Scaling Verification</button>
              <button class="tab-btn ${state.prepTab === "maps" ? "active" : ""}" data-ptab="maps">Label Mappings</button>
            </div>
            ${
              state.prepTab === "preview"
                ? `<div class="two-col"><div><h3>Before (cleaned_df)</h3>${renderTable(r.before_preview)}</div><div><h3>After (preprocessed_df)</h3>${renderTable(r.after_preview)}</div></div>`
                : state.prepTab === "stats"
                ? `<h3>Numeric Summary Before</h3>${renderTable(r.numeric_summary_before, "None")}<h3 style="margin-top:1rem;">Numeric Summary After</h3>${renderTable(r.numeric_summary_after, "None")}`
                : mapHtml
            }
          </div>`;
      }

      $("view-root").innerHTML = `
        ${pageHeader("Data Preprocessing", "", s.has_preprocessed ? "Output ready" : "Not generated", s.has_preprocessed ? "success" : "neutral")}
        <div class="panel">
          <div class="form-grid cols-2">
            <div class="field"><label class="field-label">1. Exclude Columns</label>
              <select id="pr-excl" multiple>${selectOptions(s.columns, exclDefault)}</select></div>
            <div class="field"><label class="field-label">2. Missing Strategy</label>
              <select id="pr-miss-strat"><option value="impute">Impute missing values</option><option value="drop_rows">Drop rows with NaN</option><option value="leave">Leave unchanged</option></select>
              <div class="btn-row" style="margin-top:0.5rem;">
                <select id="pr-num-imp" class="input" style="width:140px;"><option value="median">Num: median</option><option value="mean">Num: mean</option><option value="mode">Num: mode</option></select>
                <select id="pr-cat-imp" class="input" style="width:155px;"><option value="mode">Cat: mode</option><option value="missing_label">Cat: 'Missing'</option></select>
              </div>
            </div>
          </div>
          <div class="form-grid cols-2">
            <div class="field"><label class="field-label">3a. Label Encoding</label><select id="pr-le" multiple>${selectOptions(s.categorical_cols, [])}</select></div>
            <div class="field"><label class="field-label">3b. One-Hot Encoding</label><select id="pr-ohe" multiple>${selectOptions(s.categorical_cols, [])}</select>
              <label class="check-row" style="margin-top:0.35rem;"><input id="pr-drop-first" type="checkbox" /> drop_first</label></div>
          </div>
          <div class="form-grid cols-2">
            <div class="field"><label class="field-label">4a. StandardScaler (Z-score)</label><select id="pr-std" multiple>${selectOptions(remNum, [])}</select></div>
            <div class="field"><label class="field-label">4b. MinMaxScaler (0–1)</label><select id="pr-mm" multiple>${selectOptions(remNum, [])}</select></div>
          </div>
          <button id="btn-pr-run" class="btn btn-primary">Run Preprocessing Pipeline</button>
        </div>
        ${outputHtml}
      `;

      $("btn-pr-run").onclick = async () => {
        try {
          const res = await postJson("/api/preprocess/run", {
            exclude_cols: getMulti($("pr-excl")),
            missing_strategy: $("pr-miss-strat").value,
            numeric_impute: $("pr-num-imp").value,
            cat_impute: $("pr-cat-imp").value,
            label_encode_cols: getMulti($("pr-le")),
            onehot_encode_cols: getMulti($("pr-ohe")),
            drop_first: $("pr-drop-first").checked,
            standard_scale_cols: getMulti($("pr-std")),
            minmax_scale_cols: getMulti($("pr-mm")),
          });
          state.lastPrepResult = res;
          state.summary = res.state;
          updateSidebar();
          toast(res.message, "success");
          renderPreprocessing();
        } catch (err) {
          toast(err.message, "error");
        }
      };

      document.querySelectorAll("[data-ptab]").forEach((b) => {
        b.onclick = () => {
          state.prepTab = b.dataset.ptab;
          syncSidebarNav();
          renderPreprocessing();
        };
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // =========================================================================
  // Section 7: Export & Download
  // =========================================================================
  async function renderExport() {
    const s = state.summary;
    const saved = s.saved_charts || [];
    $("view-root").innerHTML = `
      ${pageHeader("Export & Download", "", "Windows-safe", "success")}
      <div class="two-col">
        <div class="panel">
          <h3>Cleaned Dataset</h3>
          <p class="table-note">${s.rows.toLocaleString()} rows × ${s.cols.toLocaleString()} columns · ${s.cleaning_steps} cleaning step(s)</p>
          <div class="btn-row" style="margin-top:0.8rem;">
            <a class="btn btn-primary" href="/api/export/cleaned/csv">Download Cleaned (.csv)</a>
            <a class="btn" href="/api/export/cleaned/xlsx">Download Cleaned (.xlsx)</a>
          </div>
        </div>
        <div class="panel">
          <h3>Preprocessed ML Dataset</h3>
          ${
            s.has_preprocessed
              ? `<div class="btn-row" style="margin-top:0.8rem;">
                   <a class="btn btn-primary" href="/api/export/preprocessed/csv">Download Preprocessed (.csv)</a>
                   <a class="btn" href="/api/export/preprocessed/xlsx">Download Preprocessed (.xlsx)</a>
                 </div>`
              : `<div class="alert alert-info">Not generated yet.</div>`
          }
        </div>
      </div>
      <div class="panel">
        <h3>Analysis &amp; Data Quality Reports</h3>
        <div class="btn-row">
          <a class="btn btn-primary" href="/api/export/report/pdf">Download PDF Report (.pdf)</a>
          <a class="btn" href="/api/export/report/html">Download HTML Report (.html)</a>
          <a class="btn" href="/api/export/report/md">Download Markdown (.md)</a>
          <button id="btn-md-prev" class="btn">Preview Markdown</button>
        </div>
        <div id="md-preview-box" style="margin-top:0.9rem;"></div>
      </div>
      <div class="panel">
        <h3>Saved Visualizations (${saved.length})</h3>
        ${
          saved.length
            ? `<div class="btn-row" style="margin-bottom:0.9rem;"><a class="btn btn-primary" href="/api/export/charts/zip">Download All ${saved.length} Charts (.zip)</a></div>
               <div class="saved-charts-grid">${saved
                 .map(
                   (c) => `<div class="saved-chart-card"><strong>${esc(c.title)}</strong> <span class="badge badge-info">${esc(c.type)}</span>
                     <img src="/api/viz/saved/${encodeURIComponent(c.id)}/png" alt="${esc(c.title)}" />
                     <a class="btn btn-sm" href="/api/viz/saved/${encodeURIComponent(c.id)}/png?download=1">Download PNG</a></div>`
                 )
                 .join("")}</div>`
            : `<div class="alert alert-info">No charts saved yet.</div>`
        }
      </div>
    `;

    $("btn-md-prev").onclick = async () => {
      try {
        const res = await api("/api/export/report/md?preview=1");
        $("md-preview-box").innerHTML = `<pre class="code-box">${esc(res.markdown)}</pre>`;
      } catch (err) {
        toast(err.message, "error");
      }
    };
  }

  // =========================================================================
  // Global Event Wiring
  // =========================================================================
  async function boot() {
    buildSidebarAccordion();
    syncSidebarNav();

    syncThemeUI();
    $("btn-theme").onclick = () => {
      const root = document.documentElement;
      const next = root.dataset.theme === "dark" ? "light" : "dark";
      root.dataset.theme = next;
      try {
        localStorage.setItem("autodata-theme", next);
      } catch {
        // Ignore storage restrictions
      }
      syncThemeUI();
      applyPlotlyTheme("vz-stage");
    };

    $("dataset-file-input").onchange = async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        const res = await api("/api/upload", { method: "POST", body: fd });
        state.summary = res.state;
        state.activeFilters = {};
        state.lastPrepResult = null;
        updateSidebar();
        toast(res.message, "success");
        renderActiveSection();
      } catch (err) {
        toast(err.message, "error");
      } finally {
        e.target.value = "";
      }
    };

    $("sheet-selector").onchange = async (e) => {
      try {
        const res = await postJson("/api/switch-sheet", { sheet_name: e.target.value });
        state.summary = res.state;
        state.activeFilters = {};
        state.lastPrepResult = null;
        updateSidebar();
        toast(res.message, "success");
        renderActiveSection();
      } catch (err) {
        toast(err.message, "error");
      }
    };

    $("btn-undo").onclick = async () => {
      try {
        const res = await postJson("/api/undo", {});
        state.summary = res.state;
        state.lastPrepResult = null;
        updateSidebar();
        toast(res.message, "info");
        renderActiveSection();
      } catch (err) {
        toast(err.message, "error");
      }
    };

    $("btn-reset").onclick = async () => {
      try {
        const res = await postJson("/api/reset", {});
        state.summary = res.state;
        state.lastPrepResult = null;
        updateSidebar();
        toast(res.message, "info");
        renderActiveSection();
      } catch (err) {
        toast(err.message, "error");
      }
    };

    try {
      state.summary = await api("/api/state");
    } catch {
      state.summary = { has_dataset: false };
    }
    const viewRoot = $("view-root");
    if (viewRoot && typeof MutationObserver !== "undefined") {
      const obs = new MutationObserver(() => enhanceMultiSelects(viewRoot));
      obs.observe(viewRoot, { childList: true, subtree: true });
    }
    enhanceMultiSelects(document);
    updateSidebar();
    renderActiveSection();
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
