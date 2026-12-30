"""
Migración segura, aditiva e idempotente para TEC-PURCHASES (incluyendo soporte multi-hotel).
- Crea respaldo automático online de inventory.db antes de migraciones críticas.
- Crea tablas `tp_*` y actualiza `tp_period`, `tp_item`, `tp_export_document`, `tp_history_log`
  agregando `hotel_id` y `hotel_name` sin perder un solo registro existente.
- Migra registros históricos desde `purchase_request_*` conservando intactas las tablas legadas.
- Vincula hotel únicamente cuando existe una correspondencia confiable exacta en `hotel`;
  deja `hotel_id = NULL` en registros históricos sin correspondencia confiable para que un
  administrador complete la asignación manualmente.
"""
import json
import os
import sqlite3
from datetime import datetime, date

from purchases.context import app, db, User, Hotel, basedir, backups_dir
from purchases.constants import (
    DEFAULT_CALENDAR_CONFIG,
    ITEM_STATUS_CLOSED,
    ITEM_STATUS_APPROVED,
    ITEM_STATUS_PARTIAL_APPROVED,
    ITEM_STATUS_NOT_APPROVED,
    ITEM_STATUS_PARTIAL_RECEPTION,
    ITEM_STATUS_RECEIVED_COMPLETE,
    PERIOD_STATUS_COMPLETED,
    PERIOD_STATUS_IN_RECEPTION,
    PERIOD_STATUS_CLOSED_REGISTRATION,
)
from purchases.models import (
    TpPeriod,
    TpItem,
    TpApprovalHistory,
    TpReception,
    TpHistoryLog,
    TpSetting,
)


def _auto_backup_db_once(tag="pre_tec_purchases_db_auto.db"):
    """Respaldo online de seguridad antes de la primera migración TEC-PURCHASES."""
    try:
        src_db = os.path.join(basedir, "inventory.db")
        if not os.path.exists(src_db):
            return
        os.makedirs(backups_dir, exist_ok=True)
        dst_db = os.path.join(backups_dir, tag)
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
        print(f"[TEC-PURCHASES BACKUP] Respaldo previo automático guardado en: {dst_db}")
    except Exception as e:
        print(f"[TEC-PURCHASES BACKUP WARNING] {e}")


def _parse_iso_dt(val):
    if isinstance(val, datetime):
        return val
    if not val:
        return datetime.utcnow()
    s = str(val).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:26], fmt)
        except Exception:
            pass
    return datetime.utcnow()


