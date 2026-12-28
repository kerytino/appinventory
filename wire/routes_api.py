"""
API REST interna completa del módulo TEC-WIRE (prefijo /wire/api/).
Protegida por autenticación, RBAC, aislamiento por propiedad y auditoría.
"""
from collections import defaultdict
from datetime import datetime
from io import BytesIO
import json
import os
from flask import Blueprint, jsonify, request, send_file
from wire.context import db, User, Hotel
from wire.constants import (
    INSTALLATION_CABLING_TYPES,
    REPAIR_SERVICES,
    REPAIR_FAULT_TYPES,
    INSTALLATION_STATUSES,
    REPAIR_STATUSES,
    CLOSED_STATUSES,
    ASSIGNMENT_RULES,
    WIRE_INTERNAL_ROLES,
    DEFAULT_TIMEZONE,
)
from wire.models import (
    WireProperty,
    WireDepartment,
    WireUserPropertyAccess,
    WireProvider,
    WireProviderProperty,
    WireProviderUser,
    WireWorkOrder,
    WireInstallationDetail,
    WireRepairDetail,
    WireOrderStatusHistory,
    WireOrderComment,
    WireOrderFile,
    WireValidationRecord,
    WireSlaConfig,
    WireCalendarConfig,
    WireInboundEmail,
    WireNotification,
    WireAuditLog,
    WireSetting,
)
from wire.auth import (
    require_wire_api_auth,
    require_wire_telecom,
    get_wire_role,
    is_wire_telecom,
    get_allowed_property_ids,
    can_access_property,
    generate_next_ticket_number,
    log_wire_audit,
    get_internal_user,
    get_current_vendor_user,
    vendor_can_access_order,
)
from wire.services.sla import (
    initialize_order_sla,
    recalculate_order_sla_on_priority_change,
    pause_order_sla,
    resume_order_sla,
    finalize_order_sla_on_close,
    run_sla_monitor_job,
)
from wire.services.assignment import (
    auto_assign_order,
    manual_assign_order,
    get_assignment_settings,
)
from wire.services.storage import (
    save_uploaded_filestorage,
    get_abs_file_path,
    check_mandatory_evidences_for_validation,
)
from wire.services.email_service import (
    notify_order_event,
    get_wire_inbound_email_settings,
    get_wire_email_notification_settings,
    poll_inbound_imap_mailbox,
    process_inbound_email_payload,
)
from wire.services.pdf_service import (
    build_order_closure_pdf_bytes,
    generate_and_store_closure_pdf,
    build_report_pdf_bytes,
)
from wire.services.export_service import build_report_excel_bytes

wire_api_bp = Blueprint("wire_api", __name__, url_prefix="/wire/api")


def _extract_payload():
    """Admite tanto application/json como multipart/form-data (para formularios con adjuntos)."""
    if request.content_type and "multipart/form-data" in request.content_type.lower():
        raw_payload = request.form.get("payload")
        if raw_payload:
            try:
                return json.loads(raw_payload)
            except Exception:
                return dict(request.form)
        data = {}
        for key in request.form:
            vals = request.form.getlist(key)
            data[key] = vals if len(vals) > 1 else vals[0]
        return data
    return request.get_json(silent=True) or {}


