"""
Modelos SQLAlchemy del módulo TEC-WIRE.
Se integran en la base de datos existente (inventory.db) mediante tablas prefijadas `wire_*`.
No modifican ni eliminan ninguna tabla existente de TEC-INVENTORY ni TEC-RADIOS.
"""
import json
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash
from wire.context import db
from wire.constants import DEFAULT_TIMEZONE


def _json_loads(raw, default):
    if not raw:
        return default
    try:
        val = json.loads(raw)
        return val if val is not None else default
    except Exception:
        return default


def _fmt_dt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S") if dt else ""


class WireProperty(db.Model):
    __tablename__ = "wire_property"
    id = db.Column(db.Integer, primary_key=True)
    hotel_id = db.Column(db.Integer, db.ForeignKey("hotel.id"), nullable=True, index=True)
    code = db.Column(db.String(30), nullable=False, unique=True, index=True)
    name = db.Column(db.String(150), nullable=False, unique=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    timezone = db.Column(db.String(64), nullable=False, default=DEFAULT_TIMEZONE)
    address = db.Column(db.String(250), nullable=True, default="")
    contact_email = db.Column(db.String(150), nullable=True, default="")
    notes = db.Column(db.Text, nullable=True, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    departments = db.relationship("WireDepartment", backref="property_obj", cascade="all, delete-orphan", lazy=True)

    def to_dict(self, include_stats=False):
        data = {
            "id": self.id,
            "hotel_id": self.hotel_id,
            "code": self.code,
            "name": self.name,
            "is_active": self.is_active,
            "timezone": self.timezone or DEFAULT_TIMEZONE,
            "address": self.address or "",
            "contact_email": self.contact_email or "",
            "notes": self.notes or "",
            "departments_count": len(self.departments) if self.departments else 0,
            "created_at": _fmt_dt(self.created_at),
            "updated_at": _fmt_dt(self.updated_at),
        }
        if include_stats:
            orders = WireWorkOrder.query.filter_by(property_id=self.id).all()
            data["stats"] = {
                "total_orders": len(orders),
                "installations": sum(1 for o in orders if o.order_type == "INST"),
                "repairs": sum(1 for o in orders if o.order_type == "REP"),
                "open_orders": sum(1 for o in orders if o.status not in ("Cerrado", "Cancelado")),
                "closed_orders": sum(1 for o in orders if o.status == "Cerrado"),
                "sla_breached": sum(1 for o in orders if o.is_sla_overdue()),
            }
        return data


class WireDepartment(db.Model):
    __tablename__ = "wire_department"
    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("wire_property.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    code = db.Column(db.String(40), nullable=True, default="")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint("property_id", "name", name="uq_wire_dept_prop_name"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "property_id": self.property_id,
            "property_name": self.property_obj.name if self.property_obj else "",
            "property_code": self.property_obj.code if self.property_obj else "",
            "name": self.name,
            "code": self.code or "",
            "is_active": self.is_active,
            "created_at": _fmt_dt(self.created_at),
        }


class WireUserPropertyAccess(db.Model):
    __tablename__ = "wire_user_property_access"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("wire_property.id", ondelete="CASCADE"), nullable=False, index=True)
    wire_role = db.Column(db.String(40), nullable=False, default="property_user")  # admin, telecom, property_user, viewer
    can_manage = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    property_obj = db.relationship("WireProperty")

    __table_args__ = (
        db.UniqueConstraint("user_id", "property_id", name="uq_wire_user_prop"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "property_id": self.property_id,
            "property_name": self.property_obj.name if self.property_obj else "",
            "property_code": self.property_obj.code if self.property_obj else "",
            "wire_role": self.wire_role,
            "can_manage": self.can_manage,
            "created_at": _fmt_dt(self.created_at),
        }


class WireProvider(db.Model):
    __tablename__ = "wire_provider"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False, unique=True)
    rnc = db.Column(db.String(50), nullable=True, default="")
    contact_name = db.Column(db.String(120), nullable=True, default="")
    email = db.Column(db.String(150), nullable=False, default="")
    phone = db.Column(db.String(50), nullable=True, default="")
    address = db.Column(db.String(250), nullable=True, default="")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_available = db.Column(db.Boolean, nullable=False, default=True)
    assignment_priority = db.Column(db.Integer, nullable=False, default=10)
    authorized_modules = db.Column(db.Text, nullable=False, default='["INST", "REP"]')
    authorized_services = db.Column(db.Text, nullable=False, default="[]")
    max_active_orders = db.Column(db.Integer, nullable=False, default=50)
    last_assigned_at = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.Text, nullable=True, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    property_links = db.relationship("WireProviderProperty", backref="provider", cascade="all, delete-orphan", lazy=True)
    portal_users = db.relationship("WireProviderUser", backref="provider", cascade="all, delete-orphan", lazy=True)

    def get_modules(self):
        return _json_loads(self.authorized_modules, ["INST", "REP"])

    def get_services(self):
        return _json_loads(self.authorized_services, [])

    def get_property_ids(self):
        return [lp.property_id for lp in self.property_links if lp.is_active]

    def to_dict(self, include_metrics=False):
        data = {
            "id": self.id,
            "name": self.name,
            "rnc": self.rnc or "",
            "contact_name": self.contact_name or "",
            "email": self.email or "",
            "phone": self.phone or "",
            "address": self.address or "",
            "is_active": self.is_active,
            "is_available": self.is_available,
            "assignment_priority": self.assignment_priority,
            "authorized_modules": self.get_modules(),
            "authorized_services": self.get_services(),
            "max_active_orders": self.max_active_orders,
            "last_assigned_at": _fmt_dt(self.last_assigned_at),
            "notes": self.notes or "",
            "property_ids": self.get_property_ids(),
            "properties": [
                {
                    "id": lp.property_id,
                    "name": lp.property_obj.name if lp.property_obj else "",
                    "code": lp.property_obj.code if lp.property_obj else "",
                    "priority_override": lp.priority_override,
                }
                for lp in self.property_links if lp.is_active
            ],
            "users_count": len(self.portal_users) if self.portal_users else 0,
            "users": [u.to_dict() for u in self.portal_users] if self.portal_users else [],
            "created_at": _fmt_dt(self.created_at),
        }
        if include_metrics:
            orders = WireWorkOrder.query.filter_by(assigned_provider_id=self.id).all()
            closed = [o for o in orders if o.status == "Cerrado"]
            active = [o for o in orders if o.status not in ("Cerrado", "Cancelado")]
            breached = [o for o in orders if o.is_sla_overdue() or (o.sla_resolution_met is False)]
            met = [o for o in closed if o.sla_resolution_met is True]
            avg_res_h = 0.0
            res_durations = []
            for o in closed:
                if o.created_at and o.closed_at:
                    eff_sec = max(0, (o.closed_at - o.created_at).total_seconds() - (o.sla_total_paused_seconds or 0))
                    res_durations.append(eff_sec / 3600.0)
            if res_durations:
                avg_res_h = round(sum(res_durations) / len(res_durations), 2)
            compliance_pct = round((len(met) / len(closed) * 100.0), 1) if closed else 100.0
            data["metrics"] = {
                "total_orders": len(orders),
                "active_orders": len(active),
                "closed_orders": len(closed),
                "sla_breaches": len(breached),
                "sla_compliance_pct": compliance_pct,
                "avg_resolution_hours": avg_res_h,
            }
        return data


class WireProviderProperty(db.Model):
    __tablename__ = "wire_provider_property"
    id = db.Column(db.Integer, primary_key=True)
    provider_id = db.Column(db.Integer, db.ForeignKey("wire_provider.id", ondelete="CASCADE"), nullable=False, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("wire_property.id", ondelete="CASCADE"), nullable=False, index=True)
    priority_override = db.Column(db.Integer, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    property_obj = db.relationship("WireProperty")

    __table_args__ = (
        db.UniqueConstraint("provider_id", "property_id", name="uq_wire_prov_prop"),
    )


class WireProviderUser(db.Model):
    """Cuenta independiente exclusiva del Portal de Proveedores de TEC-WIRE."""
    __tablename__ = "wire_provider_user"
    id = db.Column(db.Integer, primary_key=True)
    provider_id = db.Column(db.Integer, db.ForeignKey("wire_provider.id", ondelete="CASCADE"), nullable=False, index=True)
    username = db.Column(db.String(80), nullable=False, unique=True, index=True)
    email = db.Column(db.String(150), nullable=False, unique=True)
    full_name = db.Column(db.String(150), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(40), nullable=False, default="provider_tech")  # provider_admin, provider_tech
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    last_login_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, raw_password):
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password):
        return check_password_hash(self.password_hash, raw_password)

    def to_dict(self):
        return {
            "id": self.id,
            "provider_id": self.provider_id,
            "provider_name": self.provider.name if self.provider else "",
            "username": self.username,
            "email": self.email,
            "full_name": self.full_name,
            "role": self.role,
            "is_active": self.is_active,
            "last_login_at": _fmt_dt(self.last_login_at),
            "created_at": _fmt_dt(self.created_at),
        }


