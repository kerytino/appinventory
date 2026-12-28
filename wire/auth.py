"""
Autenticación, RBAC interno de TEC-WIRE, auditoría y aislamiento estricto
para el Portal Independiente de Proveedores.
"""
from functools import wraps
from flask import session, jsonify, redirect, request
from wire.context import db, User
from wire.models import (
    WireProperty,
    WireUserPropertyAccess,
    WireProviderUser,
    WireAuditLog,
    WireSequence,
)
from datetime import datetime


def get_client_ip():
    if not request:
        return ""
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or ""


def log_wire_audit(actor_type, actor_name, action, entity_type, entity_id=None, property_id=None, details="", actor_id=None):
    try:
        entry = WireAuditLog(
            actor_type=actor_type,
            actor_id=actor_id,
            actor_name=actor_name or "Sistema",
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else "",
            property_id=property_id,
            details=details or "",
            ip_address=get_client_ip(),
        )
        db.session.add(entry)
        db.session.flush()
    except Exception as e:
        print(f"[TEC-WIRE AUDIT ERROR] {e}")


def generate_next_ticket_number(order_type):
    """
    Genera folio único y atómico:
    - INST-AÑO-SECUENCIA (ej. INST-2026-00001)
    - REP-AÑO-SECUENCIA  (ej. REP-2026-00001)
    """
    year = datetime.now().year
    prefix = "INST" if order_type == "INST" else "REP"
    seq = WireSequence.query.filter_by(order_type=prefix, year=year).first()
    if not seq:
        seq = WireSequence(order_type=prefix, year=year, last_number=0)
        db.session.add(seq)
        db.session.flush()
    seq.last_number += 1
    db.session.flush()
    return f"{prefix}-{year}-{seq.last_number:05d}"


# ==============================================================================
# AUTENTICACIÓN Y PERMISOS INTERNOS (REUTILIZA SESIÓN EXISTENTE)
# ==============================================================================

def get_internal_user():
    user_id = session.get("user_id")
    if not user_id or User is None:
        return None
    try:
        return db.session.get(User, user_id)
    except Exception:
        return User.query.filter_by(id=user_id).first()


def get_wire_role(user):
    """
    Determina el perfil efectivo en TEC-WIRE:
    - 'admin': Admin global o tec-wire:role:admin
    - 'telecom': Telecomunicaciones (gestión, asignación, validación, cierre, todas las propiedades)
    - 'property_user': Usuario de propiedad (crea solicitudes y consulta solo sus propiedades)
    - 'viewer': Solo lectura en propiedades autorizadas
    """
    if not user:
        return None
    raw_role = (user.role or "").strip().lower()
    if raw_role == "admin":
        return "admin"

    perms = user.get_permissions() if hasattr(user, "get_permissions") else []
    for p in perms:
        if isinstance(p, str) and p.startswith("tec-wire:role:"):
            r = p.split(":", 2)[2].strip().lower()
            if r in ("admin", "telecom", "property_user", "viewer"):
                return r

    if raw_role in ("tecnico", "técnico"):
        return "telecom"
    return "property_user"


def user_has_wire_access(user):
    if not user:
        return False
    if (user.role or "").strip().lower() == "admin":
        return True
    perms = user.get_permissions() if hasattr(user, "get_permissions") else []
    if "tec-wire" in perms or any(isinstance(p, str) and p.startswith("tec-wire:") for p in perms):
        return True
    if WireUserPropertyAccess.query.filter_by(user_id=user.id).first():
        return True
    return False


def is_wire_telecom(user):
    role = get_wire_role(user)
    return role in ("admin", "telecom")


def is_wire_admin(user):
    return get_wire_role(user) == "admin"


def get_allowed_property_ids(user, active_only=False):
    if not user:
        return []
    if is_wire_telecom(user):
        q = WireProperty.query
        if active_only:
            q = q.filter_by(is_active=True)
        return [p.id for p in q.all()]

    accesses = WireUserPropertyAccess.query.filter_by(user_id=user.id).all()
    prop_ids = [a.property_id for a in accesses]
    if not prop_ids:
        return []
    if active_only:
        return [p.id for p in WireProperty.query.filter(WireProperty.id.in_(prop_ids), WireProperty.is_active == True).all()]
    return prop_ids


def can_access_property(user, property_id):
    if not user:
        return False
    if is_wire_telecom(user):
        return True
    return int(property_id) in set(get_allowed_property_ids(user))


def require_wire_api_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_internal_user()
        if not user:
            return jsonify({"error": "No autenticado"}), 401
        if not user_has_wire_access(user):
            return jsonify({"error": "No autorizado para acceder al módulo TEC-WIRE"}), 403
        return fn(user, *args, **kwargs)
    return wrapper


def require_wire_telecom(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_internal_user()
        if not user:
            return jsonify({"error": "No autenticado"}), 401
        if not user_has_wire_access(user) or not is_wire_telecom(user):
            return jsonify({"error": "Acción reservada para Telecomunicaciones o Administradores de TEC-WIRE"}), 403
        return fn(user, *args, **kwargs)
    return wrapper


# ==============================================================================
# AUTENTICACIÓN INDEPENDIENTE DEL PORTAL DE PROVEEDORES
# ==============================================================================

def get_current_vendor_user():
    v_uid = session.get("wire_vendor_user_id")
    if not v_uid:
        return None
    v_user = db.session.get(WireProviderUser, v_uid)
    if not v_user or not v_user.is_active:
        session.pop("wire_vendor_user_id", None)
        session.pop("wire_vendor_provider_id", None)
        return None
    if not v_user.provider or not v_user.provider.is_active:
        session.pop("wire_vendor_user_id", None)
        session.pop("wire_vendor_provider_id", None)
        return None
    return v_user


def vendor_can_access_order(v_user, order):
    if not v_user or not order:
        return False
    if order.assigned_provider_id != v_user.provider_id:
        return False
    allowed_props = set(v_user.provider.get_property_ids())
    if allowed_props and order.property_id not in allowed_props:
        return False
    return True


def require_vendor_api_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        v_user = get_current_vendor_user()
        if not v_user:
            return jsonify({"error": "Sesión de proveedor no autenticada"}), 401
        return fn(v_user, *args, **kwargs)
    return wrapper


def require_vendor_view_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        v_user = get_current_vendor_user()
        if not v_user:
            return redirect("/wire/portal/login")
        return fn(v_user, *args, **kwargs)
    return wrapper
