"""
API REST completa del módulo TEC-PURCHASES (/api/purchases/...) con aislamiento
estricto por HOTEL + AÑO + MES, gestión de logos de hoteles, exportación Excel
con formato oficial de referencia, aprobaciones, recepciones múltiples, historial
y permisos por propiedad.
"""
import base64
import io
import json
import os
import uuid
from datetime import datetime
from urllib.parse import urlparse

from flask import Blueprint, jsonify, request, send_file
from PIL import Image as PILImage
from sqlalchemy import func
from werkzeug.utils import secure_filename

from purchases.context import db, User, Hotel, Provider, photos_dir
from purchases.constants import (
    ALL_ITEM_STATUSES,
    ALLOWED_PHOTO_EXTENSIONS,
    MAX_PHOTO_SIZE_BYTES,
    MONTH_NAMES_ES,
    MONTH_NAMES_TITLE_ES,
    ITEM_STATUS_OPEN,
    ITEM_STATUS_CLOSED,
    ITEM_STATUS_SENT,
    ITEM_STATUS_QUOTING,
    ITEM_STATUS_PENDING_APPROVAL,
    ITEM_STATUS_APPROVED,
    ITEM_STATUS_PARTIAL_APPROVED,
    ITEM_STATUS_NOT_APPROVED,
    ITEM_STATUS_PENDING_RECEPTION,
    ITEM_STATUS_PARTIAL_RECEPTION,
    ITEM_STATUS_RECEIVED_COMPLETE,
    PERIOD_STATUS_SENT_TO_PURCHASING,
)
from purchases.models import (
    TpUserHotelAccess,
    TpPeriod,
    TpItem,
    TpApprovalHistory,
    TpReception,
    TpExportDocument,
    TpHistoryLog,
)
from purchases.auth import (
    require_purchases_auth,
    require_purchases_admin,
    get_purchases_role,
    is_purchases_admin,
    get_all_hotels,
    get_allowed_hotels,
    get_allowed_hotel_ids,
    get_default_hotel_for_user,
    get_user_hotel_assignments,
    user_can_access_hotel,
    serialize_hotel,
    log_purchases_history,
)
from purchases.services.calendar_service import (
    get_calendar_config,
    save_calendar_config,
    get_now,
    get_or_create_period,
    get_phase_info_for_today,
    evaluate_period_state,
    sync_period_calendar_state,
)
from purchases.services.excel_service import (
    generate_period_excel,
    decode_hotel_logo_bytes,
)

purchases_api_bp = Blueprint("purchases_api", __name__, url_prefix="/api/purchases")


# ==============================================================================
# HELPERS DE VALIDACIÓN, HOTEL Y RESUMEN
# ==============================================================================

def _is_valid_url(url_str):
    if not url_str:
        return True
    s = url_str.strip()
    if not s:
        return True
    parsed = urlparse(s)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc) and "." in parsed.netloc


def _parse_date_strict(val, field_label):
    if not val:
        raise ValueError(f"El campo '{field_label}' es obligatorio.")
    s = str(val).strip()[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except Exception:
        raise ValueError(f"Formato de fecha inválido para '{field_label}' (esperado YYYY-MM-DD).")


def _generate_item_code(year, month, hotel=None):
    sigla = (getattr(hotel, "sigla", "") or "").strip().upper() if hotel else ""
    prefix = f"TP-{sigla}-{int(year)}-{int(month):02d}-" if sigla else f"TP-{int(year)}-{int(month):02d}-"
    existing_codes = (
        db.session.query(TpItem.item_code)
        .filter(TpItem.item_code.like(f"{prefix}%"))
        .all()
    )
    max_seq = 0
    for (code,) in existing_codes:
        try:
            num = int(str(code).rsplit("-", 1)[-1])
            if num > max_seq:
                max_seq = num
        except Exception:
            pass
    return f"{prefix}{max_seq + 1:04d}"


def _save_uploaded_photo(file_storage):
    if not file_storage or not getattr(file_storage, "filename", ""):
        return "", "", ""
    original_name = secure_filename(file_storage.filename)
    ext = os.path.splitext(original_name)[1].lower()
    if ext not in ALLOWED_PHOTO_EXTENSIONS:
        raise ValueError(f"Formato de imagen no permitido ({ext}). Usa PNG, JPG, JPEG, WEBP o GIF.")
    file_storage.stream.seek(0, os.SEEK_END)
    size = file_storage.stream.tell()
    file_storage.stream.seek(0)
    if size > MAX_PHOTO_SIZE_BYTES:
        raise ValueError("La fotografía supera el límite permitido de 8 MB.")
    if size <= 0:
        raise ValueError("El archivo de fotografía está vacío.")

    os.makedirs(photos_dir, exist_ok=True)
    stored_name = f"tp_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}{ext}"
    full_path = os.path.join(photos_dir, stored_name)
    file_storage.save(full_path)
    mime = file_storage.mimetype or "image/jpeg"
    return original_name, full_path, mime


def _compute_items_summary(items):
    total_items = len(items)
    units_requested = 0
    units_approved = 0
    units_received = 0
    units_pending = 0
    items_not_approved = 0
    units_not_approved = 0

    for it in items:
        req = int(it.quantity_requested or 0)
        units_requested += req
        if it.quantity_approved is not None:
            appr = int(it.quantity_approved)
            rec = int(it.quantity_received_total or 0)
            units_approved += appr
            units_received += rec
            units_pending += max(0, appr - rec)
            units_not_approved += max(0, req - appr)
            if appr == 0 or it.status == ITEM_STATUS_NOT_APPROVED:
                items_not_approved += 1

    return {
        "total_items": total_items,
        "units_requested": units_requested,
        "units_approved": units_approved,
        "units_received": units_received,
        "units_pending": units_pending,
        "items_not_approved": items_not_approved,
        "units_not_approved": units_not_approved,
    }


def _collect_provider_suggestions():
    names = set()
    if Provider is not None:
        try:
            for p in Provider.query.order_by(Provider.name.asc()).all():
                if p.name and p.name.strip():
                    names.add(p.name.strip())
        except Exception:
            pass
    try:
        for (n,) in db.session.query(TpItem.recommended_provider).distinct().all():
            if n and n.strip():
                names.add(n.strip())
        for (n,) in db.session.query(TpItem.quoted_provider).distinct().all():
            if n and n.strip():
                names.add(n.strip())
    except Exception:
        pass
    return sorted(names, key=lambda x: x.lower())


def _extract_item_payload():
    if request.content_type and "multipart/form-data" in request.content_type.lower():
        data = request.form.to_dict()
        photo_file = request.files.get("photo")
    else:
        data = request.get_json(silent=True) or {}
        photo_file = None
    return data, photo_file


def _resolve_requested_hotel(user, raw_hotel_id=None, required=True):
    """
    Resuelve y valida el hotel sobre el cual opera la petición.
    - Usuario estándar: solo puede usar hoteles asignados en `tp_user_hotel_access`.
      Si no envía `hotel_id`, se completa automáticamente con su hotel por defecto.
    - Administrador: puede seleccionar cualquier hotel válido del catálogo `hotel`.
    Retorna `(hotel_obj, error_response_tuple_or_None)`.
    """
    if Hotel is None:
        return None, (jsonify({"error": "Catálogo de hoteles no disponible."}), 500)

    if raw_hotel_id is None:
        raw_hotel_id = request.args.get("hotel_id")
    if raw_hotel_id in (None, "", "null", "undefined"):
        default_h = get_default_hotel_for_user(user)
        if default_h:
            return default_h, None
        if required:
            return None, (
                jsonify(
                    {
                        "error": (
                            "Tu usuario no tiene un hotel/propiedad asignado en TEC-PURCHASES. "
                            "Solicita a un Administrador que te asigne tu hotel en Configuración."
                        )
                    }
                ),
                403,
            )
        return None, None

    if str(raw_hotel_id).strip().lower() == "all":
        if required:
            return None, (jsonify({"error": "Debes seleccionar un hotel específico para esta operación."}), 400)
        return None, None

    try:
        hid = int(raw_hotel_id)
    except Exception:
        return None, (jsonify({"error": "El identificador de hotel es inválido."}), 400)

    hotel = db.session.get(Hotel, hid)
    if not hotel:
        return None, (jsonify({"error": "Hotel no encontrado en el catálogo TEC."}), 404)

    if not user_can_access_hotel(user, hotel.id):
        return None, (
            jsonify({"error": f"No tienes permiso para acceder a los pedidos de '{hotel.name}'."}),
            403,
        )

    return hotel, None


def _check_item_hotel_access(user, item):
    if is_purchases_admin(user):
        return True
    if item.hotel_id is None:
        return False
    return user_can_access_hotel(user, item.hotel_id)


# ==============================================================================
# CONTEXTO, HOTELES Y LOGOS OFICIALES
# ==============================================================================

@purchases_api_bp.route("/context", methods=["GET"])
@require_purchases_auth
def api_purchases_context(user):
    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])
    phase = get_phase_info_for_today(now_dt=now, cfg=cfg)

    years_set = {now.year - 1, now.year, now.year + 1}
    for (yr,) in db.session.query(TpPeriod.year).distinct().all():
        if yr:
            years_set.add(int(yr))
    for (yr,) in db.session.query(TpItem.year).distinct().all():
        if yr:
            years_set.add(int(yr))

    allowed_hotels = get_allowed_hotels(user)
    default_hotel = get_default_hotel_for_user(user)
    is_admin = is_purchases_admin(user)
    unassigned_count = TpItem.query.filter(TpItem.hotel_id.is_(None)).count() if is_admin else 0

    return jsonify(
        {
            "user": {
                "id": user.id,
                "username": user.username,
                "role": user.role,
                "purchases_role": get_purchases_role(user),
                "is_admin": is_admin,
                "default_hotel_id": default_hotel.id if default_hotel else None,
                "default_hotel_name": default_hotel.name if default_hotel else "",
            },
            "hotels": [serialize_hotel(h) for h in allowed_hotels],
            "unassigned_items_count": unassigned_count,
            "calendar": cfg,
            "phase": phase,
            "current_year": now.year,
            "current_month": now.month,
            "available_years": sorted(years_set),
            "statuses": ALL_ITEM_STATUSES,
            "providers": _collect_provider_suggestions(),
        }
    )


