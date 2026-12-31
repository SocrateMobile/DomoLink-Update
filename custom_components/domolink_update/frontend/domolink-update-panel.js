/**
 * DomoLink Update — Panneau latéral d'actualisation forcée HACS / Marketplace
 * Custom Web Component <domolink-update-panel>
 */

function esc(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtDate(iso) {
  if (!iso) return "Jamais";
  try {
    const d = new Date(iso);
    return d.toLocaleString("fr-FR", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch (_e) {
    return String(iso);
  }
}

const CAT_LABELS = {
  integration: "Intégration",
  plugin: "Frontend / Carte",
  theme: "Thème",
  appdaemon: "AppDaemon",
  python_script: "Python Script",
  template: "Template",
};

class DomoLinkUpdatePanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._data = null;
    this._loading = false;
    this._forcing = false;
    this._forcingRepo = null;
    this._installingAll = false;
    this._progress = {
      scanning: false,
      current: 0,
      total: 0,
      pct: 0,
      current_repo: "",
      updates_found: 0,
    };
    this._progressTimer = null;
    this._filter = "all"; // all | updates | integration | plugin | uptodate
    this._search = "";
    this._toast = "";
    this._toastTimer = null;
    this._themePref = "auto";
    try {
      this._themePref = localStorage.getItem("domolink_update_theme") || "auto";
    } catch (_e) {}
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this._applyTheme();
    if (first) {
      this.fetchDashboard();
    }
  }

  _applyTheme() {
    const pref = this._themePref || "auto";
    let mode = pref;
    if (pref === "auto") {
      const haDark = this._hass?.themes?.darkMode;
      mode = haDark === false ? "light" : "dark";
    }
    this.setAttribute("data-theme", mode);
  }

  _themeLabel() {
    if (this._themePref === "light") return "☀️ Clair";
    if (this._themePref === "dark") return "🌙 Sombre";
    return "🌓 Auto";
  }

  showToast(msg) {
    this._toast = msg;
    this.render();
    if (this._toastTimer) clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => {
      this._toast = "";
      this.render();
    }, 4000);
  }

  disconnectedCallback() {
    this._stopProgressPolling();
    if (this._toastTimer) {
      clearTimeout(this._toastTimer);
      this._toastTimer = null;
    }
  }

  _startProgressPolling() {
    this._stopProgressPolling();
    this._progressTimer = setInterval(async () => {
      if (!this._hass) return;
      try {
        const prog = await this._hass.callWS({ type: "domolink_update/progress" });
        if (!prog) return;
        this._progress = prog;
        this._updateProgressBarDOM();
        if (!prog.scanning && !this._forcing) {
          this._stopProgressPolling();
          await this.fetchDashboard();
        }
      } catch (_e) {
        // Ignore transient WS errors while polling
      }
    }, 300);
  }

  _stopProgressPolling() {
    if (this._progressTimer) {
      clearInterval(this._progressTimer);
      this._progressTimer = null;
    }
  }

  _updateProgressBarDOM() {
    const root = this.shadowRoot;
    if (!root) return;
    const card = root.getElementById("scan-progress-card");
    const active = this._forcing || this._progress.scanning;
    if (!card) {
      if (active) this.render();
      return;
    }
    const p = this._progress;
    const total = p.total || 0;
    const cur = p.current || 0;
    const pct = total > 0 ? Math.min(100, Math.max(0, Math.round((cur / total) * 100))) : 0;
    const fill = root.getElementById("scan-progress-fill");
    const pctEl = root.getElementById("scan-progress-pct");
    const countEl = root.getElementById("scan-progress-count");
    const repoEl = root.getElementById("scan-progress-repo");
    const foundEl = root.getElementById("scan-progress-found");
    if (fill) {
      fill.style.width = total > 0 ? `${pct}%` : "35%";
      fill.classList.toggle("indeterminate", total === 0);
    }
    if (pctEl) pctEl.textContent = total > 0 ? `${pct}%` : "…";
    if (countEl) countEl.textContent = total > 0 ? `${cur} / ${total} dépôts` : "Découverte des dépôts…";
    if (repoEl) repoEl.textContent = p.current_repo ? `Analyse : ${p.current_repo}` : "Initialisation de l'analyse forcée…";
    if (foundEl) {
      const f = p.updates_found || 0;
      foundEl.style.display = f > 0 ? "inline-flex" : "none";
      foundEl.textContent = `🔥 ${f} MAJ`;
    }
  }

  async fetchDashboard() {
    if (!this._hass) return;
    this._loading = true;
    this.render();
    try {
      this._data = await this._hass.callWS({ type: "domolink_update/dashboard" });
      if (this._data?.scanning) {
        this._progress = {
          scanning: true,
          current: this._data.scan_progress_current || 0,
          total: this._data.scan_progress_total || 0,
          pct: this._data.scan_progress_pct || 0,
          current_repo: this._data.scan_progress_repo || "",
          updates_found: this._data.updates_available_count || 0,
        };
        this._startProgressPolling();
      }
    } catch (err) {
      this.showToast(`Erreur chargement : ${err?.message || err}`);
    } finally {
      this._loading = false;
      this.render();
    }
  }

  async forceRefreshAll(repoFullName = null) {
    if (!this._hass || this._forcing) return;
    this._forcing = true;
    this._forcingRepo = repoFullName;
    this._progress = {
      scanning: true,
      current: 0,
      total: repoFullName ? 1 : (this._data?.total_repositories || 0),
      pct: 0,
      current_repo: repoFullName || "Initialisation…",
      updates_found: 0,
    };
    this.render();
    this._startProgressPolling();
    try {
      const msg = { type: "domolink_update/force_refresh" };
      if (repoFullName) msg.repository = repoFullName;
      this._data = await this._hass.callWS(msg);
      const cnt = this._data?.updates_available_count ?? 0;
      this.showToast(
        repoFullName
          ? `✅ ${repoFullName} actualisé (${cnt} MAJ détectée${cnt > 1 ? "s" : ""})`
          : `✅ Actualisation forcée terminée : ${cnt} mise${cnt > 1 ? "s" : ""} à jour détectée${cnt > 1 ? "s" : ""}`
      );
    } catch (err) {
      this.showToast(`❌ Échec actualisation : ${err?.message || err}`);
    } finally {
      this._stopProgressPolling();
      this._forcing = false;
      this._forcingRepo = null;
      this._progress = { scanning: false, current: 0, total: 0, pct: 0, current_repo: "", updates_found: 0 };
      this.render();
    }
  }

  async installAllUpdates() {
    if (!this._hass || this._installingAll) return;
    this._installingAll = true;
    this.showToast("🔥 Lancement de toutes les mises à jour disponibles…");
    this.render();
    try {
      const res = await this._hass.callWS({ type: "domolink_update/install_all_updates" });
      if (res && res.dashboard) this._data = res.dashboard;
      const okCount = (res?.installed || []).length;
      const errCount = (res?.failed || []).length;
      this.showToast(
        errCount > 0
          ? `✅ ${okCount} mise(s) à jour lancée(s), ${errCount} erreur(s).`
          : `✅ ${okCount} mise(s) à jour lancée(s) avec succès !`
      );
    } catch (err) {
      this.showToast(`❌ Erreur mise à jour globale : ${err?.message || err}`);
    } finally {
      this._installingAll = false;
      this.render();
    }
  }

  async installUpdate(repo, entityId, version, name) {
    if (!this._hass || (!repo && !entityId)) return;
    this.showToast(`⬇️ Lancement de la mise à jour pour ${name}…`);
    try {
      const msg = { type: "domolink_update/install_update" };
      if (repo) msg.repository = repo;
      if (entityId) msg.entity_id = entityId;
      if (version) msg.version = version;
      const res = await this._hass.callWS(msg);
      if (res && res.dashboard) this._data = res.dashboard;
      this.showToast(`✅ Mise à jour lancée pour ${name} !`);
    } catch (err) {
      this.showToast(`❌ Erreur installation : ${err?.message || err}`);
    }
    this.render();
  }

  _filteredRepos() {
    const repos = this._data?.repositories || [];
    const q = this._search.trim().toLowerCase();
    return repos.filter((r) => {
      if (this._filter === "updates" && !r.update_available) return false;
      if (this._filter === "uptodate" && r.update_available) return false;
      if (this._filter === "custom" && !r.is_custom) return false;
      if (this._filter === "official" && r.is_custom) return false;
      if (this._filter === "integration" && r.category !== "integration") return false;
      if (this._filter === "plugin" && r.category !== "plugin") return false;
      if (q) {
        const hay = `${r.name} ${r.full_name} ${r.store} ${r.category}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  render() {
    const d = this._data || {};
    const repos = this._filteredRepos();
    const total = d.total_repositories ?? 0;
    const updates = d.updates_available_count ?? 0;
    const stores = (d.stores_detected || []).join(", ") || "En attente";
    const ghQuota =
      d.github_rate_remaining !== null && d.github_rate_remaining !== undefined
        ? `${d.github_rate_remaining} / ${d.github_rate_limit || "?"}`
        : "—";

    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: block;
          min-height: 100vh;
          font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
          background: radial-gradient(circle at 12% 10%, rgba(56, 189, 248, 0.14), transparent 36%),
                      radial-gradient(circle at 88% 12%, rgba(239, 68, 68, 0.10), transparent 34%),
                      #0b1120;
          color: #e2e8f0;
          box-sizing: border-box;
        }
        :host([data-theme="light"]) {
          background: radial-gradient(circle at 12% 10%, rgba(37, 99, 235, 0.08), transparent 36%),
                      #f1f5f9;
          color: #0f172a;
        }
        .wrap { max-width: 1360px; margin: 0 auto; padding: 22px 24px 48px; }
        .header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 14px; margin-bottom: 20px; }
        h1 { margin: 0; font-size: 1.55rem; font-weight: 800; letter-spacing: -0.02em; }
        .sub { font-size: 0.84rem; color: #94a3b8; margin-top: 3px; }
        :host([data-theme="light"]) .sub { color: #475569; }
        .actions { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }

        .btn {
          display: inline-flex; align-items: center; gap: 6px;
          padding: 9px 14px; border-radius: 10px; font-size: 0.84rem; font-weight: 600;
          border: 1px solid rgba(148, 163, 184, 0.25);
          background: rgba(30, 41, 59, 0.78); color: #f8fafc;
          cursor: pointer; transition: all 0.16s ease;
        }
        .btn:hover:not(:disabled) { border-color: #38bdf8; transform: translateY(-1px); }
        .btn:disabled { opacity: 0.55; cursor: not-allowed; }
        .btn-primary { background: linear-gradient(135deg, #2563eb, #0284c7); border-color: transparent; color: #fff; }
        .btn-fire {
          background: linear-gradient(135deg, #dc2626, #ea580c);
          border-color: rgba(251, 146, 60, 0.6); color: #fff;
          box-shadow: 0 0 12px rgba(239, 68, 68, 0.45);
        }
        .btn-sm { padding: 6px 10px; font-size: 0.78rem; border-radius: 8px; }
        :host([data-theme="light"]) .btn { background: #ffffff; color: #0f172a; border-color: rgba(15, 23, 42, 0.16); }
        :host([data-theme="light"]) .btn-primary { background: #2563eb; color: #fff; border-color: #2563eb; }
        :host([data-theme="light"]) .btn-fire { background: linear-gradient(135deg, #dc2626, #ea580c); color: #fff; }

        .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; margin-bottom: 18px; }
        .kpi {
          background: rgba(15, 23, 42, 0.72); border: 1px solid rgba(148, 163, 184, 0.16);
          border-radius: 14px; padding: 14px 16px; backdrop-filter: blur(10px);
        }
        :host([data-theme="light"]) .kpi { background: #ffffff; border-color: rgba(15, 23, 42, 0.10); box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04); }
        .kpi-k { font-size: 0.74rem; text-transform: uppercase; letter-spacing: 0.05em; color: #94a3b8; }
        .kpi-v { font-size: 1.45rem; font-weight: 800; margin-top: 4px; }
        .kpi-sub { font-size: 0.76rem; color: #94a3b8; margin-top: 2px; }

        .toolbar {
          display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between;
          margin-bottom: 16px;
        }
        .tabs { display: flex; flex-wrap: wrap; gap: 8px; }
        .tab {
          padding: 7px 12px; border-radius: 999px; font-size: 0.8rem; font-weight: 600;
          border: 1px solid rgba(148, 163, 184, 0.22); background: rgba(15, 23, 42, 0.55); color: #cbd5e1;
          cursor: pointer;
        }
        .tab.active { background: #2563eb; border-color: #2563eb; color: #fff; }
        :host([data-theme="light"]) .tab { background: #ffffff; color: #334155; border-color: rgba(15, 23, 42, 0.14); }
        :host([data-theme="light"]) .tab.active { background: #2563eb; color: #fff; }

        .search {
          padding: 8px 12px; border-radius: 10px; min-width: 240px;
          border: 1px solid rgba(148, 163, 184, 0.24); background: rgba(15, 23, 42, 0.75); color: #f8fafc;
          font-size: 0.84rem;
        }
        :host([data-theme="light"]) .search { background: #ffffff; color: #0f172a; border-color: rgba(15, 23, 42, 0.18); }

        .list { display: grid; gap: 10px; }
        .row {
          display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px;
          padding: 13px 16px; border-radius: 13px;
          background: rgba(15, 23, 42, 0.72); border: 1px solid rgba(148, 163, 184, 0.15);
        }
        .row.has-update {
          border-color: rgba(239, 68, 68, 0.55);
          box-shadow: 0 0 18px rgba(239, 68, 68, 0.16);
        }
        :host([data-theme="light"]) .row { background: #ffffff; border-color: rgba(15, 23, 42, 0.10); }
        :host([data-theme="light"]) .row.has-update { border-color: rgba(220, 38, 38, 0.55); }

        .repo-left { min-width: 240px; flex: 1; }
        .repo-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-weight: 700; font-size: 0.96rem; }
        .repo-meta { font-size: 0.78rem; color: #94a3b8; margin-top: 3px; }
        .pill {
          font-size: 0.7rem; font-weight: 700; padding: 2px 8px; border-radius: 999px;
          background: rgba(56, 189, 248, 0.16); color: #38bdf8;
        }
        .pill-ok { background: rgba(52, 211, 153, 0.16); color: #34d399; }
        .pill-err { background: rgba(248, 113, 113, 0.18); color: #f87171; }
        @keyframes firePulse {
          0%, 100% { box-shadow: 0 0 8px rgba(239, 68, 68, 0.75), 0 0 16px rgba(249, 115, 22, 0.45); }
          50% { box-shadow: 0 0 14px rgba(239, 68, 68, 0.95), 0 0 24px rgba(251, 146, 60, 0.75); }
        }
        .badge-maj {
          display: inline-flex; align-items: center; gap: 4px;
          padding: 3px 9px; border-radius: 999px; font-size: 0.72rem; font-weight: 800;
          background: linear-gradient(135deg, #dc2626, #ea580c); color: #fff;
          animation: firePulse 1.6s ease-in-out infinite;
        }
        .ver-box { display: flex; align-items: center; gap: 8px; font-family: ui-monospace, SFMono-Regular, monospace; font-size: 0.82rem; }
        .ver-old { color: #94a3b8; }
        .ver-new { color: #fb923c; font-weight: 800; }
        .toast {
          position: fixed; bottom: 20px; right: 20px; z-index: 999;
          padding: 11px 16px; border-radius: 12px; font-size: 0.84rem; font-weight: 600;
          background: #0f172a; color: #f8fafc; border: 1px solid rgba(56, 189, 248, 0.45);
          box-shadow: 0 10px 28px rgba(0, 0, 0, 0.4);
        }
        .empty { text-align: center; padding: 36px 16px; color: #94a3b8; font-size: 0.92rem; }

        .progress-card {
          background: rgba(15, 23, 42, 0.82);
          border: 1px solid rgba(56, 189, 248, 0.45);
          border-radius: 14px;
          padding: 14px 18px;
          margin-bottom: 18px;
          box-shadow: 0 0 22px rgba(56, 189, 248, 0.14);
          backdrop-filter: blur(10px);
        }
        :host([data-theme="light"]) .progress-card {
          background: #ffffff;
          border-color: rgba(37, 99, 235, 0.35);
          box-shadow: 0 4px 16px rgba(37, 99, 235, 0.10);
        }
        .progress-head {
          display: flex; align-items: center; justify-content: space-between;
          gap: 10px; flex-wrap: wrap; margin-bottom: 10px;
        }
        .progress-title { font-size: 0.9rem; font-weight: 700; display: flex; align-items: center; gap: 8px; }
        .progress-stats { display: flex; align-items: center; gap: 10px; font-size: 0.82rem; font-weight: 700; }
        .progress-pct { color: #38bdf8; font-family: ui-monospace, SFMono-Regular, monospace; font-size: 0.92rem; }
        :host([data-theme="light"]) .progress-pct { color: #2563eb; }
        .progress-count { color: #94a3b8; font-weight: 600; }
        :host([data-theme="light"]) .progress-count { color: #475569; }
        .progress-track {
          position: relative; height: 10px; border-radius: 999px;
          background: rgba(148, 163, 184, 0.20); overflow: hidden;
        }
        :host([data-theme="light"]) .progress-track { background: rgba(15, 23, 42, 0.10); }
        @keyframes progressShimmer {
          0% { background-position: 200% 0; }
          100% { background-position: -200% 0; }
        }
        @keyframes progressIndeterminate {
          0% { transform: translateX(-100%); }
          100% { transform: translateX(300%); }
        }
        .progress-fill {
          height: 100%; border-radius: 999px;
          background: linear-gradient(90deg, #2563eb 0%, #38bdf8 50%, #2563eb 100%);
          background-size: 200% 100%;
          animation: progressShimmer 1.6s linear infinite;
          transition: width 0.25s ease;
          box-shadow: 0 0 12px rgba(56, 189, 248, 0.55);
        }
        .progress-fill.indeterminate {
          width: 35% !important;
          animation: progressIndeterminate 1.4s ease-in-out infinite;
        }
        .progress-repo {
          margin-top: 8px; font-size: 0.78rem; color: #94a3b8;
          white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
          font-family: ui-monospace, SFMono-Regular, monospace;
        }
        :host([data-theme="light"]) .progress-repo { color: #475569; }
      </style>

      <div class="wrap">
        <div class="header">
          <div>
            <h1>🚀 DomoLink Update</h1>
            <div class="sub">Actualisation forcée &amp; détection immédiate des mises à jour HACS / Marketplace</div>
          </div>
          <div class="actions">
            ${updates > 0 ? `
              <button class="btn btn-fire" id="btn-install-all" ${this._installingAll || this._forcing ? "disabled" : ""}>
                ${this._installingAll ? "⏳ Installation en cours…" : `🔥 Lancer les mises à jour (${updates})`}
              </button>
            ` : ""}
            <button class="btn btn-primary" id="btn-force-all" ${this._forcing ? "disabled" : ""}>
              ${this._forcing ? "⏳ Actualisation forcée en cours…" : "⚡ Forcer l'actualisation de tous les dépôts"}
            </button>
            <button class="btn" id="btn-reload" ${this._loading ? "disabled" : ""}>🔄 Rafraîchir la vue</button>
            <button class="btn" id="btn-theme" title="Changer le thème (Auto / Clair / Sombre)">${this._themeLabel()}</button>
          </div>
        </div>

        ${(this._forcing || this._progress.scanning || d.scanning) ? (() => {
          const p = this._progress.scanning ? this._progress : {
            current: d.scan_progress_current || 0,
            total: d.scan_progress_total || 0,
            pct: d.scan_progress_pct || 0,
            current_repo: d.scan_progress_repo || "",
            updates_found: this._progress.updates_found || 0,
          };
          const pTotal = p.total || 0;
          const pCur = p.current || 0;
          const pPct = pTotal > 0 ? Math.min(100, Math.max(0, Math.round((pCur / pTotal) * 100))) : 0;
          const pFound = p.updates_found || 0;
          return `
            <div class="progress-card" id="scan-progress-card">
              <div class="progress-head">
                <div class="progress-title">
                  <span>🔍 ${this._forcingRepo ? `Vérification de ${esc(this._forcingRepo)}…` : "Recherche des mises à jour en cours…"}</span>
                  <span class="badge-maj" id="scan-progress-found" style="display:${pFound > 0 ? "inline-flex" : "none"}">🔥 ${pFound} MAJ</span>
                </div>
                <div class="progress-stats">
                  <span class="progress-count" id="scan-progress-count">${pTotal > 0 ? `${pCur} / ${pTotal} dépôts` : "Découverte des dépôts…"}</span>
                  <span class="progress-pct" id="scan-progress-pct">${pTotal > 0 ? `${pPct}%` : "…"}</span>
                </div>
              </div>
              <div class="progress-track">
                <div class="progress-fill ${pTotal === 0 ? "indeterminate" : ""}" id="scan-progress-fill" style="width:${pTotal > 0 ? `${pPct}%` : "35%"}"></div>
              </div>
              <div class="progress-repo" id="scan-progress-repo">${p.current_repo ? `Analyse : ${esc(p.current_repo)}` : "Initialisation de l'analyse forcée…"}</div>
            </div>
          `;
        })() : ""}

        <div class="kpis">
          <div class="kpi">
            <div class="kpi-k">Mises à jour disponibles</div>
            <div class="kpi-v" style="color:${updates > 0 ? "#f87171" : "#34d399"}">${updates > 0 ? `🔥 ${updates}` : "0"}</div>
            <div class="kpi-sub">${updates > 0 ? "Prêtes à installer" : "Tout est à jour"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-k">Dépôts installés</div>
            <div class="kpi-v">${total}</div>
            <div class="kpi-sub">Store(s) : ${esc(stores)}</div>
          </div>
          <div class="kpi">
            <div class="kpi-k">Dernière analyse forcée</div>
            <div class="kpi-v" style="font-size:1.02rem">${esc(fmtDate(d.last_scan_iso))}</div>
            <div class="kpi-sub">${d.last_scan_duration_s ? `${d.last_scan_refreshed || 0} dépôts en ${d.last_scan_duration_s}s` : "Cliquez sur Forcer pour lancer"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-k">Quota API GitHub</div>
            <div class="kpi-v" style="font-size:1.15rem">${esc(ghQuota)}</div>
            <div class="kpi-sub">${d.github_rate_reset_iso ? `Reset : ${esc(fmtDate(d.github_rate_reset_iso))}` : "Vérification directe"}</div>
          </div>
        </div>

        <div class="toolbar">
          <div class="tabs">
            <button class="tab ${this._filter === "all" ? "active" : ""}" data-filter="all">Tous (${total})</button>
            <button class="tab ${this._filter === "updates" ? "active" : ""}" data-filter="updates">🔥 Mises à jour (${updates})</button>
            <button class="tab ${this._filter === "official" ? "active" : ""}" data-filter="official">Officiels</button>
            <button class="tab ${this._filter === "custom" ? "active" : ""}" data-filter="custom">Dépôts perso</button>
            <button class="tab ${this._filter === "integration" ? "active" : ""}" data-filter="integration">Intégrations</button>
            <button class="tab ${this._filter === "plugin" ? "active" : ""}" data-filter="plugin">Frontend / Cartes</button>
            <button class="tab ${this._filter === "uptodate" ? "active" : ""}" data-filter="uptodate">À jour (${Math.max(0, total - updates)})</button>
          </div>
          <input class="search" id="search-input" type="search" placeholder="Rechercher un dépôt, auteur…" value="${esc(this._search)}" />
        </div>

        <div class="list">
          ${repos.length === 0
            ? `<div class="empty">${this._loading ? "Chargement des dépôts HACS / Marketplace…" : "Aucun dépôt correspondant à ce filtre."}</div>`
            : repos.map((r) => `
              <div class="row ${r.update_available ? "has-update" : ""}">
                <div class="repo-left">
                  <div class="repo-title">
                    <span>${esc(r.name)}</span>
                    <span class="pill">${esc(CAT_LABELS[r.category] || r.category)}</span>
                    <span class="pill" style="opacity:0.8">${esc(r.store.toUpperCase())}</span>
                    <span class="pill" style="background:${r.is_custom ? "rgba(168,85,247,0.18);color:#c084fc" : "rgba(148,163,184,0.16);color:#94a3b8"}">${r.is_custom ? "Dépôt perso" : "Officiel"}</span>
                    ${!r.installed ? `<span class="pill" style="background:rgba(251,191,36,0.16);color:#fbbf24">Non installé</span>` : r.update_available ? `<span class="badge-maj">🔥 MAJ</span>` : `<span class="pill pill-ok">✓ À jour</span>`}
                    ${r.refresh_status === "error" ? `<span class="pill pill-err" title="${esc(r.refresh_error || "")}">⚠️ Erreur</span>` : ""}
                  </div>
                  <div class="repo-meta">
                    ${esc(r.full_name)}
                    ${r.last_refreshed ? ` • Vérifié à ${esc(fmtDate(r.last_refreshed))}` : ""}
                  </div>
                </div>

                <div class="ver-box">
                  <span class="ver-old">${esc(r.installed_version || "—")}</span>
                  ${r.update_available && r.available_version ? `<span>→</span><span class="ver-new">${esc(r.available_version)}</span>` : ""}
                </div>

                <div class="actions">
                  <button class="btn btn-sm btn-force-one" data-repo="${esc(r.full_name || r.repo_id)}" ${this._forcing ? "disabled" : ""}>
                    ${this._forcingRepo === (r.full_name || r.repo_id) ? "⏳…" : "🔄 Forcer"}
                  </button>
                  ${r.update_available ? `
                    <button class="btn btn-sm btn-fire btn-install" data-repo="${esc(r.full_name || r.repo_id)}" data-eid="${esc(r.update_entity_id || "")}" data-ver="${esc(r.available_version || "")}" data-name="${esc(r.name)}">
                      ⬆️ Installer
                    </button>
                  ` : ""}
                  ${r.release_url ? `<a class="btn btn-sm" href="${esc(r.release_url)}" target="_blank" rel="noopener" style="text-decoration:none">Notes ↗</a>` : ""}
                </div>
              </div>
            `).join("")}
        </div>
      </div>

      ${this._toast ? `<div class="toast">${esc(this._toast)}</div>` : ""}
    `;

    this._bindEvents();
  }

  _bindEvents() {
    const root = this.shadowRoot;
    root.getElementById("btn-install-all")?.addEventListener("click", () => this.installAllUpdates());
    root.getElementById("btn-force-all")?.addEventListener("click", () => this.forceRefreshAll(null));
    root.getElementById("btn-reload")?.addEventListener("click", () => this.fetchDashboard());
    root.getElementById("btn-theme")?.addEventListener("click", () => {
      const order = ["auto", "light", "dark"];
      this._themePref = order[(order.indexOf(this._themePref) + 1) % order.length];
      try { localStorage.setItem("domolink_update_theme", this._themePref); } catch (_e) {}
      this._applyTheme();
      this.render();
    });
    root.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._filter = btn.dataset.filter || "all";
        this.render();
      });
    });
    root.getElementById("search-input")?.addEventListener("input", (e) => {
      this._search = e.target.value || "";
      this.render();
      const inp = this.shadowRoot.getElementById("search-input");
      if (inp) {
        inp.focus();
        inp.setSelectionRange(this._search.length, this._search.length);
      }
    });
    root.querySelectorAll(".btn-force-one").forEach((btn) => {
      btn.addEventListener("click", () => this.forceRefreshAll(btn.dataset.repo));
    });
    root.querySelectorAll(".btn-install").forEach((btn) => {
      btn.addEventListener("click", () =>
        this.installUpdate(btn.dataset.repo, btn.dataset.eid, btn.dataset.ver, btn.dataset.name)
      );
    });
  }
}

if (!customElements.get("domolink-update-panel")) {
  customElements.define("domolink-update-panel", DomoLinkUpdatePanel);
}
