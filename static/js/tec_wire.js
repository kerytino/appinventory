/**
 * TEC-WIRE — Frontend Corporativo Completo
 * The Excellence Collection — Gestión de instalaciones y reparaciones de cableado
 * 100% conectado a la API REST real (/wire/api/*), sin datos ficticios.
 */
(function () {
    "use strict";

    const CTX = window.WIRE_CONTEXT || { section: "dashboard", orderId: null, role: "viewer", isTelecom: false };
    const ROOT = document.getElementById("wire-main-root");
    if (!ROOT || CTX.accessDenied) return;

    let META = null;
    const CHARTS = {};

    // =========================================================================
    // UTILIDADES GENERALES
    // =========================================================================

    function esc(str) {
        return String(str ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function toast(msg, type = "info") {
        if (typeof window.showToast === "function") {
            window.showToast(msg, type);
            return;
        }
        const el = document.createElement("div");
        el.style.cssText =
            "position:fixed;bottom:20px;right:20px;z-index:20000;padding:12px 18px;border-radius:10px;font-weight:700;font-size:0.86rem;box-shadow:0 10px 24px rgba(0,0,0,0.22);color:#fff;background:" +
            (type === "error" ? "#b91c1c" : type === "success" ? "#15803d" : "#292929");
        el.textContent = msg;
        document.body.appendChild(el);
        setTimeout(() => el.remove(), 3800);
    }

    async function api(url, opts = {}) {
        const res = await fetch(url, opts);
        const contentType = res.headers.get("content-type") || "";
        const data = contentType.includes("application/json") ? await res.json() : await res.text();
        if (!res.ok) {
            const errMsg = (data && data.error) ? data.error : `Error HTTP ${res.status}`;
            const err = new Error(errMsg);
            err.payload = data;
            throw err;
        }
        return data;
    }

    function statusBadge(status) {
        const map = {
            "Pendiente": "wb-warning",
            "En revisión": "wb-warning",
            "Asignado": "wb-info",
            "En proceso": "wb-info",
            "Instalación realizada": "wb-clay",
            "Reparación realizada": "wb-clay",
            "En validación": "wb-clay",
            "Requiere corrección": "wb-danger",
            "Cerrado": "wb-success",
            "Cancelado": "wb-neutral",
        };
        return `<span class="wire-badge ${map[status] || "wb-neutral"}">${esc(status)}</span>`;
    }

    function priorityBadge(p) {
        const cls = p >= 5 ? "wb-danger" : p === 4 ? "wb-warning" : p === 3 ? "wb-clay" : "wb-neutral";
        return `<span class="wire-badge ${cls}">P${esc(p)}</span>`;
    }

    function slaBadge(slaSummary) {
        if (!slaSummary) return `<span class="wire-badge wb-neutral">N/A</span>`;
        const clsMap = {
            ON_TRACK: "wb-success",
            MET: "wb-success",
            WARNING: "wb-warning",
            BREACHED: "wb-danger",
            PAUSED: "wb-info",
            CANCELLED: "wb-neutral",
        };
        let extra = "";
        if (slaSummary.remaining_seconds && (slaSummary.state === "ON_TRACK" || slaSummary.state === "WARNING" || slaSummary.state === "BREACHED")) {
            const hrs = (Math.abs(slaSummary.remaining_seconds) / 3600).toFixed(1);
            extra = slaSummary.remaining_seconds < 0 ? ` (-${hrs}h)` : ` (${hrs}h)`;
        }
        return `<span class="wire-badge ${clsMap[slaSummary.state] || "wb-neutral"}">${esc(slaSummary.label)}${extra}</span>`;
    }

    function openWireModal(title, html) {
        document.getElementById("wire-modal-title").innerHTML = title;
        document.getElementById("wire-modal-body").innerHTML = html;
        document.getElementById("wire-modal-backdrop").classList.add("open");
    }

    function closeWireModal() {
        document.getElementById("wire-modal-backdrop").classList.remove("open");
    }

    document.getElementById("wire-modal-close")?.addEventListener("click", closeWireModal);
    document.getElementById("wire-modal-backdrop")?.addEventListener("click", (e) => {
        if (e.target.id === "wire-modal-backdrop") closeWireModal();
    });

    function propOptionsHtml(includeAll = true, selected = "") {
        const list = (META?.properties || []).filter((p) => p.is_active || includeAll);
        return (
            (includeAll ? `<option value="all">Todas las propiedades</option>` : `<option value="">Selecciona una propiedad...</option>`) +
            list.map((p) => `<option value="${p.id}" ${String(p.id) === String(selected) ? "selected" : ""}>${esc(p.name)} (${esc(p.code)})</option>`).join("")
        );
    }

    function deptOptionsHtml(propertyId, includeAll = false, includeOther = true) {
        const depts = (META?.departments || []).filter((d) => d.is_active && (!propertyId || String(propertyId) === "all" || String(d.property_id) === String(propertyId)));
        let html = includeAll ? `<option value="all">Todos los departamentos</option>` : `<option value="">Selecciona departamento...</option>`;
        html += depts.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join("");
        if (includeOther) html += `<option value="other">Otros (Especificar)</option>`;
        return html;
    }

    function providerOptionsHtml(includeAll = true) {
        const provs = META?.providers || [];
        return (
            (includeAll ? `<option value="all">Todos los proveedores</option><option value="unassigned">Sin asignar</option>` : `<option value="">Selecciona proveedor...</option>`) +
            provs.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("")
        );
    }

    async function loadNotifications() {
        try {
            const data = await api("/wire/api/notifications");
            const badge = document.getElementById("wire-notif-badge");
            if (badge) {
                badge.textContent = data.unread_count;
                badge.style.display = data.unread_count > 0 ? "inline-flex" : "none";
            }
            return data;
        } catch (_) {
            return { unread_count: 0, notifications: [] };
        }
    }

    document.getElementById("wire-btn-notifs")?.addEventListener("click", async () => {
        const data = await loadNotifications();
        const rows = (data.notifications || [])
            .map(
                (n) => `
            <div style="padding:10px 12px; border:1px solid var(--wire-border); border-radius:10px; margin-bottom:8px; background:${n.is_read ? "var(--wire-surface-alt)" : "var(--wire-clay-soft)"};">
                <div style="display:flex; justify-content:space-between; gap:8px; font-size:0.82rem;">
                    <strong>${esc(n.title)}</strong>
                    <span style="color:var(--wire-muted); font-size:0.74rem;">${esc(n.created_at)}</span>
                </div>
                <p style="margin:4px 0 6px 0; font-size:0.8rem; color:var(--wire-muted);">${esc(n.message)}</p>
                ${n.order_id ? `<a href="/wire/orders/${n.order_id}" class="btn-wire-outline" style="padding:3px 9px; font-size:0.75rem;">Abrir expediente</a>` : ""}
            </div>`
            )
            .join("");
        openWireModal(
            `<i class="fa-regular fa-bell" style="color:var(--wire-clay);"></i> Notificaciones TEC-WIRE`,
            `<div style="display:flex; justify-content:flex-end; margin-bottom:10px;">
                <button class="btn-wire-outline" id="wire-mark-all-read" style="font-size:0.78rem;">Marcar todas como leídas</button>
            </div>
            <div style="max-height:55vh; overflow-y:auto;">${rows || `<p style="text-align:center; color:var(--wire-muted);">No hay notificaciones registradas.</p>`}</div>`
        );
        document.getElementById("wire-mark-all-read")?.addEventListener("click", async () => {
            await api("/wire/api/notifications", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) });
            await loadNotifications();
            closeWireModal();
            toast("Notificaciones marcadas como leídas", "success");
        });
    });

    // =========================================================================
    // 1. DASHBOARD TEC-WIRE
    // =========================================================================

    function destroyCharts() {
        Object.keys(CHARTS).forEach((k) => {
            try { CHARTS[k].destroy(); } catch (_) {}
            delete CHARTS[k];
        });
    }

    async function renderDashboard() {
        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div>
                <h2>Dashboard Operativo TEC-WIRE</h2>
                <p>Indicadores en tiempo real de instalaciones, reparaciones, SLA y desempeño de proveedores</p>
            </div>
            <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
                <select id="wd-filter-prop" class="wire-select" style="min-width:230px;">${propOptionsHtml(true)}</select>
                <button class="btn-wire-outline" id="wd-btn-refresh"><i class="fa-solid fa-rotate"></i> Actualizar</button>
            </div>
        </div>
        <div class="wire-kpi-grid" id="wd-kpis"></div>
        <div class="wire-charts-grid">
            <div class="wire-card"><div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-hotel"></i> Solicitudes por Propiedad</h3></div><div class="wire-chart-box"><canvas id="wc-prop"></canvas></div></div>
            <div class="wire-card"><div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-ethernet"></i> Instalaciones por Mes</h3></div><div class="wire-chart-box"><canvas id="wc-inst-m"></canvas></div></div>
            <div class="wire-card"><div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-wrench"></i> Reparaciones por Mes</h3></div><div class="wire-chart-box"><canvas id="wc-rep-m"></canvas></div></div>
            <div class="wire-card"><div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-cable-car"></i> Tipos de Cableado</h3></div><div class="wire-chart-box"><canvas id="wc-cabling"></canvas></div></div>
            <div class="wire-card"><div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-people-carry-box"></i> Trabajos por Proveedor</h3></div><div class="wire-chart-box"><canvas id="wc-prov"></canvas></div></div>
            <div class="wire-card"><div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-stopwatch"></i> Cumplimiento de SLA</h3></div><div class="wire-chart-box"><canvas id="wc-sla"></canvas></div></div>
            <div class="wire-card"><div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-layer-group"></i> Distribución por Prioridad</h3></div><div class="wire-chart-box"><canvas id="wc-prio"></canvas></div></div>
        </div>
        <div class="wire-card">
            <div class="wire-card-header">
                <h3 class="wire-card-title"><i class="fa-solid fa-list-ul"></i> Órdenes Recientes</h3>
                <div style="display:flex; gap:8px; flex-wrap:wrap;">
                    <input type="text" id="wd-search" class="wire-input" placeholder="Buscar ticket, solicitante, ubicación..." style="width:240px;">
                    <select id="wd-filter-type" class="wire-select" style="width:155px;">
                        <option value="all">Todos los tipos</option>
                        <option value="INST">Instalaciones</option>
                        <option value="REP">Reparaciones</option>
                    </select>
                    <a href="/wire/orders" class="btn-wire-outline">Ver todas</a>
                </div>
            </div>
            <div class="wire-table-wrap">
                <table class="wire-table">
                    <thead><tr><th>Ticket</th><th>Tipo</th><th>Propiedad</th><th>Solicitante</th><th>Ubicación</th><th>Prioridad</th><th>Proveedor</th><th>Estado</th><th>SLA</th><th>Acción</th></tr></thead>
                    <tbody id="wd-recent-tbody"></tbody>
                </table>
            </div>
        </div>`;

        let lastOrders = [];
        async function load() {
            const propVal = document.getElementById("wd-filter-prop").value;
            const data = await api(`/wire/api/dashboard?property_id=${encodeURIComponent(propVal)}`);
            const k = data.kpis;
            document.getElementById("wd-kpis").innerHTML = `
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Total Solicitudes</span><span class="wire-kpi-value">${k.total_requests}</span><span class="wire-kpi-sub">Inst: ${k.installations_total} • Rep: ${k.repairs_total}</span></div><div class="wire-kpi-icon"><i class="fa-solid fa-layer-group"></i></div></div>
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Instalaciones Pendientes</span><span class="wire-kpi-value">${k.installations_pending}</span><span class="wire-kpi-sub">En proceso: ${k.installations_in_progress} • Cerradas: ${k.installations_closed}</span></div><div class="wire-kpi-icon"><i class="fa-solid fa-ethernet"></i></div></div>
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Reparaciones Pendientes</span><span class="wire-kpi-value">${k.repairs_pending}</span><span class="wire-kpi-sub">En proceso: ${k.repairs_in_progress} • Cerradas: ${k.repairs_closed}</span></div><div class="wire-kpi-icon"><i class="fa-solid fa-wrench"></i></div></div>
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Trabajos en Proceso</span><span class="wire-kpi-value">${k.in_progress}</span><span class="wire-kpi-sub">Asignación manual: ${k.manual_assignment_count}</span></div><div class="wire-kpi-icon"><i class="fa-solid fa-person-digging"></i></div></div>
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Esperando Validación</span><span class="wire-kpi-value">${k.waiting_validation}</span><span class="wire-kpi-sub">Revisión manual: ${k.manual_review_count}</span></div><div class="wire-kpi-icon"><i class="fa-solid fa-clipboard-check"></i></div></div>
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Órdenes Cerradas</span><span class="wire-kpi-value">${k.closed_orders}</span><span class="wire-kpi-sub">Validado por Telecom</span></div><div class="wire-kpi-icon" style="background:rgba(22,163,74,0.14);color:#15803d;"><i class="fa-solid fa-circle-check"></i></div></div>
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Vencidas por SLA</span><span class="wire-kpi-value" style="color:${k.sla_overdue > 0 ? "#b91c1c" : "inherit"};">${k.sla_overdue}</span><span class="wire-kpi-sub">Atención prioritaria</span></div><div class="wire-kpi-icon" style="background:rgba(239,68,68,0.14);color:#b91c1c;"><i class="fa-solid fa-triangle-exclamation"></i></div></div>
            `;

            drawDashboardCharts(data.charts);
            lastOrders = data.recent_orders || [];
            paintRecentTable();
        }

        function paintRecentTable() {
            const q = (document.getElementById("wd-search").value || "").toLowerCase();
            const tp = document.getElementById("wd-filter-type").value;
            const filtered = lastOrders.filter((o) => {
                if (tp !== "all" && o.order_type !== tp) return false;
                if (q) {
                    const hay = `${o.ticket_number} ${o.requester_name} ${o.location} ${o.property_name} ${o.assigned_provider_name}`.toLowerCase();
                    if (!hay.includes(q)) return false;
                }
                return true;
            });
            const tb = document.getElementById("wd-recent-tbody");
            tb.innerHTML = filtered.length
                ? filtered
                      .map(
                          (o) => `<tr>
                        <td><strong>${esc(o.ticket_number)}</strong></td>
                        <td><span class="wire-badge ${o.order_type === "INST" ? "wb-clay" : "wb-neutral"}">${o.order_type === "INST" ? "Instalación" : "Reparación"}</span></td>
                        <td>${esc(o.property_name)}</td>
                        <td>${esc(o.requester_name)}</td>
                        <td>${esc(o.location)}</td>
                        <td>${priorityBadge(o.priority)}</td>
                        <td>${esc(o.assigned_provider_name)}</td>
                        <td>${statusBadge(o.status)}</td>
                        <td>${slaBadge(o.sla_summary)}</td>
                        <td><a href="/wire/orders/${o.id}" class="btn-wire-outline" style="padding:4px 10px;font-size:0.76rem;">Expediente</a></td>
                    </tr>`
                      )
                      .join("")
                : `<tr><td colspan="10" style="text-align:center; padding:26px; color:var(--wire-muted);">No hay órdenes registradas con estos criterios.</td></tr>`;
        }

        document.getElementById("wd-filter-prop").addEventListener("change", load);
        document.getElementById("wd-btn-refresh").addEventListener("click", load);
        document.getElementById("wd-search").addEventListener("input", paintRecentTable);
        document.getElementById("wd-filter-type").addEventListener("change", paintRecentTable);
        await load();
    }

    function drawDashboardCharts(c) {
        if (typeof Chart === "undefined") return;
        destroyCharts();
        const opts = { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom" } } };

        CHARTS.prop = new Chart(document.getElementById("wc-prop"), {
            type: "bar",
            data: {
                labels: (c.by_property || []).map((x) => x.name),
                datasets: [
                    { label: "Instalaciones", data: (c.by_property || []).map((x) => x.installations), backgroundColor: "#C89B87" },
                    { label: "Reparaciones", data: (c.by_property || []).map((x) => x.repairs), backgroundColor: "#292929" },
                ],
            },
            options: { ...opts, scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true } } },
        });

        CHARTS.instM = new Chart(document.getElementById("wc-inst-m"), {
            type: "line",
            data: { labels: c.months || [], datasets: [{ label: "Instalaciones", data: c.installations_by_month || [], borderColor: "#C89B87", backgroundColor: "rgba(200,155,135,0.22)", fill: true, tension: 0.3 }] },
            options: { ...opts, scales: { y: { beginAtZero: true } } },
        });

        CHARTS.repM = new Chart(document.getElementById("wc-rep-m"), {
            type: "line",
            data: { labels: c.months || [], datasets: [{ label: "Reparaciones", data: c.repairs_by_month || [], borderColor: "#292929", backgroundColor: "rgba(215,195,165,0.3)", fill: true, tension: 0.3 }] },
            options: { ...opts, scales: { y: { beginAtZero: true } } },
        });

        CHARTS.cabling = new Chart(document.getElementById("wc-cabling"), {
            type: "bar",
            data: { labels: (c.cabling_types || []).map((x) => x.label), datasets: [{ label: "Solicitudes", data: (c.cabling_types || []).map((x) => x.count), backgroundColor: "#D7C3A5", borderColor: "#C89B87", borderWidth: 1 }] },
            options: { ...opts, indexAxis: "y", scales: { x: { beginAtZero: true } } },
        });

        CHARTS.prov = new Chart(document.getElementById("wc-prov"), {
            type: "bar",
            data: { labels: (c.by_provider || []).map((x) => x.label), datasets: [{ label: "Órdenes", data: (c.by_provider || []).map((x) => x.count), backgroundColor: "#C89B87" }] },
            options: { ...opts, scales: { y: { beginAtZero: true } } },
        });

        const sla = c.sla_compliance || {};
        CHARTS.sla = new Chart(document.getElementById("wc-sla"), {
            type: "doughnut",
            data: {
                labels: ["Cumplido (Cerrado)", "En tiempo", "Próximo a vencer", "Vencido", "Pausado"],
                datasets: [{ data: [sla.met || 0, sla.on_track || 0, sla.warning || 0, sla.breached || 0, sla.paused || 0], backgroundColor: ["#16a34a", "#C89B87", "#f59e0b", "#dc2626", "#777777"] }],
            },
            options: opts,
        });

        CHARTS.prio = new Chart(document.getElementById("wc-prio"), {
            type: "bar",
            data: {
                labels: (c.priority_distribution || []).map((x) => x.label),
                datasets: [{ label: "Órdenes", data: (c.priority_distribution || []).map((x) => x.count), backgroundColor: ["#D7C3A5", "#C89B87", "#9c7b67", "#5c4d44", "#292929"] }],
            },
            options: { ...opts, scales: { y: { beginAtZero: true } } },
        });
    }

    // =========================================================================
    // 2. NUEVAS INSTALACIONES
    // =========================================================================

    async function renderInstallations() {
        const types = META.catalogs.installation_cabling_types || [];
        const slaMap = {};
        (META.sla_configs || []).forEach((s) => (slaMap[s.priority] = s));

        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div>
                <h2>Nuevas Instalaciones de Cableado</h2>
                <p>Solicitud formal de nuevos puntos de red, WiFi, VoIP, TV, CCTV y Fibra Óptica (Numeración INST-AÑO-SECUENCIA)</p>
            </div>
        </div>
        ${
            CTX.role !== "viewer"
                ? `<div class="wire-card">
            <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-file-circle-plus"></i> Formulario de Solicitud de Nueva Instalación</h3></div>
            <form id="wire-inst-form">
                <div class="wire-form-grid">
                    <div class="wire-form-group"><label>Propiedad *</label><select id="wi-prop" class="wire-select" required>${propOptionsHtml(false)}</select></div>
                    <div class="wire-form-group"><label>Departamento *</label><select id="wi-dept" class="wire-select" required>${deptOptionsHtml("", false, true)}</select></div>
                    <div class="wire-form-group" id="wi-dept-other-wrap" style="display:none;"><label>Especificar Otro Departamento *</label><input type="text" id="wi-dept-other" class="wire-input" placeholder="Nombre del departamento..."></div>
                    <div class="wire-form-group"><label>Nombre del Solicitante *</label><input type="text" id="wi-req-name" class="wire-input" value="${esc(CTX.username)}" required></div>
                    <div class="wire-form-group"><label>Correo Electrónico del Solicitante *</label><input type="email" id="wi-req-email" class="wire-input" placeholder="nombre@theexcellencecollection.com" required></div>
                    <div class="wire-form-group"><label>Ubicación de Instalación *</label><input type="text" id="wi-location" class="wire-input" placeholder="Ej: Edificio 4 / Lobby / Restaurante..." required></div>
                    <div class="wire-form-group"><label>Ubicación Específica</label><input type="text" id="wi-spec-loc" class="wire-input" placeholder="Ej: Oficina Gerencia, Rack MDF-2, Puesto 3"></div>
                    <div class="wire-form-group"><label>Fecha Preferida</label><input type="date" id="wi-pref-date" class="wire-input"></div>
                    <div class="wire-form-group"><label>Cantidad Aproximada de Puntos *</label><input type="number" id="wi-points" class="wire-input" min="1" value="1" required></div>
                    <div class="wire-form-group">
                        <label>Prioridad (1 a 5) *</label>
                        <select id="wi-priority" class="wire-select" required>
                            ${[1, 2, 3, 4, 5].map((p) => `<option value="${p}" ${p === 3 ? "selected" : ""}>Prioridad ${p} (Resp: ${slaMap[p]?.response_hours || "-"}h / Res: ${slaMap[p]?.resolution_hours || "-"}h)</option>`).join("")}
                        </select>
                    </div>
                    <div class="wire-form-group full">
                        <label>Tipo de Cableado (selección múltiple) *</label>
                        <div class="wire-checkbox-grid">
                            ${types.map((t) => `<label class="wire-checkbox-chip"><input type="checkbox" class="wi-cabling-chk" value="${esc(t)}"> <span>${esc(t)}</span></label>`).join("")}
                        </div>
                    </div>
                    <div class="wire-form-group full" id="wi-cabling-other-wrap" style="display:none;">
                        <label>Especificar Otro Tipo de Cableado *</label>
                        <input type="text" id="wi-cabling-other" class="wire-input" placeholder="Detalla el tipo de cableado requerido...">
                    </div>
                    <div class="wire-form-group full"><label>Descripción Detallada *</label><textarea id="wi-desc" class="wire-textarea" rows="3" placeholder="Describe alcance, requerimientos técnicos, canalización o horarios de acceso..." required></textarea></div>
                    <div class="wire-form-group full"><label>Fotografías y Documentos (opcionales)</label><input type="file" id="wi-files" class="wire-input" multiple accept="image/*,.pdf,.doc,.docx,.xls,.xlsx"></div>
                </div>
                <div style="display:flex; justify-content:flex-end; gap:10px; margin-top:16px;">
                    <button type="reset" class="btn-wire-outline">Limpiar</button>
                    <button type="submit" class="btn-wire-primary" id="wi-submit-btn"><i class="fa-solid fa-paper-plane"></i> Registrar Solicitud de Instalación</button>
                </div>
            </form>
        </div>`
                : ""
        }
        <div class="wire-card">
            <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-list"></i> Solicitudes de Instalación Registradas</h3></div>
            <div class="wire-table-wrap">
                <table class="wire-table">
                    <thead><tr><th>Ticket</th><th>Propiedad</th><th>Ubicación</th><th>Cableado</th><th>Pts Est./Real</th><th>Prioridad</th><th>Proveedor</th><th>Estado</th><th>SLA</th><th>Acción</th></tr></thead>
                    <tbody id="wi-list-tbody"></tbody>
                </table>
            </div>
        </div>`;

        document.getElementById("wi-prop")?.addEventListener("change", (e) => {
            document.getElementById("wi-dept").innerHTML = deptOptionsHtml(e.target.value, false, true);
        });
        document.getElementById("wi-dept")?.addEventListener("change", (e) => {
            const show = e.target.value === "other";
            document.getElementById("wi-dept-other-wrap").style.display = show ? "flex" : "none";
            document.getElementById("wi-dept-other").required = show;
        });
        document.querySelectorAll(".wi-cabling-chk").forEach((chk) => {
            chk.addEventListener("change", () => {
                const otherChecked = Array.from(document.querySelectorAll(".wi-cabling-chk:checked")).some((c) => c.value === "Otros");
                document.getElementById("wi-cabling-other-wrap").style.display = otherChecked ? "flex" : "none";
                document.getElementById("wi-cabling-other").required = otherChecked;
            });
        });

        document.getElementById("wire-inst-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            const cabling = Array.from(document.querySelectorAll(".wi-cabling-chk:checked")).map((c) => c.value);
            if (!cabling.length) return toast("Selecciona al menos un tipo de cableado.", "error");
            const payload = {
                property_id: document.getElementById("wi-prop").value,
                department_id: document.getElementById("wi-dept").value,
                department_other: document.getElementById("wi-dept-other").value,
                requester_name: document.getElementById("wi-req-name").value,
                requester_email: document.getElementById("wi-req-email").value,
                location: document.getElementById("wi-location").value,
                specific_location: document.getElementById("wi-spec-loc").value,
                preferred_date: document.getElementById("wi-pref-date").value,
                estimated_points: document.getElementById("wi-points").value,
                priority: document.getElementById("wi-priority").value,
                cabling_types: cabling,
                cabling_types_other: document.getElementById("wi-cabling-other").value,
                description: document.getElementById("wi-desc").value,
            };
            const fd = new FormData();
            fd.append("payload", JSON.stringify(payload));
            for (const f of document.getElementById("wi-files").files) fd.append("files", f);

            const btn = document.getElementById("wi-submit-btn");
            btn.disabled = true;
            try {
                const res = await api("/wire/api/installations", { method: "POST", body: fd });
                toast(res.message || "Instalación registrada.", "success");
                e.target.reset();
                document.getElementById("wi-cabling-other-wrap").style.display = "none";
                document.getElementById("wi-dept-other-wrap").style.display = "none";
                await loadList();
            } catch (err) {
                toast(err.message, "error");
            } finally {
                btn.disabled = false;
            }
        });

        async function loadList() {
            const list = await api("/wire/api/installations");
            document.getElementById("wi-list-tbody").innerHTML = list.length
                ? list
                      .map((o) => {
                          const d = o.installation_detail || {};
                          return `<tr>
                            <td><strong>${esc(o.ticket_number)}</strong></td>
                            <td>${esc(o.property_name)}</td>
                            <td>${esc(o.location)}</td>
                            <td>${esc((d.cabling_types || []).join(", "))}</td>
                            <td>${esc(d.estimated_points || 1)} / ${esc(d.actual_points_installed ?? "-")}</td>
                            <td>${priorityBadge(o.priority)}</td>
                            <td>${esc(o.assigned_provider_name)}</td>
                            <td>${statusBadge(o.status)}</td>
                            <td>${slaBadge(o.sla_summary)}</td>
                            <td><a href="/wire/orders/${o.id}" class="btn-wire-outline" style="padding:4px 10px;font-size:0.76rem;">Expediente</a></td>
                          </tr>`;
                      })
                      .join("")
                : `<tr><td colspan="10" style="text-align:center; padding:24px; color:var(--wire-muted);">Sin solicitudes de instalación aún.</td></tr>`;
        }
        await loadList();
    }

    // =========================================================================
    // 3. REPARACIONES DE CABLEADO
    // =========================================================================

    async function renderRepairs() {
        const cablingTypes = META.catalogs.installation_cabling_types || [];
        const services = META.catalogs.repair_services || [];
        const faults = META.catalogs.repair_fault_types || [];
        const slaMap = {};
        (META.sla_configs || []).forEach((s) => (slaMap[s.priority] = s));

        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div>
                <h2>Reparaciones de Cableado Existente</h2>
                <p>Gestión de averías, intermitencias y fallas de conectividad (Numeración REP-AÑO-SECUENCIA)</p>
            </div>
        </div>
        ${
            CTX.role !== "viewer"
                ? `<div class="wire-card">
            <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-screwdriver-wrench"></i> Reportar Falla / Solicitud de Reparación</h3></div>
            <form id="wire-rep-form">
                <div class="wire-form-grid">
                    <div class="wire-form-group"><label>Propiedad *</label><select id="wr-prop" class="wire-select" required>${propOptionsHtml(false)}</select></div>
                    <div class="wire-form-group"><label>Departamento *</label><select id="wr-dept" class="wire-select" required>${deptOptionsHtml("", false, true)}</select></div>
                    <div class="wire-form-group" id="wr-dept-other-wrap" style="display:none;"><label>Especificar Otro Departamento *</label><input type="text" id="wr-dept-other" class="wire-input"></div>
                    <div class="wire-form-group"><label>Solicitante *</label><input type="text" id="wr-req-name" class="wire-input" value="${esc(CTX.username)}" required></div>
                    <div class="wire-form-group"><label>Correo del Solicitante</label><input type="email" id="wr-req-email" class="wire-input" placeholder="nombre@theexcellencecollection.com"></div>
                    <div class="wire-form-group"><label>Ubicación *</label><input type="text" id="wr-location" class="wire-input" placeholder="Ej: Edificio 2, Habitación / Oficina" required></div>
                    <div class="wire-form-group"><label>Identificación del Punto Afectado *</label><input type="text" id="wr-point-id" class="wire-input" placeholder="Ej: P-204 / Patch Panel B-12 / AP-Lobby-02" required></div>
                    <div class="wire-form-group"><label>Tipo de Cableado *</label><select id="wr-cabling" class="wire-select" required><option value="">Selecciona...</option>${cablingTypes.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("")}</select></div>
                    <div class="wire-form-group" id="wr-cabling-other-wrap" style="display:none;"><label>Especificar Otro Tipo de Cableado *</label><input type="text" id="wr-cabling-other" class="wire-input"></div>
                    <div class="wire-form-group"><label>Servicio Afectado *</label><select id="wr-service" class="wire-select" required><option value="">Selecciona...</option>${services.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join("")}</select></div>
                    <div class="wire-form-group" id="wr-service-other-wrap" style="display:none;"><label>Especificar Otro Servicio *</label><input type="text" id="wr-service-other" class="wire-input"></div>
                    <div class="wire-form-group"><label>Tipo de Avería *</label><select id="wr-fault" class="wire-select" required><option value="">Selecciona...</option>${faults.map((f) => `<option value="${esc(f)}">${esc(f)}</option>`).join("")}</select></div>
                    <div class="wire-form-group" id="wr-fault-other-wrap" style="display:none;"><label>Especificar Otra Avería *</label><input type="text" id="wr-fault-other" class="wire-input"></div>
                    <div class="wire-form-group">
                        <label>Prioridad (1 a 5) *</label>
                        <select id="wr-priority" class="wire-select" required>
                            ${[1, 2, 3, 4, 5].map((p) => `<option value="${p}" ${p === 4 ? "selected" : ""}>Prioridad ${p} (Resp: ${slaMap[p]?.response_hours || "-"}h / Res: ${slaMap[p]?.resolution_hours || "-"}h)</option>`).join("")}
                        </select>
                    </div>
                    <div class="wire-form-group full"><label>Descripción de la Falla *</label><textarea id="wr-desc" class="wire-textarea" rows="3" placeholder="Síntomas, impacto operativo, pruebas preliminares realizadas..." required></textarea></div>
                    <div class="wire-form-group full"><label>Fotografías Iniciales</label><input type="file" id="wr-files" class="wire-input" multiple accept="image/*,.pdf"></div>
                </div>
                <div style="display:flex; justify-content:flex-end; gap:10px; margin-top:16px;">
                    <button type="reset" class="btn-wire-outline">Limpiar</button>
                    <button type="submit" class="btn-wire-dark" id="wr-submit-btn"><i class="fa-solid fa-wrench"></i> Registrar Solicitud de Reparación</button>
                </div>
            </form>
        </div>`
                : ""
        }
        <div class="wire-card">
            <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-list"></i> Solicitudes de Reparación Registradas</h3></div>
            <div class="wire-table-wrap">
                <table class="wire-table">
                    <thead><tr><th>Ticket</th><th>Propiedad</th><th>Punto</th><th>Servicio</th><th>Avería</th><th>Prioridad</th><th>Proveedor</th><th>Estado</th><th>SLA</th><th>Acción</th></tr></thead>
                    <tbody id="wr-list-tbody"></tbody>
                </table>
            </div>
        </div>`;

        const bindOther = (selId, wrapId, inpId, matchVal) => {
            document.getElementById(selId)?.addEventListener("change", (e) => {
                const show = e.target.value === matchVal;
                document.getElementById(wrapId).style.display = show ? "flex" : "none";
                document.getElementById(inpId).required = show;
            });
        };
        document.getElementById("wr-prop")?.addEventListener("change", (e) => {
            document.getElementById("wr-dept").innerHTML = deptOptionsHtml(e.target.value, false, true);
        });
        bindOther("wr-dept", "wr-dept-other-wrap", "wr-dept-other", "other");
        bindOther("wr-cabling", "wr-cabling-other-wrap", "wr-cabling-other", "Otros");
        bindOther("wr-service", "wr-service-other-wrap", "wr-service-other", "Otros");
        bindOther("wr-fault", "wr-fault-other-wrap", "wr-fault-other", "Otros");

        document.getElementById("wire-rep-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            const payload = {
                property_id: document.getElementById("wr-prop").value,
                department_id: document.getElementById("wr-dept").value,
                department_other: document.getElementById("wr-dept-other").value,
                requester_name: document.getElementById("wr-req-name").value,
                requester_email: document.getElementById("wr-req-email").value,
                location: document.getElementById("wr-location").value,
                affected_point_id: document.getElementById("wr-point-id").value,
                cabling_type: document.getElementById("wr-cabling").value,
                cabling_type_other: document.getElementById("wr-cabling-other").value,
                affected_service: document.getElementById("wr-service").value,
                affected_service_other: document.getElementById("wr-service-other").value,
                fault_type: document.getElementById("wr-fault").value,
                fault_type_other: document.getElementById("wr-fault-other").value,
                priority: document.getElementById("wr-priority").value,
                description: document.getElementById("wr-desc").value,
            };
            const fd = new FormData();
            fd.append("payload", JSON.stringify(payload));
            for (const f of document.getElementById("wr-files").files) fd.append("files", f);

            const btn = document.getElementById("wr-submit-btn");
            btn.disabled = true;
            try {
                const res = await api("/wire/api/repairs", { method: "POST", body: fd });
                toast(res.message || "Reparación registrada.", "success");
                e.target.reset();
                await loadList();
            } catch (err) {
                toast(err.message, "error");
            } finally {
                btn.disabled = false;
            }
        });

        async function loadList() {
            const list = await api("/wire/api/repairs");
            document.getElementById("wr-list-tbody").innerHTML = list.length
                ? list
                      .map((o) => {
                          const d = o.repair_detail || {};
                          return `<tr>
                            <td><strong>${esc(o.ticket_number)}</strong></td>
                            <td>${esc(o.property_name)}</td>
                            <td><code>${esc(d.affected_point_id || "-")}</code></td>
                            <td>${esc(d.affected_service || "-")}</td>
                            <td>${esc(d.fault_type || "-")}</td>
                            <td>${priorityBadge(o.priority)}</td>
                            <td>${esc(o.assigned_provider_name)}</td>
                            <td>${statusBadge(o.status)}</td>
                            <td>${slaBadge(o.sla_summary)}</td>
                            <td><a href="/wire/orders/${o.id}" class="btn-wire-outline" style="padding:4px 10px;font-size:0.76rem;">Expediente</a></td>
                          </tr>`;
                      })
                      .join("")
                : `<tr><td colspan="10" style="text-align:center; padding:24px; color:var(--wire-muted);">Sin solicitudes de reparación aún.</td></tr>`;
        }
        await loadList();
    }

    // =========================================================================
    // 4. ÓRDENES DE TRABAJO (CENTRALIZADAS CON FILTROS, ORDENACIÓN Y PAGINACIÓN)
    // =========================================================================

    async function renderOrders() {
        let state = { page: 1, sort_by: "created_at", sort_dir: "desc" };
        const allStatuses = Array.from(new Set([...(META.catalogs.installation_statuses || []), ...(META.catalogs.repair_statuses || [])]));

        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div>
                <h2>Órdenes de Trabajo TEC-WIRE</h2>
                <p>Centro unificado de solicitudes de instalación y reparación con control de SLA y trazabilidad</p>
            </div>
        </div>
        <div class="wire-card">
            <div class="wire-filter-bar">
                <input type="text" id="wo-search" class="wire-input" placeholder="Buscar ticket, solicitante, ubicación..." style="width:230px;">
                <select id="wo-prop" class="wire-select" style="width:190px;">${propOptionsHtml(true)}</select>
                <select id="wo-type" class="wire-select" style="width:140px;"><option value="all">Todos módulos</option><option value="INST">Instalaciones</option><option value="REP">Reparaciones</option></select>
                <select id="wo-status" class="wire-select" style="width:165px;"><option value="all">Todos estados</option><option value="open">Solo abiertas</option>${allStatuses.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join("")}</select>
                <select id="wo-prio" class="wire-select" style="width:130px;"><option value="all">Prioridad</option>${[1, 2, 3, 4, 5].map((p) => `<option value="${p}">P${p}</option>`).join("")}</select>
                ${CTX.isTelecom ? `<select id="wo-prov" class="wire-select" style="width:175px;">${providerOptionsHtml(true)}</select>` : ""}
                <label class="wire-checkbox-chip" style="padding:7px 10px;"><input type="checkbox" id="wo-overdue"> Solo SLA vencido</label>
                <button class="btn-wire-primary" id="wo-apply"><i class="fa-solid fa-filter"></i> Filtrar</button>
            </div>
            <div class="wire-table-wrap">
                <table class="wire-table">
                    <thead>
                        <tr>
                            <th style="cursor:pointer;" data-sort="ticket_number">Ticket ⇅</th>
                            <th>Tipo</th>
                            <th>Propiedad</th>
                            <th>Solicitante</th>
                            <th>Ubicación</th>
                            <th style="cursor:pointer;" data-sort="priority">Prior. ⇅</th>
                            <th>Proveedor</th>
                            <th style="cursor:pointer;" data-sort="status">Estado ⇅</th>
                            <th style="cursor:pointer;" data-sort="sla_resolution_due_at">SLA ⇅</th>
                            <th style="cursor:pointer;" data-sort="created_at">Creación ⇅</th>
                            <th>Expediente</th>
                        </tr>
                    </thead>
                    <tbody id="wo-tbody"></tbody>
                </table>
            </div>
            <div class="wire-pagination" id="wo-pagination"></div>
        </div>`;

        async function load() {
            const qs = new URLSearchParams({
                page: state.page,
                per_page: 20,
                sort_by: state.sort_by,
                sort_dir: state.sort_dir,
                search: document.getElementById("wo-search").value,
                property_id: document.getElementById("wo-prop").value,
                order_type: document.getElementById("wo-type").value,
                status: document.getElementById("wo-status").value,
                priority: document.getElementById("wo-prio").value,
                provider_id: document.getElementById("wo-prov")?.value || "all",
                sla_overdue: document.getElementById("wo-overdue").checked ? "true" : "false",
            });
            const data = await api(`/wire/api/orders?${qs.toString()}`);
            document.getElementById("wo-tbody").innerHTML = (data.orders || []).length
                ? data.orders
                      .map(
                          (o) => `<tr>
                        <td><strong>${esc(o.ticket_number)}</strong>${o.needs_manual_review ? ` <span class="wire-badge wb-warning" title="Revisión manual">REV</span>` : ""}${o.needs_manual_assignment ? ` <span class="wire-badge wb-danger" title="Requiere asignación manual">ASIG</span>` : ""}</td>
                        <td><span class="wire-badge ${o.order_type === "INST" ? "wb-clay" : "wb-neutral"}">${o.order_type === "INST" ? "Instalación" : "Reparación"}</span></td>
                        <td>${esc(o.property_name)}</td>
                        <td>${esc(o.requester_name)}</td>
                        <td>${esc(o.location)}</td>
                        <td>${priorityBadge(o.priority)}</td>
                        <td>${esc(o.assigned_provider_name)}</td>
                        <td>${statusBadge(o.status)}</td>
                        <td>${slaBadge(o.sla_summary)}</td>
                        <td style="font-size:0.78rem; color:var(--wire-muted);">${esc(o.created_at).slice(0, 16)}</td>
                        <td><a href="/wire/orders/${o.id}" class="btn-wire-primary" style="padding:4px 10px; font-size:0.75rem;">Abrir</a></td>
                    </tr>`
                      )
                      .join("")
                : `<tr><td colspan="11" style="text-align:center; padding:26px; color:var(--wire-muted);">No se encontraron órdenes.</td></tr>`;

            document.getElementById("wo-pagination").innerHTML = `
                <span>Mostrando página <strong>${data.page}</strong> de <strong>${data.pages}</strong> (${data.total} órdenes)</span>
                <div style="display:flex; gap:8px;">
                    <button class="btn-wire-outline" id="wo-prev" ${data.page <= 1 ? "disabled" : ""}>Anterior</button>
                    <button class="btn-wire-outline" id="wo-next" ${data.page >= data.pages ? "disabled" : ""}>Siguiente</button>
                </div>`;
            document.getElementById("wo-prev")?.addEventListener("click", () => { state.page--; load(); });
            document.getElementById("wo-next")?.addEventListener("click", () => { state.page++; load(); });
        }

        document.querySelectorAll("th[data-sort]").forEach((th) => {
            th.addEventListener("click", () => {
                const col = th.getAttribute("data-sort");
                if (state.sort_by === col) state.sort_dir = state.sort_dir === "asc" ? "desc" : "asc";
                else { state.sort_by = col; state.sort_dir = "desc"; }
                load();
            });
        });
        document.getElementById("wo-apply").addEventListener("click", () => { state.page = 1; load(); });
        document.getElementById("wo-search").addEventListener("keydown", (e) => { if (e.key === "Enter") { state.page = 1; load(); } });
        await load();
    }

    // =========================================================================
    // 5. EXPEDIENTE DE ORDEN (VALIDACIÓN, ASIGNACIÓN, SLA, EVIDENCIAS, PDF)
    // =========================================================================

    async function renderOrderDetail(orderId) {
        const o = await api(`/wire/api/orders/${orderId}`);
        const evCheck = o.evidence_check || { complete: false, missing: [] };
        const validStatuses = o.order_type === "INST" ? META.catalogs.installation_statuses : META.catalogs.repair_statuses;

        const detailBlock = o.order_type === "INST" && o.installation_detail
            ? `
              <div><strong>Tipos de cableado:</strong> ${esc((o.installation_detail.cabling_types || []).join(", "))} ${o.installation_detail.cabling_types_other ? `(${esc(o.installation_detail.cabling_types_other)})` : ""}</div>
              <div><strong>Puntos estimados / reales:</strong> ${esc(o.installation_detail.estimated_points)} estimados / <strong>${esc(o.installation_detail.actual_points_installed ?? "Pendiente")}</strong> reales</div>
              <div><strong>Identificación de puntos:</strong> ${esc(o.installation_detail.installed_points_ids || "Pendiente")}</div>
              <div><strong>Trabajo ejecutado:</strong> ${esc(o.installation_detail.execution_description || "Pendiente")}</div>
              <div><strong>Técnico responsable:</strong> ${esc(o.installation_detail.responsible_technician || "Pendiente")}</div>`
            : o.repair_detail
            ? `
              <div><strong>Punto afectado:</strong> <code>${esc(o.repair_detail.affected_point_id)}</code></div>
              <div><strong>Cableado / Servicio:</strong> ${esc(o.repair_detail.cabling_type)} / ${esc(o.repair_detail.affected_service)}</div>
              <div><strong>Tipo de avería:</strong> ${esc(o.repair_detail.fault_type)} ${o.repair_detail.fault_type_other ? `(${esc(o.repair_detail.fault_type_other)})` : ""}</div>
              <div><strong>Diagnóstico:</strong> ${esc(o.repair_detail.diagnosis || "Pendiente")}</div>
              <div><strong>Trabajo realizado:</strong> ${esc(o.repair_detail.work_performed || "Pendiente")}</div>
              <div><strong>Materiales utilizados:</strong> ${esc(o.repair_detail.materials_used || "Pendiente")}</div>
              <div><strong>Técnico responsable:</strong> ${esc(o.repair_detail.responsible_technician || "Pendiente")}</div>`
            : "";

        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div>
                <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:4px;">
                    <a href="/wire/orders" class="btn-wire-outline" style="padding:4px 10px; font-size:0.78rem;"><i class="fa-solid fa-arrow-left"></i> Volver</a>
                    <h2 style="margin:0;">${esc(o.ticket_number)}</h2>
                    ${statusBadge(o.status)}
                    ${priorityBadge(o.priority)}
                    ${slaBadge(o.sla_summary)}
                </div>
                <p>${esc(o.order_type_label)} • ${esc(o.property_name)} • Origen: ${esc(o.source)} • Creada: ${esc(o.created_at)}</p>
            </div>
            <div style="display:flex; gap:8px; flex-wrap:wrap;">
                <a href="/wire/api/orders/${o.id}/pdf" class="btn-wire-dark"><i class="fa-solid fa-file-pdf"></i> Descargar PDF</a>
            </div>
        </div>

        <div class="wire-detail-grid">
            <div>
                <div class="wire-card">
                    <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-circle-info"></i> Información de la Solicitud</h3></div>
                    <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px; font-size:0.85rem;">
                        <div><strong>Propiedad:</strong> ${esc(o.property_name)} (${esc(o.property_code)})</div>
                        <div><strong>Departamento:</strong> ${esc(o.department_name || "-")}</div>
                        <div><strong>Solicitante:</strong> ${esc(o.requester_name)}</div>
                        <div><strong>Correo:</strong> ${esc(o.requester_email || "-")}</div>
                        <div><strong>Ubicación:</strong> ${esc(o.location)}</div>
                        <div><strong>Ubicación específica:</strong> ${esc(o.specific_location || "-")}</div>
                        <div><strong>Fecha preferida:</strong> ${esc(o.preferred_date || "-")}</div>
                        <div><strong>Fecha programada:</strong> ${esc(o.scheduled_date || "Por programar")}</div>
                        <div><strong>Proveedor asignado:</strong> ${esc(o.assigned_provider_name)}</div>
                        <div><strong>Límite SLA resolución:</strong> ${esc(o.sla_resolution_due_at || "-")} UTC</div>
                    </div>
                    <hr style="border:none; border-top:1px solid var(--wire-border); margin:12px 0;">
                    <div style="font-size:0.86rem;"><strong>Descripción:</strong><p style="margin:4px 0 0 0; white-space:pre-wrap; color:var(--wire-muted);">${esc(o.description)}</p></div>
                    <hr style="border:none; border-top:1px solid var(--wire-border); margin:12px 0;">
                    <div style="display:flex; flex-direction:column; gap:6px; font-size:0.85rem;">${detailBlock}</div>
                </div>

                <!-- Evidencias y Documentos Versionados -->
                <div class="wire-card">
                    <div class="wire-card-header">
                        <h3 class="wire-card-title"><i class="fa-solid fa-images"></i> Evidencias y Documentos (Versionado)</h3>
                        <span class="wire-badge ${evCheck.complete ? "wb-success" : "wb-warning"}">${evCheck.complete ? "Evidencias completas" : "Evidencias pendientes"}</span>
                    </div>
                    ${
                        !evCheck.complete
                            ? `<div style="background:rgba(245,158,11,0.12); border:1px solid rgba(245,158,11,0.35); border-radius:8px; padding:10px 12px; font-size:0.8rem; margin-bottom:12px;">
                                <strong>Faltantes obligatorios para validación/cierre:</strong>
                                <ul style="margin:6px 0 0 18px;">${evCheck.missing.map((m) => `<li>${esc(m)}</li>`).join("")}</ul>
                               </div>`
                            : ""
                    }
                    <div class="wire-evidence-grid">
                        ${(o.files || []).length
                            ? o.files
                                  .map(
                                      (f) => `<div class="wire-evidence-card" style="opacity:${f.is_current ? "1" : "0.65"};">
                                    <div class="wire-evidence-thumb">
                                        ${f.is_image ? `<img src="/wire/api/files/${f.id}?inline=1" alt="${esc(f.original_filename)}">` : `<i class="fa-solid fa-file-lines" style="font-size:2rem; color:#D7C3A5;"></i>`}
                                    </div>
                                    <div class="wire-evidence-meta">
                                        <div style="font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;" title="${esc(f.original_filename)}">${esc(f.original_filename)}</div>
                                        <div style="color:var(--wire-muted);">${esc(f.category)} • <strong>v${f.version_number}</strong> ${f.is_current ? "" : "(Histórica)"}</div>
                                        <div style="color:var(--wire-muted); font-size:0.7rem;">${esc(f.uploaded_by_name)} • ${esc(f.created_at).slice(0, 16)}</div>
                                        <a href="/wire/api/files/${f.id}" class="btn-wire-outline" style="margin-top:6px; width:100%; justify-content:center; padding:4px 8px; font-size:0.74rem;"><i class="fa-solid fa-download"></i> Descargar</a>
                                    </div>
                                </div>`
                                  )
                                  .join("")
                            : `<p style="color:var(--wire-muted); font-size:0.84rem;">No hay archivos adjuntos todavía.</p>`}
                    </div>
                    ${
                        CTX.role !== "viewer"
                            ? `<form id="wod-upload-form" style="margin-top:14px; padding-top:12px; border-top:1px solid var(--wire-border); display:flex; flex-wrap:wrap; gap:8px; align-items:center;">
                                <select id="wod-file-cat" class="wire-select" style="width:210px;">
                                    <option value="EVIDENCE_INSTALLED">Evidencia Puntos Instalados</option>
                                    <option value="EVIDENCE_BEFORE">Evidencia Antes (Reparación)</option>
                                    <option value="EVIDENCE_AFTER">Evidencia Después (Reparación)</option>
                                    <option value="INITIAL_PHOTO">Fotografía Inicial</option>
                                    <option value="INITIAL_DOC">Documento Técnico</option>
                                </select>
                                <input type="file" id="wod-file-input" class="wire-input" style="flex:1; min-width:200px;" required>
                                <button type="submit" class="btn-wire-primary"><i class="fa-solid fa-upload"></i> Adjuntar</button>
                               </form>`
                            : ""
                    }
                </div>

                <!-- Comentarios -->
                <div class="wire-card">
                    <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-regular fa-comments"></i> Bitácora de Comentarios</h3></div>
                    <div style="display:flex; flex-direction:column; gap:8px; margin-bottom:12px;">
                        ${(o.comments || []).length
                            ? o.comments
                                  .map(
                                      (c) => `<div style="padding:10px 12px; border-radius:10px; border:1px solid var(--wire-border); background:${c.is_internal ? "var(--wire-sand-soft)" : "var(--wire-surface-alt)"};">
                                    <div style="display:flex; justify-content:space-between; font-size:0.78rem; margin-bottom:4px;">
                                        <strong>${esc(c.author_name)} ${c.is_internal ? `<span class="wire-badge wb-clay">Nota Interna</span>` : ""}</strong>
                                        <span style="color:var(--wire-muted);">${esc(c.created_at)}</span>
                                    </div>
                                    <div style="font-size:0.84rem; white-space:pre-wrap;">${esc(c.message)}</div>
                                </div>`
                                  )
                                  .join("")
                            : `<p style="color:var(--wire-muted); font-size:0.82rem;">Sin comentarios registrados.</p>`}
                    </div>
                    <form id="wod-comment-form" style="display:flex; flex-direction:column; gap:8px;">
                        <textarea id="wod-comment-msg" class="wire-textarea" rows="2" placeholder="Agregar comentario o seguimiento..." required></textarea>
                        <div style="display:flex; justify-content:space-between; align-items:center;">
                            ${CTX.isTelecom ? `<label style="font-size:0.8rem; display:flex; align-items:center; gap:6px;"><input type="checkbox" id="wod-comment-internal"> Solo interno (oculto al proveedor)</label>` : `<span></span>`}
                            <button type="submit" class="btn-wire-primary">Publicar Comentario</button>
                        </div>
                    </form>
                </div>
            </div>

            <!-- Columna Derecha: Gestión Telecom, Validación, SLA e Historial -->
            <div>
                ${
                    CTX.isTelecom && o.status !== "Cerrado" && o.status !== "Cancelado"
                        ? `<div class="wire-card">
                            <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-user-shield"></i> Gestión de Telecomunicaciones</h3></div>
                            <div style="display:flex; flex-direction:column; gap:12px;">
                                <!-- Asignación de Proveedor -->
                                <div>
                                    <label style="font-size:0.78rem; font-weight:700; display:block; margin-bottom:4px;">Asignar / Reasignar Proveedor</label>
                                    <div style="display:flex; gap:6px;">
                                        <select id="wod-assign-prov" class="wire-select">${providerOptionsHtml(false)}</select>
                                        <button type="button" class="btn-wire-primary" id="wod-btn-assign">Asignar</button>
                                    </div>
                                    <button type="button" class="btn-wire-outline" id="wod-btn-auto-assign" style="margin-top:6px; width:100%; justify-content:center; font-size:0.78rem;"><i class="fa-solid fa-wand-magic-sparkles"></i> Ejecutar Asignación Automática</button>
                                </div>

                                <!-- Cambiar Estado / Prioridad -->
                                <div style="display:grid; grid-template-columns:1fr auto; gap:6px; align-items:end;">
                                    <div>
                                        <label style="font-size:0.78rem; font-weight:700; display:block; margin-bottom:4px;">Estado Operativo</label>
                                        <select id="wod-status-sel" class="wire-select">${validStatuses.filter((s) => s !== "Cerrado").map((s) => `<option value="${esc(s)}" ${s === o.status ? "selected" : ""}>${esc(s)}</option>`).join("")}</select>
                                    </div>
                                    <button type="button" class="btn-wire-outline" id="wod-btn-status">Aplicar</button>
                                </div>

                                <!-- Control de Pausas SLA -->
                                <div style="padding-top:10px; border-top:1px solid var(--wire-border);">
                                    <label style="font-size:0.78rem; font-weight:700; display:block; margin-bottom:6px;">Control de SLA (${o.sla_paused ? "PAUSADO" : "ACTIVO"})</label>
                                    ${
                                        o.sla_paused
                                            ? `<button type="button" class="btn-wire-primary" id="wod-btn-resume-sla" style="width:100%; justify-content:center;"><i class="fa-solid fa-play"></i> Reanudar SLA</button>`
                                            : `<div style="display:flex; gap:6px;"><input type="text" id="wod-pause-reason" class="wire-input" placeholder="Justificación obligatoria de pausa..."><button type="button" class="btn-wire-outline" id="wod-btn-pause-sla">Pausar</button></div>`
                                    }
                                </div>

                                <!-- Validación y Cierre Definitivo -->
                                <div style="padding-top:10px; border-top:1px solid var(--wire-border);">
                                    <label style="font-size:0.8rem; font-weight:800; display:block; margin-bottom:6px; color:var(--wire-clay-dark);"><i class="fa-solid fa-stamp"></i> Validación y Cierre Definitivo</label>
                                    <textarea id="wod-val-reason" class="wire-textarea" rows="2" placeholder="Observaciones de cierre o motivo obligatorio si devuelves / solicitas info..."></textarea>
                                    <div style="display:flex; flex-direction:column; gap:6px; margin-top:8px;">
                                        <button type="button" class="btn-wire-primary" id="wod-btn-approve" style="width:100%; justify-content:center; background:#15803d; border-color:#15803d;"><i class="fa-solid fa-circle-check"></i> Aprobar y Cerrar Definitivamente (Genera PDF)</button>
                                        <div style="display:grid; grid-template-columns:1fr 1fr; gap:6px;">
                                            <button type="button" class="btn-wire-outline" id="wod-btn-return" style="justify-content:center; color:#b91c1c; border-color:rgba(239,68,68,0.4);"><i class="fa-solid fa-rotate-left"></i> Devolver</button>
                                            <button type="button" class="btn-wire-outline" id="wod-btn-reqinfo" style="justify-content:center;"><i class="fa-solid fa-circle-question"></i> Solicitar Info</button>
                                        </div>
                                    </div>
                                </div>
                            </div>
                          </div>`
                        : ""
                }

                <!-- Historial de Transiciones -->
                <div class="wire-card">
                    <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-clock-rotate-left"></i> Historial de Estados</h3></div>
                    <div class="wire-timeline">
                        ${(o.status_history || [])
                            .map(
                                (h) => `<div class="wire-timeline-item">
                                <div><strong>${h.from_status ? `${esc(h.from_status)} → ` : ""}${esc(h.to_status)}</strong></div>
                                <div style="font-size:0.74rem; color:var(--wire-muted);">${esc(h.actor_name)} (${esc(h.actor_type)}) • ${esc(h.created_at)}</div>
                                ${h.comment ? `<div style="margin-top:3px;">${esc(h.comment)}</div>` : ""}
                            </div>`
                            )
                            .join("")}
                    </div>
                </div>

                <!-- Historial de Asignaciones y Pausas -->
                <div class="wire-card">
                    <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-people-arrows"></i> Asignaciones y Pausas SLA</h3></div>
                    <div style="font-size:0.8rem; display:flex; flex-direction:column; gap:6px;">
                        ${(o.assignment_history || [])
                            .map((a) => `<div style="padding:7px 9px; background:var(--wire-surface-alt); border:1px solid var(--wire-border); border-radius:8px;"><strong>${esc(a.action)}</strong> (${esc(a.assignment_mode)}) — ${esc(a.provider_name || "N/A")}<div style="color:var(--wire-muted); font-size:0.74rem;">${esc(a.assigned_by)} • ${esc(a.created_at)}</div><div>${esc(a.reason)}</div></div>`)
                            .join("") || `<span style="color:var(--wire-muted);">Sin historial de asignación.</span>`}
                        ${(o.sla_pauses || [])
                            .map((p) => `<div style="padding:7px 9px; background:rgba(37,99,235,0.08); border:1px solid var(--wire-border); border-radius:8px;"><strong>Pausa SLA:</strong> ${esc(p.reason)}<div style="color:var(--wire-muted); font-size:0.74rem;">${esc(p.paused_at)} → ${esc(p.resumed_at || "Activa")} (${esc(p.paused_by)})</div></div>`)
                            .join("")}
                    </div>
                </div>
            </div>
        </div>`;

        if (o.assigned_provider_id && document.getElementById("wod-assign-prov")) {
            document.getElementById("wod-assign-prov").value = String(o.assigned_provider_id);
        }

        document.getElementById("wod-btn-assign")?.addEventListener("click", async () => {
            const pid = document.getElementById("wod-assign-prov").value;
            if (!pid) return toast("Selecciona un proveedor.", "error");
            try {
                const res = await api(`/wire/api/orders/${o.id}/assign`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ provider_id: pid }) });
                toast(res.message, "success");
                renderOrderDetail(o.id);
            } catch (e) { toast(e.message, "error"); }
        });

        document.getElementById("wod-btn-auto-assign")?.addEventListener("click", async () => {
            try {
                const res = await api(`/wire/api/orders/${o.id}/auto-assign`, { method: "POST" });
                toast(res.message, res.assigned ? "success" : "info");
                renderOrderDetail(o.id);
            } catch (e) { toast(e.message, "error"); }
        });

        document.getElementById("wod-btn-status")?.addEventListener("click", async () => {
            const st = document.getElementById("wod-status-sel").value;
            try {
                const res = await api(`/wire/api/orders/${o.id}/status`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status: st }) });
                toast(res.message, "success");
                renderOrderDetail(o.id);
            } catch (e) { toast(e.message, "error"); }
        });

        document.getElementById("wod-btn-pause-sla")?.addEventListener("click", async () => {
            const reason = document.getElementById("wod-pause-reason").value.trim();
            if (!reason) return toast("Ingresa la justificación obligatoria de pausa.", "error");
            try {
                const res = await api(`/wire/api/orders/${o.id}/sla/pause`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reason }) });
                toast(res.message, "success");
                renderOrderDetail(o.id);
            } catch (e) { toast(e.message, "error"); }
        });

        document.getElementById("wod-btn-resume-sla")?.addEventListener("click", async () => {
            try {
                const res = await api(`/wire/api/orders/${o.id}/sla/resume`, { method: "POST" });
                toast(res.message, "success");
                renderOrderDetail(o.id);
            } catch (e) { toast(e.message, "error"); }
        });

        const doValidate = async (action) => {
            const reason = document.getElementById("wod-val-reason").value.trim();
            try {
                const res = await api(`/wire/api/orders/${o.id}/validate`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action, reason }) });
                toast(res.message, "success");
                renderOrderDetail(o.id);
            } catch (e) {
                const extra = e.payload?.missing ? " Faltan: " + e.payload.missing.join(" | ") : "";
                toast(e.message + extra, "error");
            }
        };
        document.getElementById("wod-btn-approve")?.addEventListener("click", () => doValidate("APPROVE_CLOSE"));
        document.getElementById("wod-btn-return")?.addEventListener("click", () => doValidate("RETURN_CORRECTION"));
        document.getElementById("wod-btn-reqinfo")?.addEventListener("click", () => doValidate("REQUEST_INFO"));

        document.getElementById("wod-comment-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            try {
                await api(`/wire/api/orders/${o.id}/comments`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        message: document.getElementById("wod-comment-msg").value,
                        is_internal: !!document.getElementById("wod-comment-internal")?.checked,
                    }),
                });
                toast("Comentario publicado.", "success");
                renderOrderDetail(o.id);
            } catch (err) { toast(err.message, "error"); }
        });

        document.getElementById("wod-upload-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            const f = document.getElementById("wod-file-input").files[0];
            if (!f) return;
            const fd = new FormData();
            fd.append("file", f);
            fd.append("category", document.getElementById("wod-file-cat").value);
            try {
                await api(`/wire/api/orders/${o.id}/files`, { method: "POST", body: fd });
                toast("Archivo subido y versionado.", "success");
                renderOrderDetail(o.id);
            } catch (err) { toast(err.message, "error"); }
        });
    }

    // =========================================================================
    // 6. PROVEEDORES Y CUENTAS DEL PORTAL
    // =========================================================================

    async function renderProviders() {
        const provs = await api("/wire/api/providers");
        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div>
                <h2>Proveedores TEC-WIRE</h2>
                <p>Administración de empresas, cuentas del Portal Independiente, propiedades, servicios y cumplimiento SLA</p>
            </div>
            <div style="display:flex; gap:8px;">
                <a href="/wire/portal/login" target="_blank" class="btn-wire-outline"><i class="fa-solid fa-arrow-up-right-from-square"></i> Abrir Portal Proveedores</a>
                <button class="btn-wire-primary" id="wp-btn-new"><i class="fa-solid fa-plus"></i> Nuevo Proveedor</button>
            </div>
        </div>
        <div class="wire-card">
            <div class="wire-table-wrap">
                <table class="wire-table">
                    <thead><tr><th>Proveedor</th><th>Contacto / Correo</th><th>Módulos</th><th>Propiedades</th><th>Prior.</th><th>Activas / Cerradas</th><th>Cumpl. SLA</th><th>Cuentas Portal</th><th>Acciones</th></tr></thead>
                    <tbody>
                        ${provs.length
                            ? provs
                                  .map((p) => {
                                      const m = p.metrics || {};
                                      return `<tr>
                                        <td><strong>${esc(p.name)}</strong><div style="font-size:0.74rem; color:var(--wire-muted);">${esc(p.rnc)} ${p.is_available ? `<span class="wire-badge wb-success">Disponible</span>` : `<span class="wire-badge wb-warning">No disp.</span>`}</div></td>
                                        <td>${esc(p.contact_name)}<div style="font-size:0.75rem; color:var(--wire-muted);">${esc(p.email)}</div></td>
                                        <td>${(p.authorized_modules || []).map((mod) => `<span class="wire-badge wb-clay">${esc(mod)}</span>`).join(" ")}</td>
                                        <td>${(p.properties || []).map((pr) => `<span class="wire-badge wb-neutral">${esc(pr.code)}</span>`).join(" ") || "Ninguna"}</td>
                                        <td>#${esc(p.assignment_priority)}</td>
                                        <td>${m.active_orders || 0} / ${m.closed_orders || 0}</td>
                                        <td><span class="wire-badge ${(m.sla_breaches || 0) > 0 ? "wb-warning" : "wb-success"}">${m.sla_compliance_pct ?? 100}% (${m.sla_breaches || 0} inc.)</span></td>
                                        <td><button class="btn-wire-outline wp-btn-users" data-id="${p.id}" style="padding:4px 10px; font-size:0.76rem;"><i class="fa-solid fa-users"></i> ${p.users_count || 0}</button></td>
                                        <td><button class="btn-wire-outline wp-btn-edit" data-id="${p.id}" style="padding:4px 10px; font-size:0.76rem;">Editar</button></td>
                                      </tr>`;
                                  })
                                  .join("")
                            : `<tr><td colspan="9" style="text-align:center; padding:26px; color:var(--wire-muted);">Aún no hay proveedores registrados en TEC-WIRE.</td></tr>`}
                    </tbody>
                </table>
            </div>
        </div>`;

        const openProviderModal = (existing = null) => {
            const props = META.properties || [];
            const servicesAll = Array.from(new Set([...(META.catalogs.installation_cabling_types || []), ...(META.catalogs.repair_services || [])])).filter((s) => s !== "Otros");
            const selProps = new Set((existing?.property_ids || []).map(String));
            const selMods = new Set(existing?.authorized_modules || ["INST", "REP"]);
            const selSvcs = new Set(existing?.authorized_services || []);

            openWireModal(
                existing ? `Editar Proveedor: ${esc(existing.name)}` : "Nuevo Proveedor TEC-WIRE",
                `<form id="wp-form">
                    <div class="wire-form-grid">
                        <div class="wire-form-group"><label>Empresa Proveedora *</label><input id="wpf-name" class="wire-input" value="${esc(existing?.name || "")}" required></div>
                        <div class="wire-form-group"><label>RNC / ID Fiscal</label><input id="wpf-rnc" class="wire-input" value="${esc(existing?.rnc || "")}"></div>
                        <div class="wire-form-group"><label>Contacto Principal</label><input id="wpf-contact" class="wire-input" value="${esc(existing?.contact_name || "")}"></div>
                        <div class="wire-form-group"><label>Correo Corporativo *</label><input type="email" id="wpf-email" class="wire-input" value="${esc(existing?.email || "")}" required></div>
                        <div class="wire-form-group"><label>Teléfono</label><input id="wpf-phone" class="wire-input" value="${esc(existing?.phone || "")}"></div>
                        <div class="wire-form-group"><label>Prioridad de Asignación (1=Más alta)</label><input type="number" id="wpf-prio" class="wire-input" min="1" value="${existing?.assignment_priority ?? 10}"></div>
                        <div class="wire-form-group full">
                            <label>Módulos Autorizados</label>
                            <div style="display:flex; gap:12px;">
                                <label class="wire-checkbox-chip"><input type="checkbox" class="wpf-mod" value="INST" ${selMods.has("INST") ? "checked" : ""}> Instalaciones (INST)</label>
                                <label class="wire-checkbox-chip"><input type="checkbox" class="wpf-mod" value="REP" ${selMods.has("REP") ? "checked" : ""}> Reparaciones (REP)</label>
                                <label class="wire-checkbox-chip"><input type="checkbox" id="wpf-avail" ${existing ? (existing.is_available ? "checked" : "") : "checked"}> Disponible para auto-asignación</label>
                            </div>
                        </div>
                        <div class="wire-form-group full">
                            <label>Propiedades Autorizadas</label>
                            <div class="wire-checkbox-grid">${props.map((pr) => `<label class="wire-checkbox-chip"><input type="checkbox" class="wpf-prop" value="${pr.id}" ${selProps.has(String(pr.id)) ? "checked" : ""}> ${esc(pr.name)} (${esc(pr.code)})</label>`).join("")}</div>
                        </div>
                        <div class="wire-form-group full">
                            <label>Servicios / Tipos de Cableado (vacío = todos)</label>
                            <div class="wire-checkbox-grid">${servicesAll.map((sv) => `<label class="wire-checkbox-chip"><input type="checkbox" class="wpf-svc" value="${esc(sv)}" ${selSvcs.has(sv) ? "checked" : ""}> ${esc(sv)}</label>`).join("")}</div>
                        </div>
                    </div>
                    <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:16px;">
                        <button type="button" class="btn-wire-outline" onclick="document.getElementById('wire-modal-backdrop').classList.remove('open')">Cancelar</button>
                        <button type="submit" class="btn-wire-primary">Guardar Proveedor</button>
                    </div>
                </form>`
            );

            document.getElementById("wp-form").addEventListener("submit", async (e) => {
                e.preventDefault();
                const payload = {
                    name: document.getElementById("wpf-name").value,
                    rnc: document.getElementById("wpf-rnc").value,
                    contact_name: document.getElementById("wpf-contact").value,
                    email: document.getElementById("wpf-email").value,
                    phone: document.getElementById("wpf-phone").value,
                    assignment_priority: Number(document.getElementById("wpf-prio").value || 10),
                    is_available: document.getElementById("wpf-avail").checked,
                    authorized_modules: Array.from(document.querySelectorAll(".wpf-mod:checked")).map((c) => c.value),
                    property_ids: Array.from(document.querySelectorAll(".wpf-prop:checked")).map((c) => Number(c.value)),
                    authorized_services: Array.from(document.querySelectorAll(".wpf-svc:checked")).map((c) => c.value),
                };
                try {
                    await api(existing ? `/wire/api/providers/${existing.id}` : "/wire/api/providers", {
                        method: existing ? "PUT" : "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(payload),
                    });
                    closeWireModal();
                    toast("Proveedor guardado.", "success");
                    META = await api("/wire/api/meta");
                    renderProviders();
                } catch (err) { toast(err.message, "error"); }
            });
        };

        const openUsersModal = async (prov) => {
            const users = await api(`/wire/api/providers/${prov.id}/users`);
            openWireModal(
                `Cuentas del Portal — ${esc(prov.name)}`,
                `<form id="wpu-form" style="margin-bottom:14px; padding-bottom:14px; border-bottom:1px solid var(--wire-border);">
                    <div class="wire-form-grid">
                        <div class="wire-form-group"><label>Usuario Portal *</label><input id="wpu-user" class="wire-input" required placeholder="ej: prov_red1"></div>
                        <div class="wire-form-group"><label>Nombre Completo *</label><input id="wpu-name" class="wire-input" required></div>
                        <div class="wire-form-group"><label>Correo *</label><input type="email" id="wpu-email" class="wire-input" required></div>
                        <div class="wire-form-group"><label>Contraseña (mín. 6) *</label><input type="password" id="wpu-pass" class="wire-input" minlength="6" required></div>
                    </div>
                    <div style="margin-top:10px; text-align:right;"><button type="submit" class="btn-wire-primary"><i class="fa-solid fa-user-plus"></i> Crear Cuenta Portal</button></div>
                </form>
                <div class="wire-table-wrap"><table class="wire-table"><thead><tr><th>Usuario</th><th>Nombre</th><th>Correo</th><th>Estado</th><th>Último ingreso</th></tr></thead><tbody>
                    ${users.map((u) => `<tr><td><strong>${esc(u.username)}</strong></td><td>${esc(u.full_name)}</td><td>${esc(u.email)}</td><td><span class="wire-badge ${u.is_active ? "wb-success" : "wb-danger"}">${u.is_active ? "Activa" : "Inactiva"}</span></td><td>${esc(u.last_login_at || "Nunca")}</td></tr>`).join("") || `<tr><td colspan="5" style="text-align:center;color:var(--wire-muted);">Sin cuentas creadas aún.</td></tr>`}
                </tbody></table></div>`
            );
            document.getElementById("wpu-form").addEventListener("submit", async (e) => {
                e.preventDefault();
                try {
                    await api(`/wire/api/providers/${prov.id}/users`, {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            username: document.getElementById("wpu-user").value,
                            full_name: document.getElementById("wpu-name").value,
                            email: document.getElementById("wpu-email").value,
                            password: document.getElementById("wpu-pass").value,
                        }),
                    });
                    toast("Cuenta de proveedor creada.", "success");
                    openUsersModal(prov);
                    renderProviders();
                } catch (err) { toast(err.message, "error"); }
            });
        };

        document.getElementById("wp-btn-new")?.addEventListener("click", () => openProviderModal(null));
        document.querySelectorAll(".wp-btn-edit").forEach((b) => b.addEventListener("click", () => openProviderModal(provs.find((p) => String(p.id) === b.dataset.id))));
        document.querySelectorAll(".wp-btn-users").forEach((b) => b.addEventListener("click", () => openUsersModal(provs.find((p) => String(p.id) === b.dataset.id))));
    }

    // =========================================================================
    // 7. PROPIEDADES Y DEPARTAMENTOS
    // =========================================================================

    async function renderProperties() {
        const props = await api("/wire/api/properties?stats=1");
        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div><h2>Propiedades TEC-WIRE</h2><p>Administración dinámica de propiedades, usuarios autorizados y estadísticas operativas</p></div>
            ${CTX.isTelecom ? `<button class="btn-wire-primary" id="wpr-btn-new"><i class="fa-solid fa-plus"></i> Nueva Propiedad</button>` : ""}
        </div>
        <div class="wire-card">
            <div class="wire-table-wrap">
                <table class="wire-table">
                    <thead><tr><th>Código</th><th>Propiedad</th><th>Zona Horaria</th><th>Deptos.</th><th>Inst. / Rep.</th><th>Abiertas / Cerradas</th><th>Estado</th>${CTX.isTelecom ? "<th>Acciones</th>" : ""}</tr></thead>
                    <tbody>
                        ${props
                            .map((p) => {
                                const st = p.stats || {};
                                return `<tr>
                                <td><code>${esc(p.code)}</code></td>
                                <td><strong>${esc(p.name)}</strong><div style="font-size:0.74rem; color:var(--wire-muted);">${esc(p.contact_email || "")}</div></td>
                                <td>${esc(p.timezone)}</td>
                                <td>${p.departments_count || 0}</td>
                                <td>${st.installations || 0} / ${st.repairs || 0}</td>
                                <td>${st.open_orders || 0} / ${st.closed_orders || 0}</td>
                                <td><span class="wire-badge ${p.is_active ? "wb-success" : "wb-neutral"}">${p.is_active ? "Activa" : "Inactiva"}</span></td>
                                ${
                                    CTX.isTelecom
                                        ? `<td style="display:flex; gap:6px;">
                                            <button class="btn-wire-outline wpr-edit" data-id="${p.id}" style="padding:4px 9px;font-size:0.75rem;">Editar</button>
                                            <button class="btn-wire-outline wpr-users" data-id="${p.id}" style="padding:4px 9px;font-size:0.75rem;"><i class="fa-solid fa-users"></i> Usuarios</button>
                                           </td>`
                                        : ""
                                }
                              </tr>`;
                            })
                            .join("")}
                    </tbody>
                </table>
            </div>
        </div>`;

        const openPropModal = (existing = null) => {
            openWireModal(
                existing ? `Editar Propiedad: ${esc(existing.name)}` : "Nueva Propiedad TEC-WIRE",
                `<form id="wpr-form">
                    <div class="wire-form-grid">
                        <div class="wire-form-group"><label>Nombre *</label><input id="wprf-name" class="wire-input" value="${esc(existing?.name || "")}" required></div>
                        <div class="wire-form-group"><label>Código *</label><input id="wprf-code" class="wire-input" value="${esc(existing?.code || "")}" required style="text-transform:uppercase;"></div>
                        <div class="wire-form-group"><label>Correo de Contacto</label><input type="email" id="wprf-email" class="wire-input" value="${esc(existing?.contact_email || "")}"></div>
                        <div class="wire-form-group"><label>Zona Horaria</label><input id="wprf-tz" class="wire-input" value="${esc(existing?.timezone || "America/Santo_Domingo")}"></div>
                        <div class="wire-form-group full"><label>Dirección / Notas</label><input id="wprf-addr" class="wire-input" value="${esc(existing?.address || "")}"></div>
                        <div class="wire-form-group full"><label class="wire-checkbox-chip"><input type="checkbox" id="wprf-active" ${existing ? (existing.is_active ? "checked" : "") : "checked"}> Propiedad Activa</label></div>
                    </div>
                    <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:16px;"><button type="submit" class="btn-wire-primary">Guardar</button></div>
                </form>`
            );
            document.getElementById("wpr-form").addEventListener("submit", async (e) => {
                e.preventDefault();
                const payload = {
                    name: document.getElementById("wprf-name").value,
                    code: document.getElementById("wprf-code").value,
                    contact_email: document.getElementById("wprf-email").value,
                    timezone: document.getElementById("wprf-tz").value,
                    address: document.getElementById("wprf-addr").value,
                    is_active: document.getElementById("wprf-active").checked,
                };
                try {
                    await api(existing ? `/wire/api/properties/${existing.id}` : "/wire/api/properties", {
                        method: existing ? "PUT" : "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(payload),
                    });
                    closeWireModal();
                    toast("Propiedad guardada.", "success");
                    META = await api("/wire/api/meta");
                    renderProperties();
                } catch (err) { toast(err.message, "error"); }
            });
        };

        const openPropUsersModal = async (prop) => {
            const list = await api(`/wire/api/properties/${prop.id}/users`);
            openWireModal(
                `Usuarios Autorizados — ${esc(prop.name)}`,
                `<form id="wpru-form">
                    <div style="max-height:55vh; overflow-y:auto; display:flex; flex-direction:column; gap:8px;">
                        ${list
                            .map(
                                (u) => `<div style="display:flex; justify-content:space-between; align-items:center; padding:8px 10px; border:1px solid var(--wire-border); border-radius:8px;">
                                <label style="display:flex; align-items:center; gap:8px;"><input type="checkbox" class="wpru-chk" data-uid="${u.user_id}" ${u.assigned ? "checked" : ""}> <strong>${esc(u.username)}</strong> <span style="font-size:0.75rem;color:var(--wire-muted);">(${esc(u.global_role)})</span></label>
                                <select class="wire-select wpru-role" data-uid="${u.user_id}" style="width:190px;">
                                    <option value="property_user" ${u.wire_role === "property_user" ? "selected" : ""}>Usuario Propiedad</option>
                                    <option value="viewer" ${u.wire_role === "viewer" ? "selected" : ""}>Solo Consulta</option>
                                    <option value="telecom" ${u.wire_role === "telecom" ? "selected" : ""}>Telecomunicaciones</option>
                                </select>
                            </div>`
                            )
                            .join("")}
                    </div>
                    <div style="text-align:right; margin-top:14px;"><button type="submit" class="btn-wire-primary">Guardar Accesos</button></div>
                </form>`
            );
            document.getElementById("wpru-form").addEventListener("submit", async (e) => {
                e.preventDefault();
                const users = Array.from(document.querySelectorAll(".wpru-chk")).map((c) => ({
                    user_id: Number(c.dataset.uid),
                    assigned: c.checked,
                    wire_role: document.querySelector(`.wpru-role[data-uid="${c.dataset.uid}"]`).value,
                }));
                await api(`/wire/api/properties/${prop.id}/users`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ users }) });
                closeWireModal();
                toast("Accesos de propiedad guardados.", "success");
            });
        };

        document.getElementById("wpr-btn-new")?.addEventListener("click", () => openPropModal(null));
        document.querySelectorAll(".wpr-edit").forEach((b) => b.addEventListener("click", () => openPropModal(props.find((p) => String(p.id) === b.dataset.id))));
        document.querySelectorAll(".wpr-users").forEach((b) => b.addEventListener("click", () => openPropUsersModal(props.find((p) => String(p.id) === b.dataset.id))));
    }

    async function renderDepartments() {
        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div><h2>Departamentos por Propiedad</h2><p>Catálogo dinámico de departamentos para solicitudes TEC-WIRE</p></div>
            <select id="wdep-filter" class="wire-select" style="min-width:230px;">${propOptionsHtml(true)}</select>
        </div>
        ${
            CTX.isTelecom
                ? `<div class="wire-card">
                    <form id="wdep-form" style="display:flex; gap:10px; flex-wrap:wrap; align-items:flex-end;">
                        <div class="wire-form-group" style="min-width:220px;"><label>Propiedad *</label><select id="wdep-prop" class="wire-select" required>${propOptionsHtml(false)}</select></div>
                        <div class="wire-form-group" style="flex:1; min-width:200px;"><label>Nombre del Departamento *</label><input id="wdep-name" class="wire-input" required placeholder="Ej: Sistemas / Recepción"></div>
                        <div class="wire-form-group" style="width:130px;"><label>Código</label><input id="wdep-code" class="wire-input" placeholder="SIS"></div>
                        <button type="submit" class="btn-wire-primary"><i class="fa-solid fa-plus"></i> Agregar</button>
                    </form>
                  </div>`
                : ""
        }
        <div class="wire-card">
            <div class="wire-table-wrap"><table class="wire-table"><thead><tr><th>Propiedad</th><th>Departamento</th><th>Código</th><th>Estado</th>${CTX.isTelecom ? "<th>Acción</th>" : ""}</tr></thead><tbody id="wdep-tbody"></tbody></table></div>
        </div>`;

        async function load() {
            const pid = document.getElementById("wdep-filter").value;
            const list = await api(`/wire/api/departments?property_id=${encodeURIComponent(pid)}`);
            document.getElementById("wdep-tbody").innerHTML = list
                .map(
                    (d) => `<tr>
                    <td>${esc(d.property_name)}</td>
                    <td><strong>${esc(d.name)}</strong></td>
                    <td><code>${esc(d.code || "-")}</code></td>
                    <td><span class="wire-badge ${d.is_active ? "wb-success" : "wb-neutral"}">${d.is_active ? "Activo" : "Inactivo"}</span></td>
                    ${CTX.isTelecom ? `<td><button class="btn-wire-outline wdep-del" data-id="${d.id}" style="padding:3px 9px;font-size:0.75rem;">Eliminar</button></td>` : ""}
                </tr>`
                )
                .join("");
            document.querySelectorAll(".wdep-del").forEach((b) =>
                b.addEventListener("click", async () => {
                    if (!confirm("¿Eliminar o desactivar este departamento?")) return;
                    const res = await api(`/wire/api/departments/${b.dataset.id}`, { method: "DELETE" });
                    toast(res.message, "success");
                    META = await api("/wire/api/meta");
                    load();
                })
            );
        }

        document.getElementById("wdep-filter").addEventListener("change", load);
        document.getElementById("wdep-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            try {
                await api("/wire/api/departments", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        property_id: document.getElementById("wdep-prop").value,
                        name: document.getElementById("wdep-name").value,
                        code: document.getElementById("wdep-code").value,
                    }),
                });
                toast("Departamento agregado.", "success");
                document.getElementById("wdep-name").value = "";
                document.getElementById("wdep-code").value = "";
                META = await api("/wire/api/meta");
                load();
            } catch (err) { toast(err.message, "error"); }
        });
        await load();
    }

    // =========================================================================
    // 8. REPORTES Y ESTADÍSTICAS (EXPORTACIÓN EXCEL Y PDF)
    // =========================================================================

    async function renderReports() {
        const allStatuses = Array.from(new Set([...(META.catalogs.installation_statuses || []), ...(META.catalogs.repair_statuses || [])]));
        const cablings = META.catalogs.installation_cabling_types || [];

        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div><h2>Reportes y Estadísticas TEC-WIRE</h2><p>Análisis de instalaciones, reparaciones, tiempos de respuesta/resolución y cumplimiento SLA</p></div>
            <div style="display:flex; gap:8px;">
                <button class="btn-wire-primary" id="wrep-exp-xlsx"><i class="fa-solid fa-file-excel"></i> Exportar Excel</button>
                <button class="btn-wire-dark" id="wrep-exp-pdf"><i class="fa-solid fa-file-pdf"></i> Exportar PDF</button>
            </div>
        </div>
        <div class="wire-card">
            <div class="wire-filter-bar">
                <select id="wrep-prop" class="wire-select" style="width:180px;">${propOptionsHtml(true)}</select>
                ${CTX.isTelecom ? `<select id="wrep-prov" class="wire-select" style="width:170px;">${providerOptionsHtml(true)}</select>` : ""}
                <select id="wrep-mod" class="wire-select" style="width:140px;"><option value="all">Todos módulos</option><option value="INST">Instalaciones</option><option value="REP">Reparaciones</option></select>
                <select id="wrep-cab" class="wire-select" style="width:170px;"><option value="all">Tipo de cableado</option>${cablings.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("")}</select>
                <select id="wrep-prio" class="wire-select" style="width:120px;"><option value="all">Prioridad</option>${[1, 2, 3, 4, 5].map((p) => `<option value="${p}">P${p}</option>`).join("")}</select>
                <select id="wrep-stat" class="wire-select" style="width:155px;"><option value="all">Todos estados</option>${allStatuses.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join("")}</select>
                <select id="wrep-dept" class="wire-select" style="width:165px;">${deptOptionsHtml("all", true, false)}</select>
                <input type="date" id="wrep-from" class="wire-input" style="width:145px;">
                <input type="date" id="wrep-to" class="wire-input" style="width:145px;">
                <button class="btn-wire-primary" id="wrep-run"><i class="fa-solid fa-magnifying-glass-chart"></i> Generar</button>
            </div>
            <div class="wire-kpi-grid" id="wrep-kpis" style="margin-top:12px;"></div>
        </div>
        <div class="wire-card">
            <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-award"></i> Desempeño y Cumplimiento SLA por Proveedor</h3></div>
            <div class="wire-table-wrap"><table class="wire-table"><thead><tr><th>Proveedor</th><th>Total</th><th>Cerradas</th><th>Incumplimientos SLA</th><th>Cumplimiento %</th><th>Prom. Resolución (h)</th></tr></thead><tbody id="wrep-prov-tbody"></tbody></table></div>
        </div>
        <div class="wire-card">
            <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-table"></i> Detalle de Órdenes Filtradas</h3></div>
            <div class="wire-table-wrap"><table class="wire-table"><thead><tr><th>Ticket</th><th>Tipo</th><th>Propiedad</th><th>Depto.</th><th>Prior.</th><th>Proveedor</th><th>Estado</th><th>SLA</th><th>Creación</th></tr></thead><tbody id="wrep-orders-tbody"></tbody></table></div>
        </div>`;

        function buildQs() {
            return new URLSearchParams({
                property_id: document.getElementById("wrep-prop").value,
                provider_id: document.getElementById("wrep-prov")?.value || "all",
                order_type: document.getElementById("wrep-mod").value,
                cabling_type: document.getElementById("wrep-cab").value,
                priority: document.getElementById("wrep-prio").value,
                status: document.getElementById("wrep-stat").value,
                department_id: document.getElementById("wrep-dept").value,
                date_from: document.getElementById("wrep-from").value,
                date_to: document.getElementById("wrep-to").value,
            });
        }

        async function load() {
            const data = await api(`/wire/api/reports?${buildQs().toString()}`);
            const s = data.summary;
            document.getElementById("wrep-kpis").innerHTML = `
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Total Filtrado</span><span class="wire-kpi-value">${s.total}</span><span class="wire-kpi-sub">Inst: ${s.installations} • Rep: ${s.repairs}</span></div></div>
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Pendientes / Cerradas</span><span class="wire-kpi-value">${s.pending} / ${s.closed}</span></div></div>
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Cumplimiento SLA</span><span class="wire-kpi-value">${s.sla_compliance_pct}%</span><span class="wire-kpi-sub">Incumplidas: ${s.sla_breached}</span></div></div>
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Tiempo Prom. Respuesta</span><span class="wire-kpi-value">${s.avg_response_hours}h</span></div></div>
                <div class="wire-kpi-card"><div><span class="wire-kpi-label">Tiempo Prom. Resolución</span><span class="wire-kpi-value">${s.avg_resolution_hours}h</span></div></div>`;

            document.getElementById("wrep-prov-tbody").innerHTML = (data.by_provider || [])
                .map((p) => `<tr><td><strong>${esc(p.provider)}</strong></td><td>${p.total}</td><td>${p.closed}</td><td>${p.breached}</td><td><span class="wire-badge ${p.breached > 0 ? "wb-warning" : "wb-success"}">${p.compliance_pct}%</span></td><td>${p.avg_hours}h</td></tr>`)
                .join("") || `<tr><td colspan="6" style="text-align:center;color:var(--wire-muted);">Sin datos.</td></tr>`;

            document.getElementById("wrep-orders-tbody").innerHTML = (data.orders || [])
                .map((o) => `<tr><td><a href="/wire/orders/${o.id}"><strong>${esc(o.ticket_number)}</strong></a></td><td>${o.order_type === "INST" ? "Instalación" : "Reparación"}</td><td>${esc(o.property_name)}</td><td>${esc(o.department_name)}</td><td>${priorityBadge(o.priority)}</td><td>${esc(o.assigned_provider_name)}</td><td>${statusBadge(o.status)}</td><td>${slaBadge(o.sla_summary)}</td><td>${esc(o.created_at).slice(0, 16)}</td></tr>`)
                .join("") || `<tr><td colspan="9" style="text-align:center;color:var(--wire-muted);">Sin órdenes para los filtros seleccionados.</td></tr>`;
        }

        document.getElementById("wrep-run").addEventListener("click", load);
        document.getElementById("wrep-exp-xlsx").addEventListener("click", () => {
            const qs = buildQs();
            qs.set("format", "xlsx");
            window.location.href = `/wire/api/reports/export?${qs.toString()}`;
        });
        document.getElementById("wrep-exp-pdf").addEventListener("click", () => {
            const qs = buildQs();
            qs.set("format", "pdf");
            window.location.href = `/wire/api/reports/export?${qs.toString()}`;
        });
        await load();
    }

    // =========================================================================
    // 9. CONFIGURACIÓN (SLA, CALENDARIO, ASIGNACIÓN, CORREO IMAP/SMTP)
    // =========================================================================

    async function renderSettings() {
        const cfg = await api("/wire/api/settings");
        const inboundLogs = await api("/wire/api/settings/inbound-emails");
        const cal = cfg.calendar || {};
        const asg = cfg.assignment || {};
        const en = cfg.email_notifications || {};
        const ei = cfg.email_inbound || {};

        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div><h2>Configuración Corporativa TEC-WIRE</h2><p>Reglas SLA por prioridad, calendario (America/Santo_Domingo), asignación automática y correo electrónico</p></div>
            <div style="display:flex; gap:8px;">
                <button class="btn-wire-outline" id="wcfg-run-sla"><i class="fa-solid fa-stopwatch"></i> Ejecutar Monitor SLA</button>
                <button class="btn-wire-outline" id="wcfg-poll-imap"><i class="fa-solid fa-envelope-open-text"></i> Revisar Buzón IMAP</button>
            </div>
        </div>
        <form id="wcfg-form">
            <div class="wire-card">
                <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-gauge-high"></i> Tiempos SLA por Prioridad (1 a 5)</h3></div>
                <div class="wire-table-wrap">
                    <table class="wire-table">
                        <thead><tr><th>Prioridad</th><th>Respuesta (horas)</th><th>Resolución (horas)</th><th>Alerta Preventiva (%)</th></tr></thead>
                        <tbody>
                            ${(cfg.sla_configs || [])
                                .map(
                                    (s) => `<tr>
                                    <td><strong>Prioridad ${s.priority}</strong> — ${esc(s.label)}</td>
                                    <td><input type="number" min="1" class="wire-input wsla-resp" data-p="${s.priority}" value="${s.response_hours}" style="width:110px;"></td>
                                    <td><input type="number" min="1" class="wire-input wsla-res" data-p="${s.priority}" value="${s.resolution_hours}" style="width:110px;"></td>
                                    <td><input type="number" min="10" max="99" class="wire-input wsla-pct" data-p="${s.priority}" value="${s.preventive_alert_pct}" style="width:110px;"></td>
                                </tr>`
                                )
                                .join("")}
                        </tbody>
                    </table>
                </div>
            </div>

            <div class="wire-detail-grid">
                <div class="wire-card">
                    <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-calendar-days"></i> Calendario de Atención y Asignación</h3></div>
                    <div class="wire-form-grid">
                        <div class="wire-form-group"><label>Zona Horaria</label><input id="wcfg-tz" class="wire-input" value="${esc(cal.timezone || "America/Santo_Domingo")}"></div>
                        <div class="wire-form-group"><label class="wire-checkbox-chip" style="margin-top:20px;"><input type="checkbox" id="wcfg-247" ${cal.use_24x7 ? "checked" : ""}> Operación 24x7</label></div>
                        <div class="wire-form-group"><label>Hora Inicio (si no es 24x7)</label><input type="number" min="0" max="23" id="wcfg-sh" class="wire-input" value="${cal.start_hour ?? 8}"></div>
                        <div class="wire-form-group"><label>Hora Fin</label><input type="number" min="1" max="24" id="wcfg-eh" class="wire-input" value="${cal.end_hour ?? 18}"></div>
                        <div class="wire-form-group"><label>Regla de Asignación Automática</label>
                            <select id="wcfg-rule" class="wire-select">
                                <option value="priority" ${asg.rule === "priority" ? "selected" : ""}>Prioridad configurada del proveedor</option>
                                <option value="least_load" ${asg.rule === "least_load" ? "selected" : ""}>Menor carga activa de órdenes</option>
                                <option value="round_robin" ${asg.rule === "round_robin" ? "selected" : ""}>Distribución rotativa equilibrada</option>
                            </select>
                        </div>
                        <div class="wire-form-group"><label class="wire-checkbox-chip" style="margin-top:20px;"><input type="checkbox" id="wcfg-auto" ${asg.auto_assign_enabled ? "checked" : ""}> Activar Asignación Automática</label></div>
                    </div>
                </div>

                <div class="wire-card">
                    <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-envelope"></i> Notificaciones y Recepción por Correo (IMAP)</h3></div>
                    <div class="wire-form-grid">
                        <div class="wire-form-group full"><label class="wire-checkbox-chip"><input type="checkbox" id="wcfg-en-enabled" ${en.enabled ? "checked" : ""}> Enviar notificaciones corporativas por SMTP</label></div>
                        <div class="wire-form-group full"><label>Correos Telecomunicaciones (separados por coma)</label><input id="wcfg-telecom-emails" class="wire-input" value="${esc(en.telecom_recipients || "")}" placeholder="telecom@theexcellencecollection.com"></div>
                        <div class="wire-form-group full"><label class="wire-checkbox-chip"><input type="checkbox" id="wcfg-ei-enabled" ${ei.enabled ? "checked" : ""}> Habilitar recepción automática por correo (IMAP)</label></div>
                        <div class="wire-form-group"><label>Dirección de Solicitudes</label><input id="wcfg-ei-addr" class="wire-input" value="${esc(ei.address || "solicitudes.cableado@theexcellencecollection.com")}"></div>
                        <div class="wire-form-group"><label>Servidor IMAP</label><input id="wcfg-ei-srv" class="wire-input" value="${esc(ei.imap_server || "")}" placeholder="imap.gmail.com / outlook.office365.com"></div>
                        <div class="wire-form-group"><label>Puerto IMAP</label><input type="number" id="wcfg-ei-port" class="wire-input" value="${ei.imap_port || 993}"></div>
                        <div class="wire-form-group"><label>Usuario IMAP</label><input id="wcfg-ei-user" class="wire-input" value="${esc(ei.imap_user || "")}"></div>
                        <div class="wire-form-group"><label>Contraseña IMAP ${ei.has_password ? "(configurada)" : ""}</label><input type="password" id="wcfg-ei-pass" class="wire-input" placeholder="Dejar vacío para conservar"></div>
                    </div>
                </div>
            </div>
            <div style="text-align:right; margin-bottom:20px;"><button type="submit" class="btn-wire-primary"><i class="fa-solid fa-floppy-disk"></i> Guardar Configuración TEC-WIRE</button></div>
        </form>

        <div class="wire-card">
            <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-inbox"></i> Correos Entrantes Procesados</h3></div>
            <div class="wire-table-wrap"><table class="wire-table"><thead><tr><th>Fecha</th><th>Remitente</th><th>Asunto</th><th>Estado</th><th>Notas</th><th>Orden</th></tr></thead><tbody>
                ${inboundLogs.map((i) => `<tr><td>${esc(i.received_at)}</td><td>${esc(i.sender)}</td><td>${esc(i.subject)}</td><td><span class="wire-badge wb-clay">${esc(i.status)}</span></td><td>${esc(i.processing_notes)}</td><td>${i.order_id ? `<a href="/wire/orders/${i.order_id}" class="btn-wire-outline" style="padding:3px 8px;font-size:0.74rem;">Ver Orden</a>` : "-"}</td></tr>`).join("") || `<tr><td colspan="6" style="text-align:center;color:var(--wire-muted);">No se han recibido correos todavía.</td></tr>`}
            </tbody></table></div>
        </div>`;

        document.getElementById("wcfg-form").addEventListener("submit", async (e) => {
            e.preventDefault();
            const slas = [1, 2, 3, 4, 5].map((p) => ({
                priority: p,
                response_hours: Number(document.querySelector(`.wsla-resp[data-p="${p}"]`).value),
                resolution_hours: Number(document.querySelector(`.wsla-res[data-p="${p}"]`).value),
                preventive_alert_pct: Number(document.querySelector(`.wsla-pct[data-p="${p}"]`).value),
            }));
            const payload = {
                sla_configs: slas,
                calendar: {
                    timezone: document.getElementById("wcfg-tz").value,
                    use_24x7: document.getElementById("wcfg-247").checked,
                    start_hour: Number(document.getElementById("wcfg-sh").value),
                    end_hour: Number(document.getElementById("wcfg-eh").value),
                },
                assignment: {
                    rule: document.getElementById("wcfg-rule").value,
                    auto_assign_enabled: document.getElementById("wcfg-auto").checked,
                },
                email_notifications: {
                    enabled: document.getElementById("wcfg-en-enabled").checked,
                    telecom_recipients: document.getElementById("wcfg-telecom-emails").value,
                },
                email_inbound: {
                    enabled: document.getElementById("wcfg-ei-enabled").checked,
                    address: document.getElementById("wcfg-ei-addr").value,
                    imap_server: document.getElementById("wcfg-ei-srv").value,
                    imap_port: Number(document.getElementById("wcfg-ei-port").value),
                    imap_user: document.getElementById("wcfg-ei-user").value,
                    imap_password: document.getElementById("wcfg-ei-pass").value,
                },
            };
            try {
                const res = await api("/wire/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
                toast(res.message, "success");
            } catch (err) { toast(err.message, "error"); }
        });

        document.getElementById("wcfg-run-sla").addEventListener("click", async () => {
            const res = await api("/wire/api/settings/run-sla-check", { method: "POST" });
            toast(`Monitor SLA: ${res.checked || 0} revisadas, ${res.warnings || 0} alertas, ${res.breaches || 0} incumplimientos.`, "info");
        });
        document.getElementById("wcfg-poll-imap").addEventListener("click", async () => {
            const res = await api("/wire/api/settings/poll-email", { method: "POST" });
            toast(res.skipped ? res.reason : `IMAP: ${res.processed} procesados, ${res.duplicates} duplicados.`, res.skipped ? "info" : "success");
            renderSettings();
        });
    }

    // =========================================================================
    // 10. AUDITORÍA TEC-WIRE
    // =========================================================================

    async function renderAudit() {
        ROOT.innerHTML = `
        <div class="wire-header-banner"><div><h2>Auditoría TEC-WIRE</h2><p>Registro completo e inmutable de operaciones internas, portal de proveedores y eventos automáticos</p></div></div>
        <div class="wire-card">
            <div class="wire-filter-bar">
                <input id="waud-search" class="wire-input" placeholder="Buscar ticket, detalle o actor..." style="width:280px;">
                <button class="btn-wire-primary" id="waud-run">Buscar</button>
            </div>
            <div class="wire-table-wrap"><table class="wire-table"><thead><tr><th>Fecha</th><th>Tipo Actor</th><th>Usuario / Actor</th><th>Acción</th><th>Entidad</th><th>ID</th><th>Detalles</th><th>IP</th></tr></thead><tbody id="waud-tbody"></tbody></table></div>
        </div>`;

        async function load() {
            const q = document.getElementById("waud-search").value;
            const logs = await api(`/wire/api/audit?search=${encodeURIComponent(q)}`);
            document.getElementById("waud-tbody").innerHTML = logs
                .map((l) => `<tr><td style="font-size:0.78rem;">${esc(l.created_at)}</td><td><span class="wire-badge wb-neutral">${esc(l.actor_type)}</span></td><td><strong>${esc(l.actor_name)}</strong></td><td><code>${esc(l.action)}</code></td><td>${esc(l.entity_type)}</td><td>${esc(l.entity_id)}</td><td>${esc(l.details)}</td><td style="font-size:0.76rem;color:var(--wire-muted);">${esc(l.ip_address)}</td></tr>`)
                .join("") || `<tr><td colspan="8" style="text-align:center;color:var(--wire-muted);">Sin registros de auditoría.</td></tr>`;
        }
        document.getElementById("waud-run").addEventListener("click", load);
        await load();
    }

    // =========================================================================
    // BOOTSTRAP
    // =========================================================================

    async function init() {
        try {
            META = await api("/wire/api/meta");
            await loadNotifications();
            switch (CTX.section) {
                case "dashboard": await renderDashboard(); break;
                case "installations": await renderInstallations(); break;
                case "repairs": await renderRepairs(); break;
                case "orders": await renderOrders(); break;
                case "order_detail": await renderOrderDetail(CTX.orderId); break;
                case "providers": await renderProviders(); break;
                case "properties": await renderProperties(); break;
                case "departments": await renderDepartments(); break;
                case "reports": await renderReports(); break;
                case "settings": await renderSettings(); break;
                case "audit": await renderAudit(); break;
                default: await renderDashboard();
            }
        } catch (err) {
            ROOT.innerHTML = `<div class="wire-card" style="text-align:center; padding:32px; color:#b91c1c;">
                <i class="fa-solid fa-triangle-exclamation" style="font-size:2rem;"></i>
                <h3 style="margin:10px 0 6px 0;">Error cargando TEC-WIRE</h3>
                <p>${esc(err.message)}</p>
            </div>`;
        }
    }

    document.addEventListener("DOMContentLoaded", init);
})();