@purchases_api_bp.route("/hotels", methods=["GET"])
@require_purchases_auth
def api_list_hotels(user):
    hotels = get_allowed_hotels(user)
    return jsonify({"hotels": [serialize_hotel(h) for h in hotels]})


@purchases_api_bp.route("/hotels/<int:hotel_id>/logo", methods=["GET"])
@require_purchases_auth
def api_get_hotel_logo(user, hotel_id):
    if not user_can_access_hotel(user, hotel_id):
        return jsonify({"error": "No autorizado para este hotel."}), 403
    hotel = db.session.get(Hotel, hotel_id)
    if not hotel or not (hotel.logo or "").strip():
        return jsonify({"error": "Este hotel aún no tiene logo configurado."}), 404

    raw_bytes = decode_hotel_logo_bytes(hotel.logo)
    if not raw_bytes:
        return jsonify({"error": "Logo inválido."}), 404

    mime = "image/png"
    header_part = (hotel.logo or "").split(",", 1)[0].lower()
    if "image/jpeg" in header_part or "image/jpg" in header_part:
        mime = "image/jpeg"
    elif "image/webp" in header_part:
        mime = "image/webp"
    return send_file(io.BytesIO(raw_bytes), mimetype=mime)


@purchases_api_bp.route("/hotels/<int:hotel_id>/logo", methods=["POST"])
@require_purchases_admin
def api_upload_hotel_logo(user, hotel_id):
    hotel = db.session.get(Hotel, hotel_id)
    if not hotel:
        return jsonify({"error": "Hotel no encontrado."}), 404

    file_storage = request.files.get("logo")
    if not file_storage or not getattr(file_storage, "filename", ""):
        return jsonify({"error": "Debes seleccionar un archivo de imagen para el logo del hotel."}), 400

    ext = os.path.splitext(secure_filename(file_storage.filename))[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        return jsonify({"error": "Formato no soportado. Usa PNG, JPG o WEBP."}), 400

    raw = file_storage.read()
    if not raw or len(raw) > 5 * 1024 * 1024:
        return jsonify({"error": "El archivo debe pesar entre 1 byte y 5 MB."}), 400

    try:
        # Validar que sea una imagen real con Pillow y normalizar a PNG de buena calidad
        with PILImage.open(io.BytesIO(raw)) as img:
            img.verify()
        with PILImage.open(io.BytesIO(raw)) as img2:
            if img2.width > 1600 or img2.height > 1600:
                img2.thumbnail((1600, 1600))
            out = io.BytesIO()
            img2.save(out, format="PNG")
            b64 = base64.b64encode(out.getvalue()).decode("ascii")
            hotel.logo = f"data:image/png;base64,{b64}"

        log_purchases_history(
            action="Actualización de logo de hotel",
            details=f"Logo oficial actualizado para el hotel '{hotel.name}' por {user.username}.",
            actor=user,
            hotel_id=hotel.id,
            hotel_name=hotel.name,
            entity_type="hotel",
        )
        db.session.commit()
        return jsonify({"hotel": serialize_hotel(hotel)})
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": f"No se pudo procesar la imagen del logo: {str(e)}"}), 400


# ==============================================================================
# ASIGNACIÓN MANUAL DE HOTEL A REGISTROS HISTÓRICOS SIN HOTEL (SOLO ADMIN)
# ==============================================================================

@purchases_api_bp.route("/items/unassigned-hotel", methods=["GET"])
@require_purchases_admin
def api_list_unassigned_hotel_items(user):
    items = TpItem.query.filter(TpItem.hotel_id.is_(None)).order_by(TpItem.year.desc(), TpItem.month.desc(), TpItem.id.asc()).all()
    return jsonify({"items": [it.to_dict() for it in items]})


@purchases_api_bp.route("/items/<int:item_id>/assign-hotel", methods=["POST"])
@require_purchases_admin
def api_assign_hotel_to_item(user, item_id):
    item = db.session.get(TpItem, item_id)
    if not item:
        return jsonify({"error": "Artículo no encontrado."}), 404

    data = request.get_json(silent=True) or {}
    hotel, err = _resolve_requested_hotel(user, data.get("hotel_id"), required=True)
    if err:
        return err

    try:
        old_hotel_name = item.hotel_name or "Sin hotel asignado"
        target_period = get_or_create_period(item.year, item.month, hotel=hotel, commit=False)

        item.hotel_id = hotel.id
        item.hotel_name = hotel.name
        item.period_id = target_period.id
        item.version = (item.version or 1) + 1

        # Mantener aprobaciones, recepciones e historial vinculados al artículo y nuevo período
        TpApprovalHistory.query.filter_by(item_id=item.id).update({"period_id": target_period.id})
        TpReception.query.filter_by(item_id=item.id).update({"period_id": target_period.id})

        log_purchases_history(
            action="Asignación de hotel a registro histórico",
            details=f"Artículo {item.item_code} ('{item.description}') asignado de '{old_hotel_name}' a '{hotel.name}' por {user.username}.",
            actor=user,
            period_id=target_period.id,
            hotel_id=hotel.id,
            hotel_name=hotel.name,
            item_id=item.id,
            year=item.year,
            month=item.month,
            entity_type="item",
        )
        sync_period_calendar_state(target_period, commit=False)
        db.session.commit()
        return jsonify({"item": item.to_dict(include_details=True)})
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": f"Error al asignar hotel: {str(e)}"}), 500


# ==============================================================================
# DASHBOARD (FILTRABLE POR HOTEL Y AÑO)
# ==============================================================================

@purchases_api_bp.route("/dashboard", methods=["GET"])
@require_purchases_auth
def api_purchases_dashboard(user):
    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])
    year = request.args.get("year", type=int) or now.year
    raw_hotel = request.args.get("hotel_id")
    is_admin = is_purchases_admin(user)

    # Admin puede ver 'all' (consolidado) o un hotel específico; estándar solo sus hoteles autorizados
    if is_admin and str(raw_hotel or "").strip().lower() == "all":
        selected_hotel = None
        allowed_ids = None
    else:
        selected_hotel, err = _resolve_requested_hotel(user, raw_hotel, required=True)
        if err:
            return err
        allowed_ids = [selected_hotel.id]

    if selected_hotel:
        current_period = get_or_create_period(now.year, now.month, hotel=selected_hotel, commit=False)
        current_period_state = sync_period_calendar_state(current_period, now_dt=now, cfg=cfg, commit=True)
    else:
        temp_p = TpPeriod(year=now.year, month=now.month, hotel_name="Todos los hoteles")
        current_period_state = evaluate_period_state(temp_p, now_dt=now, cfg=cfg, items=[])

    q_items = TpItem.query.filter_by(year=year)
    if allowed_ids is not None:
        q_items = q_items.filter(TpItem.hotel_id.in_(allowed_ids))
    year_items = q_items.order_by(TpItem.created_at.desc()).all()
    year_summary = _compute_items_summary(year_items)

    monthly_breakdown = []
    periods_with_orders = 0
    for m in range(1, 13):
        m_items = [it for it in year_items if it.month == m]
        if m_items:
            periods_with_orders += 1
        if selected_hotel:
            p = TpPeriod.query.filter_by(hotel_id=selected_hotel.id, year=year, month=m).first()
            if p:
                p_state = sync_period_calendar_state(p, now_dt=now, cfg=cfg, commit=False)
            else:
                p_state = evaluate_period_state(
                    TpPeriod(hotel_id=selected_hotel.id, hotel_name=selected_hotel.name, year=year, month=m),
                    now_dt=now,
                    cfg=cfg,
                    items=m_items,
                )
        else:
            p_state = evaluate_period_state(
                TpPeriod(year=year, month=m, hotel_name="Todos los hoteles"),
                now_dt=now,
                cfg=cfg,
                items=m_items,
            )
        m_sum = _compute_items_summary(m_items)
        monthly_breakdown.append(
            {
                "hotel_id": selected_hotel.id if selected_hotel else None,
                "hotel_name": selected_hotel.name if selected_hotel else "Todos los hoteles",
                "year": year,
                "month": m,
                "month_name": MONTH_NAMES_ES[m],
                "month_title": MONTH_NAMES_TITLE_ES[m],
                "status": p_state["status"],
                "status_label": p_state["status_label"],
                "is_current": p_state["is_current"],
                "is_future": p_state["is_future"],
                "is_past": p_state["is_past"],
                "registration_open": p_state["registration_open"],
                "is_frozen": p_state["is_frozen"],
                **m_sum,
            }
        )
    db.session.commit()

    recent_items = [it.to_dict() for it in year_items[:8]]

    appr_q = TpApprovalHistory.query.join(TpItem, TpItem.id == TpApprovalHistory.item_id).filter(TpItem.year == year)
    if allowed_ids is not None:
        appr_q = appr_q.filter(TpItem.hotel_id.in_(allowed_ids))
    recent_approvals = []
    for a in appr_q.order_by(TpApprovalHistory.created_at.desc()).limit(8).all():
        d = a.to_dict()
        d["item_description"] = a.item.description if a.item else ""
        d["item_code"] = a.item.item_code if a.item else ""
        d["hotel_name"] = a.item.hotel_name if a.item else ""
        recent_approvals.append(d)

    rec_q = TpReception.query.join(TpItem, TpItem.id == TpReception.item_id).filter(TpItem.year == year)
    if allowed_ids is not None:
        rec_q = rec_q.filter(TpItem.hotel_id.in_(allowed_ids))
    recent_receptions = []
    for r in rec_q.order_by(TpReception.created_at.desc()).limit(8).all():
        d = r.to_dict()
        d["item_description"] = r.item.description if r.item else ""
        d["item_code"] = r.item.item_code if r.item else ""
        d["hotel_name"] = r.item.hotel_name if r.item else ""
        recent_receptions.append(d)

    phase = get_phase_info_for_today(now_dt=now, cfg=cfg)
    return jsonify(
        {
            "year": year,
            "hotel": serialize_hotel(selected_hotel) if selected_hotel else {"id": "all", "name": "Todos los hoteles"},
            "kpis": {
                "total_periods_with_orders": periods_with_orders,
                **year_summary,
            },
            "current_period": current_period_state,
            "phase": phase,
            "monthly_breakdown": monthly_breakdown,
            "recent_items": recent_items,
            "recent_approvals": recent_approvals,
            "recent_receptions": recent_receptions,
        }
    )


