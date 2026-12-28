"""
Portal Independiente de Proveedores TEC-WIRE (prefijo /wire/portal/).
Autenticación y permisos completamente aislados del entorno interno.
Restricciones de seguridad aplicadas en backend:
- Solo visualiza órdenes asignadas a su empresa proveedora y propiedades autorizadas.
- No puede modificar la solicitud original, cambiar prioridades, eliminar órdenes,
  modificar asignaciones, cerrar definitivamente ni ver otros proveedores.
- Bloquea envío a validación si faltan datos o evidencias obligatorias.
"""
from datetime import datetime
import os
from flask import Blueprint, jsonify, redirect, render_template, request, send_file, session
from wire.context import db
from wire.constants import CLOSED_STATUSES, PROVIDER_ALLOWED_TRANSITIONS
from wire.models import (
    WireProviderUser,
    WireWorkOrder,
    WireOrderStatusHistory,
    WireOrderAssignmentHistory,
    WireOrderComment,
    WireOrderFile,
    WireNotification,
)
from wire.auth import (
    get_current_vendor_user,
    require_vendor_api_auth,
    require_vendor_view_auth,
    vendor_can_access_order,
    log_wire_audit,
)
from wire.services.sla import mark_first_response
from wire.services.storage import (
    save_uploaded_filestorage,
    get_abs_file_path,
    check_mandatory_evidences_for_validation,
)
from wire.services.email_service import notify_order_event

wire_portal_bp = Blueprint("wire_portal", __name__, url_prefix="/wire/portal")


def _vendor_orders_query(v_user):
    allowed_props = v_user.provider.get_property_ids()
    q = WireWorkOrder.query.filter(WireWorkOrder.assigned_provider_id == v_user.provider_id)
    if allowed_props:
        q = q.filter(WireWorkOrder.property_id.in_(allowed_props))
    else:
        q = q.filter(WireWorkOrder.id == -1)
    return q


# ==============================================================================
# VISTAS HTML DEL PORTAL DE PROVEEDORES
# ==============================================================================

@wire_portal_bp.route("")
@wire_portal_bp.route("/")
def portal_root():
    if get_current_vendor_user():
        return redirect("/wire/portal/dashboard")
    return redirect("/wire/portal/login")


@wire_portal_bp.route("/login", methods=["GET", "POST"])
def portal_login():
    if request.method == "GET":
        if get_current_vendor_user():
            return redirect("/wire/portal/dashboard")
        return render_template("wire/portal_login.html")

    data = request.get_json(silent=True) or request.form or {}
    username = (data.get("username") or "").strip().lower()
    password = data.get("password") or ""

    v_user = WireProviderUser.query.filter(
        db.or_(WireProviderUser.username == username, WireProviderUser.email == username)
    ).first()
    if not v_user or not v_user.is_active or not v_user.provider or not v_user.provider.is_active or not v_user.check_password(password):
        return jsonify({"error": "Credenciales de proveedor inválidas o cuenta inactiva."}), 401

    session["wire_vendor_user_id"] = v_user.id
    session["wire_vendor_provider_id"] = v_user.provider_id
    session.permanent = True
    v_user.last_login_at = datetime.utcnow()
    log_wire_audit("PROVIDER", v_user.full_name, "VENDOR_LOGIN", "WireProviderUser", v_user.id, details=f"Ingreso portal proveedor ({v_user.provider.name})", actor_id=v_user.id)
    db.session.commit()
    return jsonify({"message": "Sesión iniciada", "user": v_user.to_dict()})


@wire_portal_bp.route("/logout", methods=["POST"])
def portal_logout():
    v_user = get_current_vendor_user()
    if v_user:
        log_wire_audit("PROVIDER", v_user.full_name, "VENDOR_LOGOUT", "WireProviderUser", v_user.id, actor_id=v_user.id)
        db.session.commit()
    session.pop("wire_vendor_user_id", None)
    session.pop("wire_vendor_provider_id", None)
    return jsonify({"message": "Sesión de proveedor cerrada."})


@wire_portal_bp.route("/dashboard")
@require_vendor_view_auth
def portal_dashboard(v_user):
    return render_template("wire/portal_app.html", vendor_user=v_user, portal_section="dashboard", portal_order_id=None)