class WireSequence(db.Model):
    __tablename__ = "wire_sequence"
    id = db.Column(db.Integer, primary_key=True)
    order_type = db.Column(db.String(10), nullable=False)  # INST / REP
    year = db.Column(db.Integer, nullable=False)
    last_number = db.Column(db.Integer, nullable=False, default=0)

    __table_args__ = (
        db.UniqueConstraint("order_type", "year", name="uq_wire_seq_type_year"),
    )


class WireInboundEmail(db.Model):
    __tablename__ = "wire_inbound_email"
    id = db.Column(db.Integer, primary_key=True)
    message_id = db.Column(db.String(255), nullable=False, unique=True, index=True)
    dedup_hash = db.Column(db.String(64), nullable=True, index=True)
    sender = db.Column(db.String(200), nullable=False, default="")
    sender_name = db.Column(db.String(150), nullable=True, default="")
    subject = db.Column(db.String(300), nullable=False, default="")
    body_text = db.Column(db.Text, nullable=True, default="")
    attachments_count = db.Column(db.Integer, nullable=False, default=0)
    status = db.Column(db.String(30), nullable=False, default="PROCESSED")  # PROCESSED, MANUAL_REVIEW, DUPLICATE, ERROR
    order_id = db.Column(db.Integer, nullable=True)
    processing_notes = db.Column(db.Text, nullable=True, default="")
    received_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "message_id": self.message_id,
            "sender": self.sender,
            "sender_name": self.sender_name or "",
            "subject": self.subject,
            "attachments_count": self.attachments_count,
            "status": self.status,
            "order_id": self.order_id,
            "processing_notes": self.processing_notes or "",
            "received_at": _fmt_dt(self.received_at),
        }