# ==============================================================================
# PERÍODOS MENSUALES POR HOTEL (HOTEL + AÑO + MES)
# ==============================================================================

@purchases_api_bp.route("/periods", methods=["GET"])
@require_purchases_auth
def api_list_year_periods(user):
    hotel, err = _resolve_requested_hotel(user, request.args.get("hotel_id"), required=True)
    if err:
        return err

    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])
    year = request.args.get("year", type=int) or now.year

    items_by_month = {m: [] for m in range(1, 13)}
    for it in TpItem.query.filter_by(hotel_id=hotel.id, year=year).all():
        items_by_month.setdefault(it.month, []).append(it)

    periods_map = {p.month: p for p in TpPeriod.query.filter_by(hotel_id=hotel.id, year=year).all()}
    result = []
    for m in range(1, 13):
        p = periods_map.get(m)
        m_items = items_by_month.get(m, [])
        if p:
            st = sync_period_calendar_state(p, now_dt=now, cfg=cfg, commit=False)
        else:
            st = evaluate_period_state(
                TpPeriod(hotel_id=hotel.id, hotel_name=hotel.name, year=year, month=m),
                now_dt=now,
                cfg=cfg,
                items=m_items,
            )
        result.append(
            {
                **st,
                "month_name": MONTH_NAMES_ES[m],
                "month_title": MONTH_NAMES_TITLE_ES[m],
                "items_count": len(m_items),
                "units_requested": sum(int(i.quantity_requested or 0) for i in m_items),
            }
        )
    db.session.commit()
    return jsonify(
        {
            "hotel": serialize_hotel(hotel),
            "year": year,
            "current_year": now.year,
            "current_month": now.month,
            "months": result,
        }
    )


@purchases_api_bp.route("/periods/<int:year>/<int:month>", methods=["GET"])
@require_purchases_auth
def api_get_period_detail(user, year, month):
    if month < 1 or month > 12:
        return jsonify({"error": "Mes inválido (debe ser 1..12)."}), 400

    hotel, err = _resolve_requested_hotel(user, request.args.get("hotel_id"), required=True)
    if err:
        return err

    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])

    period = get_or_create_period(year, month, hotel=hotel, commit=False)
    period_state = sync_period_calendar_state(period, now_dt=now, cfg=cfg, commit=True)

    # Estrictamente los artículos del HOTEL + AÑO + MES seleccionados
    all_period_items = (
        TpItem.query.filter_by(hotel_id=hotel.id, year=year, month=month)
        .order_by(TpItem.id.asc())
        .all()
    )
    summary = _compute_items_summary(all_period_items)

    search = (request.args.get("search") or "").strip().lower()
    status_filter = (request.args.get("status") or "").strip()
    requester_filter = (request.args.get("requested_by") or "").strip().lower()

    filtered = []
    for it in all_period_items:
        if status_filter and it.status != status_filter:
            continue
        if requester_filter and requester_filter not in (it.requested_by_name or "").lower():
            continue
        if search:
            haystack = " ".join(
                [
                    it.item_code or "",
                    it.description or "",
                    it.usage or "",
                    it.observation or "",
                    it.recommended_provider or "",
                    it.quoted_provider or "",
                    it.requested_by_name or "",
                ]
            ).lower()
            if search not in haystack:
                continue
        filtered.append(it)

    exports = (
        TpExportDocument.query.filter_by(hotel_id=hotel.id, year=year, month=month)
        .order_by(TpExportDocument.generated_at.desc())
        .limit(20)
        .all()
    )
    official_export = next((ex for ex in exports if ex.is_official_submission), None)
    requesters = sorted({(it.requested_by_name or "").strip() for it in all_period_items if it.requested_by_name})

    return jsonify(
        {
            "hotel": serialize_hotel(hotel),
            "period": period_state,
            "summary": summary,
            "items": [it.to_dict() for it in filtered],
            "total_unfiltered_items": len(all_period_items),
            "requesters": requesters,
            "exports": [ex.to_dict() for ex in exports],
            "official_export": official_export.to_dict() if official_export else None,
            "can_add_item": bool(period_state["registration_open"]),
            "is_admin": is_purchases_admin(user),
        }
    )


# ==============================================================================
# CRUD DE ARTÍCULOS SOLICITADOS (OBLIGATORIAMENTE ASOCIADOS A UN HOTEL)
# ==============================================================================