def _parse_iso_date(val):
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    if not val:
        return None
    s = str(val).strip()[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except Exception:
        return None


def _table_columns(table_name):
    rows = db.session.execute(db.text(f"PRAGMA table_info({table_name})")).fetchall()
    return {r[1] for r in rows}


def _match_hotel_reliably(hotel_name_raw):
    """
    Busca una correspondencia confiable (coincidencia exacta case-insensitive por nombre o sigla)
    en la tabla `hotel`. Jamás adivina ni asigna un hotel por defecto si no coincide exactamente.
    """
    if not hotel_name_raw or Hotel is None:
        return None
    clean = str(hotel_name_raw).strip().lower()
    if not clean:
        return None
    for h in Hotel.query.all():
        if (h.name or "").strip().lower() == clean:
            return h
        if h.sigla and h.sigla.strip().lower() == clean:
            return h
    return None


def _upgrade_multihotel_schema():
    """
    Agrega de forma segura `hotel_id` y `hotel_name` a las tablas `tp_*` existentes y
    reconstruye `tp_period` para soportar `UNIQUE(hotel_id, year, month)` preservando
    todos los IDs y registros existentes.
    """
    try:
        # 1. Verificar si `tp_period` necesita reconstrucción (si no tiene hotel_id o tiene uq_tp_period_year_month)
        p_cols = _table_columns("tp_period")
        p_sql_row = db.session.execute(
            db.text("SELECT sql FROM sqlite_master WHERE type='table' AND name='tp_period'")
        ).fetchone()
        p_sql = (p_sql_row[0] if p_sql_row else "") or ""

        if p_cols and ("hotel_id" not in p_cols or "uq_tp_period_year_month" in p_sql):
            _auto_backup_db_once("pre_tec_purchases_multihotel_auto.db")
            has_hotel_col = "hotel_id" in p_cols
            db.session.execute(db.text("PRAGMA foreign_keys=OFF"))
            db.session.execute(db.text("DROP TABLE IF EXISTS tp_period_new"))
            db.session.execute(
                db.text(
                    """
                    CREATE TABLE tp_period_new (
                        id INTEGER PRIMARY KEY,
                        hotel_id INTEGER REFERENCES hotel(id),
                        hotel_name VARCHAR(150) DEFAULT '',
                        year INTEGER NOT NULL,
                        month INTEGER NOT NULL,
                        status VARCHAR(40) NOT NULL,
                        closed_at DATETIME,
                        is_frozen BOOLEAN NOT NULL DEFAULT 0,
                        sent_to_purchasing_at DATETIME,
                        sent_to_purchasing_by VARCHAR(120) DEFAULT '',
                        official_export_id INTEGER,
                        is_manually_reopened BOOLEAN NOT NULL DEFAULT 0,
                        reopened_by VARCHAR(120) DEFAULT '',
                        reopened_at DATETIME,
                        reopened_reason TEXT DEFAULT '',
                        notes TEXT DEFAULT '',
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL,
                        CONSTRAINT uq_tp_period_hotel_year_month UNIQUE (hotel_id, year, month)
                    )
                    """
                )
            )
            if has_hotel_col:
                db.session.execute(
                    db.text(
                        """
                        INSERT INTO tp_period_new (
                            id, hotel_id, hotel_name, year, month, status, closed_at, is_frozen,
                            sent_to_purchasing_at, sent_to_purchasing_by, official_export_id,
                            is_manually_reopened, reopened_by, reopened_at, reopened_reason,
                            notes, created_at, updated_at
                        )
                        SELECT
                            id, hotel_id, hotel_name, year, month, status, closed_at, is_frozen,
                            sent_to_purchasing_at, sent_to_purchasing_by, official_export_id,
                            is_manually_reopened, reopened_by, reopened_at, reopened_reason,
                            notes, created_at, updated_at
                        FROM tp_period
                        """
                    )
                )
            else:
                db.session.execute(
                    db.text(
                        """
                        INSERT INTO tp_period_new (
                            id, hotel_id, hotel_name, year, month, status, closed_at, is_frozen,
                            sent_to_purchasing_at, sent_to_purchasing_by, official_export_id,
                            is_manually_reopened, reopened_by, reopened_at, reopened_reason,
                            notes, created_at, updated_at
                        )
                        SELECT
                            id, NULL, '', year, month, status, closed_at, is_frozen,
                            sent_to_purchasing_at, sent_to_purchasing_by, official_export_id,
                            is_manually_reopened, reopened_by, reopened_at, reopened_reason,
                            notes, created_at, updated_at
                        FROM tp_period
                        """
                    )
                )
            db.session.execute(db.text("DROP TABLE tp_period"))
            db.session.execute(db.text("ALTER TABLE tp_period_new RENAME TO tp_period"))
            db.session.execute(db.text("CREATE INDEX IF NOT EXISTS ix_tp_period_hotel_id ON tp_period (hotel_id)"))
            db.session.execute(db.text("CREATE INDEX IF NOT EXISTS ix_tp_period_year ON tp_period (year)"))
            db.session.execute(db.text("CREATE INDEX IF NOT EXISTS ix_tp_period_month ON tp_period (month)"))
            db.session.execute(db.text("PRAGMA foreign_keys=ON"))
            db.session.commit()
            print("[TEC-PURCHASES SCHEMA] Tabla tp_period actualizada a esquema multi-hotel (hotel_id, year, month).")

        # 2. Agregar columnas hotel_id y hotel_name a tp_item, tp_export_document y tp_history_log si faltan
        for tbl in ("tp_item", "tp_export_document", "tp_history_log"):
            cols = _table_columns(tbl)
            if not cols:
                continue
            changed = False
            if "hotel_id" not in cols:
                db.session.execute(db.text(f"ALTER TABLE {tbl} ADD COLUMN hotel_id INTEGER"))
                db.session.execute(db.text(f"CREATE INDEX IF NOT EXISTS ix_{tbl}_hotel_id ON {tbl} (hotel_id)"))
                changed = True
            if "hotel_name" not in cols:
                db.session.execute(db.text(f"ALTER TABLE {tbl} ADD COLUMN hotel_name VARCHAR(150) DEFAULT ''"))
                changed = True
            if changed:
                db.session.commit()
                print(f"[TEC-PURCHASES SCHEMA] Columnas hotel_id/hotel_name agregadas a {tbl}.")
    except Exception as e:
        db.session.rollback()
        print(f"[TEC-PURCHASES SCHEMA UPGRADE WARNING] {e}")


def _backfill_reliable_hotels_on_existing_items():
    """
    Si existen artículos ya migrados en `tp_item` con `hotel_id IS NULL` que provienen de
    `purchase_request_item` (trazados por `legacy_source_item_id`) y su solicitud original
    tiene un nombre de hotel con correspondencia exacta confiable en `hotel`, vincula ese
    hotel de forma segura y actualiza su `TpPeriod` sin modificar registros sin correspondencia.
    """
    try:
        tbl_check = db.session.execute(
            db.text("SELECT name FROM sqlite_master WHERE type='table' AND name='purchase_request_item'")
        ).fetchone()
        if not tbl_check:
            return

        unassigned_legacy = TpItem.query.filter(
            TpItem.hotel_id.is_(None),
            TpItem.legacy_source_item_id.isnot(None),
        ).all()
        if not unassigned_legacy:
            return

        linked = 0
        for it in unassigned_legacy:
            row = db.session.execute(
                db.text(
                    """
                    SELECT r.hotel
                    FROM purchase_request_item i
                    LEFT JOIN purchase_request r ON r.id = i.request_id
                    WHERE i.id = :lid
                    """
                ),
                {"lid": it.legacy_source_item_id},
            ).fetchone()
            raw_hotel = row[0] if row else ""
            matched = _match_hotel_reliably(raw_hotel)
            if not matched:
                continue

            # Buscar o crear período (hotel_id, year, month)
            target_period = TpPeriod.query.filter_by(
                hotel_id=matched.id, year=it.year, month=it.month
            ).first()
            if not target_period:
                old_p = db.session.get(TpPeriod, it.period_id)
                if old_p and old_p.hotel_id is None:
                    # Comprobar si todos los artículos del período antiguo pertenecen al mismo hotel
                    other_items = TpItem.query.filter(
                        TpItem.period_id == old_p.id,
                        TpItem.id != it.id,
                        TpItem.legacy_source_item_id.is_(None),
                    ).count()
                    if other_items == 0:
                        old_p.hotel_id = matched.id
                        old_p.hotel_name = matched.name
                        target_period = old_p
                if not target_period:
                    target_period = TpPeriod(
                        hotel_id=matched.id,
                        hotel_name=matched.name,
                        year=it.year,
                        month=it.month,
                        status=old_p.status if old_p else PERIOD_STATUS_CLOSED_REGISTRATION,
                        closed_at=old_p.closed_at if old_p else it.created_at,
                        sent_to_purchasing_at=old_p.sent_to_purchasing_at if old_p else None,
                        sent_to_purchasing_by=old_p.sent_to_purchasing_by if old_p else "",
                        is_frozen=bool(old_p.is_frozen) if old_p else True,
                    )
                    db.session.add(target_period)
                    db.session.flush()

            it.hotel_id = matched.id
            it.hotel_name = matched.name
            it.period_id = target_period.id
            TpApprovalHistory.query.filter_by(item_id=it.id).update({"period_id": target_period.id})
            TpReception.query.filter_by(item_id=it.id).update({"period_id": target_period.id})
            TpHistoryLog.query.filter_by(item_id=it.id).update(
                {"period_id": target_period.id, "hotel_id": matched.id, "hotel_name": matched.name}
            )
            linked += 1

        if linked:
            db.session.commit()
            print(f"[TEC-PURCHASES HOTEL BACKFILL] {linked} artículo(s) históricos vinculados de forma confiable a su hotel.")
    except Exception as e:
        db.session.rollback()
        print(f"[TEC-PURCHASES HOTEL BACKFILL WARNING] {e}")


def _seed_defaults():
    if not db.session.get(TpSetting, "calendar_config"):
        db.session.add(
            TpSetting(
                key="calendar_config",
                value=json.dumps(DEFAULT_CALENDAR_CONFIG, ensure_ascii=False),
                updated_by="Sistema",
            )
        )
        db.session.flush()


def migrate_legacy_purchase_records():
    """
    Migra de forma segura e idempotente los registros históricos de `purchase_request_*`
    hacia `tp_*` sin borrar ni alterar las tablas originales.
    """
    try:
        tbl_check = db.session.execute(
            db.text("SELECT name FROM sqlite_master WHERE type='table' AND name='purchase_request_item'")
        ).fetchone()
        if not tbl_check:
            return

        legacy_items = db.session.execute(
            db.text(
                """
                SELECT
                    i.id,
                    i.request_id,
                    i.description,
                    i.reference,
                    i.quantity_requested,
                    i.quantity_approved,
                    i.quantity_received,
                    i.recommended_provider,
                    i.notes,
                    i.status,
                    i.created_at,
                    r.request_number,
                    r.requester_name,
                    r.requester_user_id,
                    r.department,
                    r.hotel,
                    r.general_notes
                FROM purchase_request_item i
                LEFT JOIN purchase_request r ON r.id = i.request_id
                ORDER BY i.id ASC
                """
            )
        ).mappings().all()

        if not legacy_items:
            return

        migrated_count = 0
        for row in legacy_items:
            legacy_id = int(row["id"])
            if TpItem.query.filter_by(legacy_source_item_id=legacy_id).first():
                continue

            created_dt = _parse_iso_dt(row["created_at"])
            year, month = created_dt.year, created_dt.month

            matched_hotel = _match_hotel_reliably(row["hotel"])
            h_id = matched_hotel.id if matched_hotel else None
            h_name = matched_hotel.name if matched_hotel else ""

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
                    status=PERIOD_STATUS_CLOSED_REGISTRATION,
                    closed_at=created_dt,
                    sent_to_purchasing_at=created_dt,
                    sent_to_purchasing_by="Migración histórica",
                    is_frozen=True,
                )
                db.session.add(period)
                db.session.flush()

            quote_row = db.session.execute(
                db.text(
                    "SELECT provider_name, quote_number, notes FROM purchase_item_quote WHERE item_id = :iid ORDER BY id DESC LIMIT 1"
                ),
                {"iid": legacy_id},
            ).mappings().first()

            appr_row = db.session.execute(
                db.text(
                    "SELECT approver_name, approval_date, status, original_quantity, approved_quantity, notes, created_at "
                    "FROM purchase_item_approval WHERE item_id = :iid ORDER BY id DESC LIMIT 1"
                ),
                {"iid": legacy_id},
            ).mappings().first()

            receptions_rows = db.session.execute(
                db.text(
                    "SELECT id, quantity_received, reception_date, received_by, provider_name, invoice_number, notes, created_at "
                    "FROM purchase_item_reception WHERE request_item_id = :iid ORDER BY id ASC"
                ),
                {"iid": legacy_id},
            ).mappings().all()

            qty_req = max(1, int(row["quantity_requested"] or 1))
            quoted_provider = (quote_row["provider_name"] if quote_row else "") or ""

            qty_appr = None
            appr_date = None
            appr_by = ""
            appr_notes = ""
            if appr_row:
                raw_appr = int(appr_row["approved_quantity"] or 0)
                if raw_appr == 0 and (row["status"] == "Recibido" or int(row["quantity_received"] or 0) > 0):
                    raw_appr = qty_req
                qty_appr = max(0, min(qty_req, raw_appr))
                appr_date = _parse_iso_date(appr_row["approval_date"]) or created_dt.date()
                appr_by = appr_row["approver_name"] or "Migración histórica"
                appr_notes = appr_row["notes"] or ""
                if not quoted_provider and receptions_rows:
                    quoted_provider = receptions_rows[0]["provider_name"] or ""
            elif int(row["quantity_approved"] or 0) > 0:
                qty_appr = max(0, min(qty_req, int(row["quantity_approved"])))
                appr_date = created_dt.date()
                appr_by = "Migración histórica"

            migrated_receptions = []
            running_rec = 0
            if qty_appr and qty_appr > 0 and receptions_rows:
                for rec in receptions_rows:
                    r_qty = int(rec["quantity_received"] or 0)
                    if r_qty <= 0:
                        continue
                    remaining = qty_appr - running_rec
                    if remaining <= 0:
                        break
                    capped_qty = min(r_qty, remaining)
                    running_rec += capped_qty
                    rec_obs_parts = []
                    if rec["invoice_number"]:
                        rec_obs_parts.append(f"Factura: {rec['invoice_number']}")
                    if rec["notes"]:
                        rec_obs_parts.append(rec["notes"])
                    if capped_qty < r_qty:
                        rec_obs_parts.append(f"(Ajustado en migración desde {r_qty} para respetar cantidad aprobada)")
                    migrated_receptions.append(
                        {
                            "reception_date": _parse_iso_date(rec["reception_date"]) or created_dt.date(),
                            "received_by": rec["received_by"] or "Histórico",
                            "quantity_received": capped_qty,
                            "observation": " | ".join(rec_obs_parts),
                            "created_at": _parse_iso_dt(rec["created_at"]),
                        }
                    )

            if qty_appr is None:
                item_status = ITEM_STATUS_CLOSED
            elif qty_appr == 0:
                item_status = ITEM_STATUS_NOT_APPROVED
            elif running_rec >= qty_appr:
                item_status = ITEM_STATUS_RECEIVED_COMPLETE
            elif running_rec > 0:
                item_status = ITEM_STATUS_PARTIAL_RECEPTION
            elif qty_appr < qty_req:
                item_status = ITEM_STATUS_PARTIAL_APPROVED
            else:
                item_status = ITEM_STATUS_APPROVED

            usage_parts = []
            if row["notes"]:
                usage_parts.append(str(row["notes"]).strip())
            if row["hotel"] or row["department"]:
                usage_parts.append(f"{row['department'] or 'IT'} - {row['hotel'] or 'TEC'}")
            usage_text = " | ".join(p for p in usage_parts if p) or "Uso operativo migrado desde Pedidos y Compras"

            obs_parts = []
            if row["request_number"]:
                obs_parts.append(f"Migrado de {row['request_number']}")
            if row["general_notes"]:
                obs_parts.append(str(row["general_notes"]).strip())
            obs_text = " | ".join(obs_parts)

            ref_val = (row["reference"] or "").strip()
            if ref_val and not ref_val.lower().startswith(("http://", "https://")):
                obs_text = f"Ref. anterior: {ref_val}" + (f" | {obs_text}" if obs_text else "")
                ref_val = ""

            seq_num = TpItem.query.filter_by(year=year, month=month).count() + 1
            item_code = f"TP-{year}-{month:02d}-{seq_num:04d}"
            while TpItem.query.filter_by(item_code=item_code).first():
                seq_num += 1
                item_code = f"TP-{year}-{month:02d}-{seq_num:04d}"

            tp_item = TpItem(
                period_id=period.id,
                hotel_id=h_id,
                hotel_name=h_name,
                year=year,
                month=month,
                item_code=item_code,
                quantity_requested=qty_req,
                description=(row["description"] or "Artículo migrado").strip(),
                usage=usage_text,
                reference_url=ref_val,
                observation=obs_text,
                recommended_provider=(row["recommended_provider"] or "").strip(),
                quoted_provider=quoted_provider.strip(),
                quantity_approved=qty_appr,
                approval_date=appr_date,
                approval_observation=appr_notes,
                approved_by_name=appr_by,
                approved_at=created_dt if qty_appr is not None else None,
                quantity_received_total=running_rec,
                requested_by_user_id=row["requester_user_id"],
                requested_by_name=(row["requester_name"] or "Histórico").strip(),
                status=item_status,
                is_frozen=True,
                legacy_source_item_id=legacy_id,
                created_at=created_dt,
                updated_at=created_dt,
            )
            db.session.add(tp_item)
            db.session.flush()

            if qty_appr is not None:
                appr_status_label = (
                    ITEM_STATUS_NOT_APPROVED
                    if qty_appr == 0
                    else (ITEM_STATUS_PARTIAL_APPROVED if qty_appr < qty_req else ITEM_STATUS_APPROVED)
                )
                db.session.add(
                    TpApprovalHistory(
                        item_id=tp_item.id,
                        period_id=period.id,
                        quantity_requested=qty_req,
                        quantity_approved=qty_appr,
                        quantity_not_approved=qty_req - qty_appr,
                        quoted_provider=quoted_provider.strip() or (row["recommended_provider"] or "Proveedor histórico"),
                        approval_date=appr_date or created_dt.date(),
                        status=appr_status_label,
                        observation=appr_notes,
                        approved_by_name=appr_by or "Migración histórica",
                        created_at=created_dt,
                    )
                )

            for mrec in migrated_receptions:
                db.session.add(
                    TpReception(
                        item_id=tp_item.id,
                        period_id=period.id,
                        reception_date=mrec["reception_date"],
                        received_by=mrec["received_by"],
                        quantity_received=mrec["quantity_received"],
                        observation=mrec["observation"],
                        recorded_by_name="Migración histórica",
                        created_at=mrec["created_at"],
                    )
                )

            db.session.add(
                TpHistoryLog(
                    period_id=period.id,
                    hotel_id=h_id,
                    hotel_name=h_name,
                    item_id=tp_item.id,
                    year=year,
                    month=month,
                    action="Migración histórica",
                    entity_type="item",
                    new_status=item_status,
                    details=f"Registro migrado desde Pedidos y Compras (legacy_item_id={legacy_id}, solicitud={row['request_number'] or 'N/A'}).",
                    actor_name="Sistema",
                    created_at=created_dt,
                )
            )
            migrated_count += 1

        if migrated_count > 0:
            for p in TpPeriod.query.all():
                p_items = TpItem.query.filter_by(period_id=p.id).all()
                if p_items and all(it.status in (ITEM_STATUS_RECEIVED_COMPLETE, ITEM_STATUS_NOT_APPROVED) for it in p_items):
                    p.status = PERIOD_STATUS_COMPLETED
                elif p_items and any(it.quantity_approved and it.quantity_approved > 0 for it in p_items):
                    p.status = PERIOD_STATUS_IN_RECEPTION
            db.session.commit()
            print(f"[TEC-PURCHASES MIGRATION] {migrated_count} artículo(s) históricos migrados de forma segura.")
    except Exception as e:
        db.session.rollback()
        print(f"[TEC-PURCHASES MIGRATION WARNING] {e}")