class WireWorkOrder(db.Model):
    __tablename__ = "wire_work_order"
    id = db.Column(db.Integer, primary_key=True)
    ticket_number = db.Column(db.String(40), nullable=False, unique=True, index=True)
    order_type = db.Column(db.String(10), nullable=False, index=True)  # INST | REP
    source = db.Column(db.String(20), nullable=False, default="FORM")  # FORM | EMAIL

    property_id = db.Column(db.Integer, db.ForeignKey("wire_property.id"), nullable=False, index=True)
    department_id = db.Column(db.Integer, db.ForeignKey("wire_department.id"), nullable=True, index=True)
    department_other = db.Column(db.String(120), nullable=True, default="")

    requester_name = db.Column(db.String(150), nullable=False)
    requester_email = db.Column(db.String(150), nullable=False, default="")
    requester_user_id = db.Column(db.Integer, nullable=True)

    location = db.Column(db.String(200), nullable=False, default="")
    specific_location = db.Column(db.String(250), nullable=True, default="")
    preferred_date = db.Column(db.String(30), nullable=True, default="")
    priority = db.Column(db.Integer, nullable=False, default=3, index=True)  # 1..5
    description = db.Column(db.Text, nullable=False, default="")

    status = db.Column(db.String(40), nullable=False, default="Pendiente", index=True)
    assigned_provider_id = db.Column(db.Integer, db.ForeignKey("wire_provider.id"), nullable=True, index=True)
    assigned_at = db.Column(db.DateTime, nullable=True)
    scheduled_date = db.Column(db.String(40), nullable=True, default="")

    needs_manual_review = db.Column(db.Boolean, nullable=False, default=False)
    needs_manual_assignment = db.Column(db.Boolean, nullable=False, default=False)
    inbound_email_id = db.Column(db.Integer, db.ForeignKey("wire_inbound_email.id"), nullable=True)

    # SLA tracking
    sla_response_hours = db.Column(db.Integer, nullable=False, default=8)
    sla_resolution_hours = db.Column(db.Integer, nullable=False, default=48)
    sla_response_due_at = db.Column(db.DateTime, nullable=True)
    sla_resolution_due_at = db.Column(db.DateTime, nullable=True)
    first_response_at = db.Column(db.DateTime, nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)
    closed_at = db.Column(db.DateTime, nullable=True)
    sla_paused = db.Column(db.Boolean, nullable=False, default=False)
    sla_paused_at = db.Column(db.DateTime, nullable=True)
    sla_total_paused_seconds = db.Column(db.Integer, nullable=False, default=0)
    sla_response_met = db.Column(db.Boolean, nullable=True)
    sla_resolution_met = db.Column(db.Boolean, nullable=True)
    sla_warning_sent = db.Column(db.Boolean, nullable=False, default=False)
    sla_breach_sent = db.Column(db.Boolean, nullable=False, default=False)

    # Validación y cierre
    validated_by_user_id = db.Column(db.Integer, nullable=True)
    validated_by_name = db.Column(db.String(120), nullable=True, default="")
    validated_at = db.Column(db.DateTime, nullable=True)
    closure_notes = db.Column(db.Text, nullable=True, default="")
    closure_pdf_file_id = db.Column(db.Integer, nullable=True)

    created_by_name = db.Column(db.String(120), nullable=True, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    property_obj = db.relationship("WireProperty")
    department_obj = db.relationship("WireDepartment")
    provider_obj = db.relationship("WireProvider")
    installation_detail = db.relationship("WireInstallationDetail", backref="order", uselist=False, cascade="all, delete-orphan")
    repair_detail = db.relationship("WireRepairDetail", backref="order", uselist=False, cascade="all, delete-orphan")
    status_history = db.relationship("WireOrderStatusHistory", backref="order", cascade="all, delete-orphan", order_by="WireOrderStatusHistory.created_at.desc()")
    assignment_history = db.relationship("WireOrderAssignmentHistory", backref="order", cascade="all, delete-orphan", order_by="WireOrderAssignmentHistory.created_at.desc()")
    comments = db.relationship("WireOrderComment", backref="order", cascade="all, delete-orphan", order_by="WireOrderComment.created_at.asc()")
    files = db.relationship("WireOrderFile", backref="order", cascade="all, delete-orphan", order_by="WireOrderFile.created_at.desc()")
    validations = db.relationship("WireValidationRecord", backref="order", cascade="all, delete-orphan", order_by="WireValidationRecord.created_at.desc()")
    sla_pauses = db.relationship("WireSlaPause", backref="order", cascade="all, delete-orphan", order_by="WireSlaPause.paused_at.desc()")

    def is_sla_overdue(self, now=None):
        if self.status in ("Cerrado", "Cancelado"):
            return self.sla_resolution_met is False
        if not self.sla_resolution_due_at or self.sla_paused:
            return False
        ref = now or datetime.utcnow()
        return ref > self.sla_resolution_due_at

    def get_sla_status_summary(self, now=None):
        ref = now or datetime.utcnow()
        if self.status == "Cancelado":
            return {"state": "CANCELLED", "label": "Cancelado", "remaining_seconds": 0, "percent_elapsed": 0}
        if self.status == "Cerrado":
            met = self.sla_resolution_met is not False
            return {
                "state": "MET" if met else "BREACHED",
                "label": "SLA Cumplido" if met else "SLA Incumplido",
                "remaining_seconds": 0,
                "percent_elapsed": 100,
            }
        if self.sla_paused:
            rem = int((self.sla_resolution_due_at - (self.sla_paused_at or ref)).total_seconds()) if self.sla_resolution_due_at else 0
            return {"state": "PAUSED", "label": "SLA Pausado", "remaining_seconds": rem, "percent_elapsed": 0}
        if not self.sla_resolution_due_at:
            return {"state": "OK", "label": "Sin SLA", "remaining_seconds": 0, "percent_elapsed": 0}

        rem = int((self.sla_resolution_due_at - ref).total_seconds())
        total_sec = max(1, (self.sla_resolution_hours or 48) * 3600)
        elapsed_sec = max(0, total_sec - rem)
        pct = min(100, round(elapsed_sec / total_sec * 100, 1))
        if rem < 0:
            return {"state": "BREACHED", "label": "Vencido", "remaining_seconds": rem, "percent_elapsed": 100}
        if pct >= 80:
            return {"state": "WARNING", "label": "Próximo a vencer", "remaining_seconds": rem, "percent_elapsed": pct}
        return {"state": "ON_TRACK", "label": "En tiempo", "remaining_seconds": rem, "percent_elapsed": pct}

    def to_dict(self, include_details=False, for_provider=False):
        sla_info = self.get_sla_status_summary()
        dept_name = self.department_obj.name if self.department_obj else (self.department_other or "")
        data = {
            "id": self.id,
            "ticket_number": self.ticket_number,
            "order_type": self.order_type,
            "order_type_label": "Nueva Instalación" if self.order_type == "INST" else "Reparación",
            "source": self.source,
            "property_id": self.property_id,
            "property_name": self.property_obj.name if self.property_obj else "",
            "property_code": self.property_obj.code if self.property_obj else "",
            "department_id": self.department_id,
            "department_name": dept_name,
            "department_other": self.department_other or "",
            "requester_name": self.requester_name,
            "requester_email": self.requester_email or "",
            "location": self.location or "",
            "specific_location": self.specific_location or "",
            "preferred_date": self.preferred_date or "",
            "priority": self.priority,
            "description": self.description or "",
            "status": self.status,
            "assigned_provider_id": self.assigned_provider_id,
            "assigned_provider_name": self.provider_obj.name if self.provider_obj else "Sin asignar",
            "assigned_at": _fmt_dt(self.assigned_at),
            "scheduled_date": self.scheduled_date or "",
            "needs_manual_review": self.needs_manual_review,
            "needs_manual_assignment": self.needs_manual_assignment,
            "sla_response_hours": self.sla_response_hours,
            "sla_resolution_hours": self.sla_resolution_hours,
            "sla_response_due_at": _fmt_dt(self.sla_response_due_at),
            "sla_resolution_due_at": _fmt_dt(self.sla_resolution_due_at),
            "first_response_at": _fmt_dt(self.first_response_at),
            "resolved_at": _fmt_dt(self.resolved_at),
            "closed_at": _fmt_dt(self.closed_at),
            "sla_paused": self.sla_paused,
            "sla_total_paused_seconds": self.sla_total_paused_seconds or 0,
            "sla_response_met": self.sla_response_met,
            "sla_resolution_met": self.sla_resolution_met,
            "sla_overdue": self.is_sla_overdue(),
            "sla_summary": sla_info,
            "validated_by_name": self.validated_by_name or "",
            "validated_at": _fmt_dt(self.validated_at),
            "closure_notes": self.closure_notes or "",
            "closure_pdf_file_id": self.closure_pdf_file_id,
            "created_by_name": self.created_by_name or "",
            "created_at": _fmt_dt(self.created_at),
            "updated_at": _fmt_dt(self.updated_at),
            "installation_detail": self.installation_detail.to_dict() if self.installation_detail else None,
            "repair_detail": self.repair_detail.to_dict() if self.repair_detail else None,
        }
        if include_details:
            data["status_history"] = [h.to_dict() for h in self.status_history]
            data["assignment_history"] = [a.to_dict() for a in self.assignment_history] if not for_provider else [
                a.to_dict() for a in self.assignment_history if a.provider_id == self.assigned_provider_id
            ]
            data["comments"] = [
                c.to_dict() for c in self.comments if (not for_provider or not c.is_internal)
            ]
            data["files"] = [f.to_dict() for f in self.files]
            data["validations"] = [v.to_dict() for v in self.validations]
            data["sla_pauses"] = [p.to_dict() for p in self.sla_pauses]
        return data


class WireInstallationDetail(db.Model):
    __tablename__ = "wire_installation_detail"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("wire_work_order.id", ondelete="CASCADE"), nullable=False, unique=True)
    cabling_types = db.Column(db.Text, nullable=False, default="[]")  # JSON list
    cabling_types_other = db.Column(db.String(200), nullable=True, default="")
    estimated_points = db.Column(db.Integer, nullable=False, default=1)
    # Datos de ejecución y evidencia del proveedor
    actual_points_installed = db.Column(db.Integer, nullable=True)
    installed_points_ids = db.Column(db.Text, nullable=True, default="")
    execution_description = db.Column(db.Text, nullable=True, default="")
    responsible_technician = db.Column(db.String(150), nullable=True, default="")

    def get_cabling_types(self):
        return _json_loads(self.cabling_types, [])

    def to_dict(self):
        return {
            "cabling_types": self.get_cabling_types(),
            "cabling_types_other": self.cabling_types_other or "",
            "estimated_points": self.estimated_points or 1,
            "actual_points_installed": self.actual_points_installed,
            "installed_points_ids": self.installed_points_ids or "",
            "execution_description": self.execution_description or "",
            "responsible_technician": self.responsible_technician or "",
        }