@purchases_api_bp.route("/periods/<int:year>/<int:month>/items", methods=["POST"])
@require_purchases_auth
def api_create_item(user, year, month):
    if month < 1 or month > 12:
        return jsonify({"error": "Mes inválido."}), 400

    data, photo_file = _extract_item_payload()
    raw_hotel = data.get("hotel_id") or request.args.get("hotel_id")
    hotel, err = _resolve_requested_hotel(user, raw_hotel, required=True)
    if err:
        return err

    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])

    try:
        period = get_or_create_period(year, month, hotel=hotel, commit=False)
        period_state = sync_period_calendar_state(period, now_dt=now, cfg=cfg, commit=False)

        if not period_state["registration_open"]:
            db.session.rollback()
            return (
                jsonify(
                    {
                        "error": period_state["lock_reason"]
                        or "El período está cerrado para nuevos registros."
                    }
                ),
                403,
            )

        try:
            qty = int(data.get("quantity_requested") or data.get("quantity") or 0)
        except Exception:
            qty = 0
        if qty <= 0:
            db.session.rollback()
            return jsonify({"error": "La CANTIDAD es obligatoria y debe ser mayor que cero."}), 400

        description = (data.get("description") or "").strip()
        if not description:
            db.session.rollback()
            return jsonify({"error": "La DESCRIPCIÓN del artículo es obligatoria."}), 400

        usage = (data.get("usage") or "").strip()
        if not usage:
            db.session.rollback()
            return jsonify({"error": "El campo USO es obligatorio."}), 400

        reference_url = (data.get("reference_url") or data.get("reference") or "").strip()
        if reference_url and not _is_valid_url(reference_url):
            db.session.rollback()
            return (
                jsonify(
                    {
                        "error": "La REFERENCIA debe ser una URL válida (ej. https://ejemplo.com/producto)."
                    }
                ),
                400,
            )

        observation = (data.get("observation") or "").strip()
        recommended_provider = (data.get("recommended_provider") or "").strip()
        photo_filename, photo_path, photo_mime = _save_uploaded_photo(photo_file)

        item = TpItem(
            period_id=period.id,
            hotel_id=hotel.id,
            hotel_name=hotel.name,
            year=int(year),
            month=int(month),
            item_code=_generate_item_code(year, month, hotel=hotel),
            quantity_requested=qty,
            description=description,
            usage=usage,
            reference_url=reference_url,
            observation=observation,
            recommended_provider=recommended_provider,
            requested_by_user_id=user.id,
            requested_by_name=user.username,
            photo_filename=photo_filename,
            photo_path=photo_path,
            photo_mime=photo_mime,
            status=ITEM_STATUS_OPEN,
            is_frozen=False,
            version=1,
        )
        db.session.add(item)
        db.session.flush()

        log_purchases_history(
            action="Registro de artículo",
            details=f"[{hotel.name}] Artículo '{description}' ({qty} und.) registrado en {period.label} por {user.username}.",
            actor=user,
            period_id=period.id,
            hotel_id=hotel.id,
            hotel_name=hotel.name,
            item_id=item.id,
            year=year,
            month=month,
            entity_type="item",
            new_status=ITEM_STATUS_OPEN,
            metadata={"hotel_id": hotel.id, "hotel_name": hotel.name, "quantity_requested": qty},
        )

        period_state = sync_period_calendar_state(period, now_dt=now, cfg=cfg, commit=False)
        db.session.commit()
        return jsonify({"item": item.to_dict(), "period": period_state}), 201
    except ValueError as ve:
        db.session.rollback()
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": f"Error al registrar artículo: {str(e)}"}), 500


@purchases_api_bp.route("/items/<int:item_id>", methods=["GET"])
@require_purchases_auth
def api_get_item_detail(user, item_id):
    item = db.session.get(TpItem, item_id)
    if not item:
        return jsonify({"error": "Artículo no encontrado."}), 404
    if not _check_item_hotel_access(user, item):
        return jsonify({"error": "No tienes permiso para ver artículos de este hotel."}), 403

    logs = (
        TpHistoryLog.query.filter_by(item_id=item.id)
        .order_by(TpHistoryLog.created_at.desc())
        .limit(50)
        .all()
    )
    return jsonify({"item": item.to_dict(include_details=True), "history": [l.to_dict() for l in logs]})


@purchases_api_bp.route("/items/<int:item_id>", methods=["PUT"])
@require_purchases_auth
def api_update_item(user, item_id):
    item = db.session.get(TpItem, item_id)
    if not item:
        return jsonify({"error": "Artículo no encontrado."}), 404
    if not _check_item_hotel_access(user, item):
        return jsonify({"error": "No tienes permiso para modificar artículos de este hotel."}), 403

    period = db.session.get(TpPeriod, item.period_id)
    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])
    period_state = sync_period_calendar_state(period, now_dt=now, cfg=cfg, commit=False)

    is_admin = is_purchases_admin(user)
    is_owner = item.requested_by_user_id == user.id or (
        (item.requested_by_name or "").strip().lower() == (user.username or "").strip().lower()
    )

    if not is_admin:
        if not is_owner:
            db.session.rollback()
            return jsonify({"error": "Solo puedes modificar tus propios artículos."}), 403
        if not period_state["registration_open"]:
            db.session.rollback()
            return (
                jsonify(
                    {
                        "error": period_state["lock_reason"]
                        or "No se permiten modificaciones porque el período está cerrado."
                    }
                ),
                403,
            )
        if item.is_frozen or period.sent_to_purchasing_at is not None:
            db.session.rollback()
            return jsonify({"error": "No se puede modificar un artículo ya enviado a Compras."}), 403
    else:
        if (period.is_frozen or not period_state["registration_open"]) and not period.is_manually_reopened:
            data_peek, _ = _extract_item_payload()
            admin_reason = (data_peek.get("admin_correction_reason") or "").strip()
            if not admin_reason:
                db.session.rollback()
                return (
                    jsonify(
                        {
                            "error": "El período está cerrado/congelado. Reabre el período o proporciona un motivo de corrección administrativa."
                        }
                    ),
                    403,
                )

    try:
        data, photo_file = _extract_item_payload()

        if "version" in data and data.get("version") not in (None, ""):
            try:
                req_ver = int(data["version"])
                if req_ver != int(item.version or 1):
                    db.session.rollback()
                    return (
                        jsonify(
                            {
                                "error": "El artículo fue modificado por otro usuario. Recarga la tabla e intenta nuevamente."
                            }
                        ),
                        409,
                    )
            except ValueError:
                pass

        changes = []

        if "quantity_requested" in data or "quantity" in data:
            raw_qty = data.get("quantity_requested", data.get("quantity"))
            try:
                new_qty = int(raw_qty)
            except Exception:
                new_qty = 0
            if new_qty <= 0:
                db.session.rollback()
                return jsonify({"error": "La CANTIDAD debe ser mayor que cero."}), 400
            if item.quantity_approved is not None and new_qty < item.quantity_approved:
                db.session.rollback()
                return (
                    jsonify(
                        {
                            "error": f"La cantidad solicitada ({new_qty}) no puede ser menor que la ya aprobada ({item.quantity_approved})."
                        }
                    ),
                    400,
                )
            if new_qty != item.quantity_requested:
                changes.append(f"Cantidad: {item.quantity_requested} → {new_qty}")
                item.quantity_requested = new_qty

        if "description" in data:
            desc = (data.get("description") or "").strip()
            if not desc:
                db.session.rollback()
                return jsonify({"error": "La DESCRIPCIÓN es obligatoria."}), 400
            if desc != item.description:
                changes.append("Descripción actualizada")
                item.description = desc

        if "usage" in data:
            usage = (data.get("usage") or "").strip()
            if not usage:
                db.session.rollback()
                return jsonify({"error": "El campo USO es obligatorio."}), 400
            if usage != item.usage:
                changes.append("Uso actualizado")
                item.usage = usage

        if "reference_url" in data or "reference" in data:
            ref = (data.get("reference_url", data.get("reference")) or "").strip()
            if ref and not _is_valid_url(ref):
                db.session.rollback()
                return jsonify({"error": "La REFERENCIA debe ser una URL válida (http:// o https://)."}), 400
            if ref != (item.reference_url or ""):
                changes.append("Referencia actualizada")
                item.reference_url = ref

        if "observation" in data:
            obs = (data.get("observation") or "").strip()
            if obs != (item.observation or ""):
                changes.append("Observación actualizada")
                item.observation = obs

        if "recommended_provider" in data:
            rp = (data.get("recommended_provider") or "").strip()
            if rp != (item.recommended_provider or ""):
                changes.append(f"Proveedor recomendado: '{item.recommended_provider or ''}' → '{rp}'")
                item.recommended_provider = rp

        if "quoted_provider" in data and is_admin:
            qp = (data.get("quoted_provider") or "").strip()
            if qp != (item.quoted_provider or ""):
                changes.append(f"Proveedor cotizado: '{item.quoted_provider or ''}' → '{qp}'")
                item.quoted_provider = qp

        if str(data.get("remove_photo") or "").lower() in ("true", "1", "yes"):
            item.photo_filename = ""
            item.photo_path = ""
            item.photo_mime = ""
            changes.append("Fotografía removida")

        if photo_file and getattr(photo_file, "filename", ""):
            fn, fp, fm = _save_uploaded_photo(photo_file)
            item.photo_filename = fn
            item.photo_path = fp
            item.photo_mime = fm
            changes.append(f"Fotografía actualizada ({fn})")

        item.version = (item.version or 1) + 1
        admin_reason = (data.get("admin_correction_reason") or "").strip()
        detail_msg = "; ".join(changes) if changes else "Actualización sin cambios de campo"
        if admin_reason:
            detail_msg = f"[Corrección administrativa: {admin_reason}] {detail_msg}"

        log_purchases_history(
            action="Modificación de artículo",
            details=f"[{item.hotel_name}] {item.item_code} ({item.description}): {detail_msg}",
            actor=user,
            period_id=period.id,
            hotel_id=item.hotel_id,
            hotel_name=item.hotel_name or "",
            item_id=item.id,
            year=item.year,
            month=item.month,
            entity_type="item",
            old_status=item.status,
            new_status=item.status,
        )
        db.session.commit()
        return jsonify({"item": item.to_dict()})
    except ValueError as ve:
        db.session.rollback()
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": f"Error al actualizar artículo: {str(e)}"}), 500