def migrate_legacy_user_permissions():
    if User is None:
        return
    try:
        flag = db.session.get(TpSetting, "legacy_perms_migrated")
        if flag:
            return
        users = User.query.all()
        updated = 0
        for u in users:
            try:
                perms = json.loads(u.permissions or "[]")
                if not isinstance(perms, list):
                    perms = []
            except Exception:
                perms = []
            changed = False
            has_legacy = "pedidos" in perms or any(isinstance(p, str) and p.startswith("pedidos:") for p in perms)
            if has_legacy and "tec-purchases" not in perms:
                perms.append("tec-purchases")
                changed = True
            if "pedidos:aprobar" in perms and "tec-purchases:role:admin" not in perms:
                perms.append("tec-purchases:role:admin")
                changed = True
            if changed:
                u.permissions = json.dumps(perms, ensure_ascii=False)
                updated += 1
        db.session.add(
            TpSetting(
                key="legacy_perms_migrated",
                value=json.dumps({"migrated_users": updated, "at": datetime.utcnow().isoformat()}),
                updated_by="Sistema",
            )
        )
        db.session.commit()
        if updated:
            print(f"[TEC-PURCHASES PERMS] {updated} usuario(s) migrados a permisos tec-purchases.")
    except Exception as e:
        db.session.rollback()
        print(f"[TEC-PURCHASES PERMS WARNING] {e}")


def ensure_purchases_tables():
    """Ejecuta respaldo, creación/actualización de tablas `tp_*`, semillas y migración segura."""
    with app.app_context():
        _auto_backup_db_once()
        db.create_all()
        _upgrade_multihotel_schema()
        db.create_all()
        _seed_defaults()
        db.session.commit()
        migrate_legacy_purchase_records()
        _backfill_reliable_hotels_on_existing_items()
        migrate_legacy_user_permissions()