class WireRepairDetail(db.Model):
    __tablename__ = "wire_repair_detail"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("wire_work_order.id", ondelete="CASCADE"), nullable=False, unique=True)
    affected_point_id = db.Column(db.String(120), nullable=False, default="")
    cabling_type = db.Column(db.String(100), nullable=False, default="")
    cabling_type_other = db.Column(db.String(150), nullable=True, default="")
    affected_service = db.Column(db.String(100), nullable=False, default="")
    affected_service_other = db.Column(db.String(150), nullable=True, default="")
    fault_type = db.Column(db.String(120), nullable=False, default="")
    fault_type_other = db.Column(db.String(200), nullable=True, default="")
    # Datos de diagnóstico y ejecución del proveedor
    diagnosis = db.Column(db.Text, nullable=True, default="")
    work_performed = db.Column(db.Text, nullable=True, default="")
    materials_used = db.Column(db.Text, nullable=True, default="")
    responsible_technician = db.Column(db.String(150), nullable=True, default="")

    def to_dict(self):
        return {
            "affected_point_id": self.affected_point_id or "",
            "cabling_type": self.cabling_type or "",
            "cabling_type_other": self.cabling_type_other or "",
            "affected_service": self.affected_service or "",
            "affected_service_other": self.affected_service_other or "",
            "fault_type": self.fault_type or "",
            "fault_type_other": self.fault_type_other or "",
            "diagnosis": self.diagnosis or "",
            "work_performed": self.work_performed or "",
            "materials_used": self.materials_used or "",
            "responsible_technician": self.responsible_technician or "",
        }


