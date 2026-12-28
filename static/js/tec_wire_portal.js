/**
 * TEC-WIRE — Portal Independiente de Proveedores
 * Estricto aislamiento de sesión y permisos: solo órdenes asignadas y propiedades autorizadas.
 */
(function () {
    "use strict";

    const CTX = window.WIRE_PORTAL_CTX || { section: "dashboard", orderId: null };
    const ROOT = document.getElementById("portal-root");
    if (!ROOT) return;

    // Tema claro / oscuro persistente
    const savedTheme = localStorage.getItem("wire_portal_theme") || "light";
    if (savedTheme === "dark") document.documentElement.setAttribute("data-theme", "dark");
    const themeSel = document.getElementById("portal-theme-sel");
    if (themeSel) {
        themeSel.value = savedTheme;
        themeSel.addEventListener("change", () => {
            if (themeSel.value === "dark") document.documentElement.setAttribute("data-theme", "dark");
            else document.documentElement.removeAttribute("data-theme");
            localStorage.setItem("wire_portal_theme", themeSel.value);
        });
    }

    document.getElementById("portal-btn-logout")?.addEventListener("click", async () => {
        await fetch("/wire/portal/logout", { method: "POST" });
        window.location.href = "/wire/portal/login";
    });

    function esc(str) {
        return String(str ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function toast(msg, type = "info") {
        const el = document.createElement("div");
        el.style.cssText =
            "position:fixed;bottom:20px;right:20px;z-index:20000;padding:12px 18px;border-radius:10px;font-weight:700;font-size:0.86rem;box-shadow:0 10px 24px rgba(0,0,0,0.22);color:#fff;background:" +
            (type === "error" ? "#b91c1c" : type === "success" ? "#15803d" : "#292929");
        el.textContent = msg;
        document.body.appendChild(el);
        setTimeout(() => el.remove(), 4000);
    }

    async function api(url, opts = {}) {
        const res = await fetch(url, opts);
        const data = await res.json();
        if (!res.ok) {
            const err = new Error(data.error || `Error HTTP ${res.status}`);
            err.payload = data;
            throw err;
        }
        return data;
    }

    function statusBadge(s) {
        const map = { "Asignado": "wb-info", "En proceso": "wb-info", "Instalación realizada": "wb-clay", "Reparación realizada": "wb-clay", "En validación": "wb-clay", "Requiere corrección": "wb-danger", "Cerrado": "wb-success" };
        return `<span class="wire-badge ${map[s] || "wb-neutral"}">${esc(s)}</span>`;
    }

    function slaBadge(sla) {
        if (!sla) return "";
        const map = { ON_TRACK: "wb-success", MET: "wb-success", WARNING: "wb-warning", BREACHED: "wb-danger", PAUSED: "wb-info" };
        return `<span class="wire-badge ${map[sla.state] || "wb-neutral"}">${esc(sla.label)}</span>`;
    }

    async function loadNotifs() {
        try {
            const data = await api("/wire/portal/api/notifications");
            const b = document.getElementById("portal-notif-badge");
            if (b) {
                b.textContent = data.unread_count;
                b.style.display = data.unread_count > 0 ? "inline-flex" : "none";
            }
        } catch (_) {}
    }

    document.getElementById("portal-btn-notifs")?.addEventListener("click", async () => {
        const data = await api("/wire/portal/api/notifications");
        const txt = (data.notifications || []).slice(0, 10).map((n) => `• [${n.created_at}] ${n.title}: ${n.message}`).join("\n");
        alert(txt || "No tienes notificaciones pendientes.");
        await api("/wire/portal/api/notifications", { method: "POST" });
        loadNotifs();
    });

    async function renderDashboard() {
        const data = await api("/wire/portal/api/dashboard");
        const k = data.kpis;
        const orders = data.orders || [];

        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div>
                <h2>Panel de Trabajos Asignados — ${esc(CTX.providerName)}</h2>
                <p>Gestiona tus órdenes autorizadas, registra avances técnicos, adjunta evidencias y envía a validación de Telecomunicaciones</p>
            </div>
        </div>
        <div class="wire-kpi-grid">
            <div class="wire-kpi-card"><div><span class="wire-kpi-label">Pendientes</span><span class="wire-kpi-value">${k.pending}</span></div><div class="wire-kpi-icon"><i class="fa-solid fa-hourglass-start"></i></div></div>
            <div class="wire-kpi-card"><div><span class="wire-kpi-label">Asignados</span><span class="wire-kpi-value">${k.assigned}</span></div><div class="wire-kpi-icon"><i class="fa-solid fa-inbox"></i></div></div>
            <div class="wire-kpi-card"><div><span class="wire-kpi-label">En Proceso</span><span class="wire-kpi-value">${k.in_progress}</span></div><div class="wire-kpi-icon"><i class="fa-solid fa-person-digging"></i></div></div>
            <div class="wire-kpi-card"><div><span class="wire-kpi-label">En Validación</span><span class="wire-kpi-value">${k.sent_validation}</span></div><div class="wire-kpi-icon"><i class="fa-solid fa-clipboard-check"></i></div></div>
            <div class="wire-kpi-card"><div><span class="wire-kpi-label">Devueltos</span><span class="wire-kpi-value" style="color:${k.returned > 0 ? "#b91c1c" : "inherit"};">${k.returned}</span></div><div class="wire-kpi-icon"><i class="fa-solid fa-rotate-left"></i></div></div>
            <div class="wire-kpi-card"><div><span class="wire-kpi-label">Cerrados</span><span class="wire-kpi-value">${k.closed}</span></div><div class="wire-kpi-icon" style="background:rgba(22,163,74,0.14);color:#15803d;"><i class="fa-solid fa-circle-check"></i></div></div>
            <div class="wire-kpi-card"><div><span class="wire-kpi-label">Vencidos SLA</span><span class="wire-kpi-value" style="color:${k.overdue > 0 ? "#b91c1c" : "inherit"};">${k.overdue}</span></div><div class="wire-kpi-icon" style="background:rgba(239,68,68,0.14);color:#b91c1c;"><i class="fa-solid fa-triangle-exclamation"></i></div></div>
        </div>
        <div class="wire-card">
            <div class="wire-card-header">
                <h3 class="wire-card-title"><i class="fa-solid fa-clipboard-list"></i> Mis Órdenes de Trabajo</h3>
                <div style="display:flex; gap:8px;">
                    <input type="text" id="po-search" class="wire-input" placeholder="Buscar ticket o ubicación..." style="width:220px;">
                    <select id="po-status" class="wire-select" style="width:170px;">
                        <option value="all">Todos los estados</option>
                        <option value="Asignado">Asignado</option>
                        <option value="En proceso">En proceso</option>
                        <option value="Requiere corrección">Requiere corrección</option>
                        <option value="En validación">En validación</option>
                        <option value="Cerrado">Cerrado</option>
                    </select>
                </div>
            </div>
            <div class="wire-table-wrap">
                <table class="wire-table">
                    <thead><tr><th>Ticket</th><th>Tipo</th><th>Propiedad</th><th>Ubicación</th><th>Prioridad</th><th>Programada</th><th>Estado</th><th>SLA</th><th>Acción</th></tr></thead>
                    <tbody id="po-tbody"></tbody>
                </table>
            </div>
        </div>`;

        function paint() {
            const q = (document.getElementById("po-search").value || "").toLowerCase();
            const st = document.getElementById("po-status").value;
            const list = orders.filter((o) => {
                if (st !== "all" && o.status !== st) return false;
                if (q && !`${o.ticket_number} ${o.location} ${o.property_name}`.toLowerCase().includes(q)) return false;
                return true;
            });
            document.getElementById("po-tbody").innerHTML = list.length
                ? list
                      .map(
                          (o) => `<tr>
                        <td><strong>${esc(o.ticket_number)}</strong></td>
                        <td><span class="wire-badge ${o.order_type === "INST" ? "wb-clay" : "wb-neutral"}">${o.order_type === "INST" ? "Instalación" : "Reparación"}</span></td>
                        <td>${esc(o.property_name)}</td>
                        <td>${esc(o.location)}</td>
                        <td><span class="wire-badge ${o.priority >= 4 ? "wb-danger" : "wb-clay"}">P${o.priority}</span></td>
                        <td>${esc(o.scheduled_date || "Por programar")}</td>
                        <td>${statusBadge(o.status)}</td>
                        <td>${slaBadge(o.sla_summary)}</td>
                        <td><a href="/wire/portal/orders/${o.id}" class="btn-wire-primary" style="padding:4px 10px; font-size:0.76rem;">Gestionar</a></td>
                    </tr>`
                      )
                      .join("")
                : `<tr><td colspan="9" style="text-align:center; padding:24px; color:var(--wire-muted);">No hay órdenes asignadas que coincidan.</td></tr>`;
        }
        document.getElementById("po-search").addEventListener("input", paint);
        document.getElementById("po-status").addEventListener("change", paint);
        paint();
    }

    async function renderOrderDetail(orderId) {
        const o = await api(`/wire/portal/api/orders/${orderId}`);
        const ev = o.evidence_check || { complete: false, missing: [] };
        const isClosed = o.status === "Cerrado" || o.status === "Cancelado";
        const inst = o.installation_detail || {};
        const rep = o.repair_detail || {};

        ROOT.innerHTML = `
        <div class="wire-header-banner">
            <div>
                <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:4px;">
                    <a href="/wire/portal/dashboard" class="btn-wire-outline" style="padding:4px 10px; font-size:0.78rem;"><i class="fa-solid fa-arrow-left"></i> Volver</a>
                    <h2 style="margin:0;">${esc(o.ticket_number)}</h2>
                    ${statusBadge(o.status)}
                    <span class="wire-badge wb-clay">Prioridad ${o.priority}</span>
                    ${slaBadge(o.sla_summary)}
                </div>
                <p>${esc(o.order_type_label)} • ${esc(o.property_name)} • Ubicación: ${esc(o.location)} ${o.specific_location ? `(${esc(o.specific_location)})` : ""}</p>
            </div>
        </div>

        <div class="wire-detail-grid">
            <div>
                <!-- Solicitud Original (Solo lectura para proveedor) -->
                <div class="wire-card">
                    <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-file-lines"></i> Solicitud Original (Solo Lectura)</h3></div>
                    <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px; font-size:0.84rem;">
                        <div><strong>Propiedad:</strong> ${esc(o.property_name)}</div>
                        <div><strong>Departamento:</strong> ${esc(o.department_name || "-")}</div>
                        <div><strong>Solicitante:</strong> ${esc(o.requester_name)}</div>
                        <div><strong>Fecha preferida:</strong> ${esc(o.preferred_date || "-")}</div>
                        <div><strong>Límite SLA:</strong> ${esc(o.sla_resolution_due_at || "-")} UTC</div>
                        <div><strong>Programada:</strong> ${esc(o.scheduled_date || "Por programar")}</div>
                    </div>
                    <p style="margin:10px 0 0 0; font-size:0.85rem; color:var(--wire-muted); white-space:pre-wrap;">${esc(o.description)}</p>
                </div>

                <!-- Registro Técnico del Trabajo -->
                <div class="wire-card">
                    <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-screwdriver-wrench"></i> Registro Técnico de Ejecución</h3></div>
                    <form id="po-exec-form">
                        ${
                            o.order_type === "INST"
                                ? `<div class="wire-form-grid">
                                    <div class="wire-form-group"><label>Cantidad Real de Puntos Instalados *</label><input type="number" min="1" id="pe-actual-pts" class="wire-input" value="${esc(inst.actual_points_installed ?? "")}" ${isClosed ? "disabled" : ""}></div>
                                    <div class="wire-form-group"><label>Técnico Responsable *</label><input id="pe-tech" class="wire-input" value="${esc(inst.responsible_technician || CTX.userName)}" ${isClosed ? "disabled" : ""}></div>
                                    <div class="wire-form-group full"><label>Identificación de Puntos Instalados *</label><input id="pe-pts-ids" class="wire-input" placeholder="Ej: P-101, P-102, P-103 (Patch Panel A)" value="${esc(inst.installed_points_ids || "")}" ${isClosed ? "disabled" : ""}></div>
                                    <div class="wire-form-group full"><label>Descripción del Trabajo Realizado *</label><textarea id="pe-exec-desc" class="wire-textarea" rows="3" ${isClosed ? "disabled" : ""}>${esc(inst.execution_description || "")}</textarea></div>
                                   </div>`
                                : `<div class="wire-form-grid">
                                    <div class="wire-form-group"><label>Punto Afectado</label><input class="wire-input" value="${esc(rep.affected_point_id || "")}" disabled></div>
                                    <div class="wire-form-group"><label>Técnico Responsable *</label><input id="pe-tech" class="wire-input" value="${esc(rep.responsible_technician || CTX.userName)}" ${isClosed ? "disabled" : ""}></div>
                                    <div class="wire-form-group full"><label>Diagnóstico *</label><textarea id="pe-diag" class="wire-textarea" rows="2" ${isClosed ? "disabled" : ""}>${esc(rep.diagnosis || "")}</textarea></div>
                                    <div class="wire-form-group full"><label>Trabajo Realizado *</label><textarea id="pe-work" class="wire-textarea" rows="2" ${isClosed ? "disabled" : ""}>${esc(rep.work_performed || "")}</textarea></div>
                                    <div class="wire-form-group full"><label>Materiales Utilizados *</label><textarea id="pe-mats" class="wire-textarea" rows="2" ${isClosed ? "disabled" : ""}>${esc(rep.materials_used || "")}</textarea></div>
                                   </div>`
                        }
                        ${!isClosed ? `<div style="text-align:right; margin-top:12px;"><button type="submit" class="btn-wire-primary"><i class="fa-solid fa-save"></i> Guardar Registro Técnico</button></div>` : ""}
                    </form>
                </div>

                <!-- Evidencias Obligatorias Versionadas -->
                <div class="wire-card">
                    <div class="wire-card-header">
                        <h3 class="wire-card-title"><i class="fa-solid fa-camera"></i> Evidencias Fotográficas Obligatorias</h3>
                        <span class="wire-badge ${ev.complete ? "wb-success" : "wb-warning"}">${ev.complete ? "Listo para validación" : "Incompleto"}</span>
                    </div>
                    ${
                        !ev.complete
                            ? `<div style="background:rgba(245,158,11,0.12); border:1px solid rgba(245,158,11,0.35); border-radius:8px; padding:10px 12px; font-size:0.8rem; margin-bottom:12px;">
                                <strong>Debes completar lo siguiente antes de enviar a validación:</strong>
                                <ul style="margin:6px 0 0 18px;">${ev.missing.map((m) => `<li>${esc(m)}</li>`).join("")}</ul>
                               </div>`
                            : ""
                    }
                    <div class="wire-evidence-grid">
                        ${(o.files || [])
                            .map(
                                (f) => `<div class="wire-evidence-card" style="opacity:${f.is_current ? "1" : "0.65"};">
                                <div class="wire-evidence-thumb">${f.is_image ? `<img src="/wire/portal/api/files/${f.id}?inline=1">` : `<i class="fa-solid fa-file" style="font-size:2rem;color:#D7C3A5;"></i>`}</div>
                                <div class="wire-evidence-meta">
                                    <div style="font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${esc(f.original_filename)}</div>
                                    <div style="color:var(--wire-muted);">${esc(f.category)} • <strong>v${f.version_number}</strong></div>
                                    <a href="/wire/portal/api/files/${f.id}" class="btn-wire-outline" style="margin-top:6px;width:100%;justify-content:center;padding:3px 6px;font-size:0.74rem;">Descargar</a>
                                </div>
                            </div>`
                            )
                            .join("")}
                    </div>
                    ${
                        !isClosed
                            ? `<form id="po-upload-form" style="margin-top:14px; padding-top:12px; border-top:1px solid var(--wire-border); display:flex; flex-wrap:wrap; gap:8px;">
                                <select id="po-file-cat" class="wire-select" style="width:220px;">
                                    ${
                                        o.order_type === "INST"
                                            ? `<option value="EVIDENCE_INSTALLED">Foto de Puntos Instalados *</option><option value="OTHER">Documento Adicional</option>`
                                            : `<option value="EVIDENCE_BEFORE">Foto del ANTES *</option><option value="EVIDENCE_AFTER">Foto del DESPUÉS *</option><option value="OTHER">Documento Adicional</option>`
                                    }
                                </select>
                                <input type="file" id="po-file-input" class="wire-input" style="flex:1;" accept="image/*,.pdf" required>
                                <button type="submit" class="btn-wire-primary"><i class="fa-solid fa-upload"></i> Subir Evidencia</button>
                               </form>`
                            : ""
                    }
                </div>
            </div>

            <!-- Columna Derecha: Acciones del Proveedor y Comentarios -->
            <div>
                ${
                    !isClosed
                        ? `<div class="wire-card">
                            <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-solid fa-bolt"></i> Acciones del Proveedor</h3></div>
                            <div style="display:flex; flex-direction:column; gap:12px;">
                                ${
                                    o.status === "Asignado"
                                        ? `<div style="display:flex; flex-direction:column; gap:8px;">
                                            <label style="font-size:0.78rem; font-weight:700;">Aceptar Trabajo y Programar</label>
                                            <input type="datetime-local" id="po-accept-date" class="wire-input">
                                            <button class="btn-wire-primary" id="po-btn-accept" style="justify-content:center;"><i class="fa-solid fa-check"></i> Aceptar e Iniciar Trabajo</button>
                                            <hr style="border:none;border-top:1px solid var(--wire-border);">
                                            <label style="font-size:0.78rem; font-weight:700; color:#b91c1c;">Rechazar Asignación (Justificación obligatoria)</label>
                                            <input id="po-reject-reason" class="wire-input" placeholder="Motivo del rechazo...">
                                            <button class="btn-wire-outline" id="po-btn-reject" style="justify-content:center; color:#b91c1c; border-color:rgba(239,68,68,0.4);">Rechazar Asignación</button>
                                           </div>`
                                        : `<div style="display:flex; flex-direction:column; gap:8px;">
                                            <label style="font-size:0.78rem; font-weight:700;">Programar / Actualizar Intervención</label>
                                            <div style="display:flex; gap:6px;"><input type="datetime-local" id="po-sched-date" class="wire-input"><button class="btn-wire-outline" id="po-btn-sched">Guardar</button></div>
                                            <label style="font-size:0.78rem; font-weight:700; margin-top:6px;">Avanzar Estado Operativo</label>
                                            ${(o.allowed_next_statuses || [])
                                                .map((st) => `<button class="${st === "En validación" ? "btn-wire-primary" : "btn-wire-dark"} po-btn-next-st" data-st="${esc(st)}" style="width:100%; justify-content:center;">${st === "En validación" ? '<i class="fa-solid fa-paper-plane"></i> Enviar a Validación (Telecom)' : `Marcar como: ${esc(st)}`}</button>`)
                                                .join("") || `<span style="font-size:0.8rem; color:var(--wire-muted);">Esperando revisión de Telecomunicaciones.</span>`}
                                           </div>`
                                }
                            </div>
                          </div>`
                        : ""
                }

                <div class="wire-card">
                    <div class="wire-card-header"><h3 class="wire-card-title"><i class="fa-regular fa-comments"></i> Comunicación con Telecomunicaciones</h3></div>
                    <div style="display:flex; flex-direction:column; gap:8px; margin-bottom:12px;">
                        ${(o.comments || [])
                            .map((c) => `<div style="padding:8px 10px; border-radius:8px; border:1px solid var(--wire-border); background:var(--wire-surface-alt); font-size:0.82rem;"><strong>${esc(c.author_name)}</strong> <span style="font-size:0.72rem; color:var(--wire-muted);">${esc(c.created_at)}</span><div style="margin-top:3px;">${esc(c.message)}</div></div>`)
                            .join("") || `<span style="color:var(--wire-muted); font-size:0.82rem;">Sin mensajes.</span>`}
                    </div>
                    <form id="po-comment-form" style="display:flex; flex-direction:column; gap:8px;">
                        <textarea id="po-comment-msg" class="wire-textarea" rows="2" placeholder="Escribe un comentario..." required></textarea>
                        <button type="submit" class="btn-wire-outline" style="align-self:flex-end;">Enviar Comentario</button>
                    </form>
                </div>
            </div>
        </div>`;

        document.getElementById("po-btn-accept")?.addEventListener("click", async () => {
            try {
                const res = await api(`/wire/portal/api/orders/${o.id}/accept`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ scheduled_date: document.getElementById("po-accept-date").value }),
                });
                toast(res.message, "success");
                renderOrderDetail(o.id);
            } catch (e) { toast(e.message, "error"); }
        });

        document.getElementById("po-btn-reject")?.addEventListener("click", async () => {
            const reason = document.getElementById("po-reject-reason").value.trim();
            if (!reason) return toast("Ingresa la justificación obligatoria.", "error");
            try {
                const res = await api(`/wire/portal/api/orders/${o.id}/reject`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ reason }),
                });
                toast(res.message, "success");
                window.location.href = "/wire/portal/dashboard";
            } catch (e) { toast(e.message, "error"); }
        });

        document.getElementById("po-btn-sched")?.addEventListener("click", async () => {
            const val = document.getElementById("po-sched-date").value;
            if (!val) return toast("Selecciona una fecha y hora.", "error");
            try {
                const res = await api(`/wire/portal/api/orders/${o.id}/schedule`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ scheduled_date: val }),
                });
                toast(res.message, "success");
                renderOrderDetail(o.id);
            } catch (e) { toast(e.message, "error"); }
        });

        document.getElementById("po-exec-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            const payload = o.order_type === "INST"
                ? {
                      actual_points_installed: document.getElementById("pe-actual-pts").value,
                      installed_points_ids: document.getElementById("pe-pts-ids").value,
                      execution_description: document.getElementById("pe-exec-desc").value,
                      responsible_technician: document.getElementById("pe-tech").value,
                  }
                : {
                      diagnosis: document.getElementById("pe-diag").value,
                      work_performed: document.getElementById("pe-work").value,
                      materials_used: document.getElementById("pe-mats").value,
                      responsible_technician: document.getElementById("pe-tech").value,
                  };
            try {
                const res = await api(`/wire/portal/api/orders/${o.id}/execution`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload),
                });
                toast(res.message, "success");
                renderOrderDetail(o.id);
            } catch (err) { toast(err.message, "error"); }
        });

        document.getElementById("po-upload-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            const f = document.getElementById("po-file-input").files[0];
            if (!f) return;
            const fd = new FormData();
            fd.append("file", f);
            fd.append("category", document.getElementById("po-file-cat").value);
            try {
                await api(`/wire/portal/api/orders/${o.id}/files`, { method: "POST", body: fd });
                toast("Evidencia subida correctamente.", "success");
                renderOrderDetail(o.id);
            } catch (err) { toast(err.message, "error"); }
        });

        document.querySelectorAll(".po-btn-next-st").forEach((btn) =>
            btn.addEventListener("click", async () => {
                try {
                    const res = await api(`/wire/portal/api/orders/${o.id}/status`, {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ status: btn.dataset.st }),
                    });
                    toast(res.message, "success");
                    renderOrderDetail(o.id);
                } catch (err) {
                    const miss = err.payload?.missing ? " Faltantes: " + err.payload.missing.join(" | ") : "";
                    toast(err.message + miss, "error");
                }
            })
        );

        document.getElementById("po-comment-form")?.addEventListener("submit", async (e) => {
            e.preventDefault();
            try {
                await api(`/wire/portal/api/orders/${o.id}/comments`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ message: document.getElementById("po-comment-msg").value }),
                });
                toast("Comentario enviado.", "success");
                renderOrderDetail(o.id);
            } catch (err) { toast(err.message, "error"); }
        });
    }

    async function init() {
        await loadNotifs();
        if (CTX.section === "order_detail" && CTX.orderId) await renderOrderDetail(CTX.orderId);
        else await renderDashboard();
    }

    document.addEventListener("DOMContentLoaded", init);
})();
