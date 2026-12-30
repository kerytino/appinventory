"""
Modelos de datos de TEC-PURCHASES con soporte completo multi-hotel (HOTEL + AÑO + MES).
Todas las tablas utilizan el prefijo `tp_` y se integran directamente con `hotel` y `user`.
"""
import json
from datetime import datetime
from purchases.context import db
from purchases.constants import (
    ITEM_STATUS_OPEN,
    PERIOD_STATUS_PENDING_OPEN,
    MONTH_NAMES_ES,
    MONTH_NAMES_TITLE_ES,
)


class TpUserHotelAccess(db.Model):
    """Asigna qué hoteles/propiedades puede consultar y registrar un usuario en TEC-PURCHASES."""
    __tablename__ = "tp_user_hotel_access"
    __table_args__ = (
        db.UniqueConstraint("user_id", "hotel_id", name="uq_tp_user_hotel"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    hotel_id = db.Column(db.Integer, db.ForeignKey("hotel.id"), nullable=False, index=True)
    is_default = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class TpPeriod(db.Model):
    __tablename__ = "tp_period"
    __table_args__ = (
        db.UniqueConstraint("hotel_id", "year", "month", name="uq_tp_period_hotel_year_month"),
    )

    id = db.Column(db.Integer, primary_key=True)
    hotel_id = db.Column(db.Integer, db.ForeignKey("hotel.id"), nullable=True, index=True)
    hotel_name = db.Column(db.String(150), nullable=True, default="")
    year = db.Column(db.Integer, nullable=False, index=True)
    month = db.Column(db.Integer, nullable=False, index=True)  # 1..12
    status = db.Column(db.String(40), nullable=False, default=PERIOD_STATUS_PENDING_OPEN)

    # Cierre por calendario vs congelación oficial por envío a Compras
    closed_at = db.Column(db.DateTime, nullable=True)
    is_frozen = db.Column(db.Boolean, nullable=False, default=False)
    sent_to_purchasing_at = db.Column(db.DateTime, nullable=True)
    sent_to_purchasing_by = db.Column(db.String(120), nullable=True, default="")
    official_export_id = db.Column(db.Integer, nullable=True)

    # Reapertura administrativa auditada
    is_manually_reopened = db.Column(db.Boolean, nullable=False, default=False)
    reopened_by = db.Column(db.String(120), nullable=True, default="")
    reopened_at = db.Column(db.DateTime, nullable=True)
    reopened_reason = db.Column(db.Text, nullable=True, default="")

    notes = db.Column(db.Text, nullable=True, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    items = db.relationship(
        "TpItem",
        backref="period",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    @property
    def label(self):
        return f"{MONTH_NAMES_ES.get(self.month, str(self.month))} {self.year}"

    @property
    def label_title(self):
        return f"{MONTH_NAMES_TITLE_ES.get(self.month, str(self.month))} {self.year}"


class TpItem(db.Model):
    __tablename__ = "tp_item"

    id = db.Column(db.Integer, primary_key=True)
    period_id = db.Column(db.Integer, db.ForeignKey("tp_period.id"), nullable=False, index=True)
    hotel_id = db.Column(db.Integer, db.ForeignKey("hotel.id"), nullable=True, index=True)
    hotel_name = db.Column(db.String(150), nullable=True, default="")
    year = db.Column(db.Integer, nullable=False, index=True)
    month = db.Column(db.Integer, nullable=False, index=True)
    item_code = db.Column(db.String(40), nullable=False, unique=True, index=True)

    # Datos originales de la solicitud
    quantity_requested = db.Column(db.Integer, nullable=False)
    description = db.Column(db.String(500), nullable=False)
    usage = db.Column(db.Text, nullable=False)
    reference_url = db.Column(db.String(1000), nullable=True, default="")
    observation = db.Column(db.Text, nullable=True, default="")
    recommended_provider = db.Column(db.String(200), nullable=True, default="")

    # Datos completados en cotización / aprobación
    quoted_provider = db.Column(db.String(200), nullable=True, default="")
    quantity_approved = db.Column(db.Integer, nullable=True)  # None = aún no evaluado; 0..quantity_requested
    approval_date = db.Column(db.Date, nullable=True)
    approval_observation = db.Column(db.Text, nullable=True, default="")
    approved_by_user_id = db.Column(db.Integer, nullable=True)
    approved_by_name = db.Column(db.String(120), nullable=True, default="")
    approved_at = db.Column(db.DateTime, nullable=True)

    # Recepción acumulada (sincronizada atómicamente con TpReception)
    quantity_received_total = db.Column(db.Integer, nullable=False, default=0)

    # Usuario solicitante
    requested_by_user_id = db.Column(db.Integer, nullable=True, index=True)
    requested_by_name = db.Column(db.String(120), nullable=False, index=True)

    # Fotografía de referencia
    photo_filename = db.Column(db.String(255), nullable=True, default="")
    photo_path = db.Column(db.String(500), nullable=True, default="")
    photo_mime = db.Column(db.String(80), nullable=True, default="")

    # Estado actual del artículo (uno solo, correspondiente a su etapa actual)
    status = db.Column(db.String(50), nullable=False, default=ITEM_STATUS_OPEN, index=True)

    # Congelamiento al enviarse a Compras + control de concurrencia optimista
    is_frozen = db.Column(db.Boolean, nullable=False, default=False)
    version = db.Column(db.Integer, nullable=False, default=1)

    # Trazabilidad de migración segura desde tablas antiguas `purchase_request_item`
    legacy_source_item_id = db.Column(db.Integer, nullable=True, unique=True, index=True)

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    approvals = db.relationship(
        "TpApprovalHistory",
        backref="item",
        lazy="dynamic",
        order_by="TpApprovalHistory.created_at.desc()",
        cascade="all, delete-orphan",
    )
    receptions = db.relationship(
        "TpReception",
        backref="item",
        lazy="dynamic",
        order_by="TpReception.reception_date.asc(), TpReception.id.asc()",
        cascade="all, delete-orphan",
    )

    @property
    def quantity_not_approved(self):
        if self.quantity_approved is None:
            return 0
        return max(0, int(self.quantity_requested) - int(self.quantity_approved))

    @property
    def quantity_pending_reception(self):
        if self.quantity_approved is None or self.quantity_approved <= 0:
            return 0
        return max(0, int(self.quantity_approved) - int(self.quantity_received_total or 0))

    @property
    def is_approved_for_reception(self):
        return self.quantity_approved is not None and int(self.quantity_approved) > 0

    def to_dict(self, include_details=False):
        data = {
            "id": self.id,
            "period_id": self.period_id,
            "hotel_id": self.hotel_id,
            "hotel_name": self.hotel_name or "Sin hotel asignado",
            "year": self.year,
            "month": self.month,
            "period_label": f"{MONTH_NAMES_ES.get(self.month, str(self.month))} {self.year}",
            "item_code": self.item_code,
            "status": self.status,
            "quantity_requested": int(self.quantity_requested),
            "quantity_approved": int(self.quantity_approved) if self.quantity_approved is not None else None,
            "quantity_not_approved": self.quantity_not_approved,
            "quantity_received": int(self.quantity_received_total or 0),
            "quantity_pending": self.quantity_pending_reception,
            "description": self.description,
            "usage": self.usage,
            "reference_url": self.reference_url or "",
            "observation": self.observation or "",
            "recommended_provider": self.recommended_provider or "",
            "quoted_provider": self.quoted_provider or "",
            "requested_by_user_id": self.requested_by_user_id,
            "requested_by_name": self.requested_by_name,
            "has_photo": bool(self.photo_path),
            "photo_filename": self.photo_filename or "",
            "photo_url": f"/api/purchases/items/{self.id}/photo" if self.photo_path else "",
            "approval_date": self.approval_date.isoformat() if self.approval_date else "",
            "approval_observation": self.approval_observation or "",
            "approved_by_name": self.approved_by_name or "",
            "approved_at": self.approved_at.isoformat() if self.approved_at else "",
            "is_frozen": bool(self.is_frozen),
            "version": int(self.version or 1),
            "legacy_source_item_id": self.legacy_source_item_id,
            "created_at": self.created_at.isoformat() if self.created_at else "",
            "updated_at": self.updated_at.isoformat() if self.updated_at else "",
        }
        if include_details:
            data["approvals"] = [a.to_dict() for a in self.approvals.all()]
            data["receptions"] = [r.to_dict() for r in self.receptions.all()]
        return data


class TpApprovalHistory(db.Model):
    __tablename__ = "tp_approval_history"

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("tp_item.id"), nullable=False, index=True)
    period_id = db.Column(db.Integer, db.ForeignKey("tp_period.id"), nullable=False, index=True)

    quantity_requested = db.Column(db.Integer, nullable=False)
    quantity_approved = db.Column(db.Integer, nullable=False)
    quantity_not_approved = db.Column(db.Integer, nullable=False)
    quoted_provider = db.Column(db.String(200), nullable=False)
    approval_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(50), nullable=False)
    observation = db.Column(db.Text, nullable=True, default="")

    approved_by_user_id = db.Column(db.Integer, nullable=True)
    approved_by_name = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "item_id": self.item_id,
            "period_id": self.period_id,
            "quantity_requested": self.quantity_requested,
            "quantity_approved": self.quantity_approved,
            "quantity_not_approved": self.quantity_not_approved,
            "quoted_provider": self.quoted_provider,
            "approval_date": self.approval_date.isoformat() if self.approval_date else "",
            "status": self.status,
            "observation": self.observation or "",
            "approved_by_user_id": self.approved_by_user_id,
            "approved_by_name": self.approved_by_name,
            "created_at": self.created_at.isoformat() if self.created_at else "",
        }


class TpReception(db.Model):
    __tablename__ = "tp_reception"

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("tp_item.id"), nullable=False, index=True)
    period_id = db.Column(db.Integer, db.ForeignKey("tp_period.id"), nullable=False, index=True)

    reception_date = db.Column(db.Date, nullable=False)
    received_by = db.Column(db.String(120), nullable=False)
    quantity_received = db.Column(db.Integer, nullable=False)
    observation = db.Column(db.Text, nullable=True, default="")

    recorded_by_user_id = db.Column(db.Integer, nullable=True)
    recorded_by_name = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "item_id": self.item_id,
            "period_id": self.period_id,
            "reception_date": self.reception_date.isoformat() if self.reception_date else "",
            "received_by": self.received_by,
            "quantity_received": int(self.quantity_received),
            "observation": self.observation or "",
            "recorded_by_user_id": self.recorded_by_user_id,
            "recorded_by_name": self.recorded_by_name,
            "created_at": self.created_at.isoformat() if self.created_at else "",
        }