class WireOrderStatusHistory(db.Model):
    __tablename__ = "wire_order_status_history"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("wire_work_order.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status = db.Column(db.String(40), nullable=True, default="")
    to_status = db.Column(db.String(40), nullable=False)
    actor_type = db.Column(db.String(20), nullable=False, default="INTERNAL")  # INTERNAL, PROVIDER, SYSTEM
    actor_name = db.Column(db.String(120), nullable=False)
    comment = db.Column(db.Text, nullable=True, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "order_id": self.order_id,
            "from_status": self.from_status or "",
            "to_status": self.to_status,
            "actor_type": self.actor_type,
            "actor_name": self.actor_name,
            "comment": self.comment or "",
            "created_at": _fmt_dt(self.created_at),
        }


class WireOrderAssignmentHistory(db.Model):
    __tablename__ = "wire_order_assignment_history"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("wire_work_order.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_id = db.Column(db.Integer, db.ForeignKey("wire_provider.id"), nullable=True)
    provider_name = db.Column(db.String(150), nullable=True, default="")
    assignment_mode = db.Column(db.String(20), nullable=False, default="MANUAL")  # AUTO, MANUAL
    rule_applied = db.Column(db.String(80), nullable=True, default="")
    action = db.Column(db.String(30), nullable=False, default="ASSIGNED")  # ASSIGNED, ACCEPTED, REJECTED, REASSIGNED
    reason = db.Column(db.Text, nullable=True, default="")
    assigned_by = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "order_id": self.order_id,
            "provider_id": self.provider_id,
            "provider_name": self.provider_name or "",
            "assignment_mode": self.assignment_mode,
            "rule_applied": self.rule_applied or "",
            "action": self.action,
            "reason": self.reason or "",
            "assigned_by": self.assigned_by,
            "created_at": _fmt_dt(self.created_at),
        }


class WireOrderComment(db.Model):
    __tablename__ = "wire_order_comment"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("wire_work_order.id", ondelete="CASCADE"), nullable=False, index=True)
    author_type = db.Column(db.String(20), nullable=False, default="INTERNAL")  # INTERNAL, PROVIDER, SYSTEM
    author_name = db.Column(db.String(120), nullable=False)
    is_internal = db.Column(db.Boolean, nullable=False, default=False)
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "order_id": self.order_id,
            "author_type": self.author_type,
            "author_name": self.author_name,
            "is_internal": self.is_internal,
            "message": self.message,
            "created_at": _fmt_dt(self.created_at),
        }