@wire_portal_bp.route("/orders/<int:order_id>")
@require_vendor_view_auth
def portal_order_view(v_user, order_id):
    return render_template("wire/portal_app.html", vendor_user=v_user, portal_section="order_detail", portal_order_id=order_id)


# ==============================================================================
# API REST EXCLUSIVA DEL PORTAL DE PROVEEDORES
# ==============================================================================

@wire_portal_bp.route("/api/me", methods=["GET"])
@require_vendor_api_auth
def portal_me(v_user):
    return jsonify({
        "user": v_user.to_dict(),
        "provider": {
            "id": v_user.provider.id,
            "name": v_user.provider.name,
            "authorized_modules": v_user.provider.get_modules(),
            "authorized_services": v_user.provider.get_services(),
            "properties": [
                {"id": lp.property_id, "name": lp.property_obj.name, "code": lp.property_obj.code}
                for lp in v_user.provider.property_links if lp.is_active and lp.property_obj
            ],
        },
    })


@wire_portal_bp.route("/api/dashboard", methods=["GET"])
@require_vendor_api_auth
def portal_dashboard_api(v_user):
    orders = _vendor_orders_query(v_user).order_by(WireWorkOrder.created_at.desc()).all()
    now = datetime.utcnow()
    kpis = {
        "pending": sum(1 for o in orders if o.status in ("Pendiente", "Asignado")),
        "assigned": sum(1 for o in orders if o.status == "Asignado"),
        "in_progress": sum(1 for o in orders if o.status in ("En proceso", "Instalación realizada", "Reparación realizada")),
        "sent_validation": sum(1 for o in orders if o.status == "En validación"),
        "returned": sum(1 for o in orders if o.status == "Requiere corrección"),
        "closed": sum(1 for o in orders if o.status == "Cerrado"),
        "overdue": sum(1 for o in orders if o.is_sla_overdue(now)),
    }
    return jsonify({
        "kpis": kpis,
        "orders": [o.to_dict(for_provider=True) for o in orders],
    })


@wire_portal_bp.route("/api/orders", methods=["GET"])
@require_vendor_api_auth
def portal_list_orders(v_user):
    q = _vendor_orders_query(v_user)
    status = (request.args.get("status") or "").strip()
    if status and status != "all":
        q = q.filter(WireWorkOrder.status == status)
    order_type = (request.args.get("order_type") or "").strip().upper()
    if order_type in ("INST", "REP"):
        q = q.filter(WireWorkOrder.order_type == order_type)
    prop_id = request.args.get("property_id")
    if prop_id and str(prop_id) not in ("all", ""):
        q = q.filter(WireWorkOrder.property_id == int(prop_id))
    search = (request.args.get("search") or "").strip()
    if search:
        term = f"%{search}%"
        q = q.filter(db.or_(WireWorkOrder.ticket_number.ilike(term), WireWorkOrder.location.ilike(term), WireWorkOrder.description.ilike(term)))
    orders = q.order_by(WireWorkOrder.created_at.desc()).all()
    return jsonify([o.to_dict(for_provider=True) for o in orders])