class TpExportDocument(db.Model):
    __tablename__ = "tp_export_document"

    id = db.Column(db.Integer, primary_key=True)
    period_id = db.Column(db.Integer, db.ForeignKey("tp_period.id"), nullable=False, index=True)
    hotel_id = db.Column(db.Integer, db.ForeignKey("hotel.id"), nullable=True, index=True)
    hotel_name = db.Column(db.String(150), nullable=True, default="")
    year = db.Column(db.Integer, nullable=False, index=True)
    month = db.Column(db.Integer, nullable=False, index=True)

    filename = db.Column(db.String(255), nullable=False)
    file_path = db.Column(db.String(500), nullable=False)
    is_official_submission = db.Column(db.Boolean, nullable=False, default=False)
    items_count = db.Column(db.Integer, nullable=False, default=0)
    total_units_requested = db.Column(db.Integer, nullable=False, default=0)
    snapshot_json = db.Column(db.Text, nullable=True, default="[]")

    generated_by_user_id = db.Column(db.Integer, nullable=True)
    generated_by_name = db.Column(db.String(120), nullable=False)
    generated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    sent_at = db.Column(db.DateTime, nullable=True)
    sent_by = db.Column(db.String(120), nullable=True, default="")

    def get_snapshot(self):
        try:
            return json.loads(self.snapshot_json or "[]")
        except Exception:
            return []

    def to_dict(self, include_snapshot=False):
        data = {
            "id": self.id,
            "period_id": self.period_id,
            "hotel_id": self.hotel_id,
            "hotel_name": self.hotel_name or "",
            "year": self.year,
            "month": self.month,
            "period_label": f"{MONTH_NAMES_ES.get(self.month, str(self.month))} {self.year}",
            "filename": self.filename,
            "download_url": f"/api/purchases/exports/{self.id}/download",
            "is_official_submission": bool(self.is_official_submission),
            "items_count": int(self.items_count or 0),
            "total_units_requested": int(self.total_units_requested or 0),
            "generated_by_name": self.generated_by_name,
            "generated_at": self.generated_at.isoformat() if self.generated_at else "",
            "sent_at": self.sent_at.isoformat() if self.sent_at else "",
            "sent_by": self.sent_by or "",
        }
        if include_snapshot:
            data["snapshot"] = self.get_snapshot()
        return data