class WireOrderFile(db.Model):
    __tablename__ = "wire_order_file"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("wire_work_order.id", ondelete="CASCADE"), nullable=False, index=True)
    category = db.Column(db.String(40), nullable=False, default="OTHER")
    version_group = db.Column(db.String(120), nullable=False, index=True)
    version_number = db.Column(db.Integer, nullable=False, default=1)
    is_current = db.Column(db.Boolean, nullable=False, default=True)
    original_filename = db.Column(db.String(255), nullable=False)
    stored_path = db.Column(db.String(400), nullable=False)
    mime_type = db.Column(db.String(100), nullable=False, default="application/octet-stream")
    size_bytes = db.Column(db.Integer, nullable=False, default=0)
    sha256 = db.Column(db.String(64), nullable=False, default="")
    notes = db.Column(db.String(300), nullable=True, default="")
    uploaded_by_type = db.Column(db.String(20), nullable=False, default="INTERNAL")
    uploaded_by_name = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "order_id": self.order_id,
            "category": self.category,
            "version_group": self.version_group,
            "version_number": self.version_number,
            "is_current": self.is_current,
            "original_filename": self.original_filename,
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "notes": self.notes or "",
            "uploaded_by_type": self.uploaded_by_type,
            "uploaded_by_name": self.uploaded_by_name,
            "is_image": self.mime_type.startswith("image/"),
            "created_at": _fmt_dt(self.created_at),
        }