@purchases_api_bp.route("/items/<int:item_id>", methods=["DELETE"])
@require_purchases_auth
def api_delete_item(user, item_id):
    item = db.session.get(TpItem, item_id)
    if not item:
        return jsonify({"error": "Artículo no encontrado."}), 404
    if not _check_item_hotel_access(user, item):
        return jsonify({"error": "No tienes permiso para eliminar artículos de este hotel."}), 403

    period = db.session.get(TpPeriod, item.period_id)
    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])
    period_state = sync_period_calendar_state(period, now_dt=now, cfg=cfg, commit=False)

    is_admin = is_purchases_admin(user)
    is_owner = item.requested_by_user_id == user.id or (
        (item.requested_by_name or "").strip().lower() == (user.username or "").strip().lower()
    )

    if (item.quantity_received_total or 0) > 0:
        db.session.rollback()
        return jsonify({"error": "No se puede eliminar un artículo que ya tiene recepciones registradas."}), 400

    if not is_admin:
        if not is_owner:
            db.session.rollback()
            return jsonify({"error": "Solo puedes eliminar tus propios artículos."}), 403
        if not period_state["registration_open"] or item.is_frozen or period.sent_to_purchasing_at is not None:
            db.session.rollback()
            return (
                jsonify(
                    {
                        "error": "No puedes eliminar artículos cuando el período está cerrado o ya fue enviado a Compras."
                    }
                ),
                403,
            )
    else:
        if (period.is_frozen or not period_state["registration_open"]) and not period.is_manually_reopened:
            db.session.rollback()
            return (
                jsonify(
                    {
                        "error": "Para eliminar un artículo de un período cerrado/enviado, primero reabre el período dejando trazabilidad."
                    }
                ),
                403,
            )

    code, desc = item.item_code, item.description
    yr, mo, pid, hid, hname = item.year, item.month, item.period_id, item.hotel_id, item.hotel_name

    TpHistoryLog.query.filter_by(item_id=item.id).update({"item_id": None})
    db.session.delete(item)
    log_purchases_history(
        action="Eliminación de artículo",
        details=f"[{hname}] Artículo {code} ('{desc}') eliminado por {user.username}.",
        actor=user,
        period_id=pid,
        hotel_id=hid,
        hotel_name=hname or "",
        year=yr,
        month=mo,
        entity_type="item",
    )
    db.session.commit()
    return jsonify({"message": "Artículo eliminado correctamente."})


@purchases_api_bp.route("/items/<int:item_id>/photo", methods=["GET"])
@require_purchases_auth
def api_get_item_photo(user, item_id):
    item = db.session.get(TpItem, item_id)
    if not item or not item.photo_path or not os.path.exists(item.photo_path):
        return jsonify({"error": "Fotografía no encontrada."}), 404
    if not _check_item_hotel_access(user, item):
        return jsonify({"error": "No autorizado para ver archivos de este hotel."}), 403
    return send_file(item.photo_path, mimetype=item.photo_mime or "image/jpeg")


# ==============================================================================
# EXPORTACIÓN EXCEL POR HOTEL, ENVÍO A COMPRAS, ETAPAS Y REAPERTURA
# ==============================================================================

@purchases_api_bp.route("/periods/<int:year>/<int:month>/export", methods=["POST"])
@require_purchases_admin
def api_export_period_excel(user, year, month):
    if month < 1 or month > 12:
        return jsonify({"error": "Mes inválido."}), 400

    body = request.get_json(silent=True) or {}
    hotel, err = _resolve_requested_hotel(user, body.get("hotel_id") or request.args.get("hotel_id"), required=True)
    if err:
        return err

    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])
    period = get_or_create_period(year, month, hotel=hotel, commit=False)
    period_state = sync_period_calendar_state(period, now_dt=now, cfg=cfg, commit=False)

    # Exclusivamente artículos del HOTEL + AÑO + MES seleccionados
    items = (
        TpItem.query.filter_by(hotel_id=hotel.id, year=year, month=month)
        .order_by(TpItem.id.asc())
        .all()
    )

    if not items:
        db.session.rollback()
        return jsonify({"error": f"No hay artículos registrados en {hotel.name} para {period.label}."}), 400

    try:
        export_doc = generate_period_excel(
            period=period,
            items=items,
            generated_by_user=user,
            hotel=hotel,
            period_state=period_state,
            is_official_submission=False,
        )
        log_purchases_history(
            action="Generación de Excel para Compras",
            details=f"[{hotel.name}] Excel {export_doc.filename} generado con {len(items)} artículo(s) ({export_doc.total_units_requested} und.).",
            actor=user,
            period_id=period.id,
            hotel_id=hotel.id,
            hotel_name=hotel.name,
            year=year,
            month=month,
            entity_type="export",
            metadata={"export_id": export_doc.id, "filename": export_doc.filename, "hotel_id": hotel.id},
        )
        db.session.commit()
        return jsonify({"export": export_doc.to_dict()}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": f"Error al generar Excel: {str(e)}"}), 500


@purchases_api_bp.route("/exports/<int:export_id>/download", methods=["GET"])
@require_purchases_auth
def api_download_export(user, export_id):
    ex = db.session.get(TpExportDocument, export_id)
    if not ex or not ex.file_path or not os.path.exists(ex.file_path):
        return jsonify({"error": "Documento Excel no encontrado."}), 404
    if ex.hotel_id is not None and not user_can_access_hotel(user, ex.hotel_id):
        return jsonify({"error": "No tienes permiso para descargar exportaciones de este hotel."}), 403
    return send_file(
        ex.file_path,
        as_attachment=True,
        download_name=ex.filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@purchases_api_bp.route("/periods/<int:year>/<int:month>/send-to-purchasing", methods=["POST"])
@require_purchases_admin
def api_send_to_purchasing(user, year, month):
    if month < 1 or month > 12:
        return jsonify({"error": "Mes inválido."}), 400

    body = request.get_json(silent=True) or {}
    hotel, err = _resolve_requested_hotel(user, body.get("hotel_id") or request.args.get("hotel_id"), required=True)
    if err:
        return err

    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])
    period = get_or_create_period(year, month, hotel=hotel, commit=False)
    sync_period_calendar_state(period, now_dt=now, cfg=cfg, commit=False)

    items = (
        TpItem.query.filter_by(hotel_id=hotel.id, year=year, month=month)
        .order_by(TpItem.id.asc())
        .all()
    )
    if not items:
        db.session.rollback()
        return jsonify({"error": f"No hay artículos registrados en {hotel.name} para {period.label}."}), 400

    try:
        transitioned = 0
        for it in items:
            if it.status in (ITEM_STATUS_OPEN, ITEM_STATUS_CLOSED):
                it.status = ITEM_STATUS_SENT
                transitioned += 1
            it.is_frozen = True
            it.version = (it.version or 1) + 1

        old_period_status = period.status
        period.sent_to_purchasing_at = datetime.utcnow()
        period.sent_to_purchasing_by = user.username
        period.is_frozen = True
        period.is_manually_reopened = False
        period.status = PERIOD_STATUS_SENT_TO_PURCHASING
        if not period.closed_at:
            period.closed_at = datetime.utcnow()

        updated_state = evaluate_period_state(period, now_dt=now, cfg=cfg, items=items)
        official_export = generate_period_excel(
            period=period,
            items=items,
            generated_by_user=user,
            hotel=hotel,
            period_state=updated_state,
            is_official_submission=True,
        )
        period.official_export_id = official_export.id

        log_purchases_history(
            action="Envío oficial a Compras",
            details=(
                f"[{hotel.name}] Período {period.label} enviado oficialmente a Compras por {user.username}. "
                f"Documento congelado: {official_export.filename} ({len(items)} artículo(s), "
                f"{official_export.total_units_requested} unidades; {transitioned} artículo(s) marcados como '{ITEM_STATUS_SENT}')."
            ),
            actor=user,
            period_id=period.id,
            hotel_id=hotel.id,
            hotel_name=hotel.name,
            year=year,
            month=month,
            entity_type="period",
            old_status=old_period_status,
            new_status=PERIOD_STATUS_SENT_TO_PURCHASING,
            metadata={"official_export_id": official_export.id, "filename": official_export.filename, "hotel_id": hotel.id},
        )
        db.session.commit()
        return jsonify(
            {
                "message": f"Período {period.label} de {hotel.name} enviado a Compras y congelado exitosamente.",
                "period": evaluate_period_state(period, now_dt=now, cfg=cfg, items=items),
                "official_export": official_export.to_dict(),
            }
        )
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": f"Error al enviar período a Compras: {str(e)}"}), 500


