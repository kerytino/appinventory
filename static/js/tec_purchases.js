/**
 * TEC-PURCHASES — Frontend integral multi-hotel (HOTEL + AÑO + MES)
 * Secciones: Pedidos por mes (principal), Dashboard, Aprobaciones,
 *            Recepciones, Historial y Configuración (incluye Logos de Hoteles
 *            y asignación de hoteles por usuario).
 */
(function () {
    "use strict";

    const CTX = window.TP_CONTEXT || {};
    if (CTX.accessDenied) return;

    const MONTH_NAMES = [
        "", "ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO",
        "JULIO", "AGOSTO", "SEPTIEMBRE", "OCTUBRE", "NOVIEMBRE", "DICIEMBRE"
    ];

    const state = {
        context: null,
        selectedHotelId: null, // int o "all" (en dashboard/history para admin)
        selectedYear: null,
        selectedMonth: null,
        yearPeriods: [],
        periodData: null,
        sortCol: "id",
        sortDir: "asc",
        filters: {
            search: "",
            status: "",
            requested_by: "",
            approvalFilter: "all",
            receptionFilter: "pending",
            historyMonth: "",
            historyProvider: "",
            historyTab: "items"
        }
    };

    const $ = (sel, root = document) => root.querySelector(sel);
    const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

    function esc(val) {
        if (val === null || val === undefined) return "";
        return String(val)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function notify(msg, type = "info") {
        if (typeof window.showToast === "function") {
            window.showToast(msg, type);
            return;
        }
        alert(msg);
    }

    async function apiFetch(url, options = {}) {
        const res = await fetch(url, options);
        const contentType = res.headers.get("content-type") || "";
        const data = contentType.includes("application/json") ? await res.json() : {};
        if (!res.ok) {
            throw new Error(data.error || `Error HTTP ${res.status}`);
        }
        return data;
    }

    function todayISO() {
        if (state.context && state.context.phase && state.context.phase.today) {
            return state.context.phase.today;
        }
        const d = new Date();
        return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    }

    function formatDateShort(iso) {
        if (!iso) return "—";
        const s = String(iso).slice(0, 10);
        const parts = s.split("-");
        if (parts.length === 3) return `${parts[2]}/${parts[1]}/${parts[0]}`;
        return s;
    }

    function formatDateTime(iso) {
        if (!iso) return "—";
        try {
            const d = new Date(iso.endsWith("Z") ? iso : iso + "Z");
            return d.toLocaleString("es-DO", {
                year: "numeric", month: "2-digit", day: "2-digit",
                hour: "2-digit", minute: "2-digit"
            });
        } catch (e) {
            return iso;
        }
    }

    function statusBadgeClass(status) {
        const map = {
            "Pedido abierto": "tp-st-open",
            "Pedido cerrado": "tp-st-closed",
            "Enviado a Compras": "tp-st-sent",
            "En cotización": "tp-st-quoting",
            "Pendiente de aprobación": "tp-st-pending-appr",
            "Aprobado": "tp-st-approved",
            "Aprobado parcialmente": "tp-st-partial-appr",
            "No aprobado": "tp-st-not-approved",
            "Pendiente de recepción": "tp-st-pending-rec",
            "Recepción parcial": "tp-st-partial-rec",
            "Recibido completo": "tp-st-complete"
        };
        return map[status] || "tp-st-closed";
    }

    function periodStatusBadgeClass(status) {
        const map = {
            "open": "tp-pst-open",
            "pending_open": "tp-pst-pending",
            "closed_registration": "tp-pst-closed",
            "sent_to_purchasing": "tp-pst-sent",
            "in_quoting": "tp-pst-quoting",
            "pending_approval": "tp-pst-quoting",
            "in_reception": "tp-pst-reception",
            "completed": "tp-pst-completed"
        };
        return map[status] || "tp-pst-pending";
    }

    function renderStatusBadge(status) {
        return `<span class="tp-badge ${statusBadgeClass(status)}">${esc(status)}</span>`;
    }

    function renderPeriodBadge(status, label) {
        return `<span class="tp-badge ${periodStatusBadgeClass(status)}">${esc(label || status)}</span>`;
    }

    function getSelectedHotelObj() {
        const hotels = (state.context && state.context.hotels) || [];
        return hotels.find(h => String(h.id) === String(state.selectedHotelId)) || null;
    }

    function renderNoHotelAssignedState() {
        const root = $("#tp-main-root");
        root.innerHTML = `
            <div class="tp-card" style="max-width:600px; margin:36px auto; text-align:center; padding:34px;">
                <div style="font-size:2.4rem; color:#D97706; margin-bottom:10px;">
                    <i class="fa-solid fa-hotel"></i>
                </div>
                <h3 style="margin-bottom:8px;">Sin Hotel / Propiedad Asignada</h3>
                <p style="color:var(--tp-muted); font-size:0.9rem;">
                    Tu usuario (<strong>${esc(CTX.username)}</strong>) aún no tiene asignado un hotel en <strong>TEC-PURCHASES</strong>.
                    Solicita a un Administrador que te asigne tu propiedad en <em>TEC-PURCHASES → Configuración → Permisos de Usuarios</em>.
                </p>
            </div>
        `;
    }

    // =========================================================================
    // MODAL Y LIGHTBOX
    // =========================================================================
    function openModal(title, htmlContent, maxWidth = "720px") {
        const backdrop = $("#tp-modal-backdrop");
        const box = $("#tp-modal-box");
        if (!backdrop || !box) return;
        box.style.maxWidth = maxWidth;
        $("#tp-modal-title").textContent = title;
        $("#tp-modal-body").innerHTML = htmlContent;
        backdrop.classList.add("active");
    }

    function closeModal() {
        $("#tp-modal-backdrop")?.classList.remove("active");
    }

    function openLightbox(src, caption = "") {
        const lb = $("#tp-photo-lightbox");
        if (!lb) return;
        $("#tp-lightbox-img").src = src;
        $("#tp-lightbox-caption").textContent = caption || "";
        lb.classList.add("active");
    }

    function closeLightbox() {
        $("#tp-photo-lightbox")?.classList.remove("active");
    }

    function bindGlobalModalEvents() {
        $("#tp-modal-close")?.addEventListener("click", closeModal);
        $("#tp-modal-backdrop")?.addEventListener("click", (e) => {
            if (e.target.id === "tp-modal-backdrop") closeModal();
        });
        $("#tp-lightbox-close")?.addEventListener("click", closeLightbox);
        $("#tp-photo-lightbox")?.addEventListener("click", (e) => {
            if (e.target.id === "tp-photo-lightbox") closeLightbox();
        });
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape") {
                closeModal();
                closeLightbox();
            }
        });
    }

    function syncUrlParams() {
        const url = new URL(window.location.href);
        if (state.selectedHotelId) url.searchParams.set("hotel_id", state.selectedHotelId);
        if (state.selectedYear) url.searchParams.set("year", state.selectedYear);
        if (state.selectedMonth && CTX.section !== "dashboard") {
            url.searchParams.set("month", state.selectedMonth);
        }
        window.history.replaceState({}, "", url.toString());
    }

    function buildProviderDatalist(id) {
        const list = (state.context && state.context.providers) || [];
        return `<datalist id="${id}">${list.map(p => `<option value="${esc(p)}"></option>`).join("")}</datalist>`;
    }

    // =========================================================================
    // BARRA UNIFICADA: HOTEL + AÑO + 12 MESES
    // =========================================================================
    function renderHotelYearMonthBar() {
        const hotels = (state.context && state.context.hotels) || [];
        const activeHotel = getSelectedHotelObj();
        const years = (state.context && state.context.available_years) || [state.selectedYear];

        let hotelControlHtml = "";
        if (hotels.length > 1 || CTX.isAdmin) {
            hotelControlHtml = `
                <div class="tp-hotel-selector-wrap">
                    <span class="tp-year-label"><i class="fa-solid fa-hotel"></i> HOTEL</span>
                    <select class="tp-year-select" id="tp-hotel-select" style="min-width:210px;">
                        ${hotels.map(h => `<option value="${h.id}" ${String(h.id) === String(state.selectedHotelId) ? "selected" : ""}>${esc(h.name)}</option>`).join("")}
                    </select>
                    ${activeHotel && activeHotel.has_logo ? `<img src="${esc(activeHotel.logo_url)}?v=${Date.now()}" alt="${esc(activeHotel.name)}" class="tp-hotel-logo-mini">` : ""}
                </div>
            `;
        } else if (activeHotel) {
            hotelControlHtml = `
                <div class="tp-hotel-selector-wrap">
                    ${activeHotel.has_logo ? `<img src="${esc(activeHotel.logo_url)}" alt="${esc(activeHotel.name)}" class="tp-hotel-logo-mini">` : ""}
                    <span class="tp-hotel-fixed-badge"><i class="fa-solid fa-hotel"></i> ${esc(activeHotel.name)}</span>
                </div>
            `;
        }

        const yearOpts = years.map(y =>
            `<option value="${y}" ${y === state.selectedYear ? "selected" : ""}>${y}</option>`
        ).join("");

        const monthsHtml = (state.yearPeriods || []).map(m => {
            const cls = [
                "tp-month-pill",
                m.month === state.selectedMonth ? "active" : "",
                m.is_current ? "is-current" : "",
                m.is_future ? "is-future" : ""
            ].filter(Boolean).join(" ");
            let metaText = `${m.items_count} art.`;
            if (m.is_future && m.items_count === 0) metaText = "Pendiente";
            else if (m.registration_open) metaText = `Abierto • ${m.items_count}`;
            else if (m.is_frozen) metaText = `Enviado • ${m.items_count}`;
            return `
                <button type="button" class="${cls}" data-tp-month="${m.month}" title="${esc(m.label)} — ${esc(m.status_label)}">
                    <span>${esc(m.month_name)}</span>
                    <span class="tp-month-pill-meta">${esc(metaText)}</span>
                </button>
            `;
        }).join("");

        return `
            <div class="tp-calendar-bar">
                ${hotelControlHtml}
                <div class="tp-year-selector-wrap">
                    <span class="tp-year-label">AÑO</span>
                    <select class="tp-year-select" id="tp-year-select">${yearOpts}</select>
                </div>
                <div class="tp-months-strip" id="tp-months-strip">
                    ${monthsHtml}
                </div>
            </div>
        `;
    }

    function bindHotelYearMonthBar(onChange) {
        $("#tp-hotel-select")?.addEventListener("change", async (e) => {
            state.selectedHotelId = parseInt(e.target.value, 10);
            syncUrlParams();
            await loadYearPeriods(state.selectedHotelId, state.selectedYear);
            await onChange();
        });
        $("#tp-year-select")?.addEventListener("change", async (e) => {
            state.selectedYear = parseInt(e.target.value, 10);
            syncUrlParams();
            await loadYearPeriods(state.selectedHotelId, state.selectedYear);
            await onChange();
        });
        $$("[data-tp-month]").forEach(btn => {
            btn.addEventListener("click", async () => {
                state.selectedMonth = parseInt(btn.getAttribute("data-tp-month"), 10);
                syncUrlParams();
                await onChange();
            });
        });
    }

    async function loadYearPeriods(hotelId, year) {
        if (!hotelId || hotelId === "all") {
            state.yearPeriods = [];
            return;
        }
        const res = await apiFetch(`/api/purchases/periods?hotel_id=${hotelId}&year=${year}`);
        state.yearPeriods = res.months || [];
    }

    // =========================================================================
    // MODAL: ASIGNAR HOTEL A REGISTROS HISTÓRICOS SIN HOTEL (SOLO ADMIN)
    // =========================================================================
    async function openAssignUnassignedModal(onDone) {
        try {
            const res = await apiFetch("/api/purchases/items/unassigned-hotel");
            const items = res.items || [];
            const hotels = (state.context && state.context.hotels) || [];
            if (!items.length) {
                notify("Todos los registros históricos ya tienen un hotel asignado.", "success");
                return;
            }
            const hotelOpts = hotels.map(h => `<option value="${h.id}">${esc(h.name)}</option>`).join("");
            openModal(`Asignar Hotel a Registros Históricos (${items.length})`, `
                <p style="font-size:0.83rem; color:var(--tp-muted); margin-bottom:12px;">
                    Estos registros anteriores no tenían un hotel confiable asociado. Selecciona la propiedad correcta para cada uno; se conservarán sus aprobaciones, recepciones y fechas originales.
                </p>
                <div class="tp-mini-list">
                    ${items.map(it => `
                        <div class="tp-mini-item" style="flex-wrap:wrap;">
                            <div style="flex:1; min-width:220px;">
                                <strong>${esc(it.description)}</strong>
                                <div style="font-size:0.74rem; color:var(--tp-muted);">${esc(it.item_code)} • ${esc(it.period_label)} • Cant: ${it.quantity_requested} • Solicitó: ${esc(it.requested_by_name)}</div>
                            </div>
                            <div style="display:flex; gap:6px; align-items:center;">
                                <select class="tp-select" id="assign-h-sel-${it.id}" style="min-width:200px; padding:6px 8px;">
                                    <option value="">Seleccionar hotel...</option>
                                    ${hotelOpts}
                                </select>
                                <button type="button" class="btn-tp-primary btn-tp-sm" data-assign-btn="${it.id}">Asignar</button>
                            </div>
                        </div>
                    `).join("")}
                </div>
            `, "780px");

            $$("[data-assign-btn]").forEach(btn => {
                btn.addEventListener("click", async () => {
                    const iid = parseInt(btn.dataset.assignBtn, 10);
                    const hid = $(`#assign-h-sel-${iid}`).value;
                    if (!hid) return notify("Selecciona un hotel primero.", "error");
                    btn.disabled = true;
                    try {
                        await apiFetch(`/api/purchases/items/${iid}/assign-hotel`, {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ hotel_id: parseInt(hid, 10) })
                        });
                        notify("Hotel asignado al registro histórico.", "success");
                        state.context = await apiFetch("/api/purchases/context");
                        closeModal();
                        await loadYearPeriods(state.selectedHotelId, state.selectedYear);
                        await onDone();
                    } catch (err) {
                        notify(err.message, "error");
                        btn.disabled = false;
                    }
                });
            });
        } catch (err) {
            notify(err.message, "error");
        }
    }

    // =========================================================================
    // SECCIÓN 1 (PRINCIPAL): PEDIDOS POR MES (/purchases/monthly)
    // =========================================================================
    async function renderMonthlyView() {
        const root = $("#tp-main-root");
        if (!state.selectedHotelId || state.selectedHotelId === "all") {
            return renderNoHotelAssignedState();
        }

        const data = await apiFetch(
            `/api/purchases/periods/${state.selectedYear}/${state.selectedMonth}?hotel_id=${state.selectedHotelId}`
        );
        state.periodData = data;
        const p = data.period;
        const s = data.summary;
        const h = data.hotel;
        const isAdmin = !!CTX.isAdmin;

        updateSidebarPhase();

        // Alerta de registros históricos pendientes de hotel (solo admin)
        const unassignedAlert = (isAdmin && state.context.unassigned_items_count > 0)
            ? `
                <div class="tp-alert tp-alert-warning">
                    <div>
                        <i class="fa-solid fa-hotel"></i>
                        Hay <strong>${state.context.unassigned_items_count} registro(s) histórico(s)</strong> sin hotel asignado. Puedes asignarles su propiedad sin perder sus datos.
                    </div>
                    <button type="button" class="btn-tp-warning btn-tp-sm" id="tp-btn-assign-unassigned">
                        <i class="fa-solid fa-link"></i> Asignar hotel
                    </button>
                </div>
            `
            : "";

        // Alerta si el hotel seleccionado aún no tiene logo oficial (para que el admin lo cargue antes de exportar)
        const noLogoAlert = (isAdmin && h && !h.has_logo)
            ? `
                <div class="tp-alert tp-alert-info">
                    <div>
                        <i class="fa-regular fa-image"></i>
                        <strong>${esc(h.name)}</strong> aún no tiene un logo oficial cargado para el encabezado de Excel.
                    </div>
                    <a href="/purchases/settings" class="btn-tp-outline btn-tp-sm">
                        <i class="fa-solid fa-upload"></i> Cargar logo del hotel
                    </a>
                </div>
            `
            : "";

        let alertHtml = "";
        if (p.is_manually_reopened) {
            alertHtml = `
                <div class="tp-alert tp-alert-warning">
                    <div><i class="fa-solid fa-unlock-keyhole"></i> <strong>Período reabierto administrativamente</strong> por <strong>${esc(p.reopened_by)}</strong>. Motivo: ${esc(p.reopened_reason)}</div>
                    ${isAdmin ? `<button type="button" class="btn-tp-dark btn-tp-sm" id="tp-btn-close-reopen"><i class="fa-solid fa-lock"></i> Volver a cerrar período</button>` : ""}
                </div>
            `;
        } else if (p.is_future) {
            alertHtml = `
                <div class="tp-alert tp-alert-info">
                    <div><i class="fa-regular fa-calendar"></i> <strong>${esc(h.name)} — ${esc(p.label)}:</strong> ${esc(p.lock_reason)}</div>
                </div>
            `;
        } else if (p.sent_to_purchasing_at) {
            alertHtml = `
                <div class="tp-alert tp-alert-success">
                    <div>
                        <i class="fa-solid fa-paper-plane"></i>
                        <strong>Enviado oficialmente a Compras</strong> (${esc(h.name)}) el ${esc(formatDateTime(p.sent_to_purchasing_at))} por <strong>${esc(p.sent_to_purchasing_by)}</strong>.
                    </div>
                    ${data.official_export ? `<a href="${esc(data.official_export.download_url)}" class="btn-tp-outline btn-tp-sm"><i class="fa-solid fa-file-excel" style="color:#15803D;"></i> ${esc(data.official_export.filename)}</a>` : ""}
                </div>
            `;
        } else if (!p.registration_open) {
            alertHtml = `
                <div class="tp-alert tp-alert-warning">
                    <div><i class="fa-solid fa-lock"></i> <strong>Registro cerrado:</strong> ${esc(p.lock_reason)}</div>
                </div>
            `;
        } else {
            alertHtml = `
                <div class="tp-alert tp-alert-info">
                    <div><i class="fa-solid fa-circle-check" style="color:#16A34A;"></i> <strong>Período abierto para registro</strong> (${esc(p.registration_window_label)}) para <strong>${esc(h.name)}</strong>.</div>
                </div>
            `;
        }

        const statusOpts = (state.context.statuses || []).map(st =>
            `<option value="${esc(st)}" ${state.filters.status === st ? "selected" : ""}>${esc(st)}</option>`
        ).join("");
        const reqOpts = (data.requesters || []).map(r =>
            `<option value="${esc(r)}" ${state.filters.requested_by === r ? "selected" : ""}>${esc(r)}</option>`
        ).join("");

        root.innerHTML = `
            ${renderHotelYearMonthBar()}
            ${unassignedAlert}
            ${noLogoAlert}
            <div class="tp-card">
                <div class="tp-period-header">
                    <div class="tp-period-title-block" style="display:flex; align-items:center; gap:14px; flex-wrap:wrap;">
                        ${h && h.has_logo ? `<img src="${esc(h.logo_url)}" alt="${esc(h.name)}" class="tp-hotel-logo-header">` : ""}
                        <div>
                            <h2>
                                <span>${esc(h ? h.name : "")} — ${esc(p.label)}</span>
                                ${renderPeriodBadge(p.status, p.status_label)}
                            </h2>
                            <div class="tp-period-meta-line">
                                <span><i class="fa-solid fa-hotel"></i> Propiedad: <strong>${esc(h ? h.name : "—")}</strong></span>
                                <span><i class="fa-regular fa-calendar-days"></i> Registro: <strong>${esc(p.registration_window_label)}</strong></span>
                                <span><i class="fa-solid fa-list-ol"></i> ${data.total_unfiltered_items} artículo(s)</span>
                            </div>
                        </div>
                    </div>
                    <div class="tp-actions-toolbar">
                        <button type="button" class="btn-tp-primary" id="tp-btn-add-item" ${!data.can_add_item ? "disabled" : ""} title="${data.can_add_item ? "Agregar nuevo artículo para este hotel" : esc(p.lock_reason)}">
                            <i class="fa-solid fa-plus"></i> Agregar pedido
                        </button>
                        ${isAdmin ? `
                            <button type="button" class="btn-tp-success" id="tp-btn-export-excel" ${data.total_unfiltered_items === 0 ? "disabled" : ""}>
                                <i class="fa-solid fa-file-excel"></i> GENERAR EXCEL PARA COMPRAS
                            </button>
                            <button type="button" class="btn-tp-dark" id="tp-btn-send-purchasing" ${data.total_unfiltered_items === 0 ? "disabled" : ""}>
                                <i class="fa-solid fa-paper-plane"></i> ENVIAR A COMPRAS
                            </button>
                            ${p.sent_to_purchasing_at ? `
                                <button type="button" class="btn-tp-outline" id="tp-btn-stage-quoting">
                                    <i class="fa-solid fa-tags"></i> En cotización
                                </button>
                                <button type="button" class="btn-tp-outline" id="tp-btn-stage-pending-appr">
                                    <i class="fa-solid fa-hourglass-half"></i> Pend. aprobación
                                </button>
                            ` : ""}
                            ${!p.registration_open ? `
                                <button type="button" class="btn-tp-outline" id="tp-btn-reopen-period">
                                    <i class="fa-solid fa-unlock"></i> Reabrir
                                </button>
                            ` : ""}
                        ` : ""}
                    </div>
                </div>

                ${alertHtml}

                <div class="tp-kpi-grid">
                    <div class="tp-kpi-card"><span class="tp-kpi-label">Total Artículos</span><span class="tp-kpi-value">${s.total_items}</span></div>
                    <div class="tp-kpi-card kpi-blue"><span class="tp-kpi-label">Und. Solicitadas</span><span class="tp-kpi-value">${s.units_requested}</span></div>
                    <div class="tp-kpi-card kpi-green"><span class="tp-kpi-label">Und. Aprobadas</span><span class="tp-kpi-value">${s.units_approved}</span></div>
                    <div class="tp-kpi-card kpi-indigo"><span class="tp-kpi-label">Und. Recibidas</span><span class="tp-kpi-value">${s.units_received}</span></div>
                    <div class="tp-kpi-card kpi-amber"><span class="tp-kpi-label">Pend. de Recibir</span><span class="tp-kpi-value">${s.units_pending}</span></div>
                    <div class="tp-kpi-card kpi-red"><span class="tp-kpi-label">Art. No Aprobados</span><span class="tp-kpi-value">${s.items_not_approved}</span></div>
                </div>

                <div class="tp-filters-bar">
                    <div class="tp-search-box">
                        <i class="fa-solid fa-magnifying-glass"></i>
                        <input type="text" class="tp-input" id="tp-filter-search" placeholder="Buscar por descripción, uso, proveedor o código..." value="${esc(state.filters.search)}">
                    </div>
                    <div style="min-width:190px;">
                        <select class="tp-select" id="tp-filter-status">
                            <option value="">Todos los estados</option>
                            ${statusOpts}
                        </select>
                    </div>
                    <div style="min-width:170px;">
                        <select class="tp-select" id="tp-filter-requester">
                            <option value="">Todos los solicitantes</option>
                            ${reqOpts}
                        </select>
                    </div>
                    <button type="button" class="btn-tp-outline btn-tp-sm" id="tp-btn-clear-filters">
                        <i class="fa-solid fa-rotate-left"></i> Limpiar
                    </button>
                </div>

                <div class="tp-excel-table-wrap">
                    <table class="tp-excel-table" id="tp-monthly-table">
                        <thead>
                            <tr>
                                <th class="sortable" data-sort="status">STATUS ${sortIcon("status")}</th>
                                <th class="sortable" data-sort="quantity_requested" style="text-align:center;">CANTIDAD ${sortIcon("quantity_requested")}</th>
                                <th class="sortable" data-sort="description">DESCRIPCIÓN ${sortIcon("description")}</th>
                                <th class="sortable" data-sort="usage">USO ${sortIcon("usage")}</th>
                                <th>REFERENCIA</th>
                                <th>OBSERVACIÓN</th>
                                <th class="sortable" data-sort="recommended_provider">PROVEEDOR RECOMENDADO ${sortIcon("recommended_provider")}</th>
                                <th class="sortable" data-sort="quoted_provider">PROVEEDOR COTIZADO ${sortIcon("quoted_provider")}</th>
                                <th class="sortable" data-sort="requested_by_name">SOLICITADO POR ${sortIcon("requested_by_name")}</th>
                                <th style="text-align:center;">FOTO</th>
                                <th style="text-align:center;">ACCIONES</th>
                            </tr>
                        </thead>
                        <tbody id="tp-monthly-tbody"></tbody>
                    </table>
                </div>
            </div>
        `;

        bindHotelYearMonthBar(renderMonthlyView);
        renderMonthlyTableBody();
        bindMonthlyEvents();
    }

    function sortIcon(col) {
        if (state.sortCol !== col) return `<i class="fa-solid fa-sort" style="opacity:0.4; margin-left:4px;"></i>`;
        return state.sortDir === "asc"
            ? `<i class="fa-solid fa-sort-up" style="margin-left:4px;"></i>`
            : `<i class="fa-solid fa-sort-down" style="margin-left:4px;"></i>`;
    }

    function getFilteredSortedMonthlyItems() {
        const items = (state.periodData && state.periodData.items) || [];
        const q = state.filters.search.trim().toLowerCase();
        const st = state.filters.status;
        const req = state.filters.requested_by.trim().toLowerCase();

        const filtered = items.filter(it => {
            if (st && it.status !== st) return false;
            if (req && (it.requested_by_name || "").toLowerCase() !== req) return false;
            if (q) {
                const hay = [
                    it.item_code, it.description, it.usage, it.observation,
                    it.recommended_provider, it.quoted_provider, it.requested_by_name
                ].join(" ").toLowerCase();
                if (!hay.includes(q)) return false;
            }
            return true;
        });

        const col = state.sortCol;
        const dir = state.sortDir === "asc" ? 1 : -1;
        filtered.sort((a, b) => {
            const va = a[col] ?? "";
            const vb = b[col] ?? "";
            if (typeof va === "number" && typeof vb === "number") return (va - vb) * dir;
            return String(va).localeCompare(String(vb), "es", { sensitivity: "base" }) * dir;
        });
        return filtered;
    }

    function renderMonthlyTableBody() {
        const tbody = $("#tp-monthly-tbody");
        if (!tbody) return;
        const items = getFilteredSortedMonthlyItems();
        const p = state.periodData.period;
        const h = state.periodData.hotel;
        const isAdmin = !!CTX.isAdmin;
        const myUsername = (CTX.username || "").toLowerCase();

        if (items.length === 0) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="11">
                        <div class="tp-empty-box">
                            <i class="fa-regular fa-folder-open"></i>
                            <div style="font-weight:700; margin-bottom:4px;">No hay artículos registrados en ${esc(h ? h.name : "")} para ${esc(p.label)}</div>
                            <div style="font-size:0.8rem;">${p.registration_open ? "Haz clic en «Agregar pedido» para registrar el primer artículo del mes." : esc(p.lock_reason)}</div>
                        </div>
                    </td>
                </tr>
            `;
            return;
        }

        tbody.innerHTML = items.map(it => {
            const isOwner = (it.requested_by_name || "").toLowerCase() === myUsername;
            const canEdit = isAdmin
                ? (p.registration_open || p.is_manually_reopened)
                : (isOwner && p.registration_open && !it.is_frozen);
            const canDelete = canEdit && (it.quantity_received || 0) === 0;
            const canReceive = isAdmin && it.quantity_approved !== null && it.quantity_approved > 0 && it.quantity_pending > 0;

            let qtySub = "";
            if (it.quantity_approved !== null) {
                qtySub = `
                    <div class="tp-qty-sub">
                        <span style="color:#16A34A;">Apr: ${it.quantity_approved}</span>
                        ${it.quantity_not_approved > 0 ? `<span style="color:#DC2626;">No apr: ${it.quantity_not_approved}</span>` : ""}
                        ${it.quantity_approved > 0 ? `<span style="color:#2563EB;">Rec: ${it.quantity_received} | Pend: ${it.quantity_pending}</span>` : ""}
                    </div>
                `;
            }

            const refHtml = it.reference_url
                ? `<a href="${esc(it.reference_url)}" target="_blank" rel="noopener noreferrer" class="tp-ref-link" title="${esc(it.reference_url)}"><i class="fa-solid fa-arrow-up-right-from-square"></i> CLICK REFERENCIA</a>`
                : `<span style="color:var(--tp-muted);">—</span>`;

            const photoHtml = it.has_photo
                ? `<img src="${esc(it.photo_url)}" alt="${esc(it.description)}" class="tp-photo-thumb" data-tp-preview="${esc(it.photo_url)}" data-tp-caption="${esc(it.description)}">`
                : `<span style="color:var(--tp-muted); font-size:0.74rem;">—</span>`;

            return `
                <tr>
                    <td>${renderStatusBadge(it.status)}</td>
                    <td class="tp-qty-cell">
                        <div class="tp-qty-main">${it.quantity_requested}</div>
                        ${qtySub}
                    </td>
                    <td>
                        <div style="font-weight:700; color:var(--tp-text);">${esc(it.description)}</div>
                        <div style="font-size:0.71rem; color:var(--tp-muted);">${esc(it.item_code)}</div>
                    </td>
                    <td style="max-width:220px;">${esc(it.usage)}</td>
                    <td>${refHtml}</td>
                    <td style="max-width:200px;">${esc(it.observation || "—")}</td>
                    <td>${esc(it.recommended_provider || "—")}</td>
                    <td>${it.quoted_provider ? `<strong>${esc(it.quoted_provider)}</strong>` : `<span style="color:var(--tp-muted);">—</span>`}</td>
                    <td><strong>${esc(it.requested_by_name)}</strong></td>
                    <td style="text-align:center;">${photoHtml}</td>
                    <td>
                        <div class="tp-row-actions">
                            <button type="button" class="btn-tp-ghost btn-tp-sm" data-tp-detail="${it.id}" title="Ver detalle e historial">
                                <i class="fa-regular fa-eye"></i>
                            </button>
                            ${canEdit ? `<button type="button" class="btn-tp-ghost btn-tp-sm" data-tp-edit="${it.id}" title="Editar"><i class="fa-solid fa-pen"></i></button>` : ""}
                            ${isAdmin ? `<button type="button" class="btn-tp-ghost btn-tp-sm" data-tp-approve="${it.id}" title="Aprobar" style="color:#15803D;"><i class="fa-solid fa-clipboard-check"></i></button>` : ""}
                            ${canReceive ? `<button type="button" class="btn-tp-ghost btn-tp-sm" data-tp-receive="${it.id}" title="Registrar recepción" style="color:#2563EB;"><i class="fa-solid fa-box-open"></i></button>` : ""}
                            ${canDelete ? `<button type="button" class="btn-tp-ghost btn-tp-sm" data-tp-delete="${it.id}" title="Eliminar" style="color:#DC2626;"><i class="fa-solid fa-trash"></i></button>` : ""}
                        </div>
                    </td>
                </tr>
            `;
        }).join("");

        $$("[data-tp-preview]", tbody).forEach(img => {
            img.addEventListener("click", () => openLightbox(img.dataset.tpPreview, img.dataset.tpCaption));
        });
        $$("[data-tp-detail]", tbody).forEach(btn => {
            btn.addEventListener("click", () => openItemDetailModal(parseInt(btn.dataset.tpDetail, 10)));
        });
        $$("[data-tp-edit]", tbody).forEach(btn => {
            btn.addEventListener("click", () => {
                const it = state.periodData.items.find(x => x.id === parseInt(btn.dataset.tpEdit, 10));
                if (it) openItemFormModal(it);
            });
        });
        $$("[data-tp-approve]", tbody).forEach(btn => {
            btn.addEventListener("click", () => {
                const it = state.periodData.items.find(x => x.id === parseInt(btn.dataset.tpApprove, 10));
                if (it) openApprovalModal(it, renderMonthlyView);
            });
        });
        $$("[data-tp-receive]", tbody).forEach(btn => {
            btn.addEventListener("click", () => {
                const it = state.periodData.items.find(x => x.id === parseInt(btn.dataset.tpReceive, 10));
                if (it) openReceptionModal(it, renderMonthlyView);
            });
        });
        $$("[data-tp-delete]", tbody).forEach(btn => {
            btn.addEventListener("click", () => handleDeleteItem(parseInt(btn.dataset.tpDelete, 10)));
        });
    }

    function bindMonthlyEvents() {
        $("#tp-btn-assign-unassigned")?.addEventListener("click", () => openAssignUnassignedModal(renderMonthlyView));
        $("#tp-filter-search")?.addEventListener("input", (e) => {
            state.filters.search = e.target.value;
            renderMonthlyTableBody();
        });
        $("#tp-filter-status")?.addEventListener("change", (e) => {
            state.filters.status = e.target.value;
            renderMonthlyTableBody();
        });
        $("#tp-filter-requester")?.addEventListener("change", (e) => {
            state.filters.requested_by = e.target.value;
            renderMonthlyTableBody();
        });
        $("#tp-btn-clear-filters")?.addEventListener("click", () => {
            state.filters.search = "";
            state.filters.status = "";
            state.filters.requested_by = "";
            $("#tp-filter-search").value = "";
            $("#tp-filter-status").value = "";
            $("#tp-filter-requester").value = "";
            renderMonthlyTableBody();
        });

        $$("#tp-monthly-table thead th.sortable").forEach(th => {
            th.addEventListener("click", () => {
                const col = th.dataset.sort;
                if (state.sortCol === col) state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
                else { state.sortCol = col; state.sortDir = "asc"; }
                renderMonthlyView();
            });
        });

        $("#tp-btn-add-item")?.addEventListener("click", () => openItemFormModal(null));
        $("#tp-btn-export-excel")?.addEventListener("click", handleExportExcel);
        $("#tp-btn-send-purchasing")?.addEventListener("click", openSendToPurchasingModal);
        $("#tp-btn-reopen-period")?.addEventListener("click", () => openReopenPeriodModal(state.selectedHotelId, state.selectedYear, state.selectedMonth, renderMonthlyView));
        $("#tp-btn-close-reopen")?.addEventListener("click", () => handleCloseReopenedPeriod(state.selectedHotelId, state.selectedYear, state.selectedMonth, renderMonthlyView));
        $("#tp-btn-stage-quoting")?.addEventListener("click", () => handlePeriodStage("En cotización"));
        $("#tp-btn-stage-pending-appr")?.addEventListener("click", () => handlePeriodStage("Pendiente de aprobación"));
    }

    // =========================================================================
    // FORMULARIO REGISTRAR / EDITAR ARTÍCULO (CON HOTEL AUTOMÁTICO)
    // =========================================================================
    function openItemFormModal(existingItem = null) {
        const isEdit = !!existingItem;
        const activeHotel = getSelectedHotelObj();
        const hotelName = isEdit ? existingItem.hotel_name : (activeHotel ? activeHotel.name : "");
        const periodLabel = `${MONTH_NAMES[state.selectedMonth]} ${state.selectedYear}`;
        const title = isEdit ? `Editar Artículo — ${existingItem.item_code}` : `Agregar Pedido — ${hotelName} (${periodLabel})`;

        openModal(title, `
            <form id="tp-item-form">
                <div class="tp-form-grid">
                    <div class="tp-form-group full">
                        <label class="tp-form-label">HOTEL / PROPIEDAD</label>
                        <input type="text" class="tp-input" value="${esc(hotelName)}" disabled style="font-weight:700;">
                        <span class="tp-form-hint">Asociado automáticamente al hotel activo (${esc(periodLabel)}).</span>
                    </div>
                    <div class="tp-form-group">
                        <label class="tp-form-label">CANTIDAD *</label>
                        <input type="number" class="tp-input" id="f-qty" min="1" step="1" required value="${isEdit ? existingItem.quantity_requested : 1}">
                    </div>
                    <div class="tp-form-group">
                        <label class="tp-form-label">SOLICITADO POR</label>
                        <input type="text" class="tp-input" value="${esc(isEdit ? existingItem.requested_by_name : CTX.username)}" disabled>
                    </div>
                    <div class="tp-form-group full">
                        <label class="tp-form-label">DESCRIPCIÓN *</label>
                        <input type="text" class="tp-input" id="f-desc" maxlength="500" required placeholder="Nombre y descripción clara del artículo o servicio..." value="${isEdit ? esc(existingItem.description) : ""}">
                    </div>
                    <div class="tp-form-group full">
                        <label class="tp-form-label">USO *</label>
                        <textarea class="tp-textarea" id="f-usage" rows="2" required placeholder="¿Para qué se necesita este artículo?">${isEdit ? esc(existingItem.usage) : ""}</textarea>
                    </div>
                    <div class="tp-form-group full">
                        <label class="tp-form-label">REFERENCIA (URL del producto)</label>
                        <input type="url" class="tp-input" id="f-ref" placeholder="https://ejemplo.com/producto" value="${isEdit ? esc(existingItem.reference_url) : ""}">
                    </div>
                    <div class="tp-form-group">
                        <label class="tp-form-label">PROVEEDOR RECOMENDADO</label>
                        <input type="text" class="tp-input" id="f-rec-prov" list="tp-providers-dl" placeholder="Opcional" value="${isEdit ? esc(existingItem.recommended_provider) : ""}">
                        ${buildProviderDatalist("tp-providers-dl")}
                    </div>
                    <div class="tp-form-group">
                        <label class="tp-form-label">FOTO (Opcional)</label>
                        <input type="file" class="tp-input" id="f-photo" accept="image/png,image/jpeg,image/webp,image/gif">
                        <div id="f-photo-preview-wrap" style="margin-top:6px; display:${isEdit && existingItem.has_photo ? "flex" : "none"}; align-items:center; gap:10px;">
                            <img id="f-photo-preview" src="${isEdit && existingItem.has_photo ? esc(existingItem.photo_url) : ""}" style="width:64px; height:64px; object-fit:cover; border-radius:8px; border:1px solid var(--tp-border);">
                            ${isEdit && existingItem.has_photo ? `<label style="font-size:0.76rem; color:#DC2626; cursor:pointer;"><input type="checkbox" id="f-remove-photo"> Quitar foto actual</label>` : ""}
                        </div>
                    </div>
                    <div class="tp-form-group full">
                        <label class="tp-form-label">OBSERVACIÓN</label>
                        <textarea class="tp-textarea" id="f-obs" rows="2" placeholder="Comentarios adicionales (opcional)">${isEdit ? esc(existingItem.observation) : ""}</textarea>
                    </div>
                </div>
                <div class="tp-form-footer">
                    <button type="button" class="btn-tp-outline" id="tp-item-cancel">Cancelar</button>
                    <button type="submit" class="btn-tp-primary" id="tp-item-save">
                        <i class="fa-solid fa-floppy-disk"></i> ${isEdit ? "Guardar cambios" : "Registrar artículo"}
                    </button>
                </div>
            </form>
        `);

        $("#tp-item-cancel")?.addEventListener("click", closeModal);
        $("#f-photo")?.addEventListener("change", (e) => {
            const file = e.target.files && e.target.files[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = (ev) => {
                $("#f-photo-preview").src = ev.target.result;
                $("#f-photo-preview-wrap").style.display = "flex";
            };
            reader.readAsDataURL(file);
        });

        $("#tp-item-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            const qty = parseInt($("#f-qty").value, 10);
            const desc = $("#f-desc").value.trim();
            const usage = $("#f-usage").value.trim();
            const ref = $("#f-ref").value.trim();
            const recProv = $("#f-rec-prov").value.trim();
            const obs = $("#f-obs").value.trim();

            if (!qty || qty <= 0) return notify("La cantidad debe ser mayor que cero.", "error");
            if (!desc) return notify("La descripción es obligatoria.", "error");
            if (!usage) return notify("El campo Uso es obligatorio.", "error");
            if (ref && !/^https?:\/\/.+\..+/i.test(ref)) {
                return notify("La referencia debe ser una URL válida (http:// o https://).", "error");
            }

            const fd = new FormData();
            fd.append("hotel_id", String(state.selectedHotelId));
            fd.append("quantity_requested", String(qty));
            fd.append("description", desc);
            fd.append("usage", usage);
            fd.append("reference_url", ref);
            fd.append("recommended_provider", recProv);
            fd.append("observation", obs);
            if (isEdit) {
                fd.append("version", String(existingItem.version || 1));
                if ($("#f-remove-photo")?.checked) fd.append("remove_photo", "true");
            }
            const photoInput = $("#f-photo");
            if (photoInput && photoInput.files && photoInput.files[0]) {
                fd.append("photo", photoInput.files[0]);
            }

            const btn = $("#tp-item-save");
            btn.disabled = true;
            try {
                if (isEdit) {
                    await apiFetch(`/api/purchases/items/${existingItem.id}`, { method: "PUT", body: fd });
                    notify("Artículo actualizado correctamente.", "success");
                } else {
                    await apiFetch(`/api/purchases/periods/${state.selectedYear}/${state.selectedMonth}/items`, { method: "POST", body: fd });
                    notify(`Artículo registrado para ${hotelName}.`, "success");
                }
                closeModal();
                await loadYearPeriods(state.selectedHotelId, state.selectedYear);
                await renderMonthlyView();
            } catch (err) {
                notify(err.message, "error");
                btn.disabled = false;
            }
        });
    }

    async function handleDeleteItem(itemId) {
        if (!confirm("¿Deseas eliminar este artículo del pedido mensual?")) return;
        try {
            await apiFetch(`/api/purchases/items/${itemId}`, { method: "DELETE" });
            notify("Artículo eliminado.", "success");
            await loadYearPeriods(state.selectedHotelId, state.selectedYear);
            await renderMonthlyView();
        } catch (err) {
            notify(err.message, "error");
        }
    }

    // =========================================================================
    // EXPORTAR EXCEL, ENVIAR A COMPRAS, ETAPAS Y REAPERTURA (POR HOTEL)
    // =========================================================================
    async function handleExportExcel() {
        const btn = $("#tp-btn-export-excel");
        if (btn) btn.disabled = true;
        try {
            const res = await apiFetch(
                `/api/purchases/periods/${state.selectedYear}/${state.selectedMonth}/export`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ hotel_id: state.selectedHotelId })
                }
            );
            notify(`Excel ${res.export.filename} generado correctamente.`, "success");
            window.location.href = res.export.download_url;
            await renderMonthlyView();
        } catch (err) {
            notify(err.message, "error");
            if (btn) btn.disabled = false;
        }
    }

    function openSendToPurchasingModal() {
        const p = state.periodData.period;
        const h = state.periodData.hotel;
        const s = state.periodData.summary;
        openModal(`Confirmar envío oficial a Compras — ${h.name} (${p.label})`, `
            <div class="tp-alert tp-alert-warning">
                <div>
                    <i class="fa-solid fa-triangle-exclamation"></i>
                    Al confirmar el envío oficial a Compras para <strong>${esc(h.name)} — ${esc(p.label)}</strong>:
                    <ul style="margin:8px 0 0 18px; line-height:1.5;">
                        <li>Se generará y conservará el Excel oficial exclusivo de <strong>${esc(h.name)}</strong> (${s.total_items} artículos / ${s.units_requested} unidades) con su logo oficial.</li>
                        <li>Se registrará la fecha de envío y el usuario responsable (<strong>${esc(CTX.username)}</strong>).</li>
                        <li>El período de esta propiedad cambiará a <strong>Enviado a Compras</strong> y quedará congelado sin afectar a otros hoteles.</li>
                    </ul>
                </div>
            </div>
            <div class="tp-form-footer">
                <button type="button" class="btn-tp-outline" id="tp-send-cancel">Cancelar</button>
                <button type="button" class="btn-tp-dark" id="tp-send-confirm">
                    <i class="fa-solid fa-paper-plane"></i> Confirmar y Enviar a Compras
                </button>
            </div>
        `, "580px");

        $("#tp-send-cancel")?.addEventListener("click", closeModal);
        $("#tp-send-confirm")?.addEventListener("click", async () => {
            const btn = $("#tp-send-confirm");
            btn.disabled = true;
            try {
                const res = await apiFetch(
                    `/api/purchases/periods/${state.selectedYear}/${state.selectedMonth}/send-to-purchasing`,
                    {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ hotel_id: state.selectedHotelId })
                    }
                );
                closeModal();
                notify(res.message || "Período enviado a Compras.", "success");
                if (res.official_export && res.official_export.download_url) {
                    window.location.href = res.official_export.download_url;
                }
                await loadYearPeriods(state.selectedHotelId, state.selectedYear);
                await renderMonthlyView();
            } catch (err) {
                notify(err.message, "error");
                btn.disabled = false;
            }
        });
    }

    async function handlePeriodStage(targetStatus) {
        if (!confirm(`¿Marcar los artículos pendientes de este hotel y mes como "${targetStatus}"?`)) return;
        try {
            const res = await apiFetch(
                `/api/purchases/periods/${state.selectedYear}/${state.selectedMonth}/stage`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ hotel_id: state.selectedHotelId, status: targetStatus })
                }
            );
            notify(`${res.updated_count} artículo(s) actualizados a "${targetStatus}".`, "success");
            await loadYearPeriods(state.selectedHotelId, state.selectedYear);
            await renderMonthlyView();
        } catch (err) {
            notify(err.message, "error");
        }
    }

    function openReopenPeriodModal(hotelId, year, month, onDone) {
        const hObj = (state.context.hotels || []).find(x => String(x.id) === String(hotelId));
        openModal(`Reabrir período — ${hObj ? hObj.name + " / " : ""}${MONTH_NAMES[month]} ${year}`, `
            <form id="tp-reopen-form">
                <p style="font-size:0.84rem; color:var(--tp-muted); margin-bottom:12px;">
                    La reapertura administrativa aplica exclusivamente al hotel y período seleccionados y queda registrada en auditoría.
                </p>
                <div class="tp-form-group">
                    <label class="tp-form-label">Motivo de la reapertura *</label>
                    <textarea class="tp-textarea" id="f-reopen-reason" rows="3" required placeholder="Indica la razón de la reapertura o corrección autorizada..."></textarea>
                </div>
                <div class="tp-form-footer">
                    <button type="button" class="btn-tp-outline" id="tp-reopen-cancel">Cancelar</button>
                    <button type="submit" class="btn-tp-warning"><i class="fa-solid fa-unlock"></i> Autorizar Reapertura</button>
                </div>
            </form>
        `, "520px");
        $("#tp-reopen-cancel")?.addEventListener("click", closeModal);
        $("#tp-reopen-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            const reason = $("#f-reopen-reason").value.trim();
            if (!reason) return notify("Debes indicar un motivo.", "error");
            try {
                await apiFetch(`/api/purchases/periods/${year}/${month}/reopen`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ hotel_id: hotelId, reason })
                });
                closeModal();
                notify("Período reabierto temporalmente.", "success");
                await loadYearPeriods(hotelId, year);
                await onDone();
            } catch (err) {
                notify(err.message, "error");
            }
        });
    }

    async function handleCloseReopenedPeriod(hotelId, year, month, onDone) {
        try {
            await apiFetch(`/api/purchases/periods/${year}/${month}/close`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ hotel_id: hotelId })
            });
            notify("Período cerrado nuevamente.", "success");
            await loadYearPeriods(hotelId, year);
            await onDone();
        } catch (err) {
            notify(err.message, "error");
        }
    }

    // =========================================================================
    // MODALES DE APROBACIÓN, RECEPCIÓN Y DETALLE
    // =========================================================================
    function openApprovalModal(item, onDone) {
        const defaultQty = item.quantity_approved !== null ? item.quantity_approved : item.quantity_requested;
        const defaultProv = item.quoted_provider || item.recommended_provider || "";
        const defaultDate = item.approval_date || todayISO();

        openModal(`Aprobación — ${item.item_code} (${item.hotel_name})`, `
            <div class="tp-card tp-card-tight" style="background:var(--tp-surface-alt); margin-bottom:14px;">
                <div style="font-weight:800; margin-bottom:4px;">${esc(item.description)}</div>
                <div style="font-size:0.8rem; color:var(--tp-muted);">
                    Hotel: <strong>${esc(item.hotel_name)}</strong> | Uso: ${esc(item.usage)} | Solicitó: <strong>${esc(item.requested_by_name)}</strong>
                </div>
                <div style="display:flex; gap:16px; margin-top:8px; font-size:0.84rem; flex-wrap:wrap;">
                    <span>Solicitado: <strong style="color:#2563EB;">${item.quantity_requested}</strong></span>
                    <span>Aprobado: <strong id="appr-live-approved" style="color:#16A34A;">${defaultQty}</strong></span>
                    <span>No aprobado: <strong id="appr-live-rejected" style="color:#DC2626;">${item.quantity_requested - defaultQty}</strong></span>
                    <span id="appr-live-badge"></span>
                </div>
            </div>
            <form id="tp-approval-form">
                <div class="tp-form-grid">
                    <div class="tp-form-group full">
                        <label class="tp-form-label">PROVEEDOR COTIZADO *</label>
                        <input type="text" class="tp-input" id="f-appr-prov" list="tp-appr-providers-dl" required value="${esc(defaultProv)}">
                        ${buildProviderDatalist("tp-appr-providers-dl")}
                    </div>
                    <div class="tp-form-group">
                        <label class="tp-form-label">CANTIDAD APROBADA * (0 a ${item.quantity_requested})</label>
                        <input type="number" class="tp-input" id="f-appr-qty" min="0" max="${item.quantity_requested}" step="1" required value="${defaultQty}">
                    </div>
                    <div class="tp-form-group">
                        <label class="tp-form-label">FECHA DE APROBACIÓN *</label>
                        <input type="date" class="tp-input" id="f-appr-date" required value="${esc(defaultDate)}">
                    </div>
                    <div class="tp-form-group full">
                        <label class="tp-form-label">OBSERVACIÓN</label>
                        <textarea class="tp-textarea" id="f-appr-obs" rows="2">${esc(item.approval_observation || "")}</textarea>
                    </div>
                </div>
                <div class="tp-form-footer">
                    <button type="button" class="btn-tp-outline" id="tp-appr-cancel">Cancelar</button>
                    <button type="submit" class="btn-tp-success" id="tp-appr-save"><i class="fa-solid fa-check-double"></i> Guardar Aprobación</button>
                </div>
            </form>
        `, "620px");

        function updateLiveCalc() {
            const val = parseInt($("#f-appr-qty").value, 10);
            const qty = Number.isNaN(val) ? 0 : Math.max(0, Math.min(item.quantity_requested, val));
            $("#appr-live-approved").textContent = qty;
            $("#appr-live-rejected").textContent = item.quantity_requested - qty;
            let st = "Aprobado";
            if (qty === 0) st = "No aprobado";
            else if (qty < item.quantity_requested) st = "Aprobado parcialmente";
            $("#appr-live-badge").innerHTML = renderStatusBadge(st);
        }
        updateLiveCalc();
        $("#f-appr-qty")?.addEventListener("input", updateLiveCalc);
        $("#tp-appr-cancel")?.addEventListener("click", closeModal);

        $("#tp-approval-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            const btn = $("#tp-appr-save");
            btn.disabled = true;
            try {
                await apiFetch(`/api/purchases/items/${item.id}/approve`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        quoted_provider: $("#f-appr-prov").value.trim(),
                        quantity_approved: parseInt($("#f-appr-qty").value, 10),
                        approval_date: $("#f-appr-date").value,
                        observation: $("#f-appr-obs").value.trim()
                    })
                });
                closeModal();
                notify("Aprobación registrada correctamente.", "success");
                await onDone();
            } catch (err) {
                notify(err.message, "error");
                btn.disabled = false;
            }
        });
    }

    async function openReceptionModal(item, onDone) {
        let prevReceptions = [];
        try {
            const rdata = await apiFetch(`/api/purchases/items/${item.id}/receptions`);
            prevReceptions = rdata.receptions || [];
            item = rdata.item || item;
        } catch (e) {}

        const prevHtml = prevReceptions.length
            ? `
                <div style="margin-top:14px; border-top:1px solid var(--tp-border); padding-top:12px;">
                    <div style="font-size:0.78rem; font-weight:700; margin-bottom:6px; color:var(--tp-muted);">RECEPCIONES PREVIAS (${prevReceptions.length})</div>
                    <div class="tp-mini-list">
                        ${prevReceptions.map((r, i) => `
                            <div class="tp-mini-item">
                                <div>
                                    <strong>#${i + 1} • ${esc(formatDateShort(r.reception_date))}</strong> — Recibido por <strong>${esc(r.received_by)}</strong>
                                    ${r.observation ? `<div style="font-size:0.75rem; color:var(--tp-muted);">${esc(r.observation)}</div>` : ""}
                                </div>
                                <span class="tp-badge tp-st-approved">+${r.quantity_received} und.</span>
                            </div>
                        `).join("")}
                    </div>
                </div>
            `
            : "";

        openModal(`Registrar Recepción — ${item.item_code} (${item.hotel_name})`, `
            <div class="tp-card tp-card-tight" style="background:var(--tp-surface-alt); margin-bottom:14px;">
                <div style="font-weight:800; margin-bottom:4px;">${esc(item.description)}</div>
                <div style="font-size:0.8rem; color:var(--tp-muted);">Hotel: <strong>${esc(item.hotel_name)}</strong> | Proveedor cotizado: <strong>${esc(item.quoted_provider || "—")}</strong></div>
                <div style="display:flex; gap:16px; margin-top:8px; font-size:0.84rem; flex-wrap:wrap;">
                    <span>Aprobado: <strong style="color:#16A34A;">${item.quantity_approved}</strong></span>
                    <span>Recibido: <strong style="color:#2563EB;">${item.quantity_received}</strong></span>
                    <span>Pendiente: <strong style="color:#D97706;">${item.quantity_pending}</strong></span>
                    <span>${renderStatusBadge(item.status)}</span>
                </div>
            </div>
            <form id="tp-reception-form">
                <div class="tp-form-grid">
                    <div class="tp-form-group">
                        <label class="tp-form-label">FECHA DE RECEPCIÓN *</label>
                        <input type="date" class="tp-input" id="f-rec-date" required value="${esc(todayISO())}">
                    </div>
                    <div class="tp-form-group">
                        <label class="tp-form-label">CANTIDAD RECIBIDA * (máx. ${item.quantity_pending})</label>
                        <input type="number" class="tp-input" id="f-rec-qty" min="1" max="${item.quantity_pending}" step="1" required value="${item.quantity_pending}">
                    </div>
                    <div class="tp-form-group full">
                        <label class="tp-form-label">RECIBIDO POR *</label>
                        <input type="text" class="tp-input" id="f-rec-by" required value="${esc(CTX.username)}">
                    </div>
                    <div class="tp-form-group full">
                        <label class="tp-form-label">OBSERVACIÓN</label>
                        <textarea class="tp-textarea" id="f-rec-obs" rows="2"></textarea>
                    </div>
                </div>
                <div class="tp-form-footer">
                    <button type="button" class="btn-tp-outline" id="tp-rec-cancel">Cancelar</button>
                    <button type="submit" class="btn-tp-primary" id="tp-rec-save"><i class="fa-solid fa-box-open"></i> Registrar Recepción</button>
                </div>
            </form>
            ${prevHtml}
        `, "640px");

        $("#tp-rec-cancel")?.addEventListener("click", closeModal);
        $("#tp-reception-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            const qty = parseInt($("#f-rec-qty").value, 10);
            if (!qty || qty <= 0 || qty > item.quantity_pending) {
                return notify(`Cantidad inválida (debe estar entre 1 y ${item.quantity_pending}).`, "error");
            }
            const btn = $("#tp-rec-save");
            btn.disabled = true;
            try {
                await apiFetch(`/api/purchases/items/${item.id}/receptions`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        reception_date: $("#f-rec-date").value,
                        received_by: $("#f-rec-by").value.trim(),
                        quantity_received: qty,
                        observation: $("#f-rec-obs").value.trim()
                    })
                });
                closeModal();
                notify("Recepción registrada correctamente.", "success");
                await onDone();
            } catch (err) {
                notify(err.message, "error");
                btn.disabled = false;
            }
        });
    }

    async function openItemDetailModal(itemId) {
        try {
            const data = await apiFetch(`/api/purchases/items/${itemId}`);
            const it = data.item;
            const hist = data.history || [];

            const apprHtml = (it.approvals && it.approvals.length)
                ? it.approvals.map(a => `
                    <div class="tp-mini-item">
                        <div>
                            <strong>${esc(formatDateShort(a.approval_date))}</strong> • Proveedor: <strong>${esc(a.quoted_provider)}</strong>
                            <div style="font-size:0.76rem; color:var(--tp-muted);">Solicitado: ${a.quantity_requested} | Aprobado: ${a.quantity_approved} | No aprobado: ${a.quantity_not_approved} • Por: ${esc(a.approved_by_name)}</div>
                            ${a.observation ? `<div style="font-size:0.76rem;">Obs: ${esc(a.observation)}</div>` : ""}
                        </div>
                        ${renderStatusBadge(a.status)}
                    </div>
                `).join("")
                : `<div style="font-size:0.8rem; color:var(--tp-muted);">Sin aprobaciones registradas.</div>`;

            const recHtml = (it.receptions && it.receptions.length)
                ? it.receptions.map((r, i) => `
                    <div class="tp-mini-item">
                        <div>
                            <strong>Entrega #${i + 1} (${esc(formatDateShort(r.reception_date))})</strong> • Recibido por: <strong>${esc(r.received_by)}</strong>
                            <div style="font-size:0.75rem; color:var(--tp-muted);">Registrado por: ${esc(r.recorded_by_name)}</div>
                            ${r.observation ? `<div style="font-size:0.76rem;">Obs: ${esc(r.observation)}</div>` : ""}
                        </div>
                        <span class="tp-badge tp-st-approved">+${r.quantity_received} und.</span>
                    </div>
                `).join("")
                : `<div style="font-size:0.8rem; color:var(--tp-muted);">Sin recepciones registradas.</div>`;

            const logHtml = hist.map(l => `
                <div class="tp-mini-item">
                    <div>
                        <strong>${esc(l.action)}</strong> — ${esc(l.details)}
                        <div style="font-size:0.72rem; color:var(--tp-muted);">${esc(formatDateTime(l.created_at))} • ${esc(l.actor_name)}</div>
                    </div>
                </div>
            `).join("");

            openModal(`Expediente — ${it.item_code} (${it.hotel_name} • ${it.period_label})`, `
                <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:14px; flex-wrap:wrap; margin-bottom:14px;">
                    <div style="flex:1;">
                        <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-bottom:6px;">
                            ${renderStatusBadge(it.status)}
                            <span class="tp-badge tp-st-closed"><i class="fa-solid fa-hotel"></i> ${esc(it.hotel_name)}</span>
                        </div>
                        <h4 style="margin:0 0 6px; font-size:1.05rem;">${esc(it.description)}</h4>
                        <div style="font-size:0.83rem; color:var(--tp-muted);"><strong>Uso:</strong> ${esc(it.usage)}</div>
                        ${it.observation ? `<div style="font-size:0.83rem; color:var(--tp-muted); margin-top:4px;"><strong>Observación:</strong> ${esc(it.observation)}</div>` : ""}
                        ${it.reference_url ? `<div style="margin-top:6px;"><a href="${esc(it.reference_url)}" target="_blank" rel="noopener noreferrer" class="tp-ref-link"><i class="fa-solid fa-link"></i> CLICK REFERENCIA</a></div>` : ""}
                    </div>
                    ${it.has_photo ? `<img src="${esc(it.photo_url)}" style="width:96px; height:96px; object-fit:cover; border-radius:10px; border:1px solid var(--tp-border); cursor:pointer;" onclick="document.getElementById('tp-lightbox-img').src='${esc(it.photo_url)}'; document.getElementById('tp-lightbox-caption').textContent='${esc(it.description)}'; document.getElementById('tp-photo-lightbox').classList.add('active');">` : ""}
                </div>
                <div class="tp-kpi-grid" style="grid-template-columns:repeat(4, 1fr); margin-bottom:14px;">
                    <div class="tp-kpi-card kpi-blue"><span class="tp-kpi-label">Solicitado</span><span class="tp-kpi-value">${it.quantity_requested}</span></div>
                    <div class="tp-kpi-card kpi-green"><span class="tp-kpi-label">Aprobado</span><span class="tp-kpi-value">${it.quantity_approved ?? "—"}</span></div>
                    <div class="tp-kpi-card kpi-indigo"><span class="tp-kpi-label">Recibido</span><span class="tp-kpi-value">${it.quantity_received}</span></div>
                    <div class="tp-kpi-card kpi-amber"><span class="tp-kpi-label">Pendiente</span><span class="tp-kpi-value">${it.quantity_pending}</span></div>
                </div>
                <h5 style="margin:12px 0 6px; font-size:0.8rem; text-transform:uppercase; color:var(--tp-muted);">Historial de Aprobaciones</h5>
                <div class="tp-mini-list">${apprHtml}</div>
                <h5 style="margin:14px 0 6px; font-size:0.8rem; text-transform:uppercase; color:var(--tp-muted);">Recepciones Registradas</h5>
                <div class="tp-mini-list">${recHtml}</div>
                <h5 style="margin:14px 0 6px; font-size:0.8rem; text-transform:uppercase; color:var(--tp-muted);">Bitácora de Movimientos</h5>
                <div class="tp-mini-list" style="max-height:190px; overflow-y:auto;">${logHtml || '<span style="font-size:0.8rem;color:var(--tp-muted);">Sin registros.</span>'}</div>
            `, "780px");
        } catch (err) {
            notify(err.message, "error");
        }
    }

    // =========================================================================
    // SECCIÓN 2: DASHBOARD (/purchases/dashboard)
    // =========================================================================
    async function renderDashboardView() {
        const root = $("#tp-main-root");
        const hotels = (state.context && state.context.hotels) || [];
        if (!CTX.isAdmin && !hotels.length) return renderNoHotelAssignedState();

        const hidParam = state.selectedHotelId || (CTX.isAdmin ? "all" : (hotels[0] && hotels[0].id));
        const data = await apiFetch(`/api/purchases/dashboard?year=${state.selectedYear}&hotel_id=${hidParam}`);
        const k = data.kpis;
        const cp = data.current_period;
        const ph = data.phase;
        const years = (state.context && state.context.available_years) || [state.selectedYear];
        const targetHotelForLink = (hidParam && hidParam !== "all") ? hidParam : (hotels[0] ? hotels[0].id : "");

        updateSidebarPhase();

        root.innerHTML = `
            <div class="tp-card">
                <div class="tp-period-header" style="margin-bottom:0;">
                    <div class="tp-period-title-block">
                        <h2>
                            <span>Dashboard TEC-PURCHASES ${data.year} — ${esc(data.hotel.name)}</span>
                            ${renderPeriodBadge(cp.status, `${cp.label}: ${cp.status_label}`)}
                        </h2>
                        <div class="tp-period-meta-line">
                            <span><i class="fa-regular fa-clock"></i> Fase actual: <strong>${esc(ph.phase_label)}</strong></span>
                            <span><i class="fa-solid fa-calendar-day"></i> Próxima fecha: <strong>${esc(ph.next_important_label)}</strong> (${ph.days_remaining} día(s) restantes)</span>
                        </div>
                    </div>
                    <div class="tp-actions-toolbar">
                        <select class="tp-year-select" id="tp-dash-hotel" style="min-width:200px;">
                            ${CTX.isAdmin ? `<option value="all" ${String(hidParam) === "all" ? "selected" : ""}>Todos los hoteles</option>` : ""}
                            ${hotels.map(h => `<option value="${h.id}" ${String(hidParam) === String(h.id) ? "selected" : ""}>${esc(h.name)}</option>`).join("")}
                        </select>
                        <select class="tp-year-select" id="tp-dash-year">
                            ${years.map(y => `<option value="${y}" ${y === data.year ? "selected" : ""}>Año ${y}</option>`).join("")}
                        </select>
                        <a href="/purchases/monthly?hotel_id=${targetHotelForLink}&year=${ph.current_year}&month=${ph.current_month}" class="btn-tp-primary">
                            <i class="fa-solid fa-table-cells"></i> Ir a ${esc(ph.current_month_label)}
                        </a>
                    </div>
                </div>
            </div>

            <div class="tp-kpi-grid tp-kpi-grid-7">
                <div class="tp-kpi-card"><span class="tp-kpi-label">Períodos c/ Pedidos</span><span class="tp-kpi-value">${k.total_periods_with_orders}</span></div>
                <div class="tp-kpi-card"><span class="tp-kpi-label">Artículos Solicitados</span><span class="tp-kpi-value">${k.total_items}</span></div>
                <div class="tp-kpi-card kpi-blue"><span class="tp-kpi-label">Und. Solicitadas</span><span class="tp-kpi-value">${k.units_requested}</span></div>
                <div class="tp-kpi-card kpi-green"><span class="tp-kpi-label">Und. Aprobadas</span><span class="tp-kpi-value">${k.units_approved}</span></div>
                <div class="tp-kpi-card kpi-indigo"><span class="tp-kpi-label">Und. Recibidas</span><span class="tp-kpi-value">${k.units_received}</span></div>
                <div class="tp-kpi-card kpi-amber"><span class="tp-kpi-label">Pend. de Recibir</span><span class="tp-kpi-value">${k.units_pending}</span></div>
                <div class="tp-kpi-card kpi-red"><span class="tp-kpi-label">Art. No Aprobados</span><span class="tp-kpi-value">${k.items_not_approved}</span></div>
            </div>

            <div class="tp-card">
                <h3 style="margin:0 0 12px; font-size:1rem; font-weight:800;">
                    <i class="fa-regular fa-calendar-check" style="color:var(--tp-primary);"></i> Panorama Mensual ${data.year} (${esc(data.hotel.name)})
                </h3>
                <div class="tp-excel-table-wrap">
                    <table class="tp-excel-table" style="min-width:860px;">
                        <thead>
                            <tr>
                                <th>MES</th>
                                <th>ESTADO DEL PERÍODO</th>
                                <th style="text-align:center;">ARTÍCULOS</th>
                                <th style="text-align:center;">SOLICITADO</th>
                                <th style="text-align:center;">APROBADO</th>
                                <th style="text-align:center;">RECIBIDO</th>
                                <th style="text-align:center;">PENDIENTE</th>
                                <th style="text-align:center;">NO APROBADOS</th>
                                <th style="text-align:center;">ACCIÓN</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${data.monthly_breakdown.map(m => `
                                <tr style="${m.is_current ? "background:var(--tp-primary-soft);" : ""}">
                                    <td><strong>${esc(m.month_name)} ${m.year}</strong> ${m.is_current ? `<span class="tp-badge tp-st-open" style="margin-left:6px;">Mes actual</span>` : ""}</td>
                                    <td>${renderPeriodBadge(m.status, m.status_label)}</td>
                                    <td style="text-align:center; font-weight:700;">${m.total_items}</td>
                                    <td style="text-align:center;">${m.units_requested}</td>
                                    <td style="text-align:center; color:#16A34A; font-weight:700;">${m.units_approved}</td>
                                    <td style="text-align:center; color:#2563EB; font-weight:700;">${m.units_received}</td>
                                    <td style="text-align:center; color:#D97706; font-weight:700;">${m.units_pending}</td>
                                    <td style="text-align:center; color:#DC2626; font-weight:700;">${m.items_not_approved}</td>
                                    <td style="text-align:center;">
                                        <a href="/purchases/monthly?hotel_id=${targetHotelForLink}&year=${m.year}&month=${m.month}" class="btn-tp-outline btn-tp-sm">Abrir mes</a>
                                    </td>
                                </tr>
                            `).join("")}
                        </tbody>
                    </table>
                </div>
            </div>

            <div class="tp-dash-grid-3">
                <div class="tp-card">
                    <h4 style="margin:0 0 10px; font-size:0.92rem; font-weight:800;"><i class="fa-solid fa-cart-plus" style="color:#2563EB;"></i> Últimos pedidos registrados</h4>
                    <div class="tp-mini-list">
                        ${data.recent_items.length ? data.recent_items.map(it => `
                            <div class="tp-mini-item">
                                <div>
                                    <strong>${esc(it.description)}</strong>
                                    <div style="font-size:0.74rem; color:var(--tp-muted);">${esc(it.hotel_name)} • ${esc(it.period_label)} • ${it.quantity_requested} und.</div>
                                </div>
                                ${renderStatusBadge(it.status)}
                            </div>
                        `).join("") : `<div style="font-size:0.82rem; color:var(--tp-muted);">Sin pedidos en ${data.year}.</div>`}
                    </div>
                </div>
                <div class="tp-card">
                    <h4 style="margin:0 0 10px; font-size:0.92rem; font-weight:800;"><i class="fa-solid fa-clipboard-check" style="color:#16A34A;"></i> Últimas aprobaciones</h4>
                    <div class="tp-mini-list">
                        ${data.recent_approvals.length ? data.recent_approvals.map(a => `
                            <div class="tp-mini-item">
                                <div>
                                    <strong>${esc(a.item_description)}</strong>
                                    <div style="font-size:0.74rem; color:var(--tp-muted);">${esc(a.hotel_name)} • ${esc(formatDateShort(a.approval_date))} • Apr: ${a.quantity_approved}/${a.quantity_requested}</div>
                                </div>
                                ${renderStatusBadge(a.status)}
                            </div>
                        `).join("") : `<div style="font-size:0.82rem; color:var(--tp-muted);">Sin aprobaciones en ${data.year}.</div>`}
                    </div>
                </div>
                <div class="tp-card">
                    <h4 style="margin:0 0 10px; font-size:0.92rem; font-weight:800;"><i class="fa-solid fa-boxes-packing" style="color:#4F46E5;"></i> Últimas recepciones</h4>
                    <div class="tp-mini-list">
                        ${data.recent_receptions.length ? data.recent_receptions.map(r => `
                            <div class="tp-mini-item">
                                <div>
                                    <strong>${esc(r.item_description)}</strong>
                                    <div style="font-size:0.74rem; color:var(--tp-muted);">${esc(r.hotel_name)} • ${esc(formatDateShort(r.reception_date))} • ${esc(r.received_by)}</div>
                                </div>
                                <span class="tp-badge tp-st-approved">+${r.quantity_received} und.</span>
                            </div>
                        `).join("") : `<div style="font-size:0.82rem; color:var(--tp-muted);">Sin recepciones en ${data.year}.</div>`}
                    </div>
                </div>
            </div>
        `;

        $("#tp-dash-hotel")?.addEventListener("change", async (e) => {
            state.selectedHotelId = e.target.value === "all" ? "all" : parseInt(e.target.value, 10);
            syncUrlParams();
            await renderDashboardView();
        });
        $("#tp-dash-year")?.addEventListener("change", async (e) => {
            state.selectedYear = parseInt(e.target.value, 10);
            syncUrlParams();
            await renderDashboardView();
        });
    }

    // =========================================================================
    // SECCIÓN 3: APROBACIONES (/purchases/approvals)
    // =========================================================================
    async function renderApprovalsView() {
        const root = $("#tp-main-root");
        if (!state.selectedHotelId || state.selectedHotelId === "all") return renderNoHotelAssignedState();

        const data = await apiFetch(
            `/api/purchases/periods/${state.selectedYear}/${state.selectedMonth}?hotel_id=${state.selectedHotelId}`
        );
        state.periodData = data;
        const p = data.period;
        const h = data.hotel;
        const isAdmin = !!CTX.isAdmin;

        const items = (data.items || []).filter(it => {
            const f = state.filters.approvalFilter;
            if (f === "pending") return it.quantity_approved === null;
            if (f === "approved") return it.quantity_approved !== null && it.quantity_approved === it.quantity_requested;
            if (f === "partial") return it.quantity_approved !== null && it.quantity_approved > 0 && it.quantity_approved < it.quantity_requested;
            if (f === "rejected") return it.quantity_approved === 0;
            return true;
        });

        root.innerHTML = `
            ${renderHotelYearMonthBar()}
            <div class="tp-card">
                <div class="tp-period-header">
                    <div class="tp-period-title-block">
                        <h2>Aprobaciones — ${esc(h.name)} (${esc(p.label)}) ${renderPeriodBadge(p.status, p.status_label)}</h2>
                        <div class="tp-period-meta-line">
                            <span>Registra proveedor cotizado, cantidad aprobada y fecha de aprobación por artículo.</span>
                        </div>
                    </div>
                    <div class="tp-actions-toolbar">
                        <select class="tp-select" id="tp-appr-filter" style="width:auto; min-width:210px;">
                            <option value="all" ${state.filters.approvalFilter === "all" ? "selected" : ""}>Todos (${data.items.length})</option>
                            <option value="pending" ${state.filters.approvalFilter === "pending" ? "selected" : ""}>Pendientes de aprobación</option>
                            <option value="approved" ${state.filters.approvalFilter === "approved" ? "selected" : ""}>Aprobados completos</option>
                            <option value="partial" ${state.filters.approvalFilter === "partial" ? "selected" : ""}>Aprobados parcialmente</option>
                            <option value="rejected" ${state.filters.approvalFilter === "rejected" ? "selected" : ""}>No aprobados</option>
                        </select>
                    </div>
                </div>

                <div class="tp-excel-table-wrap">
                    <table class="tp-excel-table" style="min-width:1050px;">
                        <thead>
                            <tr>
                                <th>ESTADO</th>
                                <th>ARTÍCULO / USO</th>
                                <th style="text-align:center;">SOLICITADO</th>
                                <th style="text-align:center;">APROBADO</th>
                                <th style="text-align:center;">NO APROBADO</th>
                                <th>PROV. RECOMENDADO</th>
                                <th>PROV. COTIZADO</th>
                                <th>FECHA APROBACIÓN</th>
                                <th>OBSERVACIÓN APROB.</th>
                                <th style="text-align:center;">ACCIÓN</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${items.length ? items.map(it => `
                                <tr>
                                    <td>${renderStatusBadge(it.status)}</td>
                                    <td>
                                        <div style="font-weight:700;">${esc(it.description)}</div>
                                        <div style="font-size:0.75rem; color:var(--tp-muted);">${esc(it.usage)} • Solicitó: ${esc(it.requested_by_name)}</div>
                                    </td>
                                    <td style="text-align:center; font-weight:800;">${it.quantity_requested}</td>
                                    <td style="text-align:center; font-weight:800; color:#16A34A;">${it.quantity_approved !== null ? it.quantity_approved : "—"}</td>
                                    <td style="text-align:center; font-weight:800; color:#DC2626;">${it.quantity_approved !== null ? it.quantity_not_approved : "—"}</td>
                                    <td>${esc(it.recommended_provider || "—")}</td>
                                    <td><strong>${esc(it.quoted_provider || "—")}</strong></td>
                                    <td>${esc(formatDateShort(it.approval_date))}</td>
                                    <td style="max-width:200px;">${esc(it.approval_observation || "—")}</td>
                                    <td style="text-align:center;">
                                        ${isAdmin
                                            ? `<button type="button" class="btn-tp-success btn-tp-sm" data-tp-appr-btn="${it.id}"><i class="fa-solid fa-clipboard-check"></i> ${it.quantity_approved !== null ? "Editar" : "Aprobar"}</button>`
                                            : `<button type="button" class="btn-tp-outline btn-tp-sm" data-tp-det-btn="${it.id}">Ver</button>`}
                                    </td>
                                </tr>
                            `).join("") : `<tr><td colspan="10"><div class="tp-empty-box"><i class="fa-solid fa-clipboard-check"></i><div>No hay artículos en esta vista para ${esc(h.name)} (${esc(p.label)}).</div></div></td></tr>`}
                        </tbody>
                    </table>
                </div>
            </div>
        `;

        bindHotelYearMonthBar(renderApprovalsView);
        $("#tp-appr-filter")?.addEventListener("change", (e) => {
            state.filters.approvalFilter = e.target.value;
            renderApprovalsView();
        });
        $$("[data-tp-appr-btn]").forEach(btn => {
            btn.addEventListener("click", () => {
                const it = state.periodData.items.find(x => x.id === parseInt(btn.dataset.tpApprBtn, 10));
                if (it) openApprovalModal(it, renderApprovalsView);
            });
        });
        $$("[data-tp-det-btn]").forEach(btn => {
            btn.addEventListener("click", () => openItemDetailModal(parseInt(btn.dataset.tpDetBtn, 10)));
        });
    }

    // =========================================================================
    // SECCIÓN 4: RECEPCIONES (/purchases/receptions)
    // =========================================================================
    async function renderReceptionsView() {
        const root = $("#tp-main-root");
        if (!state.selectedHotelId || state.selectedHotelId === "all") return renderNoHotelAssignedState();

        const data = await apiFetch(
            `/api/purchases/periods/${state.selectedYear}/${state.selectedMonth}?hotel_id=${state.selectedHotelId}`
        );
        state.periodData = data;
        const p = data.period;
        const h = data.hotel;
        const isAdmin = !!CTX.isAdmin;

        const approvedItems = (data.items || []).filter(it => it.quantity_approved !== null && it.quantity_approved > 0);
        const items = approvedItems.filter(it => {
            if (state.filters.receptionFilter === "pending") return it.quantity_pending > 0;
            if (state.filters.receptionFilter === "complete") return it.quantity_pending === 0;
            return true;
        });

        root.innerHTML = `
            ${renderHotelYearMonthBar()}
            <div class="tp-card">
                <div class="tp-period-header">
                    <div class="tp-period-title-block">
                        <h2>Recepciones — ${esc(h.name)} (${esc(p.label)}) ${renderPeriodBadge(p.status, p.status_label)}</h2>
                        <div class="tp-period-meta-line">
                            <span>Registra entregas parciales o totales para este hotel. Cada entrega queda registrada de forma independiente.</span>
                        </div>
                    </div>
                    <div class="tp-actions-toolbar">
                        <select class="tp-select" id="tp-rec-filter" style="width:auto; min-width:220px;">
                            <option value="pending" ${state.filters.receptionFilter === "pending" ? "selected" : ""}>Con unidades pendientes</option>
                            <option value="complete" ${state.filters.receptionFilter === "complete" ? "selected" : ""}>Recibidos completos</option>
                            <option value="all" ${state.filters.receptionFilter === "all" ? "selected" : ""}>Todos los aprobados (${approvedItems.length})</option>
                        </select>
                    </div>
                </div>

                <div class="tp-excel-table-wrap">
                    <table class="tp-excel-table" style="min-width:1000px;">
                        <thead>
                            <tr>
                                <th>ESTADO</th>
                                <th>ARTÍCULO</th>
                                <th>PROVEEDOR COTIZADO</th>
                                <th style="text-align:center;">SOLICITADO</th>
                                <th style="text-align:center;">APROBADO</th>
                                <th style="text-align:center;">TOTAL RECIBIDO</th>
                                <th style="text-align:center;">PENDIENTE</th>
                                <th>SOLICITADO POR</th>
                                <th style="text-align:center;">ACCIONES</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${items.length ? items.map(it => `
                                <tr>
                                    <td>${renderStatusBadge(it.status)}</td>
                                    <td>
                                        <div style="font-weight:700;">${esc(it.description)}</div>
                                        <div style="font-size:0.74rem; color:var(--tp-muted);">${esc(it.item_code)} • Aprobado: ${esc(formatDateShort(it.approval_date))}</div>
                                    </td>
                                    <td><strong>${esc(it.quoted_provider || "—")}</strong></td>
                                    <td style="text-align:center;">${it.quantity_requested}</td>
                                    <td style="text-align:center; font-weight:800; color:#16A34A;">${it.quantity_approved}</td>
                                    <td style="text-align:center; font-weight:800; color:#2563EB;">${it.quantity_received}</td>
                                    <td style="text-align:center; font-weight:800; color:${it.quantity_pending > 0 ? "#D97706" : "#16A34A"};">${it.quantity_pending}</td>
                                    <td>${esc(it.requested_by_name)}</td>
                                    <td style="text-align:center;">
                                        <div class="tp-row-actions">
                                            ${isAdmin && it.quantity_pending > 0 ? `<button type="button" class="btn-tp-primary btn-tp-sm" data-tp-rec-btn="${it.id}"><i class="fa-solid fa-box-open"></i> REGISTRAR RECEPCIÓN</button>` : ""}
                                            <button type="button" class="btn-tp-outline btn-tp-sm" data-tp-rec-det="${it.id}"><i class="fa-solid fa-list"></i> Entregas</button>
                                        </div>
                                    </td>
                                </tr>
                            `).join("") : `<tr><td colspan="9"><div class="tp-empty-box"><i class="fa-solid fa-boxes-packing"></i><div>No hay artículos aprobados en esta vista para ${esc(h.name)} (${esc(p.label)}).</div></div></td></tr>`}
                        </tbody>
                    </table>
                </div>
            </div>
        `;

        bindHotelYearMonthBar(renderReceptionsView);
        $("#tp-rec-filter")?.addEventListener("change", (e) => {
            state.filters.receptionFilter = e.target.value;
            renderReceptionsView();
        });
        $$("[data-tp-rec-btn]").forEach(btn => {
            btn.addEventListener("click", () => {
                const it = state.periodData.items.find(x => x.id === parseInt(btn.dataset.tpRecBtn, 10));
                if (it) openReceptionModal(it, renderReceptionsView);
            });
        });
        $$("[data-tp-rec-det]").forEach(btn => {
            btn.addEventListener("click", () => openItemDetailModal(parseInt(btn.dataset.tpRecDet, 10)));
        });
    }

    // =========================================================================
    // SECCIÓN 5: HISTORIAL Y AUDITORÍA (/purchases/history)
    // =========================================================================
    async function renderHistoryView() {
        const root = $("#tp-main-root");
        const hotels = (state.context && state.context.hotels) || [];
        if (!CTX.isAdmin && !hotels.length) return renderNoHotelAssignedState();

        const params = new URLSearchParams();
        if (state.selectedHotelId) params.set("hotel_id", state.selectedHotelId);
        if (state.selectedYear) params.set("year", state.selectedYear);
        if (state.filters.historyMonth) params.set("month", state.filters.historyMonth);
        if (state.filters.search) params.set("search", state.filters.search);
        if (state.filters.requested_by) params.set("requested_by", state.filters.requested_by);
        if (state.filters.historyProvider) params.set("provider", state.filters.historyProvider);
        if (state.filters.status) params.set("status", state.filters.status);

        const data = await apiFetch(`/api/purchases/history?${params.toString()}`);
        const years = (state.context && state.context.available_years) || [state.selectedYear];
        const tab = state.filters.historyTab || "items";

        let tabContent = "";
        if (tab === "items") {
            tabContent = `
                <div class="tp-excel-table-wrap">
                    <table class="tp-excel-table" style="min-width:1240px;">
                        <thead>
                            <tr>
                                <th>HOTEL</th>
                                <th>PERÍODO</th>
                                <th>STATUS</th>
                                <th>DESCRIPCIÓN</th>
                                <th style="text-align:center;">SOLIC. / APROB. / RECIB.</th>
                                <th>PROV. RECOMENDADO</th>
                                <th>PROV. COTIZADO</th>
                                <th>FECHA APROB.</th>
                                <th>RECEPCIONES</th>
                                <th>SOLICITADO POR</th>
                                <th style="text-align:center;">DETALLE</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${data.items.length ? data.items.map(it => `
                                <tr>
                                    <td>
                                        <strong>${esc(it.hotel_name)}</strong>
                                        ${CTX.isAdmin && !it.hotel_id ? `<div style="margin-top:4px;"><button type="button" class="btn-tp-warning btn-tp-sm" data-hist-assign="1">Asignar hotel</button></div>` : ""}
                                    </td>
                                    <td><strong>${esc(it.period_label)}</strong></td>
                                    <td>${renderStatusBadge(it.status)}</td>
                                    <td>
                                        <div style="font-weight:700;">${esc(it.description)}</div>
                                        <div style="font-size:0.74rem; color:var(--tp-muted);">${esc(it.usage)}</div>
                                    </td>
                                    <td style="text-align:center; white-space:nowrap;">
                                        <strong>${it.quantity_requested}</strong> /
                                        <span style="color:#16A34A; font-weight:700;">${it.quantity_approved ?? "—"}</span> /
                                        <span style="color:#2563EB; font-weight:700;">${it.quantity_received}</span>
                                    </td>
                                    <td>${esc(it.recommended_provider || "—")}</td>
                                    <td><strong>${esc(it.quoted_provider || "—")}</strong></td>
                                    <td>${esc(formatDateShort(it.approval_date))}</td>
                                    <td>
                                        ${(it.receptions && it.receptions.length)
                                            ? it.receptions.map(r => `<div style="font-size:0.74rem;">${esc(formatDateShort(r.reception_date))}: +${r.quantity_received} (${esc(r.received_by)})</div>`).join("")
                                            : `<span style="color:var(--tp-muted);">—</span>`}
                                    </td>
                                    <td>${esc(it.requested_by_name)}</td>
                                    <td style="text-align:center;"><button type="button" class="btn-tp-outline btn-tp-sm" data-tp-hist-det="${it.id}">Ver</button></td>
                                </tr>
                            `).join("") : `<tr><td colspan="11"><div class="tp-empty-box"><i class="fa-solid fa-clock-rotate-left"></i><div>No se encontraron artículos históricos con los filtros aplicados.</div></div></td></tr>`}
                        </tbody>
                    </table>
                </div>
            `;
        } else if (tab === "logs") {
            tabContent = `
                <div class="tp-excel-table-wrap">
                    <table class="tp-excel-table" style="min-width:960px;">
                        <thead>
                            <tr>
                                <th>FECHA / HORA</th>
                                <th>HOTEL</th>
                                <th>USUARIO</th>
                                <th>ACCIÓN</th>
                                <th>DETALLE</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${data.logs.length ? data.logs.map(l => `
                                <tr>
                                    <td style="white-space:nowrap;">${esc(formatDateTime(l.created_at))}</td>
                                    <td><strong>${esc(l.hotel_name || "General")}</strong></td>
                                    <td><strong>${esc(l.actor_name)}</strong></td>
                                    <td><span class="tp-badge tp-st-closed">${esc(l.action)}</span></td>
                                    <td>${esc(l.details)}</td>
                                </tr>
                            `).join("") : `<tr><td colspan="5"><div class="tp-empty-box">Sin eventos de auditoría.</div></td></tr>`}
                        </tbody>
                    </table>
                </div>
            `;
        } else {
            tabContent = `
                <div class="tp-excel-table-wrap">
                    <table class="tp-excel-table" style="min-width:920px;">
                        <thead>
                            <tr>
                                <th>HOTEL</th>
                                <th>PERÍODO</th>
                                <th>TIPO</th>
                                <th>ARCHIVO EXCEL</th>
                                <th style="text-align:center;">ARTÍCULOS</th>
                                <th style="text-align:center;">UNIDADES</th>
                                <th>RESPONSABLE</th>
                                <th>FECHA</th>
                                <th style="text-align:center;">DESCARGA</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${data.exports.length ? data.exports.map(ex => `
                                <tr>
                                    <td><strong>${esc(ex.hotel_name || "—")}</strong></td>
                                    <td><strong>${esc(ex.period_label)}</strong></td>
                                    <td>${ex.is_official_submission ? `<span class="tp-badge tp-st-sent">Envío Oficial</span>` : `<span class="tp-badge tp-st-closed">Exportación</span>`}</td>
                                    <td>${esc(ex.filename)}</td>
                                    <td style="text-align:center; font-weight:700;">${ex.items_count}</td>
                                    <td style="text-align:center; font-weight:700;">${ex.total_units_requested}</td>
                                    <td>${esc(ex.sent_by || ex.generated_by_name)}</td>
                                    <td>${esc(formatDateTime(ex.sent_at || ex.generated_at))}</td>
                                    <td style="text-align:center;"><a href="${esc(ex.download_url)}" class="btn-tp-success btn-tp-sm"><i class="fa-solid fa-download"></i> XLSX</a></td>
                                </tr>
                            `).join("") : `<tr><td colspan="9"><div class="tp-empty-box">No hay archivos Excel registrados en este rango.</div></td></tr>`}
                        </tbody>
                    </table>
                </div>
            `;
        }

        root.innerHTML = `
            <div class="tp-card">
                <div class="tp-period-header">
                    <div class="tp-period-title-block">
                        <h2>Historial y Auditoría por Hotel</h2>
                        <div class="tp-period-meta-line">
                            <span>Consulta cualquier hotel, año y mes conservando solicitudes, aprobaciones, recepciones y documentos Excel enviados.</span>
                        </div>
                    </div>
                </div>

                <div class="tp-filters-bar">
                    <select class="tp-select" id="h-hotel" style="width:210px;">
                        ${CTX.isAdmin ? `<option value="all" ${String(state.selectedHotelId) === "all" ? "selected" : ""}>Todos los hoteles</option>` : ""}
                        ${hotels.map(h => `<option value="${h.id}" ${String(state.selectedHotelId) === String(h.id) ? "selected" : ""}>${esc(h.name)}</option>`).join("")}
                        ${CTX.isAdmin && state.context.unassigned_items_count > 0 ? `<option value="unassigned" ${String(state.selectedHotelId) === "unassigned" ? "selected" : ""}>Sin hotel asignado (${state.context.unassigned_items_count})</option>` : ""}
                    </select>
                    <select class="tp-select" id="h-year" style="width:120px;">
                        <option value="">Todos años</option>
                        ${years.map(y => `<option value="${y}" ${state.selectedYear === y ? "selected" : ""}>${y}</option>`).join("")}
                    </select>
                    <select class="tp-select" id="h-month" style="width:150px;">
                        <option value="">Todos meses</option>
                        ${Array.from({ length: 12 }, (_, i) => i + 1).map(m =>
                            `<option value="${m}" ${String(state.filters.historyMonth) === String(m) ? "selected" : ""}>${MONTH_NAMES[m]}</option>`
                        ).join("")}
                    </select>
                    <div class="tp-search-box" style="min-width:170px;">
                        <i class="fa-solid fa-magnifying-glass"></i>
                        <input type="text" class="tp-input" id="h-search" placeholder="Descripción, uso..." value="${esc(state.filters.search)}">
                    </div>
                    <select class="tp-select" id="h-requester" style="width:155px;">
                        <option value="">Todos usuarios</option>
                        ${(data.requesters || []).map(r => `<option value="${esc(r)}" ${state.filters.requested_by === r ? "selected" : ""}>${esc(r)}</option>`).join("")}
                    </select>
                    <input type="text" class="tp-input" id="h-provider" style="width:155px;" placeholder="Proveedor..." value="${esc(state.filters.historyProvider)}">
                    <select class="tp-select" id="h-status" style="width:170px;">
                        <option value="">Todos estados</option>
                        ${(state.context.statuses || []).map(st => `<option value="${esc(st)}" ${state.filters.status === st ? "selected" : ""}>${esc(st)}</option>`).join("")}
                    </select>
                    <button type="button" class="btn-tp-primary btn-tp-sm" id="h-btn-apply"><i class="fa-solid fa-filter"></i> Filtrar</button>
                </div>

                <div class="tp-subtabs">
                    <button type="button" class="tp-subtab ${tab === "items" ? "active" : ""}" data-htab="items">Artículos históricos (${data.items.length})</button>
                    <button type="button" class="tp-subtab ${tab === "exports" ? "active" : ""}" data-htab="exports">Documentos Excel (${data.exports.length})</button>
                    <button type="button" class="tp-subtab ${tab === "logs" ? "active" : ""}" data-htab="logs">Bitácora de Auditoría (${data.logs.length})</button>
                </div>

                ${tabContent}
            </div>
        `;

        $("#h-btn-apply")?.addEventListener("click", () => {
            const hVal = $("#h-hotel").value;
            state.selectedHotelId = (hVal === "all" || hVal === "unassigned") ? hVal : parseInt(hVal, 10);
            const yrVal = $("#h-year").value;
            state.selectedYear = yrVal ? parseInt(yrVal, 10) : null;
            state.filters.historyMonth = $("#h-month").value;
            state.filters.search = $("#h-search").value.trim();
            state.filters.requested_by = $("#h-requester").value;
            state.filters.historyProvider = $("#h-provider").value.trim();
            state.filters.status = $("#h-status").value;
            renderHistoryView();
        });
        $$("[data-htab]").forEach(b => {
            b.addEventListener("click", () => {
                state.filters.historyTab = b.dataset.htab;
                renderHistoryView();
            });
        });
        $$("[data-tp-hist-det]").forEach(b => {
            b.addEventListener("click", () => openItemDetailModal(parseInt(b.dataset.tpHistDet, 10)));
        });
        $$("[data-hist-assign]").forEach(b => {
            b.addEventListener("click", () => openAssignUnassignedModal(renderHistoryView));
        });
    }

    // =========================================================================
    // SECCIÓN 6: CONFIGURACIÓN (LOGOS DE HOTELES, CALENDARIO Y PERMISOS POR HOTEL)
    // =========================================================================
    async function renderSettingsView() {
        const root = $("#tp-main-root");
        const hotels = (state.context && state.context.hotels) || [];
        const activeHotelId = (state.selectedHotelId && state.selectedHotelId !== "all")
            ? state.selectedHotelId
            : (hotels[0] ? hotels[0].id : null);

        const [calRes, usersRes, perRes] = await Promise.all([
            apiFetch("/api/purchases/settings/calendar"),
            apiFetch("/api/purchases/settings/users"),
            activeHotelId ? apiFetch(`/api/purchases/periods?hotel_id=${activeHotelId}&year=${state.selectedYear}`) : Promise.resolve({ months: [] })
        ]);
        const c = calRes.calendar;
        const users = usersRes.users || [];
        const allHotels = usersRes.hotels || hotels;
        const months = perRes.months || [];
        const years = (state.context && state.context.available_years) || [state.selectedYear];

        root.innerHTML = `
            <!-- 1. LOGOS OFICIALES DE HOTELES PARA EXCEL -->
            <div class="tp-card">
                <div class="tp-period-header" style="margin-bottom:12px;">
                    <div class="tp-period-title-block">
                        <h3 style="margin:0; font-size:1.05rem; font-weight:800;">
                            <i class="fa-solid fa-hotel" style="color:var(--tp-primary);"></i> Hoteles y Logos Oficiales para Exportación Excel
                        </h3>
                        <div class="tp-period-meta-line">
                            <span>Al generar el Excel de un hotel, el sistema insertará automáticamente su logo oficial manteniendo proporciones originales.</span>
                        </div>
                    </div>
                </div>
                <div class="tp-hotel-card-grid">
                    ${allHotels.map(h => `
                        <div class="tp-hotel-logo-card">
                            <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
                                <strong style="font-size:0.86rem;">${esc(h.name)}</strong>
                                ${h.sigla ? `<span class="tp-badge tp-st-closed">${esc(h.sigla)}</span>` : ""}
                            </div>
                            <div class="tp-hotel-logo-stage">
                                ${h.has_logo
                                    ? `<img src="${esc(h.logo_url)}?v=${Date.now()}" alt="${esc(h.name)}">`
                                    : `<span style="font-size:0.78rem; color:#9CA3AF;"><i class="fa-regular fa-image"></i> Sin logo cargado</span>`}
                            </div>
                            <label class="btn-tp-outline btn-tp-sm" style="width:100%; cursor:pointer;">
                                <i class="fa-solid fa-upload"></i> ${h.has_logo ? "Actualizar logo oficial" : "Cargar logo oficial"}
                                <input type="file" accept="image/png,image/jpeg,image/webp" class="tp-hotel-logo-input" data-hid="${h.id}" style="display:none;">
                            </label>
                        </div>
                    `).join("")}
                </div>
            </div>

            <!-- 2. PERMISOS DE USUARIOS Y ASIGNACIÓN DE HOTELES -->
            <div class="tp-card">
                <h3 style="margin:0 0 8px; font-size:1.05rem; font-weight:800;">
                    <i class="fa-solid fa-user-shield" style="color:var(--tp-primary);"></i> Permisos de Usuarios y Asignación de Hoteles
                </h3>
                <p style="font-size:0.82rem; color:var(--tp-muted); margin-bottom:12px;">
                    Asigna a cada usuario su rol de TEC-PURCHASES y su(s) propiedad(es) autorizada(s). Los usuarios estándar solo pueden ver y registrar pedidos en sus hoteles asignados.
                </p>
                <div class="tp-excel-table-wrap">
                    <table class="tp-excel-table" style="min-width:860px;">
                        <thead>
                            <tr>
                                <th>USUARIO</th>
                                <th>ROL TEC</th>
                                <th>ROL TEC-PURCHASES</th>
                                <th>HOTEL(ES) ASIGNADOS</th>
                                <th style="text-align:center;">GUARDAR</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${users.map(u => `
                                <tr>
                                    <td><strong>${esc(u.username)}</strong></td>
                                    <td><span class="tp-badge tp-st-closed">${esc(u.global_role)}</span></td>
                                    <td>
                                        ${u.is_global_admin
                                            ? `<span class="tp-badge tp-st-approved">Admin Global (Todos los hoteles)</span>`
                                            : `
                                                <select class="tp-select" id="u-role-${u.id}" style="padding:5px 8px; font-size:0.8rem;">
                                                    <option value="none" ${u.purchases_role === "none" ? "selected" : ""}>Sin acceso</option>
                                                    <option value="standard" ${u.purchases_role === "standard" ? "selected" : ""}>Usuario Estándar</option>
                                                    <option value="admin" ${u.purchases_role === "admin" ? "selected" : ""}>Administrador TEC-PURCHASES</option>
                                                </select>
                                            `}
                                    </td>
                                    <td>
                                        <div style="display:flex; flex-wrap:wrap; gap:8px;">
                                            ${allHotels.map(h => `
                                                <label style="display:inline-flex; align-items:center; gap:4px; font-size:0.78rem; cursor:pointer; background:var(--tp-surface-alt); padding:3px 7px; border-radius:6px; border:1px solid var(--tp-border);">
                                                    <input type="checkbox" class="u-hotel-chk-${u.id}" value="${h.id}" ${(u.hotel_ids || []).includes(h.id) ? "checked" : ""}>
                                                    <span>${esc(h.sigla || h.name)}</span>
                                                </label>
                                            `).join("")}
                                        </div>
                                    </td>
                                    <td style="text-align:center;">
                                        <button type="button" class="btn-tp-primary btn-tp-sm" data-save-user="${u.id}">
                                            <i class="fa-solid fa-floppy-disk"></i> Guardar
                                        </button>
                                    </td>
                                </tr>
                            `).join("")}
                        </tbody>
                    </table>
                </div>
            </div>

            <div class="tp-dash-grid-2">
                <!-- 3. CALENDARIO AUTOMÁTICO -->
                <div class="tp-card">
                    <h3 style="margin:0 0 12px; font-size:1rem; font-weight:800;">
                        <i class="fa-regular fa-calendar" style="color:var(--tp-primary);"></i> Calendario Mensual Automático
                    </h3>
                    <form id="tp-cal-settings-form">
                        <div class="tp-form-grid">
                            <div class="tp-form-group"><label class="tp-form-label">Registro — Desde día</label><input type="number" class="tp-input" id="cfg-reg-start" min="1" max="31" required value="${c.registration_start_day}"></div>
                            <div class="tp-form-group"><label class="tp-form-label">Registro — Hasta día</label><input type="number" class="tp-input" id="cfg-reg-end" min="1" max="31" required value="${c.registration_end_day}"></div>
                            <div class="tp-form-group"><label class="tp-form-label">Cotización — Desde día</label><input type="number" class="tp-input" id="cfg-q-start" min="1" max="31" required value="${c.quoting_start_day}"></div>
                            <div class="tp-form-group"><label class="tp-form-label">Cotización — Hasta día</label><input type="number" class="tp-input" id="cfg-q-end" min="1" max="31" required value="${c.quoting_end_day}"></div>
                            <div class="tp-form-group"><label class="tp-form-label">Aprobación — Desde día</label><input type="number" class="tp-input" id="cfg-a-start" min="1" max="31" required value="${c.approval_start_day}"></div>
                            <div class="tp-form-group"><label class="tp-form-label">Aprobación — Hasta día</label><input type="number" class="tp-input" id="cfg-a-end" min="1" max="31" required value="${c.approval_end_day}"></div>
                            <div class="tp-form-group"><label class="tp-form-label">Seguimiento — Desde día</label><input type="number" class="tp-input" id="cfg-f-start" min="1" max="31" required value="${c.followup_start_day}"></div>
                            <div class="tp-form-group"><label class="tp-form-label">Zona Horaria</label><input type="text" class="tp-input" id="cfg-tz" required value="${esc(c.timezone)}"></div>
                        </div>
                        <div class="tp-form-footer">
                            <button type="submit" class="btn-tp-primary"><i class="fa-solid fa-floppy-disk"></i> Guardar Calendario</button>
                        </div>
                    </form>
                </div>

                <!-- 4. CONTROL DE PERÍODOS POR HOTEL -->
                <div class="tp-card">
                    <div class="tp-period-header" style="margin-bottom:10px;">
                        <h3 style="margin:0; font-size:1rem; font-weight:800;">
                            <i class="fa-solid fa-lock-open" style="color:var(--tp-primary);"></i> Control de Períodos por Hotel
                        </h3>
                        <div style="display:flex; gap:6px; flex-wrap:wrap;">
                            <select class="tp-year-select" id="cfg-period-hotel">
                                ${allHotels.map(h => `<option value="${h.id}" ${String(h.id) === String(activeHotelId) ? "selected" : ""}>${esc(h.name)}</option>`).join("")}
                            </select>
                            <select class="tp-year-select" id="cfg-period-year">
                                ${years.map(y => `<option value="${y}" ${y === state.selectedYear ? "selected" : ""}>${y}</option>`).join("")}
                            </select>
                        </div>
                    </div>
                    <div class="tp-excel-table-wrap" style="max-height:360px; overflow-y:auto;">
                        <table class="tp-excel-table" style="min-width:480px;">
                            <thead>
                                <tr>
                                    <th>PERÍODO</th>
                                    <th>ESTADO</th>
                                    <th style="text-align:center;">ART.</th>
                                    <th style="text-align:center;">ACCIÓN</th>
                                </tr>
                            </thead>
                            <tbody>
                                ${months.map(m => `
                                    <tr>
                                        <td><strong>${esc(m.label)}</strong></td>
                                        <td>${renderPeriodBadge(m.status, m.status_label)}</td>
                                        <td style="text-align:center; font-weight:700;">${m.items_count}</td>
                                        <td style="text-align:center;">
                                            ${m.is_manually_reopened
                                                ? `<button type="button" class="btn-tp-dark btn-tp-sm" data-cfg-close="${m.month}"><i class="fa-solid fa-lock"></i> Cerrar</button>`
                                                : (!m.registration_open
                                                    ? `<button type="button" class="btn-tp-outline btn-tp-sm" data-cfg-reopen="${m.month}"><i class="fa-solid fa-unlock"></i> Reabrir</button>`
                                                    : `<span style="font-size:0.75rem; color:#16A34A; font-weight:700;">Abierto</span>`)}
                                        </td>
                                    </tr>
                                `).join("")}
                            </tbody>
                        </table>
                    </div>
                </div>
            </div>
        `;

        // Upload de logo por hotel
        $$(".tp-hotel-logo-input").forEach(inp => {
            inp.addEventListener("change", async (e) => {
                const file = e.target.files && e.target.files[0];
                if (!file) return;
                const hid = inp.dataset.hid;
                const fd = new FormData();
                fd.append("logo", file);
                try {
                    await apiFetch(`/api/purchases/hotels/${hid}/logo`, { method: "POST", body: fd });
                    notify("Logo oficial del hotel actualizado correctamente.", "success");
                    state.context = await apiFetch("/api/purchases/context");
                    await renderSettingsView();
                } catch (err) {
                    notify(err.message, "error");
                }
            });
        });

        // Guardar permisos + hoteles de cada usuario
        $$("[data-save-user]").forEach(btn => {
            btn.addEventListener("click", async () => {
                const uid = parseInt(btn.dataset.saveUser, 10);
                const roleSel = $(`#u-role-${uid}`);
                const hotelIds = $$(`.u-hotel-chk-${uid}:checked`).map(cb => parseInt(cb.value, 10));
                const payload = { hotel_ids: hotelIds, default_hotel_id: hotelIds[0] || null };
                if (roleSel) payload.purchases_role = roleSel.value;
                btn.disabled = true;
                try {
                    await apiFetch(`/api/purchases/settings/users/${uid}`, {
                        method: "PUT",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(payload)
                    });
                    notify("Permisos y hoteles del usuario guardados.", "success");
                    btn.disabled = false;
                } catch (err) {
                    notify(err.message, "error");
                    btn.disabled = false;
                }
            });
        });

        // Guardar calendario
        $("#tp-cal-settings-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            try {
                await apiFetch("/api/purchases/settings/calendar", {
                    method: "PUT",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        registration_start_day: parseInt($("#cfg-reg-start").value, 10),
                        registration_end_day: parseInt($("#cfg-reg-end").value, 10),
                        quoting_start_day: parseInt($("#cfg-q-start").value, 10),
                        quoting_end_day: parseInt($("#cfg-q-end").value, 10),
                        approval_start_day: parseInt($("#cfg-a-start").value, 10),
                        approval_end_day: parseInt($("#cfg-a-end").value, 10),
                        followup_start_day: parseInt($("#cfg-f-start").value, 10),
                        timezone: $("#cfg-tz").value.trim()
                    })
                });
                notify("Configuración de calendario guardada.", "success");
                state.context = await apiFetch("/api/purchases/context");
                await renderSettingsView();
            } catch (err) {
                notify(err.message, "error");
            }
        });

        $("#cfg-period-hotel")?.addEventListener("change", async (e) => {
            state.selectedHotelId = parseInt(e.target.value, 10);
            await renderSettingsView();
        });
        $("#cfg-period-year")?.addEventListener("change", async (e) => {
            state.selectedYear = parseInt(e.target.value, 10);
            await renderSettingsView();
        });
        $$("[data-cfg-reopen]").forEach(btn => {
            btn.addEventListener("click", () => {
                openReopenPeriodModal(activeHotelId, state.selectedYear, parseInt(btn.dataset.cfgReopen, 10), renderSettingsView);
            });
        });
        $$("[data-cfg-close]").forEach(btn => {
            btn.addEventListener("click", () => {
                handleCloseReopenedPeriod(activeHotelId, state.selectedYear, parseInt(btn.dataset.cfgClose, 10), renderSettingsView);
            });
        });
    }

    function updateSidebarPhase() {
        const el = $("#tp-sidebar-phase-pill");
        if (!el || !state.context || !state.context.phase) return;
        const ph = state.context.phase;
        el.innerHTML = `<i class="fa-regular fa-calendar-check"></i> <span>${esc(ph.current_month_label)} • ${ph.days_remaining}d sig. fase</span>`;
    }

    // =========================================================================
    // ARRANQUE DEL MÓDULO
    // =========================================================================
    async function bootstrap() {
        bindGlobalModalEvents();
        try {
            state.context = await apiFetch("/api/purchases/context");
            const urlParams = new URLSearchParams(window.location.search);
            const qHotel = urlParams.get("hotel_id");
            const qYear = parseInt(urlParams.get("year"), 10);
            const qMonth = parseInt(urlParams.get("month"), 10);

            const hotels = state.context.hotels || [];
            if (qHotel === "all" && CTX.isAdmin && (CTX.section === "dashboard" || CTX.section === "history")) {
                state.selectedHotelId = "all";
            } else if (qHotel && hotels.some(h => String(h.id) === String(qHotel))) {
                state.selectedHotelId = parseInt(qHotel, 10);
            } else if (state.context.user && state.context.user.default_hotel_id) {
                state.selectedHotelId = state.context.user.default_hotel_id;
            } else if (hotels.length > 0) {
                state.selectedHotelId = hotels[0].id;
            } else {
                state.selectedHotelId = null;
            }

            state.selectedYear = (qYear >= 2020 && qYear <= 2100) ? qYear : state.context.current_year;
            state.selectedMonth = (qMonth >= 1 && qMonth <= 12) ? qMonth : state.context.current_month;

            if (state.selectedHotelId && state.selectedHotelId !== "all") {
                await loadYearPeriods(state.selectedHotelId, state.selectedYear);
            }

            switch (CTX.section) {
                case "dashboard":
                    await renderDashboardView();
                    break;
                case "approvals":
                    await renderApprovalsView();
                    break;
                case "receptions":
                    await renderReceptionsView();
                    break;
                case "history":
                    await renderHistoryView();
                    break;
                case "settings":
                    await renderSettingsView();
                    break;
                case "monthly":
                default:
                    await renderMonthlyView();
                    break;
            }
        } catch (err) {
            const root = $("#tp-main-root");
            if (root) {
                root.innerHTML = `
                    <div class="tp-card" style="text-align:center; padding:32px; color:#DC2626;">
                        <i class="fa-solid fa-triangle-exclamation" style="font-size:2rem; margin-bottom:10px;"></i>
                        <h3>Error al cargar TEC-PURCHASES</h3>
                        <p>${esc(err.message)}</p>
                    </div>
                `;
            }
        }
    }

    document.addEventListener("DOMContentLoaded", bootstrap);
})();