class WireValidationRecord(db.Model):
    __tablename__ = "wire_validation_record"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("wire_work_order.id", ondelete="CASCADE"), nullable=False, index=True)
    action = db.Column(db.String(30), nullable=False)  # APPROVE_CLOSE, RETURN_CORRECTION, REQUEST_INFO
    reason = db.Column(db.Text, nullable=True, default="")
    validator_user_id = db.Column(db.Integer, nullable=True)
    validator_name = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "order_id": self.order_id,
            "action": self.action,
            "reason": self.reason or "",
            "validator_name": self.validator_name,
            "created_at": _fmt_dt(self.created_at),
        }


class WireSlaConfig(db.Model):
    __tablename__ = "wire_sla_config"
    id = db.Column(db.Integer, primary_key=True)
    priority = db.Column(db.Integer, nullable=False, unique=True)  # 1..5
    label = db.Column(db.String(80), nullable=False)
    response_hours = db.Column(db.Integer, nullable=False)
    resolution_hours = db.Column(db.Integer, nullable=False)
    preventive_alert_pct = db.Column(db.Integer, nullable=False, default=80)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "priority": self.priority,
            "label": self.label,
            "response_hours": self.response_hours,
            "resolution_hours": self.resolution_hours,
            "preventive_alert_pct": self.preventive_alert_pct,
            "updated_at": _fmt_dt(self.updated_at),
        }


class WireSlaPause(db.Model):
    __tablename__ = "wire_sla_pause"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("wire_work_order.id", ondelete="CASCADE"), nullable=False, index=True)
    paused_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    resumed_at = db.Column(db.DateTime, nullable=True)
    duration_seconds = db.Column(db.Integer, nullable=False, default=0)
    reason = db.Column(db.Text, nullable=False)
    paused_by = db.Column(db.String(120), nullable=False)
    resumed_by = db.Column(db.String(120), nullable=True, default="")

    def to_dict(self):
        return {
            "id": self.id,
            "order_id": self.order_id,
            "paused_at": _fmt_dt(self.paused_at),
            "resumed_at": _fmt_dt(self.resumed_at),
            "duration_seconds": self.duration_seconds,
            "reason": self.reason,
            "paused_by": self.paused_by,
            "resumed_by": self.resumed_by or "",
        }