@wire_portal_bp.route("/api/orders/<int:order_id>", methods=["GET"])
@require_vendor_api_auth
def portal_order_detail(v_user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order or not vendor_can_access_order(v_user, order):
        return jsonify({"error": "Orden no encontrada o no autorizada para este proveedor."}), 404
    ev_ok, missing = check_mandatory_evidences_for_validation(order)
    res = order.to_dict(include_details=True, for_provider=True)
    res["evidence_check"] = {"complete": ev_ok, "missing": missing}
    res["allowed_next_statuses"] = PROVIDER_ALLOWED_TRANSITIONS.get(order.order_type, {}).get(order.status, [])
    return jsonify(res)


@wire_portal_bp.route("/api/orders/<int:order_id>/accept", methods=["POST"])
@require_vendor_api_auth
def portal_accept_order(v_user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order or not vendor_can_access_order(v_user, order):
        return jsonify({"error": "Orden no autorizada."}), 404
    if order.status in CLOSED_STATUSES:
        return jsonify({"error": "La orden ya está cerrada."}), 400

    data = request.get_json(silent=True) or {}
    scheduled = (data.get("scheduled_date") or "").strip()
    notes = (data.get("notes") or "").strip()

    prev_status = order.status
    mark_first_response(order)
    if scheduled:
        order.scheduled_date = scheduled
    if order.status == "Asignado":
        order.status = "En proceso"

    db.session.add(
        WireOrderAssignmentHistory(
            order_id=order.id,
            provider_id=v_user.provider_id,
            provider_name=v_user.provider.name,
            assignment_mode="MANUAL",
            action="ACCEPTED",
            reason=notes or f"Trabajo aceptado por {v_user.full_name}.",
            assigned_by=v_user.full_name,
        )
    )
    if prev_status != order.status:
        db.session.add(
            WireOrderStatusHistory(
                order_id=order.id,
                from_status=prev_status,
                to_status=order.status,
                actor_type="PROVIDER",
                actor_name=v_user.full_name,
                comment=notes or "Trabajo aceptado e iniciado por proveedor.",
            )
        )
    notify_order_event(order, "PROVIDER_CONFIRMED", extra_msg=f"Aceptado por {v_user.provider.name} ({v_user.full_name}). Programado: {order.scheduled_date or 'Por definir'}.")
    log_wire_audit("PROVIDER", v_user.full_name, "PROVIDER_ACCEPT", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=notes or "Aceptado", actor_id=v_user.id)
    db.session.commit()
    return jsonify({"message": "Trabajo aceptado correctamente.", "order": order.to_dict(include_details=True, for_provider=True)})


@wire_portal_bp.route("/api/orders/<int:order_id>/reject", methods=["POST"])
@require_vendor_api_auth
def portal_reject_order(v_user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order or not vendor_can_access_order(v_user, order):
        return jsonify({"error": "Orden no autorizada."}), 404
    if order.status not in ("Asignado", "Requiere corrección"):
        return jsonify({"error": "Solo se puede rechazar una orden recién asignada."}), 400

    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "").strip()
    if not reason:
        return jsonify({"error": "Debe ingresar una justificación obligatoria para rechazar la asignación."}), 400

    prev_status = order.status
    prov_name = v_user.provider.name
    order.assigned_provider_id = None
    order.assigned_at = None
    order.needs_manual_assignment = True
    order.status = "Pendiente"

    db.session.add(
        WireOrderAssignmentHistory(
            order_id=order.id,
            provider_id=v_user.provider_id,
            provider_name=prov_name,
            assignment_mode="MANUAL",
            action="REJECTED",
            reason=reason,
            assigned_by=v_user.full_name,
        )
    )
    db.session.add(
        WireOrderStatusHistory(
            order_id=order.id,
            from_status=prev_status,
            to_status="Pendiente",
            actor_type="PROVIDER",
            actor_name=v_user.full_name,
            comment=f"Asignación rechazada por {prov_name}: {reason}",
        )
    )
    notify_order_event(order, "PROVIDER_REJECTED", extra_msg=f"{prov_name} rechazó la orden. Motivo: {reason}. Requiere reasignación.")
    log_wire_audit("PROVIDER", v_user.full_name, "PROVIDER_REJECT", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=reason, actor_id=v_user.id)
    db.session.commit()
    return jsonify({"message": "Asignación rechazada y notificada a Telecomunicaciones."})


@wire_portal_bp.route("/api/orders/<int:order_id>/schedule", methods=["POST"])
@require_vendor_api_auth
def portal_schedule_order(v_user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order or not vendor_can_access_order(v_user, order):
        return jsonify({"error": "Orden no autorizada."}), 404
    if order.status in CLOSED_STATUSES:
        return jsonify({"error": "Orden cerrada."}), 400
    data = request.get_json(silent=True) or {}
    sched = (data.get("scheduled_date") or "").strip()
    if not sched:
        return jsonify({"error": "Especifica la fecha programada de intervención."}), 400
    order.scheduled_date = sched
    mark_first_response(order)
    db.session.add(WireOrderComment(order_id=order.id, author_type="PROVIDER", author_name=v_user.full_name, is_internal=False, message=f"Intervención programada para: {sched}"))
    log_wire_audit("PROVIDER", v_user.full_name, "PROVIDER_SCHEDULE", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=f"Programado: {sched}", actor_id=v_user.id)
    db.session.commit()
    return jsonify({"message": "Intervención programada.", "order": order.to_dict(include_details=True, for_provider=True)})


@wire_portal_bp.route("/api/orders/<int:order_id>/execution", methods=["POST"])
@require_vendor_api_auth
def portal_save_execution(v_user, order_id):
    """Registra datos técnicos del trabajo ejecutado sin alterar la solicitud original."""
    order = db.session.get(WireWorkOrder, order_id)
    if not order or not vendor_can_access_order(v_user, order):
        return jsonify({"error": "Orden no autorizada."}), 404
    if order.status in CLOSED_STATUSES:
        return jsonify({"error": "No se puede modificar una orden cerrada."}), 400

    data = request.get_json(silent=True) or {}
    mark_first_response(order)

    if order.order_type == "INST" and order.installation_detail:
        det = order.installation_detail
        if "actual_points_installed" in data and data["actual_points_installed"] not in ("", None):
            det.actual_points_installed = int(data["actual_points_installed"])
        if "installed_points_ids" in data:
            det.installed_points_ids = (data["installed_points_ids"] or "").strip()
        if "execution_description" in data:
            det.execution_description = (data["execution_description"] or "").strip()
        if "responsible_technician" in data:
            det.responsible_technician = (data["responsible_technician"] or "").strip()
    elif order.order_type == "REP" and order.repair_detail:
        det = order.repair_detail
        if "diagnosis" in data:
            det.diagnosis = (data["diagnosis"] or "").strip()
        if "work_performed" in data:
            det.work_performed = (data["work_performed"] or "").strip()
        if "materials_used" in data:
            det.materials_used = (data["materials_used"] or "").strip()
        if "responsible_technician" in data:
            det.responsible_technician = (data["responsible_technician"] or "").strip()

    log_wire_audit("PROVIDER", v_user.full_name, "PROVIDER_SAVE_EXECUTION", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details="Registro técnico de ejecución actualizado.", actor_id=v_user.id)
    db.session.commit()
    ev_ok, missing = check_mandatory_evidences_for_validation(order)
    res = order.to_dict(include_details=True, for_provider=True)
    res["evidence_check"] = {"complete": ev_ok, "missing": missing}
    return jsonify({"message": "Datos técnicos guardados.", "order": res})


@wire_portal_bp.route("/api/orders/<int:order_id>/status", methods=["POST"])
@require_vendor_api_auth
def portal_update_status(v_user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order or not vendor_can_access_order(v_user, order):
        return jsonify({"error": "Orden no autorizada."}), 404

    data = request.get_json(silent=True) or {}
    target_status = (data.get("status") or "").strip()
    comment = (data.get("comment") or "").strip()

    if target_status in CLOSED_STATUSES:
        return jsonify({"error": "Los proveedores no pueden cerrar definitivamente ni cancelar órdenes. Envía la orden a validación de Telecomunicaciones."}), 403

    allowed = PROVIDER_ALLOWED_TRANSITIONS.get(order.order_type, {}).get(order.status, [])
    if target_status not in allowed:
        return jsonify({"error": f"Transición no permitida desde '{order.status}' hacia '{target_status}'."}), 400

    # Bloqueo estricto de evidencias obligatorias al enviar a validación
    if target_status == "En validación":
        ev_ok, missing = check_mandatory_evidences_for_validation(order)
        if not ev_ok:
            return jsonify({
                "error": "No se puede enviar a validación: faltan datos o evidencias obligatorias.",
                "missing": missing,
            }), 400
        order.resolved_at = datetime.utcnow()

    prev_status = order.status
    mark_first_response(order)
    order.status = target_status

    db.session.add(
        WireOrderStatusHistory(
            order_id=order.id,
            from_status=prev_status,
            to_status=target_status,
            actor_type="PROVIDER",
            actor_name=v_user.full_name,
            comment=comment or f"Estado actualizado por proveedor a {target_status}",
        )
    )
    ev_type = "WORK_COMPLETED" if target_status in ("En validación", "Instalación realizada", "Reparación realizada") else "STATUS_CHANGED"
    notify_order_event(order, ev_type, extra_msg=f"{v_user.provider.name}: {prev_status} → {target_status}. {comment}")
    log_wire_audit("PROVIDER", v_user.full_name, "PROVIDER_UPDATE_STATUS", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=f"{prev_status} -> {target_status}. {comment}", actor_id=v_user.id)
    db.session.commit()
    return jsonify({"message": f"Orden actualizada a '{target_status}'.", "order": order.to_dict(include_details=True, for_provider=True)})


@wire_portal_bp.route("/api/orders/<int:order_id>/comments", methods=["POST"])
@require_vendor_api_auth
def portal_add_comment(v_user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order or not vendor_can_access_order(v_user, order):
        return jsonify({"error": "Orden no autorizada."}), 404
    data = request.get_json(silent=True) or {}
    msg = (data.get("message") or "").strip()
    if not msg:
        return jsonify({"error": "El comentario es obligatorio."}), 400
    c = WireOrderComment(order_id=order.id, author_type="PROVIDER", author_name=f"{v_user.full_name} ({v_user.provider.name})", is_internal=False, message=msg)
    db.session.add(c)
    db.session.commit()
    return jsonify(c.to_dict()), 201


@wire_portal_bp.route("/api/orders/<int:order_id>/files", methods=["POST"])
@require_vendor_api_auth
def portal_upload_evidence(v_user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order or not vendor_can_access_order(v_user, order):
        return jsonify({"error": "Orden no autorizada."}), 404
    if order.status in CLOSED_STATUSES:
        return jsonify({"error": "No se pueden subir evidencias a una orden cerrada."}), 400

    f = request.files.get("file")
    category = (request.form.get("category") or "EVIDENCE_INSTALLED").strip().upper()
    notes = (request.form.get("notes") or "").strip()
    vgroup = (request.form.get("version_group") or "").strip() or None
    require_img = category in ("EVIDENCE_BEFORE", "EVIDENCE_AFTER", "EVIDENCE_INSTALLED")

    try:
        rec = save_uploaded_filestorage(
            order, f, category=category, uploaded_by_type="PROVIDER", uploaded_by_name=f"{v_user.full_name} ({v_user.provider.name})", notes=notes, version_group=vgroup, require_image=require_img
        )
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400

    log_wire_audit("PROVIDER", v_user.full_name, "PROVIDER_UPLOAD_EVIDENCE", "WireOrderFile", rec.id, property_id=order.property_id, details=f"{order.ticket_number}: {rec.original_filename} (v{rec.version_number}, {category})", actor_id=v_user.id)
    db.session.commit()
    return jsonify(rec.to_dict()), 201


@wire_portal_bp.route("/api/files/<int:file_id>", methods=["GET"])
@require_vendor_api_auth
def portal_download_file(v_user, file_id):
    f_rec = db.session.get(WireOrderFile, file_id)
    if not f_rec or not vendor_can_access_order(v_user, f_rec.order):
        return jsonify({"error": "Archivo no autorizado."}), 403
    abs_path = get_abs_file_path(f_rec)
    if not os.path.exists(abs_path):
        return jsonify({"error": "Archivo no encontrado."}), 404
    inline = request.args.get("inline", "0") == "1"
    return send_file(abs_path, mimetype=f_rec.mime_type, as_attachment=not inline, download_name=f_rec.original_filename)


@wire_portal_bp.route("/api/notifications", methods=["GET", "POST"])
@require_vendor_api_auth
def portal_notifications(v_user):
    if request.method == "POST":
        WireNotification.query.filter_by(recipient_type="PROVIDER", provider_id=v_user.provider_id, is_read=False).update({"is_read": True}, synchronize_session=False)
        db.session.commit()
        return jsonify({"message": "Notificaciones marcadas como leídas."})

    notifs = WireNotification.query.filter_by(recipient_type="PROVIDER", provider_id=v_user.provider_id).order_by(WireNotification.created_at.desc()).limit(30).all()
    unread = sum(1 for n in notifs if not n.is_read)
    return jsonify({"unread_count": unread, "notifications": [n.to_dict() for n in notifs]})
