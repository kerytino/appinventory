"""
Autenticación, autorización (RBAC + aislamiento por hotel/propiedad) y auditoría
del módulo TEC-PURCHASES. Reutiliza íntegramente `user` y `hotel` de TEC.
"""
import json
from functools import wraps
from flask import session, jsonify, request
from purchases.context import db, User, Hotel, log_global_activity
from purchases.models import TpHistoryLog, TpUserHotelAccess


def get_client_ip():
    if not request:
        return ""
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or ""


def get_current_purchases_user():
    user_id = session.get("user_id")
    if not user_id or User is None:
        return None
    try:
        return db.session.get(User, user_id)
    except Exception:
        return User.query.filter_by(id=user_id).first()


def _raw_user_permissions(user):
    if not user:
        return []
    if hasattr(user, "get_permissions"):
        perms = user.get_permissions()
        if isinstance(perms, list):
            return perms
    try:
        return json.loads(user.permissions or "[]")
    except Exception:
        return []


def get_purchases_role(user):
    """
    Determina el rol efectivo del usuario dentro de TEC-PURCHASES:
    - 'admin': Administrador global de TEC o permiso `tec-purchases:role:admin`
    - 'standard': Usuario estándar con acceso a `tec-purchases` (o permiso legado `pedidos` o asignación de hotel)
    - None: Sin acceso al módulo
    """
    if not user:
        return None

    raw_role = (user.role or "").strip().lower()
    if raw_role == "admin":
        return "admin"

    perms = _raw_user_permissions(user)
    if "tec-purchases:role:admin" in perms or "tec-purchases:admin" in perms:
        return "admin"

    if (
        "tec-purchases" in perms
        or "tec-purchases:role:standard" in perms
        or "tec-purchases:role:user" in perms
        or "pedidos" in perms
        or any(isinstance(p, str) and (p.startswith("tec-purchases:") or p.startswith("pedidos:")) for p in perms)
    ):
        return "standard"

    return None


def user_has_purchases_access(user):
    return get_purchases_role(user) is not None


def is_purchases_admin(user):
    return get_purchases_role(user) == "admin"


# ==============================================================================
# CONTROL DE ACCESO POR HOTEL / PROPIEDAD
# ==============================================================================

def get_all_hotels():
    if Hotel is None:
        return []
    return Hotel.query.order_by(Hotel.name.asc()).all()


def get_user_hotel_assignments(user_id):
    return (
        TpUserHotelAccess.query.filter_by(user_id=user_id)
        .order_by(TpUserHotelAccess.is_default.desc(), TpUserHotelAccess.id.asc())
        .all()
    )


def get_allowed_hotels(user):
    """
    - Administradores TEC-PURCHASES: acceso a todos los hoteles del catálogo TEC.
    - Usuarios estándar: únicamente los hoteles asignados explícitamente en `tp_user_hotel_access`
      (o, si aún no tienen asignación específica en TEC-PURCHASES, se revisa si existe
      un único hotel autorizado en `radio_user_property_access` o `wire_user_property_access`
      como respaldo solo de consulta? No: preferimos mantener aislamiento explícito en
      `tp_user_hotel_access` para que ningún usuario vea propiedades que no le fueron asignadas).
    """
    if not user or Hotel is None:
        return []
    if is_purchases_admin(user):
        return get_all_hotels()

    assigns = get_user_hotel_assignments(user.id)
    if not assigns:
        return []

    hotel_ids = [a.hotel_id for a in assigns]
    hotels_map = {h.id: h for h in Hotel.query.filter(Hotel.id.in_(hotel_ids)).all()}
    # Preservar el orden (el default primero)
    ordered = []
    for a in assigns:
        h = hotels_map.get(a.hotel_id)
        if h and h not in ordered:
            ordered.append(h)
    return ordered


def get_allowed_hotel_ids(user):
    return [h.id for h in get_allowed_hotels(user)]


def get_default_hotel_for_user(user):
    allowed = get_allowed_hotels(user)
    if not allowed:
        return None
    if not is_purchases_admin(user):
        # Ya viene ordenado con is_default primero
        return allowed[0]
    # Para admin, si tiene un hotel default configurado, usarlo; si no, el primero alfabético
    assigns = get_user_hotel_assignments(user.id)
    for a in assigns:
        if a.is_default:
            h = db.session.get(Hotel, a.hotel_id)
            if h:
                return h
    return allowed[0]


def user_can_access_hotel(user, hotel_id):
    if not user or hotel_id is None:
        return False
    if is_purchases_admin(user):
        return db.session.get(Hotel, int(hotel_id)) is not None
    return int(hotel_id) in set(get_allowed_hotel_ids(user))


def serialize_hotel(hotel, include_logo=False):
    if not hotel:
        return None
    has_logo = bool((hotel.logo or "").strip())
    data = {
        "id": hotel.id,
        "name": hotel.name,
        "sigla": hotel.sigla or "",
        "has_logo": has_logo,
        "logo_url": f"/api/purchases/hotels/{hotel.id}/logo" if has_logo else "",
    }
    if include_logo:
        data["logo"] = hotel.logo or ""
    return data


def require_purchases_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_purchases_user()
        if not user:
            return jsonify({"error": "No autenticado"}), 401
        if not user_has_purchases_access(user):
            return jsonify({"error": "No autorizado para acceder al módulo TEC-PURCHASES"}), 403
        return fn(user, *args, **kwargs)
    return wrapper


def require_purchases_admin(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_purchases_user()
        if not user:
            return jsonify({"error": "No autenticado"}), 401
        if not is_purchases_admin(user):
            return jsonify({"error": "Acción reservada para Administradores de TEC-PURCHASES"}), 403
        return fn(user, *args, **kwargs)
    return wrapper


def log_purchases_history(
    action,
    details="",
    actor=None,
    period_id=None,
    hotel_id=None,
    hotel_name="",
    item_id=None,
    year=None,
    month=None,
    entity_type="item",
    old_status="",
    new_status="",
    metadata=None,
):
    actor_id = getattr(actor, "id", None) if actor is not None else None
    actor_name = getattr(actor, "username", None) if actor is not None else (actor if isinstance(actor, str) else "Sistema")
    entry = TpHistoryLog(
        period_id=period_id,
        hotel_id=hotel_id,
        hotel_name=hotel_name or "",
        item_id=item_id,
        year=year,
        month=month,
        action=action,
        entity_type=entity_type,
        old_status=old_status or "",
        new_status=new_status or "",
        details=details or "",
        metadata_json=json.dumps(metadata or {}, ensure_ascii=False, default=str),
        actor_user_id=actor_id,
        actor_name=actor_name or "Sistema",
        ip_address=get_client_ip(),
    )
    db.session.add(entry)
    db.session.flush()
    if log_global_activity and actor_name and actor_name != "Sistema":
        try:
            log_global_activity(actor_name, f"TEC-PURCHASES: {action}", details or "")
        except Exception:
            pass
    return entry