class WireCalendarConfig(db.Model):
    __tablename__ = "wire_calendar_config"
    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("wire_property.id", ondelete="CASCADE"), nullable=True, unique=True)
    timezone = db.Column(db.String(64), nullable=False, default=DEFAULT_TIMEZONE)
    use_24x7 = db.Column(db.Boolean, nullable=False, default=True)
    work_days = db.Column(db.Text, nullable=False, default="[0,1,2,3,4,5,6]")  # 0=Mon .. 6=Sun
    start_hour = db.Column(db.Integer, nullable=False, default=8)
    end_hour = db.Column(db.Integer, nullable=False, default=18)
    holidays = db.Column(db.Text, nullable=False, default="[]")  # ["YYYY-MM-DD"]
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "property_id": self.property_id,
            "timezone": self.timezone or DEFAULT_TIMEZONE,
            "use_24x7": self.use_24x7,
            "work_days": _json_loads(self.work_days, [0, 1, 2, 3, 4, 5, 6]),
            "start_hour": self.start_hour,
            "end_hour": self.end_hour,
            "holidays": _json_loads(self.holidays, []),
            "updated_at": _fmt_dt(self.updated_at),
        }


class WireNotification(db.Model):
    __tablename__ = "wire_notification"
    id = db.Column(db.Integer, primary_key=True)
    recipient_type = db.Column(db.String(20), nullable=False, default="INTERNAL")  # INTERNAL, PROVIDER
    recipient_user_id = db.Column(db.Integer, nullable=True, index=True)
    provider_id = db.Column(db.Integer, nullable=True, index=True)
    property_id = db.Column(db.Integer, nullable=True, index=True)
    order_id = db.Column(db.Integer, nullable=True, index=True)
    event_type = db.Column(db.String(50), nullable=False, default="INFO")
    title = db.Column(db.String(220), nullable=False)
    message = db.Column(db.Text, nullable=False)
    severity = db.Column(db.String(20), nullable=False, default="info")  # info, warning, danger, success
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    email_sent = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    def to_dict(self):
        return {
            "id": self.id,
            "recipient_type": self.recipient_type,
            "recipient_user_id": self.recipient_user_id,
            "provider_id": self.provider_id,
            "property_id": self.property_id,
            "order_id": self.order_id,
            "event_type": self.event_type,
            "title": self.title,
            "message": self.message,
            "severity": self.severity,
            "is_read": self.is_read,
            "email_sent": self.email_sent,
            "created_at": _fmt_dt(self.created_at),
        }


class WireAuditLog(db.Model):
    __tablename__ = "wire_audit_log"
    id = db.Column(db.Integer, primary_key=True)
    actor_type = db.Column(db.String(20), nullable=False, default="INTERNAL")  # INTERNAL, PROVIDER, SYSTEM
    actor_id = db.Column(db.Integer, nullable=True)
    actor_name = db.Column(db.String(120), nullable=False)
    action = db.Column(db.String(100), nullable=False, index=True)
    entity_type = db.Column(db.String(60), nullable=False, index=True)
    entity_id = db.Column(db.String(60), nullable=True)
    property_id = db.Column(db.Integer, nullable=True, index=True)
    details = db.Column(db.Text, nullable=True, default="")
    ip_address = db.Column(db.String(64), nullable=True, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    def to_dict(self):
        return {
            "id": self.id,
            "actor_type": self.actor_type,
            "actor_id": self.actor_id,
            "actor_name": self.actor_name,
            "action": self.action,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id or "",
            "property_id": self.property_id,
            "details": self.details or "",
            "ip_address": self.ip_address or "",
            "created_at": _fmt_dt(self.created_at),
        }


class WireSetting(db.Model):
    __tablename__ = "wire_setting"
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(80), nullable=False, unique=True, index=True)
    value = db.Column(db.Text, nullable=False, default="{}")
    updated_by = db.Column(db.String(120), nullable=True, default="")
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def get_json(self, default=None):
        return _json_loads(self.value, default if default is not None else {})
