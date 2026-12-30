"""
Control automático de calendario, fases mensuales y estados de período
en zona horaria America/Santo_Domingo para TEC-PURCHASES (organización HOTEL + AÑO + MES).
"""
import calendar
import json
from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo

from purchases.context import app, db, Hotel
from purchases.constants import (
    DEFAULT_CALENDAR_CONFIG,
    DEFAULT_TIMEZONE,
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
    PERIOD_STATUS_PENDING_OPEN,
    PERIOD_STATUS_OPEN,
    PERIOD_STATUS_CLOSED_REGISTRATION,
    PERIOD_STATUS_SENT_TO_PURCHASING,
    PERIOD_STATUS_IN_QUOTING,
    PERIOD_STATUS_PENDING_APPROVAL,
    PERIOD_STATUS_IN_RECEPTION,
    PERIOD_STATUS_COMPLETED,
    PERIOD_STATUS_LABELS,
)
from purchases.models import TpPeriod, TpItem, TpSetting
from purchases.auth import log_purchases_history


def get_calendar_config():
    cfg = dict(DEFAULT_CALENDAR_CONFIG)
    try:
        row = db.session.get(TpSetting, "calendar_config")
        if row:
            saved = row.get_json({})
            if isinstance(saved, dict):
                cfg.update(saved)
    except Exception:
        pass
    for k in (
        "registration_start_day",
        "registration_end_day",
        "quoting_start_day",
        "quoting_end_day",
        "approval_start_day",
        "approval_end_day",
        "followup_start_day",
    ):
        try:
            cfg[k] = int(cfg.get(k, DEFAULT_CALENDAR_CONFIG[k]))
        except Exception:
            cfg[k] = DEFAULT_CALENDAR_CONFIG[k]
    cfg["timezone"] = (cfg.get("timezone") or DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    return cfg


def save_calendar_config(new_cfg, updated_by="Admin"):
    cfg = get_calendar_config()
    for k in (
        "registration_start_day",
        "registration_end_day",
        "quoting_start_day",
        "quoting_end_day",
        "approval_start_day",
        "approval_end_day",
        "followup_start_day",
    ):
        if k in new_cfg:
            val = int(new_cfg[k])
            if val < 1 or val > 31:
                raise ValueError(f"El parámetro {k} debe estar entre 1 y 31.")
            cfg[k] = val

    if cfg["registration_start_day"] > cfg["registration_end_day"]:
        raise ValueError("El día de inicio de registro no puede ser mayor al día de cierre.")
    if cfg["quoting_start_day"] > cfg["quoting_end_day"]:
        raise ValueError("El día de inicio de cotización no puede ser mayor al día fin de cotización.")
    if cfg["approval_start_day"] > cfg["approval_end_day"]:
        raise ValueError("El día de inicio de aprobación no puede ser mayor al día fin de aprobación.")

    if "timezone" in new_cfg and new_cfg["timezone"]:
        tz_name = str(new_cfg["timezone"]).strip()
        try:
            ZoneInfo(tz_name)
            cfg["timezone"] = tz_name
        except Exception:
            raise ValueError(f"Zona horaria inválida: {tz_name}")

    row = db.session.get(TpSetting, "calendar_config")
    if not row:
        row = TpSetting(key="calendar_config", value=json.dumps(cfg, ensure_ascii=False), updated_by=updated_by)
        db.session.add(row)
    else:
        row.value = json.dumps(cfg, ensure_ascii=False)
        row.updated_by = updated_by
    db.session.flush()
    return cfg


def get_tz(tz_name=None):
    name = tz_name or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(name)
    except Exception:
        return timezone(timedelta(hours=-4))


def get_now(now_override=None, tz_name=None):
    tz = get_tz(tz_name)
    override = now_override
    if override is None and app is not None:
        override = app.config.get("TP_NOW_OVERRIDE")

    if override is not None:
        if isinstance(override, datetime):
            return override.astimezone(tz) if override.tzinfo else override.replace(tzinfo=tz)
        if isinstance(override, date):
            return datetime(override.year, override.month, override.day, 12, 0, 0, tzinfo=tz)
    return datetime.now(tz)


def get_or_create_period(year, month, hotel=None, hotel_id=None, commit=False):
    year = int(year)
    month = int(month)
    if month < 1 or month > 12:
        raise ValueError("El mes debe estar entre 1 y 12.")
    if year < 2020 or year > 2100:
        raise ValueError("Año fuera de rango permitido.")

    resolved_hotel = hotel
    if resolved_hotel is None and hotel_id is not None and Hotel is not None:
        resolved_hotel = db.session.get(Hotel, int(hotel_id))

    h_id = resolved_hotel.id if resolved_hotel is not None else (int(hotel_id) if hotel_id is not None else None)
    h_name = resolved_hotel.name if resolved_hotel is not None else ""

    if h_id is not None:
        period = TpPeriod.query.filter_by(hotel_id=h_id, year=year, month=month).first()
    else:
        period = TpPeriod.query.filter(
            TpPeriod.hotel_id.is_(None), TpPeriod.year == year, TpPeriod.month == month
        ).first()

    if not period:
        period = TpPeriod(
            hotel_id=h_id,
            hotel_name=h_name,
            year=year,
            month=month,
            status=PERIOD_STATUS_PENDING_OPEN,
        )
        db.session.add(period)
        db.session.flush()
        if commit:
            db.session.commit()
    elif h_name and period.hotel_name != h_name:
        period.hotel_name = h_name
        db.session.flush()
        if commit:
            db.session.commit()
    return period


def get_phase_info_for_today(now_dt=None, cfg=None):
    cfg = cfg or get_calendar_config()
    now = get_now(now_dt, cfg.get("timezone"))
    today = now.date()
    last_day = calendar.monthrange(today.year, today.month)[1]

    reg_start = min(cfg["registration_start_day"], last_day)
    reg_end = min(cfg["registration_end_day"], last_day)
    quote_start = min(cfg["quoting_start_day"], last_day)
    quote_end = min(cfg["quoting_end_day"], last_day)
    appr_start = min(cfg["approval_start_day"], last_day)
    appr_end = min(cfg["approval_end_day"], last_day)
    follow_start = min(cfg["followup_start_day"], last_day)

    d = today.day
    if reg_start <= d <= reg_end:
        phase_code = "registration"
        phase_label = f"Registro de solicitudes (Día {reg_start} al {reg_end})"
        close_day = min(reg_end + 1, last_day)
        next_date = date(today.year, today.month, close_day) if reg_end < last_day else (
            date(today.year + (1 if today.month == 12 else 0), 1 if today.month == 12 else today.month + 1, 1)
        )
        next_label = f"Cierre automático de registro ({next_date.strftime('%d/%m/%Y')})"
    elif quote_start <= d <= quote_end:
        phase_code = "quoting"
        phase_label = f"Gestión de cotizaciones por Compras (Día {quote_start} al {quote_end})"
        next_date = date(today.year, today.month, appr_start)
        next_label = f"Inicio de aprobación de cotizaciones ({next_date.strftime('%d/%m/%Y')})"
    elif appr_start <= d <= appr_end:
        phase_code = "approval"
        phase_label = f"Solicitud de aprobación de cotizaciones (Día {appr_start} al {appr_end})"
        next_date = date(today.year, today.month, follow_start)
        next_label = f"Fase de seguimiento y preparación ({next_date.strftime('%d/%m/%Y')})"
    else:
        phase_code = "followup"
        phase_label = f"Seguimiento y preparación del próximo período (Día {follow_start} al {last_day})"
        next_year = today.year + 1 if today.month == 12 else today.year
        next_month = 1 if today.month == 12 else today.month + 1
        next_month_last = calendar.monthrange(next_year, next_month)[1]
        next_date = date(next_year, next_month, min(cfg["registration_start_day"], next_month_last))
        next_label = f"Apertura de pedidos {MONTH_NAMES_TITLE_ES[next_month]} {next_year} ({next_date.strftime('%d/%m/%Y')})"

    days_remaining = max(0, (next_date - today).days)
    return {
        "today": today.isoformat(),
        "timezone": cfg["timezone"],
        "current_year": today.year,
        "current_month": today.month,
        "current_month_label": f"{MONTH_NAMES_ES[today.month]} {today.year}",
        "phase_code": phase_code,
        "phase_label": phase_label,
        "next_important_date": next_date.isoformat(),
        "next_important_label": next_label,
        "days_remaining": days_remaining,
    }


def evaluate_period_state(period, now_dt=None, cfg=None, items=None):
    cfg = cfg or get_calendar_config()
    now = get_now(now_dt, cfg.get("timezone"))
    today = now.date()

    p_ym = (int(period.year), int(period.month))
    t_ym = (today.year, today.month)
    is_future = p_ym > t_ym
    is_current = p_ym == t_ym
    is_past = p_ym < t_ym

    last_day = calendar.monthrange(period.year, period.month)[1]
    reg_start = min(cfg["registration_start_day"], last_day)
    reg_end = min(cfg["registration_end_day"], last_day)
    quote_start = min(cfg["quoting_start_day"], last_day)
    quote_end = min(cfg["quoting_end_day"], last_day)
    appr_start = min(cfg["approval_start_day"], last_day)
    appr_end = min(cfg["approval_end_day"], last_day)

    in_calendar_window = is_current and (reg_start <= today.day <= reg_end)

    if period.is_manually_reopened:
        registration_open = True
        lock_reason = ""
    elif period.is_frozen or period.sent_to_purchasing_at is not None:
        registration_open = False
        lock_reason = "El período ya fue enviado oficialmente a Compras y está congelado."
    elif is_future:
        registration_open = False
        lock_reason = f"El período {period.label} aún no está abierto (abre el día {reg_start} de {MONTH_NAMES_TITLE_ES[period.month]})."
    elif is_past:
        registration_open = False
        lock_reason = f"El período {period.label} cerró automáticamente (período histórico)."
    elif in_calendar_window:
        registration_open = True
        lock_reason = ""
    else:
        registration_open = False
        lock_reason = f"El registro cerró automáticamente a partir del día {reg_end + 1} del mes."

    if items is None and period.id is not None:
        items = TpItem.query.filter_by(period_id=period.id).all()
    elif items is None:
        items = []

    if period.is_manually_reopened:
        computed_status = PERIOD_STATUS_OPEN
    elif is_future and not items and not period.sent_to_purchasing_at:
        computed_status = PERIOD_STATUS_PENDING_OPEN
    elif registration_open and not period.sent_to_purchasing_at:
        computed_status = PERIOD_STATUS_OPEN
    else:
        statuses = {it.status for it in items}
        has_approved = any(it.quantity_approved is not None and it.quantity_approved > 0 for it in items)
        all_final = bool(items) and all(
            it.status in (ITEM_STATUS_RECEIVED_COMPLETE, ITEM_STATUS_NOT_APPROVED) for it in items
        )
        any_reception = any(
            it.status in (ITEM_STATUS_PENDING_RECEPTION, ITEM_STATUS_PARTIAL_RECEPTION, ITEM_STATUS_RECEIVED_COMPLETE)
            or (it.quantity_received_total or 0) > 0
            for it in items
        )
        any_approved_stage = has_approved or any(
            it.status in (ITEM_STATUS_APPROVED, ITEM_STATUS_PARTIAL_APPROVED, ITEM_STATUS_NOT_APPROVED)
            for it in items
        )

        if all_final:
            computed_status = PERIOD_STATUS_COMPLETED
        elif any_reception or (any_approved_stage and has_approved):
            computed_status = PERIOD_STATUS_IN_RECEPTION
        elif ITEM_STATUS_PENDING_APPROVAL in statuses or (
            period.sent_to_purchasing_at and is_current and appr_start <= today.day <= appr_end
        ):
            computed_status = PERIOD_STATUS_PENDING_APPROVAL
        elif ITEM_STATUS_QUOTING in statuses or (
            period.sent_to_purchasing_at and is_current and quote_start <= today.day <= quote_end
        ):
            computed_status = PERIOD_STATUS_IN_QUOTING
        elif period.sent_to_purchasing_at or period.is_frozen:
            computed_status = PERIOD_STATUS_SENT_TO_PURCHASING
        else:
            computed_status = PERIOD_STATUS_CLOSED_REGISTRATION

    return {
        "hotel_id": period.hotel_id,
        "hotel_name": period.hotel_name or "",
        "year": int(period.year),
        "month": int(period.month),
        "label": period.label,
        "label_title": period.label_title,
        "status": computed_status,
        "status_label": PERIOD_STATUS_LABELS.get(computed_status, computed_status),
        "is_future": is_future,
        "is_current": is_current,
        "is_past": is_past,
        "in_calendar_window": in_calendar_window,
        "registration_open": registration_open,
        "lock_reason": lock_reason,
        "is_frozen": bool(period.is_frozen),
        "is_manually_reopened": bool(period.is_manually_reopened),
        "reopened_by": period.reopened_by or "",
        "reopened_reason": period.reopened_reason or "",
        "sent_to_purchasing_at": period.sent_to_purchasing_at.isoformat() if period.sent_to_purchasing_at else "",
        "sent_to_purchasing_by": period.sent_to_purchasing_by or "",
        "official_export_id": period.official_export_id,
        "closed_at": period.closed_at.isoformat() if period.closed_at else "",
        "registration_window_label": f"Día {reg_start} al {reg_end}",
    }


def sync_period_calendar_state(period, now_dt=None, cfg=None, commit=False):
    cfg = cfg or get_calendar_config()
    now = get_now(now_dt, cfg.get("timezone"))
    items = TpItem.query.filter_by(period_id=period.id).all()
    state = evaluate_period_state(period, now_dt=now, cfg=cfg, items=items)

    changed = False
    if not state["registration_open"] and not state["is_future"] and not period.is_manually_reopened:
        open_items = [it for it in items if it.status == ITEM_STATUS_OPEN]
        if open_items:
            for it in open_items:
                it.status = ITEM_STATUS_CLOSED
                it.version = (it.version or 1) + 1
            if not period.closed_at:
                period.closed_at = datetime.utcnow()
            hotel_tag = f" ({period.hotel_name})" if period.hotel_name else ""
            log_purchases_history(
                action="Cierre automático de período",
                details=f"El período {period.label}{hotel_tag} cerró automáticamente por calendario ({len(open_items)} artículo(s) pasaron a '{ITEM_STATUS_CLOSED}').",
                actor="Sistema",
                period_id=period.id,
                hotel_id=period.hotel_id,
                hotel_name=period.hotel_name or "",
                year=period.year,
                month=period.month,
                entity_type="period",
                old_status=PERIOD_STATUS_OPEN,
                new_status=state["status"],
            )
            changed = True

    if period.status != state["status"]:
        period.status = state["status"]
        changed = True

    if changed:
        db.session.flush()
        if commit:
            db.session.commit()

    return state


def run_period_calendar_sync_job():
    if app is None:
        return
    with app.app_context():
        try:
            cfg = get_calendar_config()
            now = get_now(tz_name=cfg["timezone"])
            open_period_ids = [
                row[0]
                for row in db.session.query(TpItem.period_id)
                .filter(TpItem.status == ITEM_STATUS_OPEN)
                .distinct()
                .all()
            ]
            for pid in open_period_ids:
                p = db.session.get(TpPeriod, pid)
                if p:
                    sync_period_calendar_state(p, now_dt=now, cfg=cfg, commit=False)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            print(f"[TEC-PURCHASES CALENDAR SYNC ERROR] {e}")
