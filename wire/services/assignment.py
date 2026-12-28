"""
Motor de asignación automática y manual de proveedores en TEC-WIRE.
Evalúa: propiedad autorizada, módulo autorizado (INST/REP), tipo de servicio/cableado,
disponibilidad, capacidad activa y regla configurable de desempate.
"""
from datetime import datetime
from wire.context import db
from wire.constants import CLOSED_STATUSES
from wire.models import (
    WireProvider,
    WireProviderProperty,
    WireWorkOrder,
    WireOrderAssignmentHistory,
    WireOrderStatusHistory,
    WireSetting,
)
from wire.auth import log_wire_audit


def get_assignment_settings():
    setting = WireSetting.query.filter_by(key="assignment_rule").first()
    if setting:
        cfg = setting.get_json({})
        return {
            "rule": cfg.get("rule", "priority"),
            "auto_assign_enabled": bool(cfg.get("auto_assign_enabled", True)),
        }
    return {"rule": "priority", "auto_assign_enabled": True}


def _extract_required_services(order):
    """Obtiene los servicios/tipos de cableado requeridos por la orden."""
    reqs = []
    if order.order_type == "INST" and order.installation_detail:
        reqs = order.installation_detail.get_cabling_types()
    elif order.order_type == "REP" and order.repair_detail:
        if order.repair_detail.affected_service:
            reqs.append(order.repair_detail.affected_service)
        if order.repair_detail.cabling_type:
            reqs.append(order.repair_detail.cabling_type)
    return [r.strip().lower() for r in reqs if r and r.strip() and r.strip().lower() != "otros"]


def _provider_matches_services(provider, required_services):
    if not required_services:
        return True
    prov_services = [s.strip().lower() for s in provider.get_services() if s and s.strip()]
    if not prov_services:
        # Si el proveedor no tiene restricción de servicios específica, atiende todos
        return True
    # Coincidencia exacta o por palabra clave (ej. "WiFi" coincide con "Cableado UTP (WiFi)")
    for req in required_services:
        matched = any(req in ps or ps in req for ps in prov_services)
        if matched:
            return True
    return False


def find_eligible_providers(order):
    """Retorna lista de (provider, effective_priority, active_count) elegibles para la orden."""
    links = WireProviderProperty.query.filter_by(property_id=order.property_id, is_active=True).all()
    if not links:
        return []

    required_services = _extract_required_services(order)
    eligible = []

    for link in links:
        prov = link.provider
        if not prov or not prov.is_active or not prov.is_available:
            continue
        modules = prov.get_modules()
        if order.order_type not in modules:
            continue
        if not _provider_matches_services(prov, required_services):
            continue

        active_count = WireWorkOrder.query.filter(
            WireWorkOrder.assigned_provider_id == prov.id,
            WireWorkOrder.status.notin_(CLOSED_STATUSES),
        ).count()
        if prov.max_active_orders and active_count >= prov.max_active_orders:
            continue

        eff_prio = link.priority_override if link.priority_override is not None else (prov.assignment_priority or 10)
        eligible.append((prov, eff_prio, active_count))

    return eligible


def select_best_provider(eligible, rule="priority"):
    if not eligible:
        return None
    if rule == "least_load":
        eligible.sort(key=lambda item: (item[2], item[1], item[0].last_assigned_at or datetime.min, item[0].id))
    elif rule == "round_robin":
        eligible.sort(key=lambda item: (item[0].last_assigned_at or datetime.min, item[1], item[2], item[0].id))
    else:
        # "priority": menor número = mayor prioridad; desempate por carga y último asignado
        eligible.sort(key=lambda item: (item[1], item[2], item[0].last_assigned_at or datetime.min, item[0].id))
    return eligible[0][0]


