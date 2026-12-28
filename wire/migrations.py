"""
Migraciones seguras, idempotentes y reversibles para el módulo TEC-WIRE.
- Crea un respaldo automático online de inventory.db antes de la primera creación de tablas wire_*.
- Solo crea tablas prefijadas `wire_*`; jamás altera ni elimina tablas de TEC-INVENTORY o TEC-RADIOS.
- Incluye función `rollback_wire_tables()` para reversión limpia si fuera requerida.
"""
import json
import os
import sqlite3
from wire.context import app, db, Hotel, basedir, backups_dir
from wire.constants import DEFAULT_SLA_BY_PRIORITY, DEFAULT_TIMEZONE
from wire.models import (
    WireProperty,
    WireDepartment,
    WireSlaConfig,
    WireCalendarConfig,
    WireSetting,
)

WIRE_TABLE_NAMES = [
    "wire_validation_record",
    "wire_sla_pause",
    "wire_order_file",
    "wire_order_comment",
    "wire_order_assignment_history",
    "wire_order_status_history",
    "wire_repair_detail",
    "wire_installation_detail",
    "wire_work_order",
    "wire_inbound_email",
    "wire_sequence",
    "wire_provider_user",
    "wire_provider_property",
    "wire_provider",
    "wire_user_property_access",
    "wire_department",
    "wire_calendar_config",
    "wire_property",
    "wire_sla_config",
    "wire_notification",
    "wire_audit_log",
    "wire_setting",
]

DEFAULT_DEPARTMENTS_SEED = [
    "Sistemas / Telecomunicaciones",
    "Mantenimiento",
    "División Cuartos / Ama de Llaves",
    "Front Office / Recepción",
    "Alimentos y Bebidas (A&B)",
    "Seguridad / Prevención",
    "Administración / Finanzas",
    "Recursos Humanos",
    "Gerencia General",
    "SPA / Bienestar",
    "Entretenimiento",
    "Almacén y Compras",
]


def _auto_backup_db_once():
    """Respaldo online de seguridad de inventory.db antes de la primera migración TEC-WIRE."""
    try:
        src_db = os.path.join(basedir, "inventory.db")
        if not os.path.exists(src_db):
            return
        os.makedirs(backups_dir, exist_ok=True)
        dst_db = os.path.join(backups_dir, "pre_tec_wire_db_auto.db")
        if os.path.exists(dst_db):
            return
        src = sqlite3.connect(src_db)
        try:
            dst = sqlite3.connect(dst_db)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        print(f"[TEC-WIRE BACKUP] Respaldo previo automático guardado en: {dst_db}")
    except Exception as e:
        print(f"[TEC-WIRE BACKUP WARNING] No se pudo crear respaldo automático previo: {e}")


def sync_existing_hotels_to_wire():
    """
    Refleja las propiedades existentes de la tabla `hotel` hacia `wire_property`
    de forma idempotente y sin modificar `hotel`.
    """
    if Hotel is None:
        return
    try:
        hotels = Hotel.query.order_by(Hotel.id.asc()).all()
        for h in hotels:
            existing = WireProperty.query.filter(
                db.or_(WireProperty.hotel_id == h.id, WireProperty.name == h.name)
            ).first()
            if not existing:
                base_code = (h.sigla or "".join(c for c in h.name.upper() if c.isalnum())[:4] or f"P{h.id}").strip().upper()
                code = base_code
                suffix = 1
                while WireProperty.query.filter_by(code=code).first():
                    code = f"{base_code}{suffix}"
                    suffix += 1
                prop = WireProperty(
                    hotel_id=h.id,
                    code=code,
                    name=h.name,
                    is_active=True,
                    timezone=DEFAULT_TIMEZONE,
                )
                db.session.add(prop)
                db.session.flush()
                for dname in DEFAULT_DEPARTMENTS_SEED:
                    db.session.add(WireDepartment(property_id=prop.id, name=dname, is_active=True))
            elif existing.hotel_id is None:
                existing.hotel_id = h.id
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"[TEC-WIRE SYNC HOTELS WARNING] {e}")


def seed_wire_defaults():
    """Siembra configuración inicial de SLA (prioridades 1..5), calendario y parámetros base."""
    try:
        for prio, cfg in DEFAULT_SLA_BY_PRIORITY.items():
            if not WireSlaConfig.query.filter_by(priority=prio).first():
                db.session.add(
                    WireSlaConfig(
                        priority=prio,
                        label=cfg["label"],
                        response_hours=cfg["response_hours"],
                        resolution_hours=cfg["resolution_hours"],
                        preventive_alert_pct=cfg["preventive_alert_pct"],
                    )
                )

        if not WireCalendarConfig.query.filter_by(property_id=None).first():
            db.session.add(
                WireCalendarConfig(
                    property_id=None,
                    timezone=DEFAULT_TIMEZONE,
                    use_24x7=True,
                    work_days="[0,1,2,3,4,5,6]",
                    start_hour=8,
                    end_hour=18,
                    holidays="[]",
                )
            )

        defaults = {
            "assignment_rule": {"rule": "priority", "auto_assign_enabled": True},
            "email_inbound": {
                "enabled": False,
                "address": "solicitudes.cableado@theexcellencecollection.com",
                "imap_server": "",
                "imap_port": 993,
                "imap_ssl": True,
                "imap_user": "",
                "imap_password": "",
                "folder": "INBOX",
                "poll_minutes": 5,
            },
            "email_notifications": {
                "enabled": True,
                "use_global_smtp": True,
                "telecom_recipients": "",
            },
        }
        for key, val in defaults.items():
            if not WireSetting.query.filter_by(key=key).first():
                db.session.add(WireSetting(key=key, value=json.dumps(val, ensure_ascii=False), updated_by="Sistema"))

        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"[TEC-WIRE SEED WARNING] {e}")


def ensure_wire_tables():
    """Ejecuta migración aditiva idempotente de tablas TEC-WIRE."""
    with app.app_context():
        _auto_backup_db_once()
        db.create_all()
        seed_wire_defaults()
        sync_existing_hotels_to_wire()


def rollback_wire_tables():
    """
    Reversión limpia y segura: elimina únicamente las tablas `wire_*`.
    Jamás afecta tablas de TEC-INVENTORY ni TEC-RADIOS.
    """
    with app.app_context():
        for tbl in WIRE_TABLE_NAMES:
            db.session.execute(db.text(f"DROP TABLE IF EXISTS {tbl}"))
        db.session.commit()
        print("[TEC-WIRE ROLLBACK] Tablas wire_* eliminadas limpiamente.")