class TpHistoryLog(db.Model):
    __tablename__ = "tp_history_log"

    id = db.Column(db.Integer, primary_key=True)
    period_id = db.Column(db.Integer, db.ForeignKey("tp_period.id"), nullable=True, index=True)
    hotel_id = db.Column(db.Integer, db.ForeignKey("hotel.id"), nullable=True, index=True)
    hotel_name = db.Column(db.String(150), nullable=True, default="")
    item_id = db.Column(db.Integer, db.ForeignKey("tp_item.id"), nullable=True, index=True)
    year = db.Column(db.Integer, nullable=True, index=True)
    month = db.Column(db.Integer, nullable=True, index=True)

    action = db.Column(db.String(100), nullable=False, index=True)
    entity_type = db.Column(db.String(50), nullable=False, default="item")
    old_status = db.Column(db.String(50), nullable=True, default="")
    new_status = db.Column(db.String(50), nullable=True, default="")
    details = db.Column(db.Text, nullable=True, default="")
    metadata_json = db.Column(db.Text, nullable=True, default="{}")

    actor_user_id = db.Column(db.Integer, nullable=True)
    actor_name = db.Column(db.String(120), nullable=False, default="Sistema")
    ip_address = db.Column(db.String(60), nullable=True, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)

    def to_dict(self):
        try:
            meta = json.loads(self.metadata_json or "{}")
        except Exception:
            meta = {}
        return {
            "id": self.id,
            "period_id": self.period_id,
            "hotel_id": self.hotel_id,
            "hotel_name": self.hotel_name or "",
            "item_id": self.item_id,
            "year": self.year,
            "month": self.month,
            "action": self.action,
            "entity_type": self.entity_type,
            "old_status": self.old_status or "",
            "new_status": self.new_status or "",
            "details": self.details or "",
            "metadata": meta,
            "actor_user_id": self.actor_user_id,
            "actor_name": self.actor_name,
            "ip_address": self.ip_address or "",
            "created_at": self.created_at.isoformat() if self.created_at else "",
        }


class TpSetting(db.Model):
    __tablename__ = "tp_setting"

    key = db.Column(db.String(100), primary_key=True)
    value = db.Column(db.Text, nullable=False, default="{}")
    updated_by = db.Column(db.String(120), nullable=True, default="Sistema")
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    def get_json(self, default=None):
        try:
            return json.loads(self.value)
        except Exception:
            return default if default is not None else {}
