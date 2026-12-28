"""
Motor SLA de TEC-WIRE.
- Zona horaria predeterminada: America/Santo_Domingo (UTC-4).
- Soporta calendarios 24x7 o ventanas laborales con feriados por propiedad/global.
- Soporta pausas con justificación obligatoria e historial completo.
- Ejecuta alertas preventivas y de incumplimiento vía APScheduler.
"""
from datetime import datetime, timedelta, timezone
from wire.context import db
from wire.constants import DEFAULT_SLA_BY_PRIORITY, DEFAULT_TIMEZONE, CLOSED_STATUSES
from wire.models import (
    WireSlaConfig,
    WireCalendarConfig,
    WireSlaPause,
    WireWorkOrder,
)

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None


def get_tz(tz_name=DEFAULT_TIMEZONE):
    if ZoneInfo is not None:
        try:
            return ZoneInfo(tz_name or DEFAULT_TIMEZONE)
        except Exception:
            pass
    # America/Santo_Domingo es UTC-4 todo el año (sin horario de verano)
    return timezone(timedelta(hours=-4))


def utc_to_local_str(dt_utc, tz_name=DEFAULT_TIMEZONE):
    if not dt_utc:
        return ""
    tz = get_tz(tz_name)
    aware = dt_utc.replace(tzinfo=timezone.utc).astimezone(tz)
    return aware.strftime("%Y-%m-%d %H:%M")


def get_sla_config_for_priority(priority):
    prio = max(1, min(5, int(priority or 3)))
    cfg = WireSlaConfig.query.filter_by(priority=prio).first()
    if cfg:
        return {
            "priority": cfg.priority,
            "response_hours": cfg.response_hours,
            "resolution_hours": cfg.resolution_hours,
            "preventive_alert_pct": cfg.preventive_alert_pct,
        }
    d = DEFAULT_SLA_BY_PRIORITY[prio]
    return {
        "priority": prio,
        "response_hours": d["response_hours"],
        "resolution_hours": d["resolution_hours"],
        "preventive_alert_pct": d["preventive_alert_pct"],
    }


def get_calendar_for_property(property_id=None):
    cal = None
    if property_id:
        cal = WireCalendarConfig.query.filter_by(property_id=property_id).first()
    if not cal:
        cal = WireCalendarConfig.query.filter_by(property_id=None).first()
    if cal:
        return cal.to_dict()
    return {
        "timezone": DEFAULT_TIMEZONE,
        "use_24x7": True,
        "work_days": [0, 1, 2, 3, 4, 5, 6],
        "start_hour": 8,
        "end_hour": 18,
        "holidays": [],
    }


def add_business_hours_utc(start_utc, hours, calendar_cfg):
    """
    Calcula fecha límite en UTC respetando calendario laboral en zona horaria configurada.
    Si use_24x7=True, suma horas corridas directamente.
    """
    hours = max(1, int(hours))
    if not calendar_cfg or calendar_cfg.get("use_24x7", True):
        return start_utc + timedelta(hours=hours)

    tz = get_tz(calendar_cfg.get("timezone", DEFAULT_TIMEZONE))
    work_days = set(calendar_cfg.get("work_days", [0, 1, 2, 3, 4]))
    start_h = int(calendar_cfg.get("start_hour", 8))
    end_h = int(calendar_cfg.get("end_hour", 18))
    if end_h <= start_h:
        return start_utc + timedelta(hours=hours)
    holidays = set(calendar_cfg.get("holidays", []))

    cur = start_utc.replace(tzinfo=timezone.utc).astimezone(tz)
    remaining_seconds = hours * 3600

    # Avanzar en bloques diarios hábiles (con límite de seguridad 365 días)
    for _ in range(365):
        day_str = cur.strftime("%Y-%m-%d")
        if cur.weekday() in work_days and day_str not in holidays:
            day_start = cur.replace(hour=start_h, minute=0, second=0, microsecond=0)
            day_end = cur.replace(hour=end_h, minute=0, second=0, microsecond=0)
            if cur < day_start:
                cur = day_start
            if cur < day_end:
                avail = int((day_end - cur).total_seconds())
                if remaining_seconds <= avail:
                    cur = cur + timedelta(seconds=remaining_seconds)
                    return cur.astimezone(timezone.utc).replace(tzinfo=None)
                remaining_seconds -= avail
        # Saltar al inicio del día siguiente
        next_day = (cur + timedelta(days=1)).replace(hour=start_h, minute=0, second=0, microsecond=0)
        cur = next_day

    return start_utc + timedelta(hours=hours)


def initialize_order_sla(order):
    """Inicializa fechas límite SLA de respuesta y resolución al crear la orden."""
    cfg = get_sla_config_for_priority(order.priority)
    cal = get_calendar_for_property(order.property_id)
    now = order.created_at or datetime.utcnow()
    order.sla_response_hours = cfg["response_hours"]
    order.sla_resolution_hours = cfg["resolution_hours"]
    order.sla_response_due_at = add_business_hours_utc(now, cfg["response_hours"], cal)
    order.sla_resolution_due_at = add_business_hours_utc(now, cfg["resolution_hours"], cal)
    order.sla_paused = False
    order.sla_paused_at = None
    order.sla_total_paused_seconds = 0
    order.sla_warning_sent = False
    order.sla_breach_sent = False