def _filter_orders_query(user, args):
    allowed_props = get_allowed_property_ids(user)
    if not allowed_props:
        return WireWorkOrder.query.filter(WireWorkOrder.id == -1)

    q = WireWorkOrder.query.filter(WireWorkOrder.property_id.in_(allowed_props))

    order_type = (args.get("order_type") or args.get("module") or "").strip().upper()
    if order_type in ("INST", "REP"):
        q = q.filter(WireWorkOrder.order_type == order_type)

    prop_id = args.get("property_id")
    if prop_id and str(prop_id) not in ("all", ""):
        try:
            pid = int(prop_id)
            if pid not in allowed_props:
                return WireWorkOrder.query.filter(WireWorkOrder.id == -1)
            q = q.filter(WireWorkOrder.property_id == pid)
        except ValueError:
            pass

    dept_id = args.get("department_id")
    if dept_id and str(dept_id) not in ("all", ""):
        try:
            q = q.filter(WireWorkOrder.department_id == int(dept_id))
        except ValueError:
            pass

    provider_id = args.get("provider_id")
    if provider_id and str(provider_id) not in ("all", ""):
        if str(provider_id) == "unassigned":
            q = q.filter(WireWorkOrder.assigned_provider_id.is_(None))
        else:
            try:
                q = q.filter(WireWorkOrder.assigned_provider_id == int(provider_id))
            except ValueError:
                pass

    priority = args.get("priority")
    if priority and str(priority) not in ("all", ""):
        try:
            q = q.filter(WireWorkOrder.priority == int(priority))
        except ValueError:
            pass

    status = (args.get("status") or "").strip()
    if status and status != "all":
        if status == "open":
            q = q.filter(WireWorkOrder.status.notin_(CLOSED_STATUSES))
        else:
            q = q.filter(WireWorkOrder.status == status)

    date_from = (args.get("date_from") or "").strip()
    if date_from:
        try:
            q = q.filter(WireWorkOrder.created_at >= datetime.strptime(date_from, "%Y-%m-%d"))
        except ValueError:
            pass

    date_to = (args.get("date_to") or "").strip()
    if date_to:
        try:
            q = q.filter(WireWorkOrder.created_at <= datetime.strptime(date_to + " 23:59:59", "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            pass

    search = (args.get("search") or "").strip()
    if search:
        term = f"%{search}%"
        q = q.filter(
            db.or_(
                WireWorkOrder.ticket_number.ilike(term),
                WireWorkOrder.requester_name.ilike(term),
                WireWorkOrder.requester_email.ilike(term),
                WireWorkOrder.location.ilike(term),
                WireWorkOrder.specific_location.ilike(term),
                WireWorkOrder.description.ilike(term),
            )
        )

    return q


# ==============================================================================
# METADATA Y DASHBOARD
# ==============================================================================

@wire_api_bp.route("/meta", methods=["GET"])
@require_wire_api_auth
def get_wire_meta(user):
    allowed_props = get_allowed_property_ids(user)
    props = WireProperty.query.filter(WireProperty.id.in_(allowed_props)).order_by(WireProperty.name.asc()).all() if allowed_props else []
    depts = WireDepartment.query.filter(WireDepartment.property_id.in_(allowed_props)).order_by(WireDepartment.name.asc()).all() if allowed_props else []
    provs = WireProvider.query.order_by(WireProvider.name.asc()).all() if is_wire_telecom(user) else []
    slas = WireSlaConfig.query.order_by(WireSlaConfig.priority.asc()).all()
    return jsonify({
        "user": {
            "id": user.id,
            "username": user.username,
            "global_role": user.role,
            "wire_role": get_wire_role(user),
            "is_telecom": is_wire_telecom(user),
        },
        "catalogs": {
            "installation_cabling_types": INSTALLATION_CABLING_TYPES,
            "repair_services": REPAIR_SERVICES,
            "repair_fault_types": REPAIR_FAULT_TYPES,
            "installation_statuses": INSTALLATION_STATUSES,
            "repair_statuses": REPAIR_STATUSES,
            "assignment_rules": ASSIGNMENT_RULES,
            "wire_roles": WIRE_INTERNAL_ROLES,
        },
        "properties": [p.to_dict() for p in props],
        "departments": [d.to_dict() for d in depts],
        "providers": [p.to_dict() for p in provs],
        "sla_configs": [s.to_dict() for s in slas],
    })


@wire_api_bp.route("/dashboard", methods=["GET"])
@require_wire_api_auth
def get_wire_dashboard(user):
    orders = _filter_orders_query(user, request.args).order_by(WireWorkOrder.created_at.desc()).all()
    now = datetime.utcnow()

    inst_orders = [o for o in orders if o.order_type == "INST"]
    rep_orders = [o for o in orders if o.order_type == "REP"]

    kpis = {
        "total_requests": len(orders),
        "installations_total": len(inst_orders),
        "repairs_total": len(rep_orders),
        "installations_pending": sum(1 for o in inst_orders if o.status in ("Pendiente", "En revisión", "Asignado")),
        "repairs_pending": sum(1 for o in rep_orders if o.status in ("Pendiente", "Asignado")),
        "in_progress": sum(1 for o in orders if o.status in ("En proceso", "Instalación realizada", "Reparación realizada", "Requiere corrección")),
        "waiting_validation": sum(1 for o in orders if o.status == "En validación"),
        "closed_orders": sum(1 for o in orders if o.status == "Cerrado"),
        "sla_overdue": sum(1 for o in orders if o.is_sla_overdue(now)),
        "installations_in_progress": sum(1 for o in inst_orders if o.status in ("En proceso", "Instalación realizada", "Requiere corrección")),
        "repairs_in_progress": sum(1 for o in rep_orders if o.status in ("En proceso", "Reparación realizada", "Requiere corrección")),
        "installations_closed": sum(1 for o in inst_orders if o.status == "Cerrado"),
        "repairs_closed": sum(1 for o in rep_orders if o.status == "Cerrado"),
        "manual_review_count": sum(1 for o in orders if o.needs_manual_review and o.status not in CLOSED_STATUSES),
        "manual_assignment_count": sum(1 for o in orders if o.needs_manual_assignment and o.status not in CLOSED_STATUSES),
    }

    # Gráficos
    by_property = defaultdict(lambda: {"name": "", "installations": 0, "repairs": 0, "total": 0})
    inst_by_month = defaultdict(int)
    rep_by_month = defaultdict(int)
    cabling_types_count = defaultdict(int)
    by_provider = defaultdict(int)
    priority_dist = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
    sla_stats = {"on_track": 0, "warning": 0, "breached": 0, "met": 0, "paused": 0}

    for o in orders:
        pname = o.property_obj.name if o.property_obj else "Sin Propiedad"
        by_property[pname]["name"] = pname
        by_property[pname]["total"] += 1
        if o.order_type == "INST":
            by_property[pname]["installations"] += 1
        else:
            by_property[pname]["repairs"] += 1

        ym = o.created_at.strftime("%Y-%m") if o.created_at else "N/A"
        if o.order_type == "INST":
            inst_by_month[ym] += 1
            if o.installation_detail:
                for ct in o.installation_detail.get_cabling_types():
                    cabling_types_count[ct] += 1
        else:
            rep_by_month[ym] += 1
            if o.repair_detail and o.repair_detail.cabling_type:
                cabling_types_count[o.repair_detail.cabling_type] += 1

        prov_name = o.provider_obj.name if o.provider_obj else "Sin asignar"
        by_provider[prov_name] += 1

        if o.priority in priority_dist:
            priority_dist[o.priority] += 1

        s_state = o.get_sla_status_summary(now)["state"]
        if s_state == "MET":
            sla_stats["met"] += 1
        elif s_state == "BREACHED":
            sla_stats["breached"] += 1
        elif s_state == "WARNING":
            sla_stats["warning"] += 1
        elif s_state == "PAUSED":
            sla_stats["paused"] += 1
        elif s_state == "ON_TRACK":
            sla_stats["on_track"] += 1

    months_sorted = sorted(set(list(inst_by_month.keys()) + list(rep_by_month.keys())))[-12:]
    charts = {
        "by_property": sorted(by_property.values(), key=lambda x: x["total"], reverse=True),
        "months": months_sorted,
        "installations_by_month": [inst_by_month[m] for m in months_sorted],
        "repairs_by_month": [rep_by_month[m] for m in months_sorted],
        "cabling_types": [{"label": k, "count": v} for k, v in sorted(cabling_types_count.items(), key=lambda x: x[1], reverse=True)],
        "by_provider": [{"label": k, "count": v} for k, v in sorted(by_provider.items(), key=lambda x: x[1], reverse=True)],
        "sla_compliance": sla_stats,
        "priority_distribution": [{"priority": p, "label": f"Prioridad {p}", "count": priority_dist[p]} for p in range(1, 6)],
    }

    return jsonify({
        "kpis": kpis,
        "charts": charts,
        "recent_orders": [o.to_dict() for o in orders[:50]],
    })


# ==============================================================================
# NUEVAS INSTALACIONES Y REPARACIONES
# ==============================================================================

@wire_api_bp.route("/installations", methods=["GET"])
@require_wire_api_auth
def list_installations(user):
    args = dict(request.args)
    args["order_type"] = "INST"
    orders = _filter_orders_query(user, args).order_by(WireWorkOrder.created_at.desc()).all()
    return jsonify([o.to_dict() for o in orders])


@wire_api_bp.route("/installations", methods=["POST"])
@require_wire_api_auth
def create_installation(user):
    if get_wire_role(user) == "viewer":
        return jsonify({"error": "Tu perfil es de solo lectura en TEC-WIRE."}), 403

    data = _extract_payload()
    prop_id = data.get("property_id")
    if not prop_id:
        return jsonify({"error": "La propiedad es obligatoria."}), 400
    prop = db.session.get(WireProperty, int(prop_id))
    if not prop or not prop.is_active:
        return jsonify({"error": "Propiedad no encontrada o inactiva."}), 404
    if not can_access_property(user, prop.id):
        return jsonify({"error": "No tienes acceso autorizado a esta propiedad."}), 403

    req_name = (data.get("requester_name") or user.username or "").strip()
    req_email = (data.get("requester_email") or "").strip()
    location = (data.get("location") or "").strip()
    specific_location = (data.get("specific_location") or "").strip()
    description = (data.get("description") or "").strip()
    preferred_date = (data.get("preferred_date") or "").strip()

    if not req_name or not req_email or not location or not description:
        return jsonify({"error": "Completa los campos obligatorios: Solicitante, Correo, Ubicación y Descripción."}), 400

    dept_id = data.get("department_id")
    dept_other = (data.get("department_other") or "").strip()
    if str(dept_id) == "other" or not dept_id:
        dept_id_val = None
        if str(dept_id) == "other" and not dept_other:
            return jsonify({"error": "Debes especificar el departamento al seleccionar Otros."}), 400
    else:
        dept_id_val = int(dept_id)

    cabling_types = data.get("cabling_types") or []
    if isinstance(cabling_types, str):
        try:
            cabling_types = json.loads(cabling_types)
        except Exception:
            cabling_types = [cabling_types]
    if not isinstance(cabling_types, list) or len(cabling_types) == 0:
        return jsonify({"error": "Selecciona al menos un tipo de cableado."}), 400

    cabling_other = (data.get("cabling_types_other") or "").strip()
    if "Otros" in cabling_types and not cabling_other:
        return jsonify({"error": "Al seleccionar 'Otros' en tipo de cableado, el campo adicional es obligatorio."}), 400

    try:
        est_points = max(1, int(data.get("estimated_points") or 1))
        priority = max(1, min(5, int(data.get("priority") or 3)))
    except ValueError:
        return jsonify({"error": "Cantidad de puntos y prioridad deben ser numéricos."}), 400

    ticket = generate_next_ticket_number("INST")
    order = WireWorkOrder(
        ticket_number=ticket,
        order_type="INST",
        source="FORM",
        property_id=prop.id,
        department_id=dept_id_val,
        department_other=dept_other,
        requester_name=req_name,
        requester_email=req_email,
        requester_user_id=user.id,
        location=location,
        specific_location=specific_location,
        preferred_date=preferred_date,
        priority=priority,
        description=description,
        status="Pendiente",
        created_by_name=user.username,
    )
    initialize_order_sla(order)
    db.session.add(order)
    db.session.flush()

    detail = WireInstallationDetail(
        order_id=order.id,
        cabling_types=json.dumps(cabling_types, ensure_ascii=False),
        cabling_types_other=cabling_other,
        estimated_points=est_points,
    )
    db.session.add(detail)
    db.session.add(
        WireOrderStatusHistory(
            order_id=order.id,
            from_status="",
            to_status="Pendiente",
            actor_type="INTERNAL",
            actor_name=user.username,
            comment="Solicitud de nueva instalación registrada en TEC-WIRE.",
        )
    )

    # Adjuntos iniciales opcionales
    for f in request.files.getlist("files") + request.files.getlist("photos"):
        if f and f.filename:
            cat = "INITIAL_PHOTO" if (f.mimetype or "").startswith("image/") else "INITIAL_DOC"
            try:
                save_uploaded_filestorage(order, f, category=cat, uploaded_by_type="INTERNAL", uploaded_by_name=user.username)
            except ValueError as ve:
                db.session.rollback()
                return jsonify({"error": str(ve)}), 400

    # Asignación automática si aplica
    assigned_prov, assign_msg = auto_assign_order(order)
    notify_order_event(order, "NEW_REQUEST", extra_msg=f"Puntos estimados: {est_points}. {assign_msg}")
    if assigned_prov:
        notify_order_event(order, "ASSIGNED", extra_msg=f"Proveedor asignado: {assigned_prov.name}.")

    log_wire_audit(
        "INTERNAL",
        user.username,
        "CREATE_INSTALLATION",
        "WireWorkOrder",
        order.ticket_number,
        property_id=prop.id,
        details=f"Nueva instalación creada ({est_points} pts, P{priority}). {assign_msg}",
        actor_id=user.id,
    )
    db.session.commit()
    return jsonify({"message": f"Solicitud {ticket} registrada correctamente.", "order": order.to_dict(include_details=True)}), 201


@wire_api_bp.route("/repairs", methods=["GET"])
@require_wire_api_auth
def list_repairs(user):
    args = dict(request.args)
    args["order_type"] = "REP"
    orders = _filter_orders_query(user, args).order_by(WireWorkOrder.created_at.desc()).all()
    return jsonify([o.to_dict() for o in orders])


@wire_api_bp.route("/repairs", methods=["POST"])
@require_wire_api_auth
def create_repair(user):
    if get_wire_role(user) == "viewer":
        return jsonify({"error": "Tu perfil es de solo lectura en TEC-WIRE."}), 403

    data = _extract_payload()
    prop_id = data.get("property_id")
    if not prop_id:
        return jsonify({"error": "La propiedad es obligatoria."}), 400
    prop = db.session.get(WireProperty, int(prop_id))
    if not prop or not prop.is_active:
        return jsonify({"error": "Propiedad no encontrada o inactiva."}), 404
    if not can_access_property(user, prop.id):
        return jsonify({"error": "No tienes acceso autorizado a esta propiedad."}), 403

    req_name = (data.get("requester_name") or user.username or "").strip()
    req_email = (data.get("requester_email") or "").strip()
    location = (data.get("location") or "").strip()
    affected_point_id = (data.get("affected_point_id") or "").strip()
    cabling_type = (data.get("cabling_type") or "").strip()
    cabling_type_other = (data.get("cabling_type_other") or "").strip()
    affected_service = (data.get("affected_service") or "").strip()
    affected_service_other = (data.get("affected_service_other") or "").strip()
    fault_type = (data.get("fault_type") or "").strip()
    fault_type_other = (data.get("fault_type_other") or "").strip()
    description = (data.get("description") or "").strip()

    if not req_name or not location or not affected_point_id or not cabling_type or not affected_service or not fault_type or not description:
        return jsonify({"error": "Completa todos los campos obligatorios del formulario de reparación."}), 400

    if cabling_type == "Otros" and not cabling_type_other:
        return jsonify({"error": "Especifica el tipo de cableado al seleccionar 'Otros'."}), 400
    if affected_service == "Otros" and not affected_service_other:
        return jsonify({"error": "Especifica el servicio afectado al seleccionar 'Otros'."}), 400
    if fault_type == "Otros" and not fault_type_other:
        return jsonify({"error": "Especifica el tipo de avería al seleccionar 'Otros'."}), 400

    dept_id = data.get("department_id")
    dept_other = (data.get("department_other") or "").strip()
    if str(dept_id) == "other" or not dept_id:
        dept_id_val = None
        if str(dept_id) == "other" and not dept_other:
            return jsonify({"error": "Debes especificar el departamento al seleccionar Otros."}), 400
    else:
        dept_id_val = int(dept_id)

    try:
        priority = max(1, min(5, int(data.get("priority") or 3)))
    except ValueError:
        return jsonify({"error": "La prioridad debe estar entre 1 y 5."}), 400

    ticket = generate_next_ticket_number("REP")
    order = WireWorkOrder(
        ticket_number=ticket,
        order_type="REP",
        source="FORM",
        property_id=prop.id,
        department_id=dept_id_val,
        department_other=dept_other,
        requester_name=req_name,
        requester_email=req_email,
        requester_user_id=user.id,
        location=location,
        specific_location=(data.get("specific_location") or "").strip(),
        priority=priority,
        description=description,
        status="Pendiente",
        created_by_name=user.username,
    )
    initialize_order_sla(order)
    db.session.add(order)
    db.session.flush()

    detail = WireRepairDetail(
        order_id=order.id,
        affected_point_id=affected_point_id,
        cabling_type=cabling_type,
        cabling_type_other=cabling_type_other,
        affected_service=affected_service,
        affected_service_other=affected_service_other,
        fault_type=fault_type,
        fault_type_other=fault_type_other,
    )
    db.session.add(detail)
    db.session.add(
        WireOrderStatusHistory(
            order_id=order.id,
            from_status="",
            to_status="Pendiente",
            actor_type="INTERNAL",
            actor_name=user.username,
            comment=f"Solicitud de reparación registrada (Punto: {affected_point_id}, Avería: {fault_type}).",
        )
    )

    for f in request.files.getlist("files") + request.files.getlist("photos"):
        if f and f.filename:
            cat = "INITIAL_PHOTO" if (f.mimetype or "").startswith("image/") else "INITIAL_DOC"
            try:
                save_uploaded_filestorage(order, f, category=cat, uploaded_by_type="INTERNAL", uploaded_by_name=user.username)
            except ValueError as ve:
                db.session.rollback()
                return jsonify({"error": str(ve)}), 400

    assigned_prov, assign_msg = auto_assign_order(order)
    notify_order_event(order, "NEW_REQUEST", extra_msg=f"Punto afectado: {affected_point_id} | Avería: {fault_type}. {assign_msg}")
    if assigned_prov:
        notify_order_event(order, "ASSIGNED", extra_msg=f"Proveedor asignado: {assigned_prov.name}.")

    log_wire_audit(
        "INTERNAL",
        user.username,
        "CREATE_REPAIR",
        "WireWorkOrder",
        order.ticket_number,
        property_id=prop.id,
        details=f"Reparación creada (Punto {affected_point_id}, {fault_type}, P{priority}). {assign_msg}",
        actor_id=user.id,
    )
    db.session.commit()
    return jsonify({"message": f"Solicitud {ticket} registrada correctamente.", "order": order.to_dict(include_details=True)}), 201


# ==============================================================================
# ÓRDENES DE TRABAJO, ASIGNACIÓN, VALIDACIÓN, PAUSAS SLA, ARCHIVOS Y PDF
# ==============================================================================

@wire_api_bp.route("/orders", methods=["GET"])
@require_wire_api_auth
def list_orders(user):
    q = _filter_orders_query(user, request.args)
    sort_by = request.args.get("sort_by", "created_at")
    sort_dir = request.args.get("sort_dir", "desc")

    col_map = {
        "created_at": WireWorkOrder.created_at,
        "ticket_number": WireWorkOrder.ticket_number,
        "priority": WireWorkOrder.priority,
        "status": WireWorkOrder.status,
        "sla_resolution_due_at": WireWorkOrder.sla_resolution_due_at,
    }
    col = col_map.get(sort_by, WireWorkOrder.created_at)
    q = q.order_by(col.asc() if sort_dir == "asc" else col.desc())

    all_orders = q.all()

    # Filtro opcional por tipo de cableado o SLA vencido
    cabling_filter = (request.args.get("cabling_type") or "").strip().lower()
    if cabling_filter and cabling_filter != "all":
        filtered = []
        for o in all_orders:
            if o.order_type == "INST" and o.installation_detail:
                if any(cabling_filter in c.lower() for c in o.installation_detail.get_cabling_types()):
                    filtered.append(o)
            elif o.order_type == "REP" and o.repair_detail:
                if cabling_filter in (o.repair_detail.cabling_type or "").lower() or cabling_filter in (o.repair_detail.affected_service or "").lower():
                    filtered.append(o)
        all_orders = filtered

    if request.args.get("sla_overdue") == "true":
        all_orders = [o for o in all_orders if o.is_sla_overdue()]

    page = max(1, int(request.args.get("page") or 1))
    per_page = min(200, max(5, int(request.args.get("per_page") or 25)))
    total = len(all_orders)
    start = (page - 1) * per_page
    paged = all_orders[start:start + per_page]

    return jsonify({
        "orders": [o.to_dict() for o in paged],
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": max(1, (total + per_page - 1) // per_page),
    })


@wire_api_bp.route("/orders/<int:order_id>", methods=["GET"])
@require_wire_api_auth
def get_order_detail(user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order:
        return jsonify({"error": "Orden no encontrada."}), 404
    if not can_access_property(user, order.property_id):
        return jsonify({"error": "No autorizado para consultar esta propiedad."}), 403
    ok_ev, missing_ev = check_mandatory_evidences_for_validation(order)
    res = order.to_dict(include_details=True)
    res["evidence_check"] = {"complete": ok_ev, "missing": missing_ev}
    return jsonify(res)


@wire_api_bp.route("/orders/<int:order_id>", methods=["PUT"])
@require_wire_telecom
def update_order_internal(user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order:
        return jsonify({"error": "Orden no encontrada."}), 404
    data = request.get_json(silent=True) or {}

    if "property_id" in data and data["property_id"]:
        order.property_id = int(data["property_id"])
    if "department_id" in data:
        order.department_id = int(data["department_id"]) if data["department_id"] else None
    if "location" in data:
        order.location = (data["location"] or "").strip()
    if "specific_location" in data:
        order.specific_location = (data["specific_location"] or "").strip()
    if "scheduled_date" in data:
        order.scheduled_date = (data["scheduled_date"] or "").strip()
    if "needs_manual_review" in data:
        order.needs_manual_review = bool(data["needs_manual_review"])
    if "priority" in data and data["priority"]:
        new_p = max(1, min(5, int(data["priority"])))
        if new_p != order.priority:
            old_p = order.priority
            order.priority = new_p
            recalculate_order_sla_on_priority_change(order)
            log_wire_audit("INTERNAL", user.username, "CHANGE_PRIORITY", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=f"Prioridad {old_p} -> {new_p}", actor_id=user.id)

    db.session.commit()
    return jsonify({"message": "Orden actualizada.", "order": order.to_dict(include_details=True)})


@wire_api_bp.route("/orders/<int:order_id>/assign", methods=["POST"])
@require_wire_telecom
def assign_order_manual_api(user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order:
        return jsonify({"error": "Orden no encontrada."}), 404
    if order.status in CLOSED_STATUSES:
        return jsonify({"error": "No se puede asignar una orden cerrada o cancelada."}), 400

    data = request.get_json(silent=True) or {}
    provider_id = data.get("provider_id")
    reason = (data.get("reason") or "").strip()
    if not provider_id:
        return jsonify({"error": "Debes seleccionar un proveedor."}), 400

    ok, res = manual_assign_order(order, provider_id, user.username, actor_id=user.id, reason=reason)
    if not ok:
        return jsonify({"error": res}), 400

    notify_order_event(order, "ASSIGNED", extra_msg=f"Asignación manual a {res.name}. {reason}".strip())
    db.session.commit()
    return jsonify({"message": f"Orden asignada a {res.name}.", "order": order.to_dict(include_details=True)})


@wire_api_bp.route("/orders/<int:order_id>/auto-assign", methods=["POST"])
@require_wire_telecom
def retry_auto_assign_api(user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order:
        return jsonify({"error": "Orden no encontrada."}), 404
    order.needs_manual_review = False
    prov, msg = auto_assign_order(order, actor_name=f"{user.username} (Auto)")
    if prov:
        notify_order_event(order, "ASSIGNED", extra_msg=msg)
    db.session.commit()
    return jsonify({"assigned": prov is not None, "message": msg, "order": order.to_dict(include_details=True)})


@wire_api_bp.route("/orders/<int:order_id>/status", methods=["POST"])
@require_wire_telecom
def change_order_status_internal(user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order:
        return jsonify({"error": "Orden no encontrada."}), 404
    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip()
    comment = (data.get("comment") or "").strip()

    valid = INSTALLATION_STATUSES if order.order_type == "INST" else REPAIR_STATUSES
    if new_status not in valid:
        return jsonify({"error": f"Estado '{new_status}' no válido para este tipo de orden."}), 400
    if new_status == "Cerrado":
        return jsonify({"error": "Para cerrar definitivamente utiliza el flujo oficial de Validación y Cierre."}), 400

    prev_status = order.status
    order.status = new_status
    db.session.add(
        WireOrderStatusHistory(
            order_id=order.id,
            from_status=prev_status,
            to_status=new_status,
            actor_type="INTERNAL",
            actor_name=user.username,
            comment=comment or f"Estado actualizado a {new_status}",
        )
    )
    notify_order_event(order, "STATUS_CHANGED", extra_msg=f"Estado: {prev_status} → {new_status}. {comment}")
    log_wire_audit("INTERNAL", user.username, "UPDATE_STATUS", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=f"{prev_status} -> {new_status}. {comment}", actor_id=user.id)
    db.session.commit()
    return jsonify({"message": f"Estado actualizado a {new_status}.", "order": order.to_dict(include_details=True)})


@wire_api_bp.route("/orders/<int:order_id>/validate", methods=["POST"])
@require_wire_telecom
def validate_order_api(user, order_id):
    """
    Validación y cierre definitivo por Telecomunicaciones:
    - APPROVE_CLOSE: valida evidencias, calcula SLA final, genera PDF corporativo, notifica y cierra.
    - RETURN_CORRECTION: exige motivo obligatorio, devuelve a 'Requiere corrección' y notifica al proveedor.
    - REQUEST_INFO: registra solicitud de información adicional y notifica al proveedor.
    """
    order = db.session.get(WireWorkOrder, order_id)
    if not order:
        return jsonify({"error": "Orden no encontrada."}), 404
    if order.status in CLOSED_STATUSES:
        return jsonify({"error": "La orden ya se encuentra cerrada o cancelada."}), 400

    data = request.get_json(silent=True) or {}
    action = (data.get("action") or "").strip().upper()
    reason = (data.get("reason") or "").strip()

    if action not in ("APPROVE_CLOSE", "RETURN_CORRECTION", "REQUEST_INFO"):
        return jsonify({"error": "Acción inválida. Use APPROVE_CLOSE, RETURN_CORRECTION o REQUEST_INFO."}), 400

    prev_status = order.status

    if action == "RETURN_CORRECTION":
        if not reason:
            return jsonify({"error": "El motivo es obligatorio al devolver una orden para corrección."}), 400
        order.status = "Requiere corrección"
        db.session.add(WireValidationRecord(order_id=order.id, action=action, reason=reason, validator_user_id=user.id, validator_name=user.username))
        db.session.add(WireOrderStatusHistory(order_id=order.id, from_status=prev_status, to_status="Requiere corrección", actor_type="INTERNAL", actor_name=user.username, comment=f"Devuelto para corrección: {reason}"))
        db.session.add(WireOrderComment(order_id=order.id, author_type="INTERNAL", author_name=user.username, is_internal=False, message=f"[DEVOLUCIÓN PARA CORRECCIÓN] {reason}"))
        notify_order_event(order, "RETURNED", extra_msg=f"Motivo: {reason}")
        log_wire_audit("INTERNAL", user.username, "RETURN_FOR_CORRECTION", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=reason, actor_id=user.id)
        db.session.commit()
        return jsonify({"message": "Orden devuelta al proveedor para corrección.", "order": order.to_dict(include_details=True)})

    if action == "REQUEST_INFO":
        if not reason:
            return jsonify({"error": "Especifica la información adicional requerida."}), 400
        db.session.add(WireValidationRecord(order_id=order.id, action=action, reason=reason, validator_user_id=user.id, validator_name=user.username))
        db.session.add(WireOrderComment(order_id=order.id, author_type="INTERNAL", author_name=user.username, is_internal=False, message=f"[SOLICITUD DE INFORMACIÓN ADICIONAL] {reason}"))
        notify_order_event(order, "INFO_REQUESTED", extra_msg=reason)
        log_wire_audit("INTERNAL", user.username, "REQUEST_INFO", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=reason, actor_id=user.id)
        db.session.commit()
        return jsonify({"message": "Solicitud de información enviada.", "order": order.to_dict(include_details=True)})

    # APPROVE_CLOSE
    ev_ok, missing = check_mandatory_evidences_for_validation(order)
    if not ev_ok:
        return jsonify({"error": "No se puede aprobar y cerrar: faltan datos o evidencias obligatorias.", "missing": missing}), 400

    order.status = "Cerrado"
    order.validated_by_user_id = user.id
    order.validated_by_name = user.username
    order.validated_at = datetime.utcnow()
    order.closure_notes = reason
    finalize_order_sla_on_close(order)

    db.session.add(WireValidationRecord(order_id=order.id, action=action, reason=reason or "Aprobado y cerrado por Telecomunicaciones.", validator_user_id=user.id, validator_name=user.username))
    db.session.add(WireOrderStatusHistory(order_id=order.id, from_status=prev_status, to_status="Cerrado", actor_type="INTERNAL", actor_name=user.username, comment=reason or "Validado y cerrado definitivamente."))
    db.session.flush()

    pdf_file = generate_and_store_closure_pdf(order, user.username)
    notify_order_event(order, "CLOSED", extra_msg=f"Validado y cerrado por {user.username}. Acta PDF generada ({pdf_file.original_filename}).")
    log_wire_audit("INTERNAL", user.username, "VALIDATE_AND_CLOSE", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=f"Cerrado con SLA {'cumplido' if order.sla_resolution_met else 'incumplido'}. PDF #{pdf_file.id}", actor_id=user.id)
    db.session.commit()
    return jsonify({"message": f"Orden {order.ticket_number} validada y cerrada. Acta PDF generada.", "order": order.to_dict(include_details=True)})


@wire_api_bp.route("/orders/<int:order_id>/sla/pause", methods=["POST"])
@require_wire_telecom
def pause_sla_api(user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order:
        return jsonify({"error": "Orden no encontrada."}), 404
    data = request.get_json(silent=True) or {}
    ok, res = pause_order_sla(order, data.get("reason", ""), user.username)
    if not ok:
        return jsonify({"error": res}), 400
    log_wire_audit("INTERNAL", user.username, "SLA_PAUSE", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=res.reason, actor_id=user.id)
    db.session.commit()
    return jsonify({"message": "SLA pausado correctamente.", "order": order.to_dict(include_details=True)})


@wire_api_bp.route("/orders/<int:order_id>/sla/resume", methods=["POST"])
@require_wire_telecom
def resume_sla_api(user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order:
        return jsonify({"error": "Orden no encontrada."}), 404
    ok, res = resume_order_sla(order, user.username)
    if not ok:
        return jsonify({"error": res}), 400
    log_wire_audit("INTERNAL", user.username, "SLA_RESUME", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=f"SLA reanudado tras {res} segundos en pausa.", actor_id=user.id)
    db.session.commit()
    return jsonify({"message": "SLA reanudado correctamente.", "order": order.to_dict(include_details=True)})


@wire_api_bp.route("/orders/<int:order_id>/comments", methods=["POST"])
@require_wire_api_auth
def add_order_comment_internal(user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order:
        return jsonify({"error": "Orden no encontrada."}), 404
    if not can_access_property(user, order.property_id):
        return jsonify({"error": "No autorizado."}), 403
    data = request.get_json(silent=True) or {}
    msg = (data.get("message") or "").strip()
    if not msg:
        return jsonify({"error": "El comentario no puede estar vacío."}), 400
    is_internal = bool(data.get("is_internal", False))
    c = WireOrderComment(order_id=order.id, author_type="INTERNAL", author_name=user.username, is_internal=is_internal, message=msg)
    db.session.add(c)
    log_wire_audit("INTERNAL", user.username, "ADD_COMMENT", "WireWorkOrder", order.ticket_number, property_id=order.property_id, details=msg[:200], actor_id=user.id)
    db.session.commit()
    return jsonify(c.to_dict()), 201


@wire_api_bp.route("/orders/<int:order_id>/files", methods=["POST"])
@require_wire_api_auth
def upload_order_file_internal(user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order:
        return jsonify({"error": "Orden no encontrada."}), 404
    if not can_access_property(user, order.property_id):
        return jsonify({"error": "No autorizado."}), 403
    if get_wire_role(user) == "viewer":
        return jsonify({"error": "Tu perfil es de solo lectura."}), 403

    f = request.files.get("file")
    category = (request.form.get("category") or "OTHER").strip().upper()
    notes = (request.form.get("notes") or "").strip()
    vgroup = (request.form.get("version_group") or "").strip() or None
    require_img = category in ("EVIDENCE_BEFORE", "EVIDENCE_AFTER", "EVIDENCE_INSTALLED")

    try:
        rec = save_uploaded_filestorage(
            order, f, category=category, uploaded_by_type="INTERNAL", uploaded_by_name=user.username, notes=notes, version_group=vgroup, require_image=require_img
        )
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400

    log_wire_audit("INTERNAL", user.username, "UPLOAD_FILE", "WireOrderFile", rec.id, property_id=order.property_id, details=f"{order.ticket_number}: {rec.original_filename} (v{rec.version_number}, {category})", actor_id=user.id)
    db.session.commit()
    return jsonify(rec.to_dict()), 201


@wire_api_bp.route("/orders/<int:order_id>/pdf", methods=["GET"])
@require_wire_api_auth
def download_order_pdf_internal(user, order_id):
    order = db.session.get(WireWorkOrder, order_id)
    if not order:
        return jsonify({"error": "Orden no encontrada."}), 404
    if not can_access_property(user, order.property_id):
        return jsonify({"error": "No autorizado."}), 403

    pdf_bytes = build_order_closure_pdf_bytes(order)
    fname = f"TEC-WIRE_{order.ticket_number}.pdf"
    return send_file(BytesIO(pdf_bytes), mimetype="application/pdf", as_attachment=True, download_name=fname)


@wire_api_bp.route("/files/<int:file_id>", methods=["GET"])
def download_protected_wire_file(file_id):
    """
    Descarga protegida de evidencias/documentos (sin enlaces públicos permanentes).
    Valida sesión interna (por propiedad) o sesión de proveedor (por orden asignada).
    """
    f_rec = db.session.get(WireOrderFile, file_id)
    if not f_rec:
        return jsonify({"error": "Archivo no encontrado."}), 404
    order = f_rec.order

    internal_user = get_internal_user()
    vendor_user = get_current_vendor_user()

    authorized = False
    if internal_user and can_access_property(internal_user, order.property_id):
        authorized = True
    elif vendor_user and vendor_can_access_order(vendor_user, order):
        authorized = True

    if not authorized:
        return jsonify({"error": "No autorizado para acceder a este archivo."}), 403

    try:
        abs_path = get_abs_file_path(f_rec)
    except ValueError:
        return jsonify({"error": "Ruta inválida."}), 400
    if not os.path.exists(abs_path):
        return jsonify({"error": "El archivo físico no existe en almacenamiento."}), 404

    inline = request.args.get("inline", "0") == "1"
    return send_file(abs_path, mimetype=f_rec.mime_type, as_attachment=not inline, download_name=f_rec.original_filename)


# ==============================================================================
# PROPIEDADES Y DEPARTAMENTOS (DINÁMICOS)
# ==============================================================================

@wire_api_bp.route("/properties", methods=["GET"])
@require_wire_api_auth
def list_properties(user):
    allowed = get_allowed_property_ids(user)
    props = WireProperty.query.filter(WireProperty.id.in_(allowed)).order_by(WireProperty.name.asc()).all() if allowed else []
    include_stats = request.args.get("stats", "1") == "1"
    return jsonify([p.to_dict(include_stats=include_stats) for p in props])


@wire_api_bp.route("/properties", methods=["POST"])
@require_wire_telecom
def create_property(user):
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    code = (data.get("code") or "").strip().upper()
    if not name or not code:
        return jsonify({"error": "Nombre y código de propiedad son obligatorios."}), 400
    if WireProperty.query.filter(db.or_(WireProperty.name == name, WireProperty.code == code)).first():
        return jsonify({"error": "Ya existe una propiedad con ese nombre o código."}), 400

    # Vincular o reflejar en tabla Hotel existente sin romper nada
    hotel_id = None
    if Hotel is not None:
        h = Hotel.query.filter(db.or_(Hotel.name == name, Hotel.sigla == code)).first()
        if not h:
            h = Hotel(name=name, sigla=code)
            db.session.add(h)
            db.session.flush()
        hotel_id = h.id

    prop = WireProperty(
        hotel_id=hotel_id,
        name=name,
        code=code,
        is_active=bool(data.get("is_active", True)),
        timezone=(data.get("timezone") or DEFAULT_TIMEZONE).strip(),
        address=(data.get("address") or "").strip(),
        contact_email=(data.get("contact_email") or "").strip(),
        notes=(data.get("notes") or "").strip(),
    )
    db.session.add(prop)
    db.session.flush()
    log_wire_audit("INTERNAL", user.username, "CREATE_PROPERTY", "WireProperty", prop.id, property_id=prop.id, details=f"Propiedad {name} ({code}) creada.", actor_id=user.id)
    db.session.commit()
    return jsonify(prop.to_dict(include_stats=True)), 201


@wire_api_bp.route("/properties/<int:prop_id>", methods=["PUT"])
@require_wire_telecom
def update_property(user, prop_id):
    prop = db.session.get(WireProperty, prop_id)
    if not prop:
        return jsonify({"error": "Propiedad no encontrada."}), 404
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or prop.name).strip()
    code = (data.get("code") or prop.code).strip().upper()

    conflict = WireProperty.query.filter(db.or_(WireProperty.name == name, WireProperty.code == code), WireProperty.id != prop.id).first()
    if conflict:
        return jsonify({"error": "Otra propiedad ya utiliza ese nombre o código."}), 400

    prop.name = name
    prop.code = code
    if "is_active" in data:
        prop.is_active = bool(data["is_active"])
    if "timezone" in data:
        prop.timezone = (data["timezone"] or DEFAULT_TIMEZONE).strip()
    if "address" in data:
        prop.address = (data["address"] or "").strip()
    if "contact_email" in data:
        prop.contact_email = (data["contact_email"] or "").strip()
    if "notes" in data:
        prop.notes = (data["notes"] or "").strip()

    log_wire_audit("INTERNAL", user.username, "UPDATE_PROPERTY", "WireProperty", prop.id, property_id=prop.id, details=f"Propiedad {name} ({code}) actualizada (activa={prop.is_active}).", actor_id=user.id)
    db.session.commit()
    return jsonify(prop.to_dict(include_stats=True))


@wire_api_bp.route("/properties/<int:prop_id>/users", methods=["GET", "POST"])
@require_wire_telecom
def manage_property_users(user, prop_id):
    prop = db.session.get(WireProperty, prop_id)
    if not prop:
        return jsonify({"error": "Propiedad no encontrada."}), 404

    if request.method == "GET":
        all_users = User.query.order_by(User.username.asc()).all() if User else []
        accesses = {a.user_id: a for a in WireUserPropertyAccess.query.filter_by(property_id=prop_id).all()}
        return jsonify([
            {
                "user_id": u.id,
                "username": u.username,
                "global_role": u.role,
                "assigned": u.id in accesses,
                "wire_role": accesses[u.id].wire_role if u.id in accesses else "property_user",
            }
            for u in all_users
        ])

    data = request.get_json(silent=True) or {}
    assignments = data.get("users") or []
    WireUserPropertyAccess.query.filter_by(property_id=prop_id).delete()
    for item in assignments:
        if item.get("assigned"):
            db.session.add(
                WireUserPropertyAccess(
                    user_id=int(item["user_id"]),
                    property_id=prop_id,
                    wire_role=item.get("wire_role") or "property_user",
                    can_manage=item.get("wire_role") in ("admin", "telecom"),
                )
            )
    log_wire_audit("INTERNAL", user.username, "UPDATE_PROPERTY_USERS", "WireProperty", prop_id, property_id=prop_id, details="Usuarios asociados actualizados.", actor_id=user.id)
    db.session.commit()
    return jsonify({"message": "Usuarios de propiedad actualizados."})


@wire_api_bp.route("/departments", methods=["GET"])
@require_wire_api_auth
def list_departments(user):
    allowed = get_allowed_property_ids(user)
    if not allowed:
        return jsonify([])
    q = WireDepartment.query.filter(WireDepartment.property_id.in_(allowed))
    pid = request.args.get("property_id")
    if pid and str(pid) not in ("all", ""):
        q = q.filter(WireDepartment.property_id == int(pid))
    depts = q.order_by(WireDepartment.property_id.asc(), WireDepartment.name.asc()).all()
    return jsonify([d.to_dict() for d in depts])


@wire_api_bp.route("/departments", methods=["POST"])
@require_wire_telecom
def create_department(user):
    data = request.get_json(silent=True) or {}
    pid = data.get("property_id")
    name = (data.get("name") or "").strip()
    if not pid or not name:
        return jsonify({"error": "Propiedad y nombre de departamento son obligatorios."}), 400
    if WireDepartment.query.filter_by(property_id=int(pid), name=name).first():
        return jsonify({"error": "Ese departamento ya existe en la propiedad seleccionada."}), 400
    dept = WireDepartment(
        property_id=int(pid),
        name=name,
        code=(data.get("code") or "").strip().upper(),
        is_active=bool(data.get("is_active", True)),
    )
    db.session.add(dept)
    db.session.flush()
    log_wire_audit("INTERNAL", user.username, "CREATE_DEPARTMENT", "WireDepartment", dept.id, property_id=dept.property_id, details=f"Departamento {name} creado.", actor_id=user.id)
    db.session.commit()
    return jsonify(dept.to_dict()), 201


@wire_api_bp.route("/departments/<int:dept_id>", methods=["PUT", "DELETE"])
@require_wire_telecom
def modify_department(user, dept_id):
    dept = db.session.get(WireDepartment, dept_id)
    if not dept:
        return jsonify({"error": "Departamento no encontrado."}), 404
    if request.method == "DELETE":
        if WireWorkOrder.query.filter_by(department_id=dept.id).count() > 0:
            dept.is_active = False
            db.session.commit()
            return jsonify({"message": "Departamento desactivado (tiene órdenes históricas asociadas)."})
        db.session.delete(dept)
        db.session.commit()
        return jsonify({"message": "Departamento eliminado."})

    data = request.get_json(silent=True) or {}
    if "name" in data and data["name"].strip():
        dept.name = data["name"].strip()
    if "code" in data:
        dept.code = (data["code"] or "").strip().upper()
    if "is_active" in data:
        dept.is_active = bool(data["is_active"])
    db.session.commit()
    return jsonify(dept.to_dict())


# ==============================================================================
# PROVEEDORES Y CUENTAS DEL PORTAL DE PROVEEDORES
# ==============================================================================

@wire_api_bp.route("/providers", methods=["GET"])
@require_wire_telecom
def list_providers(user):
    provs = WireProvider.query.order_by(WireProvider.assignment_priority.asc(), WireProvider.name.asc()).all()
    return jsonify([p.to_dict(include_metrics=True) for p in provs])


@wire_api_bp.route("/providers", methods=["POST"])
@require_wire_telecom
def create_provider(user):
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "El nombre de la empresa proveedora es obligatorio."}), 400
    if WireProvider.query.filter(db.func.lower(WireProvider.name) == name.lower()).first():
        return jsonify({"error": "Ya existe un proveedor con ese nombre."}), 400

    modules = data.get("authorized_modules") or ["INST", "REP"]
    services = data.get("authorized_services") or []
    prov = WireProvider(
        name=name,
        rnc=(data.get("rnc") or "").strip(),
        contact_name=(data.get("contact_name") or "").strip(),
        email=(data.get("email") or "").strip(),
        phone=(data.get("phone") or "").strip(),
        address=(data.get("address") or "").strip(),
        is_active=bool(data.get("is_active", True)),
        is_available=bool(data.get("is_available", True)),
        assignment_priority=int(data.get("assignment_priority") or 10),
        authorized_modules=json.dumps(modules, ensure_ascii=False),
        authorized_services=json.dumps(services, ensure_ascii=False),
        max_active_orders=int(data.get("max_active_orders") or 50),
        notes=(data.get("notes") or "").strip(),
    )
    db.session.add(prov)
    db.session.flush()

    for pid in data.get("property_ids") or []:
        db.session.add(WireProviderProperty(provider_id=prov.id, property_id=int(pid), is_active=True))

    log_wire_audit("INTERNAL", user.username, "CREATE_PROVIDER", "WireProvider", prov.id, details=f"Proveedor '{name}' creado.", actor_id=user.id)
    db.session.commit()
    return jsonify(prov.to_dict(include_metrics=True)), 201


@wire_api_bp.route("/providers/<int:prov_id>", methods=["PUT", "DELETE"])
@require_wire_telecom
def update_or_delete_provider(user, prov_id):
    prov = db.session.get(WireProvider, prov_id)
    if not prov:
        return jsonify({"error": "Proveedor no encontrado."}), 404

    if request.method == "DELETE":
        if WireWorkOrder.query.filter_by(assigned_provider_id=prov.id).count() > 0:
            prov.is_active = False
            prov.is_available = False
            db.session.commit()
            return jsonify({"message": "Proveedor desactivado para conservar su historial de órdenes."})
        db.session.delete(prov)
        db.session.commit()
        return jsonify({"message": "Proveedor eliminado."})

    data = request.get_json(silent=True) or {}
    if "name" in data and data["name"].strip():
        prov.name = data["name"].strip()
    for field in ("rnc", "contact_name", "email", "phone", "address", "notes"):
        if field in data:
            setattr(prov, field, (data[field] or "").strip())
    if "is_active" in data:
        prov.is_active = bool(data["is_active"])
    if "is_available" in data:
        prov.is_available = bool(data["is_available"])
    if "assignment_priority" in data:
        prov.assignment_priority = int(data["assignment_priority"] or 10)
    if "max_active_orders" in data:
        prov.max_active_orders = int(data["max_active_orders"] or 50)
    if "authorized_modules" in data:
        prov.authorized_modules = json.dumps(data["authorized_modules"] or [], ensure_ascii=False)
    if "authorized_services" in data:
        prov.authorized_services = json.dumps(data["authorized_services"] or [], ensure_ascii=False)

    if "property_ids" in data:
        WireProviderProperty.query.filter_by(provider_id=prov.id).delete()
        for pid in data["property_ids"] or []:
            db.session.add(WireProviderProperty(provider_id=prov.id, property_id=int(pid), is_active=True))

    log_wire_audit("INTERNAL", user.username, "UPDATE_PROVIDER", "WireProvider", prov.id, details=f"Proveedor '{prov.name}' actualizado.", actor_id=user.id)
    db.session.commit()
    return jsonify(prov.to_dict(include_metrics=True))


@wire_api_bp.route("/providers/<int:prov_id>/users", methods=["GET", "POST"])
@require_wire_telecom
def provider_portal_users_api(user, prov_id):
    prov = db.session.get(WireProvider, prov_id)
    if not prov:
        return jsonify({"error": "Proveedor no encontrado."}), 404

    if request.method == "GET":
        return jsonify([u.to_dict() for u in prov.portal_users])

    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip().lower()
    email_addr = (data.get("email") or "").strip().lower()
    full_name = (data.get("full_name") or "").strip()
    password = data.get("password") or ""
    role = (data.get("role") or "provider_tech").strip()

    if not username or not email_addr or not full_name or len(password) < 6:
        return jsonify({"error": "Usuario, correo, nombre completo y contraseña (mín. 6 caracteres) son obligatorios."}), 400
    if WireProviderUser.query.filter(db.or_(WireProviderUser.username == username, WireProviderUser.email == email_addr)).first():
        return jsonify({"error": "Ya existe una cuenta de proveedor con ese usuario o correo."}), 400

    puser = WireProviderUser(provider_id=prov.id, username=username, email=email_addr, full_name=full_name, role=role, is_active=True)
    puser.set_password(password)
    db.session.add(puser)
    db.session.flush()
    log_wire_audit("INTERNAL", user.username, "CREATE_PROVIDER_USER", "WireProviderUser", puser.id, details=f"Cuenta portal '{username}' creada para {prov.name}.", actor_id=user.id)
    db.session.commit()
    return jsonify(puser.to_dict()), 201


@wire_api_bp.route("/provider-users/<int:puid>", methods=["PUT", "DELETE"])
@require_wire_telecom
def modify_provider_portal_user(user, puid):
    puser = db.session.get(WireProviderUser, puid)
    if not puser:
        return jsonify({"error": "Cuenta de proveedor no encontrada."}), 404
    if request.method == "DELETE":
        db.session.delete(puser)
        db.session.commit()
        return jsonify({"message": "Cuenta de proveedor eliminada."})

    data = request.get_json(silent=True) or {}
    if "full_name" in data:
        puser.full_name = (data["full_name"] or "").strip()
    if "email" in data and data["email"].strip():
        puser.email = data["email"].strip().lower()
    if "role" in data:
        puser.role = data["role"]
    if "is_active" in data:
        puser.is_active = bool(data["is_active"])
    if data.get("password") and len(data["password"]) >= 6:
        puser.set_password(data["password"])
    db.session.commit()
    return jsonify(puser.to_dict())


# ==============================================================================
# REPORTES, EXPORTACIÓN EXCEL / PDF, CONFIGURACIÓN, CORREO Y AUDITORÍA
# ==============================================================================

def _build_filtered_report_orders(user, args):
    orders = _filter_orders_query(user, args).order_by(WireWorkOrder.created_at.desc()).all()
    cabling_filter = (args.get("cabling_type") or "").strip().lower()
    if cabling_filter and cabling_filter != "all":
        filtered = []
        for o in orders:
            if o.order_type == "INST" and o.installation_detail:
                if any(cabling_filter in c.lower() for c in o.installation_detail.get_cabling_types()):
                    filtered.append(o)
            elif o.order_type == "REP" and o.repair_detail:
                if cabling_filter in (o.repair_detail.cabling_type or "").lower() or cabling_filter in (o.repair_detail.affected_service or "").lower():
                    filtered.append(o)
        orders = filtered
    return orders


@wire_api_bp.route("/reports", methods=["GET"])
@require_wire_api_auth
def get_reports_data(user):
    orders = _build_filtered_report_orders(user, request.args)
    closed = [o for o in orders if o.status == "Cerrado"]
    resp_hours = []
    res_hours = []
    for o in orders:
        if o.created_at and o.first_response_at:
            resp_hours.append(max(0, (o.first_response_at - o.created_at).total_seconds()) / 3600.0)
        if o.created_at and o.closed_at:
            eff = max(0, (o.closed_at - o.created_at).total_seconds() - (o.sla_total_paused_seconds or 0))
            res_hours.append(eff / 3600.0)

    sla_met = sum(1 for o in closed if o.sla_resolution_met is True)
    sla_breached = sum(1 for o in orders if o.is_sla_overdue() or o.sla_resolution_met is False)

    by_provider = defaultdict(lambda: {"provider": "", "total": 0, "closed": 0, "breached": 0, "avg_hours": 0.0, "_sum_h": 0.0, "_cnt_h": 0})
    for o in orders:
        pname = o.provider_obj.name if o.provider_obj else "Sin asignar"
        rec = by_provider[pname]
        rec["provider"] = pname
        rec["total"] += 1
        if o.status == "Cerrado":
            rec["closed"] += 1
            if o.created_at and o.closed_at:
                rec["_sum_h"] += max(0, (o.closed_at - o.created_at).total_seconds() - (o.sla_total_paused_seconds or 0)) / 3600.0
                rec["_cnt_h"] += 1
        if o.is_sla_overdue() or o.sla_resolution_met is False:
            rec["breached"] += 1
    prov_summary = []
    for r in by_provider.values():
        r["avg_hours"] = round(r["_sum_h"] / r["_cnt_h"], 2) if r["_cnt_h"] else 0.0
        r["compliance_pct"] = round(((r["total"] - r["breached"]) / r["total"] * 100.0), 1) if r["total"] else 100.0
        del r["_sum_h"]
        del r["_cnt_h"]
        prov_summary.append(r)

    return jsonify({
        "summary": {
            "total": len(orders),
            "installations": sum(1 for o in orders if o.order_type == "INST"),
            "repairs": sum(1 for o in orders if o.order_type == "REP"),
            "pending": sum(1 for o in orders if o.status not in CLOSED_STATUSES),
            "closed": len(closed),
            "sla_met": sla_met,
            "sla_breached": sla_breached,
            "sla_compliance_pct": round((sla_met / len(closed) * 100.0), 1) if closed else 100.0,
            "avg_response_hours": round(sum(resp_hours) / len(resp_hours), 2) if resp_hours else 0.0,
            "avg_resolution_hours": round(sum(res_hours) / len(res_hours), 2) if res_hours else 0.0,
        },
        "by_provider": sorted(prov_summary, key=lambda x: x["total"], reverse=True),
        "orders": [o.to_dict() for o in orders],
    })


@wire_api_bp.route("/reports/export", methods=["GET"])
@require_wire_api_auth
def export_reports_api(user):
    fmt = (request.args.get("format") or "xlsx").strip().lower()
    orders = _build_filtered_report_orders(user, request.args)
    orders_dicts = [o.to_dict() for o in orders]
    ts = datetime.now().strftime("%Y%m%d_%H%M")

    if fmt == "pdf":
        pdf_bytes = build_report_pdf_bytes(orders_dicts, title="Reporte Corporativo TEC-WIRE")
        return send_file(BytesIO(pdf_bytes), mimetype="application/pdf", as_attachment=True, download_name=f"TEC-WIRE_Reporte_{ts}.pdf")

    content, mime, ext = build_report_excel_bytes(orders_dicts, report_title="Reporte Operativo TEC-WIRE")
    return send_file(BytesIO(content), mimetype=mime, as_attachment=True, download_name=f"TEC-WIRE_Reporte_{ts}.{ext}")


@wire_api_bp.route("/settings", methods=["GET", "PUT"])
@require_wire_telecom
def wire_settings_api(user):
    if request.method == "GET":
        slas = [s.to_dict() for s in WireSlaConfig.query.order_by(WireSlaConfig.priority.asc()).all()]
        cal = WireCalendarConfig.query.filter_by(property_id=None).first()
        inbound = get_wire_inbound_email_settings()
        # No exponer contraseña IMAP en texto plano si existe
        inbound_safe = dict(inbound)
        inbound_safe["has_password"] = bool(inbound.get("imap_password"))
        inbound_safe["imap_password"] = ""
        return jsonify({
            "sla_configs": slas,
            "calendar": cal.to_dict() if cal else {},
            "assignment": get_assignment_settings(),
            "email_notifications": get_wire_email_notification_settings(),
            "email_inbound": inbound_safe,
        })

    data = request.get_json(silent=True) or {}

    # 1. SLA por prioridad
    for item in data.get("sla_configs") or []:
        prio = int(item.get("priority", 0))
        cfg = WireSlaConfig.query.filter_by(priority=prio).first()
        if cfg:
            cfg.response_hours = max(1, int(item.get("response_hours", cfg.response_hours)))
            cfg.resolution_hours = max(1, int(item.get("resolution_hours", cfg.resolution_hours)))
            cfg.preventive_alert_pct = max(10, min(99, int(item.get("preventive_alert_pct", cfg.preventive_alert_pct))))

    # 2. Calendario global
    if "calendar" in data and isinstance(data["calendar"], dict):
        c_in = data["calendar"]
        cal = WireCalendarConfig.query.filter_by(property_id=None).first()
        if not cal:
            cal = WireCalendarConfig(property_id=None)
            db.session.add(cal)
        cal.timezone = (c_in.get("timezone") or DEFAULT_TIMEZONE).strip()
        cal.use_24x7 = bool(c_in.get("use_24x7", True))
        cal.work_days = json.dumps(c_in.get("work_days") or [0, 1, 2, 3, 4, 5, 6])
        cal.start_hour = int(c_in.get("start_hour", 8))
        cal.end_hour = int(c_in.get("end_hour", 18))
        cal.holidays = json.dumps(c_in.get("holidays") or [])

    # 3. Regla de asignación
    if "assignment" in data and isinstance(data["assignment"], dict):
        s_asg = WireSetting.query.filter_by(key="assignment_rule").first()
        if not s_asg:
            s_asg = WireSetting(key="assignment_rule")
            db.session.add(s_asg)
        s_asg.value = json.dumps({
            "rule": data["assignment"].get("rule", "priority"),
            "auto_assign_enabled": bool(data["assignment"].get("auto_assign_enabled", True)),
        })
        s_asg.updated_by = user.username

    # 4. Notificaciones email
    if "email_notifications" in data and isinstance(data["email_notifications"], dict):
        s_en = WireSetting.query.filter_by(key="email_notifications").first()
        if not s_en:
            s_en = WireSetting(key="email_notifications")
            db.session.add(s_en)
        s_en.value = json.dumps({
            "enabled": bool(data["email_notifications"].get("enabled", True)),
            "use_global_smtp": bool(data["email_notifications"].get("use_global_smtp", True)),
            "telecom_recipients": (data["email_notifications"].get("telecom_recipients") or "").strip(),
        }, ensure_ascii=False)
        s_en.updated_by = user.username

    # 5. Recepción IMAP (conserva contraseña previa si viene vacía)
    if "email_inbound" in data and isinstance(data["email_inbound"], dict):
        ei = data["email_inbound"]
        prev = get_wire_inbound_email_settings()
        s_in = WireSetting.query.filter_by(key="email_inbound").first()
        if not s_in:
            s_in = WireSetting(key="email_inbound")
            db.session.add(s_in)
        s_in.value = json.dumps({
            "enabled": bool(ei.get("enabled", False)),
            "address": (ei.get("address") or prev["address"]).strip(),
            "imap_server": (ei.get("imap_server") or "").strip(),
            "imap_port": int(ei.get("imap_port") or 993),
            "imap_ssl": bool(ei.get("imap_ssl", True)),
            "imap_user": (ei.get("imap_user") or "").strip(),
            "imap_password": ei.get("imap_password") if ei.get("imap_password") else prev.get("imap_password", ""),
            "folder": (ei.get("folder") or "INBOX").strip(),
            "poll_minutes": max(1, int(ei.get("poll_minutes") or 5)),
        }, ensure_ascii=False)
        s_in.updated_by = user.username

    log_wire_audit("INTERNAL", user.username, "UPDATE_SETTINGS", "WireSetting", "global", details="Configuración TEC-WIRE actualizada.", actor_id=user.id)
    db.session.commit()
    return jsonify({"message": "Configuración de TEC-WIRE guardada correctamente."})


@wire_api_bp.route("/settings/poll-email", methods=["POST"])
@require_wire_telecom
def trigger_email_poll(user):
    res = poll_inbound_imap_mailbox()
    return jsonify(res)


@wire_api_bp.route("/settings/inbound-emails", methods=["GET"])
@require_wire_telecom
def list_inbound_emails(user):
    items = WireInboundEmail.query.order_by(WireInboundEmail.received_at.desc()).limit(100).all()
    return jsonify([i.to_dict() for i in items])


@wire_api_bp.route("/settings/inbound-simulate", methods=["POST"])
@require_wire_telecom
def ingest_inbound_email_manual(user):
    """Permite procesar manualmente un correo entrante (o integración webhook) usando el mismo motor anti-duplicados."""
    data = request.get_json(silent=True) or {}
    res = process_inbound_email_payload(
        message_id=data.get("message_id", ""),
        sender_raw=data.get("sender", ""),
        subject=data.get("subject", ""),
        body_text=data.get("body", ""),
    )
    return jsonify(res), 200 if res.get("status") == "DUPLICATE" else 201


@wire_api_bp.route("/settings/run-sla-check", methods=["POST"])
@require_wire_telecom
def trigger_sla_check(user):
    res = run_sla_monitor_job()
    return jsonify(res or {})


@wire_api_bp.route("/notifications", methods=["GET", "POST"])
@require_wire_api_auth
def internal_notifications_api(user):
    allowed = get_allowed_property_ids(user)
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        nid = data.get("id")
        if nid:
            n = db.session.get(WireNotification, int(nid))
            if n and n.recipient_type == "INTERNAL":
                n.is_read = True
        else:
            q = WireNotification.query.filter_by(recipient_type="INTERNAL", is_read=False)
            if not is_wire_telecom(user) and allowed:
                q = q.filter(WireNotification.property_id.in_(allowed))
            q.update({"is_read": True}, synchronize_session=False)
        db.session.commit()
        return jsonify({"message": "Notificaciones actualizadas."})

    q = WireNotification.query.filter_by(recipient_type="INTERNAL")
    if not is_wire_telecom(user):
        q = q.filter(WireNotification.property_id.in_(allowed)) if allowed else q.filter(WireNotification.id == -1)
    notifs = q.order_by(WireNotification.created_at.desc()).limit(40).all()
    unread = sum(1 for n in notifs if not n.is_read)
    return jsonify({"unread_count": unread, "notifications": [n.to_dict() for n in notifs]})


@wire_api_bp.route("/audit", methods=["GET"])
@require_wire_telecom
def get_wire_audit_logs(user):
    q = WireAuditLog.query
    action = (request.args.get("action") or "").strip()
    actor = (request.args.get("actor") or "").strip()
    entity = (request.args.get("entity_type") or "").strip()
    search = (request.args.get("search") or "").strip()
    if action and action != "all":
        q = q.filter(WireAuditLog.action == action)
    if actor:
        q = q.filter(WireAuditLog.actor_name.ilike(f"%{actor}%"))
    if entity and entity != "all":
        q = q.filter(WireAuditLog.entity_type == entity)
    if search:
        term = f"%{search}%"
        q = q.filter(db.or_(WireAuditLog.entity_id.ilike(term), WireAuditLog.details.ilike(term), WireAuditLog.actor_name.ilike(term)))
    logs = q.order_by(WireAuditLog.created_at.desc()).limit(300).all()
    return jsonify([l.to_dict() for l in logs])


# Integración con el modal de usuarios en Configuración Global
@wire_api_bp.route("/user-access/<int:target_user_id>", methods=["GET", "POST"])
@require_wire_telecom
def wire_user_access_api(user, target_user_id):
    target = db.session.get(User, target_user_id) if User else None
    if not target:
        return jsonify({"error": "Usuario no encontrado."}), 404

    if request.method == "GET":
        accesses = WireUserPropertyAccess.query.filter_by(user_id=target.id).all()
        return jsonify({
            "user_id": target.id,
            "username": target.username,
            "wire_role": get_wire_role(target),
            "property_ids": [a.property_id for a in accesses],
            "properties": [p.to_dict() for p in WireProperty.query.order_by(WireProperty.name.asc()).all()],
        })

    data = request.get_json(silent=True) or {}
    wire_role = (data.get("wire_role") or "property_user").strip()
    prop_ids = data.get("property_ids") or []

    perms = [p for p in target.get_permissions() if not (isinstance(p, str) and p.startswith("tec-wire:role:"))]
    if "tec-wire" not in perms:
        perms.append("tec-wire")
    perms.append(f"tec-wire:role:{wire_role}")
    target.permissions = json.dumps(perms)

    WireUserPropertyAccess.query.filter_by(user_id=target.id).delete()
    for pid in prop_ids:
        db.session.add(
            WireUserPropertyAccess(
                user_id=target.id,
                property_id=int(pid),
                wire_role=wire_role,
                can_manage=wire_role in ("admin", "telecom"),
            )
        )
    log_wire_audit("INTERNAL", user.username, "UPDATE_USER_ACCESS", "User", target.id, details=f"Rol TEC-WIRE={wire_role}, propiedades={prop_ids}", actor_id=user.id)
    db.session.commit()
    return jsonify({"message": "Permisos TEC-WIRE actualizados."})