@purchases_api_bp.route("/periods/<int:year>/<int:month>/stage", methods=["POST"])
@require_purchases_admin
def api_update_period_stage(user, year, month):
    data = request.get_json(silent=True) or {}
    hotel, err = _resolve_requested_hotel(user, data.get("hotel_id") or request.args.get("hotel_id"), required=True)
    if err:
        return err

    target_status = (data.get("status") or "").strip()
    if target_status not in (ITEM_STATUS_QUOTING, ITEM_STATUS_PENDING_APPROVAL):
        return jsonify({"error": "Estado de etapa inválido. Usa 'En cotización' o 'Pendiente de aprobación'."}), 400

    period = get_or_create_period(year, month, hotel=hotel, commit=False)
    items = TpItem.query.filter_by(hotel_id=hotel.id, year=year, month=month).all()
    eligible_prev = {ITEM_STATUS_SENT, ITEM_STATUS_QUOTING, ITEM_STATUS_CLOSED}
    if target_status == ITEM_STATUS_PENDING_APPROVAL:
        eligible_prev.add(ITEM_STATUS_QUOTING)

    updated = 0
    for it in items:
        if it.quantity_approved is None and it.status in eligible_prev:
            it.status = target_status
            it.version = (it.version or 1) + 1
            updated += 1

    log_purchases_history(
        action="Actualización de etapa del período",
        details=f"[{hotel.name}] {updated} artículo(s) del período {period.label} pasaron a '{target_status}'.",
        actor=user,
        period_id=period.id,
        hotel_id=hotel.id,
        hotel_name=hotel.name,
        year=year,
        month=month,
        entity_type="period",
        new_status=target_status,
    )
    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])
    period_state = sync_period_calendar_state(period, now_dt=now, cfg=cfg, commit=True)
    return jsonify({"updated_count": updated, "period": period_state})


@purchases_api_bp.route("/periods/<int:year>/<int:month>/reopen", methods=["POST"])
@require_purchases_admin
def api_reopen_period(user, year, month):
    data = request.get_json(silent=True) or {}
    hotel, err = _resolve_requested_hotel(user, data.get("hotel_id") or request.args.get("hotel_id"), required=True)
    if err:
        return err

    reason = (data.get("reason") or "").strip()
    if not reason:
        return jsonify({"error": "Debes indicar el motivo de la reapertura administrativa."}), 400

    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])
    period = get_or_create_period(year, month, hotel=hotel, commit=False)
    old_status = period.status

    period.is_manually_reopened = True
    period.reopened_by = user.username
    period.reopened_at = datetime.utcnow()
    period.reopened_reason = reason

    log_purchases_history(
        action="Reapertura administrativa de período",
        details=f"[{hotel.name}] Período {period.label} reabierto por {user.username}. Motivo: {reason}",
        actor=user,
        period_id=period.id,
        hotel_id=hotel.id,
        hotel_name=hotel.name,
        year=year,
        month=month,
        entity_type="period",
        old_status=old_status,
        new_status="open",
        metadata={"reason": reason, "hotel_id": hotel.id},
    )
    state = sync_period_calendar_state(period, now_dt=now, cfg=cfg, commit=True)
    return jsonify({"message": f"Período {period.label} ({hotel.name}) reabierto temporalmente.", "period": state})


@purchases_api_bp.route("/periods/<int:year>/<int:month>/close", methods=["POST"])
@require_purchases_admin
def api_close_reopened_period(user, year, month):
    data = request.get_json(silent=True) or {}
    hotel, err = _resolve_requested_hotel(user, data.get("hotel_id") or request.args.get("hotel_id"), required=True)
    if err:
        return err

    cfg = get_calendar_config()
    now = get_now(tz_name=cfg["timezone"])
    period = get_or_create_period(year, month, hotel=hotel, commit=False)

    period.is_manually_reopened = False
    period.closed_at = datetime.utcnow()

    state_preview = evaluate_period_state(period, now_dt=now, cfg=cfg)
    if not state_preview["registration_open"]:
        for it in TpItem.query.filter_by(period_id=period.id, status=ITEM_STATUS_OPEN).all():
            it.status = ITEM_STATUS_SENT if period.sent_to_purchasing_at else ITEM_STATUS_CLOSED
            it.version = (it.version or 1) + 1

    log_purchases_history(
        action="Cierre administrativo de período",
        details=f"[{hotel.name}] Reapertura del período {period.label} cerrada por {user.username}.",
        actor=user,
        period_id=period.id,
        hotel_id=hotel.id,
        hotel_name=hotel.name,
        year=year,
        month=month,
        entity_type="period",
    )
    state = sync_period_calendar_state(period, now_dt=now, cfg=cfg, commit=True)
    return jsonify({"message": f"Período {period.label} ({hotel.name}) cerrado nuevamente.", "period": state})


# ==============================================================================
# APROBACIONES INDIVIDUALES POR ARTÍCULO
# ==============================================================================

@purchases_api_bp.route("/items/<int:item_id>/approve", methods=["POST"])
@require_purchases_admin
def api_approve_item(user, item_id):
    item = db.session.get(TpItem, item_id)
    if not item:
        return jsonify({"error": "Artículo no encontrado."}), 404

    data = request.get_json(silent=True) or {}

    quoted_provider = (data.get("quoted_provider") or "").strip()
    if not quoted_provider:
        return jsonify({"error": "El campo PROVEEDOR COTIZADO es obligatorio."}), 400

    if data.get("quantity_approved") is None or str(data.get("quantity_approved")).strip() == "":
        return jsonify({"error": "El campo CANTIDAD APROBADA es obligatorio."}), 400
    try:
        qty_approved = int(data.get("quantity_approved"))
    except Exception:
        return jsonify({"error": "CANTIDAD APROBADA debe ser un número entero válido."}), 400

    if qty_approved < 0:
        return jsonify({"error": "CANTIDAD APROBADA no puede ser negativa."}), 400
    if qty_approved > int(item.quantity_requested):
        return (
            jsonify(
                {
                    "error": (
                        f"La cantidad aprobada ({qty_approved}) nunca puede superar "
                        f"la cantidad solicitada ({item.quantity_requested})."
                    )
                }
            ),
            400,
        )

    current_received = int(
        db.session.query(func.coalesce(func.sum(TpReception.quantity_received), 0))
        .filter(TpReception.item_id == item.id)
        .scalar()
        or 0
    )
    if qty_approved < current_received:
        return (
            jsonify(
                {
                    "error": (
                        f"No puedes aprobar menos unidades ({qty_approved}) que las ya recibidas ({current_received})."
                    )
                }
            ),
            400,
        )

    try:
        approval_dt = _parse_date_strict(data.get("approval_date"), "FECHA DE APROBACIÓN")
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400

    observation = (data.get("observation") or "").strip()
    old_status = item.status
    qty_req = int(item.quantity_requested)
    qty_not_approved = qty_req - qty_approved

    if qty_approved == 0:
        approval_status = ITEM_STATUS_NOT_APPROVED
        new_item_status = ITEM_STATUS_NOT_APPROVED
    elif qty_approved == qty_req:
        approval_status = ITEM_STATUS_APPROVED
        if current_received >= qty_approved:
            new_item_status = ITEM_STATUS_RECEIVED_COMPLETE
        elif current_received > 0:
            new_item_status = ITEM_STATUS_PARTIAL_RECEPTION
        else:
            new_item_status = ITEM_STATUS_APPROVED
    else:
        approval_status = ITEM_STATUS_PARTIAL_APPROVED
        if current_received >= qty_approved:
            new_item_status = ITEM_STATUS_RECEIVED_COMPLETE
        elif current_received > 0:
            new_item_status = ITEM_STATUS_PARTIAL_RECEPTION
        else:
            new_item_status = ITEM_STATUS_PARTIAL_APPROVED

    try:
        item.quoted_provider = quoted_provider
        item.quantity_approved = qty_approved
        item.approval_date = approval_dt
        item.approval_observation = observation
        item.approved_by_user_id = user.id
        item.approved_by_name = user.username
        item.approved_at = datetime.utcnow()
        item.status = new_item_status
        item.version = (item.version or 1) + 1

        appr_record = TpApprovalHistory(
            item_id=item.id,
            period_id=item.period_id,
            quantity_requested=qty_req,
            quantity_approved=qty_approved,
            quantity_not_approved=qty_not_approved,
            quoted_provider=quoted_provider,
            approval_date=approval_dt,
            status=approval_status,
            observation=observation,
            approved_by_user_id=user.id,
            approved_by_name=user.username,
        )
        db.session.add(appr_record)

        log_purchases_history(
            action="Registro de aprobación",
            details=(
                f"[{item.hotel_name}] {item.item_code} ({item.description}): {approval_status}. "
                f"Solicitado: {qty_req}, Aprobado: {qty_approved}, No aprobado: {qty_not_approved}. "
                f"Proveedor cotizado: {quoted_provider}. Fecha: {approval_dt.isoformat()}."
                + (f" Obs: {observation}" if observation else "")
            ),
            actor=user,
            period_id=item.period_id,
            hotel_id=item.hotel_id,
            hotel_name=item.hotel_name or "",
            item_id=item.id,
            year=item.year,
            month=item.month,
            entity_type="approval",
            old_status=old_status,
            new_status=new_item_status,
            metadata={
                "hotel_id": item.hotel_id,
                "quantity_requested": qty_req,
                "quantity_approved": qty_approved,
                "quantity_not_approved": qty_not_approved,
                "quoted_provider": quoted_provider,
                "approval_date": approval_dt.isoformat(),
            },
        )

        period = db.session.get(TpPeriod, item.period_id)
        if period:
            sync_period_calendar_state(period, commit=False)

        db.session.commit()
        return jsonify({"item": item.to_dict(include_details=True), "approval": appr_record.to_dict()})
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": f"Error al registrar aprobación: {str(e)}"}), 500