def recalculate_order_sla_on_priority_change(order):
    """Recalcula SLA cuando Telecomunicaciones ajusta la prioridad de una orden abierta."""
    if order.status in CLOSED_STATUSES:
        return
    cfg = get_sla_config_for_priority(order.priority)
    cal = get_calendar_for_property(order.property_id)
    base = order.created_at or datetime.utcnow()
    paused_delta = timedelta(seconds=order.sla_total_paused_seconds or 0)
    order.sla_response_hours = cfg["response_hours"]
    order.sla_resolution_hours = cfg["resolution_hours"]
    order.sla_response_due_at = add_business_hours_utc(base, cfg["response_hours"], cal) + paused_delta
    order.sla_resolution_due_at = add_business_hours_utc(base, cfg["resolution_hours"], cal) + paused_delta


def pause_order_sla(order, reason, actor_name):
    if order.status in CLOSED_STATUSES:
        return False, "No se puede pausar el SLA de una orden cerrada o cancelada."
    if order.sla_paused:
        return False, "El SLA de esta orden ya se encuentra pausado."
    clean_reason = (reason or "").strip()
    if not clean_reason:
        return False, "Debe proporcionar una justificación obligatoria para pausar el SLA."

    now = datetime.utcnow()
    order.sla_paused = True
    order.sla_paused_at = now
    pause_rec = WireSlaPause(
        order_id=order.id,
        paused_at=now,
        reason=clean_reason,
        paused_by=actor_name,
    )
    db.session.add(pause_rec)
    db.session.flush()
    return True, pause_rec


def resume_order_sla(order, actor_name):
    if not order.sla_paused:
        return False, "El SLA no está pausado actualmente."
    now = datetime.utcnow()
    open_pause = WireSlaPause.query.filter_by(order_id=order.id, resumed_at=None).order_by(WireSlaPause.paused_at.desc()).first()
    paused_from = open_pause.paused_at if open_pause else (order.sla_paused_at or now)
    delta_sec = max(0, int((now - paused_from).total_seconds()))

    if open_pause:
        open_pause.resumed_at = now
        open_pause.duration_seconds = delta_sec
        open_pause.resumed_by = actor_name

    order.sla_paused = False
    order.sla_paused_at = None
    order.sla_total_paused_seconds = (order.sla_total_paused_seconds or 0) + delta_sec
    if order.sla_response_due_at and not order.first_response_at:
        order.sla_response_due_at = order.sla_response_due_at + timedelta(seconds=delta_sec)
    if order.sla_resolution_due_at:
        order.sla_resolution_due_at = order.sla_resolution_due_at + timedelta(seconds=delta_sec)
    db.session.flush()
    return True, delta_sec


def mark_first_response(order):
    if order.first_response_at:
        return
    now = datetime.utcnow()
    order.first_response_at = now
    if order.sla_response_due_at:
        order.sla_response_met = now <= order.sla_response_due_at
    else:
        order.sla_response_met = True


def finalize_order_sla_on_close(order):
    now = datetime.utcnow()
    if order.sla_paused:
        resume_order_sla(order, "Sistema (Cierre)")
    if not order.first_response_at:
        order.first_response_at = now
        order.sla_response_met = (now <= order.sla_response_due_at) if order.sla_response_due_at else True
    if not order.resolved_at:
        order.resolved_at = now
    order.closed_at = now
    if order.sla_resolution_due_at:
        order.sla_resolution_met = order.resolved_at <= order.sla_resolution_due_at
    else:
        order.sla_resolution_met = True


def run_sla_monitor_job():
    """Job periódico de APScheduler: dispara alertas preventivas y de incumplimiento SLA."""
    from wire.context import app
    from wire.services.email_service import notify_order_event

    if app is None:
        return
    with app.app_context():
        now = datetime.utcnow()
        open_orders = WireWorkOrder.query.filter(
            WireWorkOrder.status.notin_(CLOSED_STATUSES),
            WireWorkOrder.sla_paused == False,
            WireWorkOrder.sla_resolution_due_at.isnot(None),
        ).all()

        warnings_triggered = 0
        breaches_triggered = 0

        for order in open_orders:
            cfg = get_sla_config_for_priority(order.priority)
            warn_pct = cfg.get("preventive_alert_pct", 80)
            summary = order.get_sla_status_summary(now=now)

            if summary["state"] == "BREACHED" and not order.sla_breach_sent:
                order.sla_breach_sent = True
                notify_order_event(order, "SLA_BREACH", extra_msg="La orden ha superado el tiempo límite SLA configurado.")
                breaches_triggered += 1
            elif summary["state"] == "WARNING" and summary["percent_elapsed"] >= warn_pct and not order.sla_warning_sent:
                order.sla_warning_sent = True
                notify_order_event(order, "SLA_WARNING", extra_msg=f"La orden alcanzó el {summary['percent_elapsed']}% del tiempo SLA.")
                warnings_triggered += 1

        if warnings_triggered or breaches_triggered:
            db.session.commit()
        return {"checked": len(open_orders), "warnings": warnings_triggered, "breaches": breaches_triggered}