def auto_assign_order(order, actor_name="Sistema (Asignación Automática)"):
    """
    Intenta asignar automáticamente un proveedor elegible.
    Si no existe ninguno elegible, marca `needs_manual_assignment=True`.
    """
    cfg = get_assignment_settings()
    if not cfg.get("auto_assign_enabled", True) or order.needs_manual_review:
        order.needs_manual_assignment = True
        return None, "Asignación manual requerida"

    eligible = find_eligible_providers(order)
    if not eligible:
        order.needs_manual_assignment = True
        db.session.add(
            WireOrderAssignmentHistory(
                order_id=order.id,
                provider_id=None,
                provider_name="",
                assignment_mode="AUTO",
                rule_applied=cfg["rule"],
                action="NO_ELIGIBLE",
                reason="No se encontró proveedor elegible para la propiedad/servicio; enviada a asignación manual.",
                assigned_by=actor_name,
            )
        )
        return None, "No existe proveedor elegible; enviada a asignación manual."

    chosen = select_best_provider(eligible, rule=cfg["rule"])
    prev_status = order.status
    now = datetime.utcnow()
    order.assigned_provider_id = chosen.id
    order.assigned_at = now
    order.needs_manual_assignment = False
    order.status = "Asignado"
    chosen.last_assigned_at = now

    db.session.add(
        WireOrderAssignmentHistory(
            order_id=order.id,
            provider_id=chosen.id,
            provider_name=chosen.name,
            assignment_mode="AUTO",
            rule_applied=cfg["rule"],
            action="ASSIGNED",
            reason=f"Asignado automáticamente por regla '{cfg['rule']}'.",
            assigned_by=actor_name,
        )
    )
    db.session.add(
        WireOrderStatusHistory(
            order_id=order.id,
            from_status=prev_status,
            to_status="Asignado",
            actor_type="SYSTEM",
            actor_name=actor_name,
            comment=f"Proveedor asignado automáticamente: {chosen.name}",
        )
    )
    log_wire_audit(
        "SYSTEM",
        actor_name,
        "AUTO_ASSIGN_PROVIDER",
        "WireWorkOrder",
        order.ticket_number,
        property_id=order.property_id,
        details=f"Proveedor '{chosen.name}' asignado automáticamente (regla: {cfg['rule']}).",
    )
    return chosen, f"Asignado automáticamente a {chosen.name}"


def manual_assign_order(order, provider_id, actor_name, actor_id=None, reason=""):
    """Asignación o reasignación manual por Telecomunicaciones."""
    provider = db.session.get(WireProvider, int(provider_id))
    if not provider or not provider.is_active:
        return False, "Proveedor no encontrado o inactivo."

    is_reassign = order.assigned_provider_id is not None
    prev_prov_name = order.provider_obj.name if order.provider_obj else "Sin asignar"
    prev_status = order.status
    now = datetime.utcnow()

    order.assigned_provider_id = provider.id
    order.assigned_at = now
    order.needs_manual_assignment = False
    provider.last_assigned_at = now

    if order.status in ("Pendiente", "En revisión"):
        order.status = "Asignado"

    action = "REASSIGNED" if is_reassign else "ASSIGNED"
    note = reason.strip() if reason else (f"Reasignado de {prev_prov_name} a {provider.name}" if is_reassign else f"Asignado manualmente a {provider.name}")

    db.session.add(
        WireOrderAssignmentHistory(
            order_id=order.id,
            provider_id=provider.id,
            provider_name=provider.name,
            assignment_mode="MANUAL",
            rule_applied="manual",
            action=action,
            reason=note,
            assigned_by=actor_name,
        )
    )
    if prev_status != order.status:
        db.session.add(
            WireOrderStatusHistory(
                order_id=order.id,
                from_status=prev_status,
                to_status=order.status,
                actor_type="INTERNAL",
                actor_name=actor_name,
                comment=note,
            )
        )
    log_wire_audit(
        "INTERNAL",
        actor_name,
        "MANUAL_REASSIGN_PROVIDER" if is_reassign else "MANUAL_ASSIGN_PROVIDER",
        "WireWorkOrder",
        order.ticket_number,
        property_id=order.property_id,
        details=note,
        actor_id=actor_id,
    )
    return True, provider