@purchases_api_bp.route("/items/<int:item_id>/status", methods=["POST"])
@require_purchases_admin
def api_change_item_status(user, item_id):
    item = db.session.get(TpItem, item_id)
    if not item:
        return jsonify({"error": "Artículo no encontrado."}), 404

    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip()
    allowed_manual = {
        ITEM_STATUS_QUOTING,
        ITEM_STATUS_PENDING_APPROVAL,
        ITEM_STATUS_PENDING_RECEPTION,
    }
    if new_status not in allowed_manual:
        return jsonify({"error": "Estado no permitido para cambio manual directo."}), 400

    if new_status == ITEM_STATUS_PENDING_RECEPTION:
        if not item.is_approved_for_reception:
            return jsonify({"error": "Solo artículos aprobados pueden pasar a 'Pendiente de recepción'."}), 400
        if item.quantity_pending_reception <= 0:
            return jsonify({"error": "El artículo ya fue recibido completamente."}), 400

    old_status = item.status
    item.status = new_status
    if data.get("quoted_provider"):
        item.quoted_provider = str(data["quoted_provider"]).strip()
    item.version = (item.version or 1) + 1

    log_purchases_history(
        action="Cambio de estado de artículo",
        details=f"[{item.hotel_name}] {item.item_code}: '{old_status}' → '{new_status}'.",
        actor=user,
        period_id=item.period_id,
        hotel_id=item.hotel_id,
        hotel_name=item.hotel_name or "",
        item_id=item.id,
        year=item.year,
        month=item.month,
        entity_type="item",
        old_status=old_status,
        new_status=new_status,
    )
    period = db.session.get(TpPeriod, item.period_id)
    if period:
        sync_period_calendar_state(period, commit=False)
    db.session.commit()
    return jsonify({"item": item.to_dict()})


# ==============================================================================
# RECEPCIÓN DE ARTÍCULOS (RECEPCIONES MÚLTIPLES INDEPENDIENTES)
# ==============================================================================

@purchases_api_bp.route("/items/<int:item_id>/receptions", methods=["GET"])
@require_purchases_auth
def api_list_item_receptions(user, item_id):
    item = db.session.get(TpItem, item_id)
    if not item:
        return jsonify({"error": "Artículo no encontrado."}), 404
    if not _check_item_hotel_access(user, item):
        return jsonify({"error": "No autorizado para ver recepciones de este hotel."}), 403
    receptions = item.receptions.all()
    return jsonify({"item": item.to_dict(), "receptions": [r.to_dict() for r in receptions]})


@purchases_api_bp.route("/items/<int:item_id>/receptions", methods=["POST"])
@require_purchases_admin
def api_create_item_reception(user, item_id):
    data = request.get_json(silent=True) or {}

    try:
        reception_dt = _parse_date_strict(data.get("reception_date"), "FECHA DE RECEPCIÓN")
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400

    received_by = (data.get("received_by") or "").strip()
    if not received_by:
        return jsonify({"error": "El campo RECIBIDO POR es obligatorio."}), 400

    try:
        qty = int(data.get("quantity_received") or 0)
    except Exception:
        qty = 0
    if qty <= 0:
        return jsonify({"error": "CANTIDAD RECIBIDA debe ser mayor que cero."}), 400

    observation = (data.get("observation") or "").strip()

    try:
        item = db.session.get(TpItem, item_id)
        if not item:
            return jsonify({"error": "Artículo no encontrado."}), 404

        if item.quantity_approved is None or int(item.quantity_approved) <= 0:
            return (
                jsonify(
                    {
                        "error": "No se pueden registrar recepciones para artículos no aprobados o pendientes de aprobación."
                    }
                ),
                400,
            )

        current_total = int(
            db.session.query(func.coalesce(func.sum(TpReception.quantity_received), 0))
            .filter(TpReception.item_id == item.id)
            .scalar()
            or 0
        )
        pending = int(item.quantity_approved) - current_total
        if pending <= 0:
            return jsonify({"error": "Este artículo ya fue recibido completamente (pendiente = 0)."}), 400
        if qty > pending:
            return (
                jsonify(
                    {
                        "error": (
                            f"No puedes recibir {qty} unidad(es): excede la cantidad pendiente ({pending}) "
                            f"de las {item.quantity_approved} aprobada(s) (ya recibidas: {current_total})."
                        )
                    }
                ),
                400,
            )

        rec = TpReception(
            item_id=item.id,
            period_id=item.period_id,
            reception_date=reception_dt,
            received_by=received_by,
            quantity_received=qty,
            observation=observation,
            recorded_by_user_id=user.id,
            recorded_by_name=user.username,
        )
        db.session.add(rec)
        db.session.flush()

        new_total = current_total + qty
        new_pending = int(item.quantity_approved) - new_total
        old_status = item.status
        new_status = ITEM_STATUS_RECEIVED_COMPLETE if new_pending == 0 else ITEM_STATUS_PARTIAL_RECEPTION

        item.quantity_received_total = new_total
        item.status = new_status
        item.version = (item.version or 1) + 1

        log_purchases_history(
            action="Registro de recepción",
            details=(
                f"[{item.hotel_name}] {item.item_code} ({item.description}): recibidas {qty} und. por {received_by} "
                f"el {reception_dt.isoformat()}. Acumulado: {new_total}/{item.quantity_approved} "
                f"(Pendiente: {new_pending}). Estado: {new_status}."
                + (f" Obs: {observation}" if observation else "")
            ),
            actor=user,
            period_id=item.period_id,
            hotel_id=item.hotel_id,
            hotel_name=item.hotel_name or "",
            item_id=item.id,
            year=item.year,
            month=item.month,
            entity_type="reception",
            old_status=old_status,
            new_status=new_status,
            metadata={
                "reception_id": rec.id,
                "hotel_id": item.hotel_id,
                "quantity_received": qty,
                "total_received": new_total,
                "quantity_pending": new_pending,
                "received_by": received_by,
                "reception_date": reception_dt.isoformat(),
            },
        )

        period = db.session.get(TpPeriod, item.period_id)
        if period:
            sync_period_calendar_state(period, commit=False)

        db.session.commit()
        return jsonify({"reception": rec.to_dict(), "item": item.to_dict(include_details=True)}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": f"Error al registrar recepción: {str(e)}"}), 500


# ==============================================================================
# HISTORIAL Y AUDITORÍA (FILTRABLE POR HOTEL, AÑO Y MES)
# ==============================================================================

@purchases_api_bp.route("/history", methods=["GET"])
@require_purchases_auth
def api_purchases_history(user):
    is_admin = is_purchases_admin(user)
    raw_hotel = request.args.get("hotel_id")
    year = request.args.get("year", type=int)
    month = request.args.get("month", type=int)
    search = (request.args.get("search") or "").strip().lower()
    requested_by = (request.args.get("requested_by") or "").strip().lower()
    provider = (request.args.get("provider") or "").strip().lower()
    status = (request.args.get("status") or "").strip()

    filter_hotel_ids = None
    only_unassigned = False
    if str(raw_hotel or "").strip().lower() == "unassigned":
        if not is_admin:
            return jsonify({"error": "No autorizado."}), 403
        only_unassigned = True
    elif raw_hotel and str(raw_hotel).strip().lower() != "all":
        hotel, err = _resolve_requested_hotel(user, raw_hotel, required=True)
        if err:
            return err
        filter_hotel_ids = [hotel.id]
    elif not is_admin:
        # Usuario estándar nunca puede ver hoteles fuera de su asignación
        filter_hotel_ids = get_allowed_hotel_ids(user)
        if not filter_hotel_ids:
            return jsonify({"items": [], "summary": _compute_items_summary([]), "logs": [], "exports": [], "requesters": [], "providers": []})

    q = TpItem.query
    if only_unassigned:
        q = q.filter(TpItem.hotel_id.is_(None))
    elif filter_hotel_ids is not None:
        q = q.filter(TpItem.hotel_id.in_(filter_hotel_ids))
    if year:
        q = q.filter(TpItem.year == year)
    if month:
        q = q.filter(TpItem.month == month)
    if status:
        q = q.filter(TpItem.status == status)

    items = q.order_by(TpItem.year.desc(), TpItem.month.desc(), TpItem.id.desc()).all()

    filtered_items = []
    filtered_objs = []
    for it in items:
        if requested_by and requested_by not in (it.requested_by_name or "").lower():
            continue
        if provider:
            prov_text = f"{it.recommended_provider or ''} {it.quoted_provider or ''}".lower()
            if provider not in prov_text:
                continue
        if search:
            hay = " ".join(
                [
                    it.item_code or "",
                    it.hotel_name or "",
                    it.description or "",
                    it.usage or "",
                    it.observation or "",
                    it.recommended_provider or "",
                    it.quoted_provider or "",
                    it.requested_by_name or "",
                    it.approval_observation or "",
                ]
            ).lower()
            if search not in hay:
                continue
        filtered_items.append(it.to_dict(include_details=True))
        filtered_objs.append(it)

    logs_q = TpHistoryLog.query
    if only_unassigned:
        logs_q = logs_q.filter(TpHistoryLog.hotel_id.is_(None))
    elif filter_hotel_ids is not None:
        logs_q = logs_q.filter(TpHistoryLog.hotel_id.in_(filter_hotel_ids))
    if year:
        logs_q = logs_q.filter(TpHistoryLog.year == year)
    if month:
        logs_q = logs_q.filter(TpHistoryLog.month == month)
    logs = logs_q.order_by(TpHistoryLog.created_at.desc()).limit(200).all()

    exports_q = TpExportDocument.query
    if only_unassigned:
        exports_q = exports_q.filter(TpExportDocument.hotel_id.is_(None))
    elif filter_hotel_ids is not None:
        exports_q = exports_q.filter(TpExportDocument.hotel_id.in_(filter_hotel_ids))
    if year:
        exports_q = exports_q.filter(TpExportDocument.year == year)
    if month:
        exports_q = exports_q.filter(TpExportDocument.month == month)
    exports = exports_q.order_by(TpExportDocument.generated_at.desc()).limit(100).all()

    req_q = db.session.query(TpItem.requested_by_name).distinct()
    if filter_hotel_ids is not None:
        req_q = req_q.filter(TpItem.hotel_id.in_(filter_hotel_ids))
    all_requesters = sorted({(r[0] or "").strip() for r in req_q.all() if r[0]})

    return jsonify(
        {
            "items": filtered_items,
            "summary": _compute_items_summary(filtered_objs),
            "logs": [l.to_dict() for l in logs],
            "exports": [e.to_dict() for e in exports],
            "requesters": all_requesters,
            "providers": _collect_provider_suggestions(),
        }
    )


# ==============================================================================
# CONFIGURACIÓN: CALENDARIO, HOTELES/LOGOS Y PERMISOS POR PROPIEDAD (ADMIN)
# ==============================================================================

@purchases_api_bp.route("/settings/calendar", methods=["GET"])
@require_purchases_auth
def api_get_calendar_settings(user):
    cfg = get_calendar_config()
    return jsonify({"calendar": cfg, "phase": get_phase_info_for_today(cfg=cfg)})


@purchases_api_bp.route("/settings/calendar", methods=["PUT"])
@require_purchases_admin
def api_update_calendar_settings(user):
    data = request.get_json(silent=True) or {}
    try:
        updated = save_calendar_config(data, updated_by=user.username)
        log_purchases_history(
            action="Actualización de configuración de calendario",
            details=(
                f"Registro: día {updated['registration_start_day']}-{updated['registration_end_day']}; "
                f"Cotización: día {updated['quoting_start_day']}-{updated['quoting_end_day']}; "
                f"Aprobación: día {updated['approval_start_day']}-{updated['approval_end_day']}; "
                f"Seguimiento: día {updated['followup_start_day']}+; TZ: {updated['timezone']}."
            ),
            actor=user,
            entity_type="setting",
            metadata=updated,
        )
        db.session.commit()
        return jsonify({"calendar": updated, "phase": get_phase_info_for_today(cfg=updated)})
    except ValueError as ve:
        db.session.rollback()
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": f"Error al guardar configuración: {str(e)}"}), 500


@purchases_api_bp.route("/settings/users", methods=["GET"])
@require_purchases_admin
def api_list_purchases_users(user):
    users = User.query.order_by(User.username.asc()).all()
    hotels = get_all_hotels()
    rows = []
    for u in users:
        raw_role = (u.role or "").strip()
        is_global_admin = raw_role.lower() == "admin"
        tp_role = get_purchases_role(u)
        assigns = get_user_hotel_assignments(u.id)
        hotel_ids = [a.hotel_id for a in assigns]
        default_hid = next((a.hotel_id for a in assigns if a.is_default), (hotel_ids[0] if hotel_ids else None))
        rows.append(
            {
                "id": u.id,
                "username": u.username,
                "global_role": raw_role,
                "is_global_admin": is_global_admin,
                "has_access": tp_role is not None,
                "purchases_role": tp_role or "none",
                "hotel_ids": hotel_ids,
                "default_hotel_id": default_hid,
            }
        )
    return jsonify({"users": rows, "hotels": [serialize_hotel(h) for h in hotels]})


@purchases_api_bp.route("/settings/users/<int:target_user_id>", methods=["PUT"])
@require_purchases_admin
def api_update_purchases_user_permission(user, target_user_id):
    target = db.session.get(User, target_user_id)
    if not target:
        return jsonify({"error": "Usuario no encontrado."}), 404

    data = request.get_json(silent=True) or {}
    is_global_admin = (target.role or "").strip().lower() == "admin"

    try:
        # 1. Actualizar rol si no es Admin global
        if not is_global_admin and "purchases_role" in data:
            new_role = (data.get("purchases_role") or "none").strip().lower()
            if new_role not in ("none", "standard", "admin"):
                return jsonify({"error": "Rol inválido. Usa 'none', 'standard' o 'admin'."}), 400
            try:
                perms = json.loads(target.permissions or "[]")
                if not isinstance(perms, list):
                    perms = []
            except Exception:
                perms = []

            perms = [
                p
                for p in perms
                if p not in ("tec-purchases", "tec-purchases:role:admin", "tec-purchases:role:standard", "tec-purchases:admin", "pedidos")
                and not (isinstance(p, str) and (p.startswith("tec-purchases:") or p.startswith("pedidos:")))
            ]
            if new_role == "standard":
                perms.append("tec-purchases")
                perms.append("tec-purchases:role:standard")
            elif new_role == "admin":
                perms.append("tec-purchases")
                perms.append("tec-purchases:role:admin")
            target.permissions = json.dumps(perms, ensure_ascii=False)

        # 2. Actualizar hoteles asignados y hotel principal
        if "hotel_ids" in data or "default_hotel_id" in data:
            raw_ids = data.get("hotel_ids")
            if raw_ids is None:
                raw_ids = [a.hotel_id for a in get_user_hotel_assignments(target.id)]
            valid_ids = []
            for h_raw in raw_ids:
                try:
                    hid = int(h_raw)
                    if db.session.get(Hotel, hid) and hid not in valid_ids:
                        valid_ids.append(hid)
                except Exception:
                    pass

            default_hid = data.get("default_hotel_id")
            if default_hid not in (None, ""):
                try:
                    default_hid = int(default_hid)
                    if default_hid not in valid_ids and db.session.get(Hotel, default_hid):
                        valid_ids.insert(0, default_hid)
                except Exception:
                    default_hid = None
            else:
                default_hid = valid_ids[0] if valid_ids else None

            TpUserHotelAccess.query.filter_by(user_id=target.id).delete()
            for hid in valid_ids:
                db.session.add(
                    TpUserHotelAccess(
                        user_id=target.id,
                        hotel_id=hid,
                        is_default=(hid == default_hid),
                    )
                )

        final_role = get_purchases_role(target) or "none"
        final_assigns = get_user_hotel_assignments(target.id)
        final_hids = [a.hotel_id for a in final_assigns]
        final_default = next((a.hotel_id for a in final_assigns if a.is_default), (final_hids[0] if final_hids else None))

        log_purchases_history(
            action="Actualización de permisos y hoteles TEC-PURCHASES",
            details=f"Usuario '{target.username}' actualizado: rol='{final_role}', hoteles={final_hids}, hotel_principal={final_default}.",
            actor=user,
            entity_type="permission",
            metadata={"target_user_id": target.id, "purchases_role": final_role, "hotel_ids": final_hids},
        )
        db.session.commit()
        return jsonify(
            {
                "user": {
                    "id": target.id,
                    "username": target.username,
                    "global_role": target.role,
                    "is_global_admin": is_global_admin,
                    "has_access": final_role != "none",
                    "purchases_role": final_role,
                    "hotel_ids": final_hids,
                    "default_hotel_id": final_default,
                }
            }
        )
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": f"Error al actualizar permisos: {str(e)}"}), 500
