"""
Servicio de correo electrónico corporativo para TEC-WIRE:
1. Notificaciones salientes SMTP con plantillas corporativas HTML (The Excellence Collection / TEC-WIRE)
   para los 9 eventos del ciclo de vida.
2. Recepción de solicitudes vía correo (IMAP) ej. solicitudes.cableado@theexcellencecollection.com,
   con prevención de duplicados por Message-ID / hash, guardado seguro de adjuntos y envío a
   revisión manual si faltan datos obligatorios.
"""
import email
from email.header import decode_header
from email.utils import parseaddr
import hashlib
import imaplib
import os
import re
from datetime import datetime
from wire.context import app, db, load_email_settings, send_email_alert
from wire.constants import MODULE_NAME, COMPANY_NAME, MODULE_DESCRIPTION
from wire.models import (
    WireSetting,
    WireNotification,
    WireInboundEmail,
    WireProperty,
    WireDepartment,
    WireWorkOrder,
    WireInstallationDetail,
    WireRepairDetail,
    WireOrderStatusHistory,
)
from wire.auth import generate_next_ticket_number, log_wire_audit


EVENT_LABELS = {
    "NEW_REQUEST": ("Nueva Solicitud Registrada", "info"),
    "ASSIGNED": ("Orden Asignada a Proveedor", "info"),
    "PROVIDER_CONFIRMED": ("Confirmación de Proveedor", "success"),
    "PROVIDER_REJECTED": ("Asignación Rechazada por Proveedor", "warning"),
    "STATUS_CHANGED": ("Cambio de Estado de Orden", "info"),
    "SLA_WARNING": ("Alerta Preventiva: Próximo Vencimiento SLA", "warning"),
    "SLA_BREACH": ("Incumplimiento de SLA", "danger"),
    "WORK_COMPLETED": ("Trabajo Realizado / Enviado a Validación", "info"),
    "RETURNED": ("Orden Devuelta para Corrección", "warning"),
    "INFO_REQUESTED": ("Solicitud de Información Adicional", "warning"),
    "CLOSED": ("Orden Validada y Cerrada", "success"),
}


def get_wire_email_notification_settings():
    setting = WireSetting.query.filter_by(key="email_notifications").first()
    base = setting.get_json({}) if setting else {}
    return {
        "enabled": bool(base.get("enabled", True)),
        "use_global_smtp": bool(base.get("use_global_smtp", True)),
        "telecom_recipients": base.get("telecom_recipients") or os.environ.get("TEC_WIRE_TELECOM_EMAILS", ""),
    }


def get_wire_inbound_email_settings():
    setting = WireSetting.query.filter_by(key="email_inbound").first()
    base = setting.get_json({}) if setting else {}
    return {
        "enabled": bool(base.get("enabled", os.environ.get("TEC_WIRE_IMAP_ENABLED", "false").lower() == "true")),
        "address": base.get("address") or os.environ.get("TEC_WIRE_INBOUND_EMAIL", "solicitudes.cableado@theexcellencecollection.com"),
        "imap_server": base.get("imap_server") or os.environ.get("TEC_WIRE_IMAP_SERVER", ""),
        "imap_port": int(base.get("imap_port") or os.environ.get("TEC_WIRE_IMAP_PORT", 993)),
        "imap_ssl": bool(base.get("imap_ssl", True)),
        "imap_user": base.get("imap_user") or os.environ.get("TEC_WIRE_IMAP_USER", ""),
        "imap_password": base.get("imap_password") or os.environ.get("TEC_WIRE_IMAP_PASSWORD", ""),
        "folder": base.get("folder") or os.environ.get("TEC_WIRE_IMAP_FOLDER", "INBOX"),
        "poll_minutes": int(base.get("poll_minutes") or 5),
    }


def build_corporate_email_html(order, event_title, extra_msg=""):
    prop_name = order.property_obj.name if order.property_obj else "Propiedad no asignada"
    prov_name = order.provider_obj.name if order.provider_obj else "Sin asignar"
    order_type_lbl = "Nueva Instalación" if order.order_type == "INST" else "Reparación"
    sla_due = order.sla_resolution_due_at.strftime("%Y-%m-%d %H:%M UTC") if order.sla_resolution_due_at else "N/A"
    extra_block = f"<p style='background:#F5F3EF;border-left:4px solid #C89B87;padding:12px 14px;color:#292929;margin:14px 0;'>{extra_msg}</p>" if extra_msg else ""

    return f"""
    <div style="font-family:Inter,Arial,sans-serif;max-width:680px;margin:0 auto;background:#F5F3EF;padding:24px;">
      <div style="background:#FFFFFF;border:1px solid #D7C3A5;border-radius:12px;overflow:hidden;">
        <div style="background:#292929;color:#F5F3EF;padding:22px 26px;border-bottom:4px solid #C89B87;">
          <div style="font-size:11px;letter-spacing:1.6px;text-transform:uppercase;color:#D7C3A5;font-weight:700;">{COMPANY_NAME}</div>
          <h2 style="margin:6px 0 2px 0;font-size:20px;color:#FFFFFF;">{MODULE_NAME} — {event_title}</h2>
          <div style="font-size:12px;color:#D7C3A5;">{MODULE_DESCRIPTION}</div>
        </div>
        <div style="padding:24px 26px;color:#292929;font-size:14px;line-height:1.55;">
          {extra_block}
          <table style="width:100%;border-collapse:collapse;font-size:13px;margin-top:10px;">
            <tr><td style="padding:8px;border-bottom:1px solid #F0EAE0;color:#777777;width:36%;"><strong>Orden / Ticket</strong></td><td style="padding:8px;border-bottom:1px solid #F0EAE0;font-weight:700;">{order.ticket_number}</td></tr>
            <tr><td style="padding:8px;border-bottom:1px solid #F0EAE0;color:#777777;"><strong>Tipo de solicitud</strong></td><td style="padding:8px;border-bottom:1px solid #F0EAE0;">{order_type_lbl}</td></tr>
            <tr><td style="padding:8px;border-bottom:1px solid #F0EAE0;color:#777777;"><strong>Propiedad</strong></td><td style="padding:8px;border-bottom:1px solid #F0EAE0;">{prop_name}</td></tr>
            <tr><td style="padding:8px;border-bottom:1px solid #F0EAE0;color:#777777;"><strong>Ubicación</strong></td><td style="padding:8px;border-bottom:1px solid #F0EAE0;">{order.location or 'N/A'} {('— ' + order.specific_location) if order.specific_location else ''}</td></tr>
            <tr><td style="padding:8px;border-bottom:1px solid #F0EAE0;color:#777777;"><strong>Solicitante</strong></td><td style="padding:8px;border-bottom:1px solid #F0EAE0;">{order.requester_name} ({order.requester_email or 'Sin correo'})</td></tr>
            <tr><td style="padding:8px;border-bottom:1px solid #F0EAE0;color:#777777;"><strong>Prioridad</strong></td><td style="padding:8px;border-bottom:1px solid #F0EAE0;">Prioridad {order.priority} / 5</td></tr>
            <tr><td style="padding:8px;border-bottom:1px solid #F0EAE0;color:#777777;"><strong>Estado actual</strong></td><td style="padding:8px;border-bottom:1px solid #F0EAE0;"><strong>{order.status}</strong></td></tr>
            <tr><td style="padding:8px;border-bottom:1px solid #F0EAE0;color:#777777;"><strong>Proveedor asignado</strong></td><td style="padding:8px;border-bottom:1px solid #F0EAE0;">{prov_name}</td></tr>
            <tr><td style="padding:8px;border-bottom:1px solid #F0EAE0;color:#777777;"><strong>Fecha límite SLA</strong></td><td style="padding:8px;border-bottom:1px solid #F0EAE0;">{sla_due}</td></tr>
          </table>
          <p style="margin-top:18px;font-size:12px;color:#777777;">
            Este aviso fue generado automáticamente por <strong>{MODULE_NAME}</strong> — {COMPANY_NAME}.
          </p>
        </div>
      </div>
    </div>
    """


def notify_order_event(order, event_type, extra_msg="", send_email=True):
    """
    Crea notificaciones internas/proveedor en BD y envía correo SMTP si está habilitado.
    """
    event_title, severity = EVENT_LABELS.get(event_type, ("Actualización de Orden", "info"))
    msg_summary = f"[{order.ticket_number}] {event_title} — Estado: {order.status}. {extra_msg}".strip()

    # 1. Notificación interna para Telecomunicaciones / Propiedad
    internal_notif = WireNotification(
        recipient_type="INTERNAL",
        property_id=order.property_id,
        order_id=order.id,
        event_type=event_type,
        title=f"{MODULE_NAME}: {event_title} ({order.ticket_number})",
        message=msg_summary,
        severity=severity,
        is_read=False,
        email_sent=False,
    )
    db.session.add(internal_notif)

    # 2. Notificación al proveedor asignado (cuando corresponda)
    if order.assigned_provider_id and event_type in (
        "ASSIGNED", "RETURNED", "INFO_REQUESTED", "CLOSED", "SLA_WARNING", "SLA_BREACH", "STATUS_CHANGED"
    ):
        prov_notif = WireNotification(
            recipient_type="PROVIDER",
            provider_id=order.assigned_provider_id,
            property_id=order.property_id,
            order_id=order.id,
            event_type=event_type,
            title=f"{MODULE_NAME}: {event_title} ({order.ticket_number})",
            message=msg_summary,
            severity=severity,
            is_read=False,
            email_sent=False,
        )
        db.session.add(prov_notif)

    # 3. Envío de correo SMTP (sin bloquear si SMTP está deshabilitado o en pruebas)
    if send_email and send_email_alert is not None and not (app and app.config.get("TESTING")):
        cfg = get_wire_email_notification_settings()
        if cfg.get("enabled"):
            recipients = set()
            for r in (cfg.get("telecom_recipients") or "").replace(";", ",").split(","):
                if r.strip():
                    recipients.add(r.strip())
            if order.requester_email and event_type in ("NEW_REQUEST", "ASSIGNED", "CLOSED", "STATUS_CHANGED"):
                recipients.add(order.requester_email.strip())
            if order.provider_obj and order.provider_obj.email and event_type in (
                "ASSIGNED", "RETURNED", "INFO_REQUESTED", "SLA_WARNING", "SLA_BREACH", "CLOSED"
            ):
                recipients.add(order.provider_obj.email.strip())
            if order.property_obj and order.property_obj.contact_email:
                recipients.add(order.property_obj.contact_email.strip())

            # Respaldo con destinatarios globales configurados si telecom_recipients está vacío
            if not recipients and load_email_settings is not None:
                global_cfg = load_email_settings() or {}
                for r in (global_cfg.get("notification_recipients") or "").replace(";", ",").split(","):
                    if r.strip():
                        recipients.add(r.strip())

            if recipients:
                html_body = build_corporate_email_html(order, event_title, extra_msg=extra_msg)
                subject = f"[{MODULE_NAME}] {event_title} — {order.ticket_number}"
                try:
                    ok, _ = send_email_alert(subject, html_body, recipients=",".join(sorted(recipients)))
                    if ok:
                        internal_notif.email_sent = True
                except Exception as e:
                    print(f"[TEC-WIRE EMAIL WARNING] {e}")

    db.session.flush()


# ==============================================================================
# INGESTA DE SOLICITUDES POR CORREO ELECTRÓNICO (IMAP + ANTI-DUPLICADOS)
# ==============================================================================

def _decode_mime_header(value):
    if not value:
        return ""
    parts = decode_header(value)
    decoded = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            decoded.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(str(chunk))
    return "".join(decoded).strip()


def process_inbound_email_payload(message_id, sender_raw, subject, body_text, attachments=None):
    """
    Procesa un correo entrante (tanto desde IMAP real como desde pruebas/webhook):
    - Evita duplicados por `message_id` y por hash (remitente + asunto + cuerpo).
    - Detecta propiedad, tipo (INST vs REP), prioridad y ubicación.
    - Si falta información crítica, marca `needs_manual_review=True` y estado `En revisión` / `Pendiente`.
    - Guarda adjuntos de forma segura en `wire_uploads/`.
    """
    from wire.services.sla import initialize_order_sla
    from wire.services.assignment import auto_assign_order
    from wire.services.storage import save_order_file

    attachments = attachments or []
    sender_name, sender_email = parseaddr(sender_raw or "")
    sender_email = (sender_email or sender_raw or "").strip().lower()
    sender_name = (sender_name or sender_email.split("@")[0] or "Solicitante Correo").strip()
    clean_subject = (subject or "Solicitud por correo").strip()
    clean_body = (body_text or "").strip()

    msg_id = (message_id or "").strip()
    dedup_hash = hashlib.sha256(f"{sender_email}|{clean_subject.lower()}|{clean_body[:500].lower()}".encode("utf-8")).hexdigest()
    if not msg_id:
        msg_id = f"hash-{dedup_hash[:24]}"

    # Prevención de duplicados
    existing = WireInboundEmail.query.filter(
        db.or_(WireInboundEmail.message_id == msg_id, WireInboundEmail.dedup_hash == dedup_hash)
    ).first()
    if existing:
        return {"status": "DUPLICATE", "inbound_id": existing.id, "order_id": existing.order_id}

    inbound = WireInboundEmail(
        message_id=msg_id,
        dedup_hash=dedup_hash,
        sender=sender_email,
        sender_name=sender_name,
        subject=clean_subject[:300],
        body_text=clean_body,
        attachments_count=len(attachments),
        status="PROCESSED",
    )
    db.session.add(inbound)
    db.session.flush()

    full_text = f"{clean_subject}\n{clean_body}".lower()

    # 1. Detectar tipo de orden (Reparación vs Instalación)
    repair_keywords = ("reparaci", "aver", "dañ", "cortado", "sin conexi", "intermiten", "falla", "no funciona", "conector")
    install_keywords = ("instalaci", "nuevo punto", "nuevos puntos", "cableado nuevo", "instalar", "tendido")
    is_repair = any(k in full_text for k in repair_keywords)
    is_install = any(k in full_text for k in install_keywords)
    order_type = "REP" if (is_repair and not is_install) else "INST"

    # 2. Detectar propiedad por nombre o código
    props = WireProperty.query.filter_by(is_active=True).all()
    matched_prop = None
    for p in props:
        if p.name.lower() in full_text or (p.code and re.search(rf"\b{re.escape(p.code.lower())}\b", full_text)):
            matched_prop = p
            break

    missing_fields = []
    if not matched_prop:
        missing_fields.append("Propiedad no identificada automáticamente")
        matched_prop = props[0] if props else None
    if not clean_body or len(clean_body) < 10:
        missing_fields.append("Descripción insuficiente")

    if not matched_prop:
        inbound.status = "MANUAL_REVIEW"
        inbound.processing_notes = "No existen propiedades activas en TEC-WIRE para asociar el correo."
        db.session.commit()
        return {"status": "MANUAL_REVIEW", "inbound_id": inbound.id, "order_id": None}

    # 3. Detectar prioridad opcional (ej. "prioridad 5" / "urgente")
    priority = 3
    m_prio = re.search(r"prioridad\s*[:#-]?\s*([1-5])", full_text)
    if m_prio:
        priority = int(m_prio.group(1))
    elif "urgente" in full_text or "crític" in full_text or "critic" in full_text:
        priority = 5
    elif "alta" in full_text:
        priority = 4

    needs_review = len(missing_fields) > 0
    ticket = generate_next_ticket_number(order_type)
    initial_status = "En revisión" if (needs_review and order_type == "INST") else "Pendiente"

    order = WireWorkOrder(
        ticket_number=ticket,
        order_type=order_type,
        source="EMAIL",
        property_id=matched_prop.id,
        requester_name=sender_name,
        requester_email=sender_email,
        location="Por confirmar (Correo)" if needs_review else "Definido en correo",
        priority=priority,
        description=f"[Asunto: {clean_subject}]\n\n{clean_body}",
        status=initial_status,
        needs_manual_review=needs_review,
        needs_manual_assignment=needs_review,
        inbound_email_id=inbound.id,
        created_by_name=f"Correo ({sender_email})",
    )
    initialize_order_sla(order)
    db.session.add(order)
    db.session.flush()

    if order_type == "INST":
        db.session.add(
            WireInstallationDetail(
                order_id=order.id,
                cabling_types='["Otros"]',
                cabling_types_other="Definido por correo electrónico",
                estimated_points=1,
            )
        )
    else:
        db.session.add(
            WireRepairDetail(
                order_id=order.id,
                affected_point_id="Por identificar",
                cabling_type="Otros",
                cabling_type_other="Definido por correo",
                affected_service="Otros",
                affected_service_other="Definido por correo",
                fault_type="Otros",
                fault_type_other=clean_subject[:180],
            )
        )

    db.session.add(
        WireOrderStatusHistory(
            order_id=order.id,
            from_status="",
            to_status=order.status,
            actor_type="SYSTEM",
            actor_name="Correo TEC-WIRE",
            comment="Solicitud recibida por correo electrónico." + (f" Revisión manual requerida: {', '.join(missing_fields)}." if needs_review else ""),
        )
    )

    for att_name, att_bytes, att_mime in attachments:
        try:
            save_order_file(
                order=order,
                file_bytes=att_bytes,
                original_filename=att_name,
                category="EMAIL_ATTACHMENT",
                uploaded_by_type="SYSTEM",
                uploaded_by_name=sender_email,
                notes="Adjunto recibido por correo electrónico",
                mime_type=att_mime,
            )
        except Exception as e_att:
            print(f"[TEC-WIRE EMAIL ATTACHMENT SKIP] {att_name}: {e_att}")

    inbound.order_id = order.id
    inbound.status = "MANUAL_REVIEW" if needs_review else "PROCESSED"
    inbound.processing_notes = "; ".join(missing_fields) if missing_fields else f"Orden {ticket} creada automáticamente."

    if not needs_review:
        auto_assign_order(order)

    notify_order_event(
        order,
        "NEW_REQUEST",
        extra_msg="Solicitud ingresada vía correo electrónico." + (" Enviada a revisión manual por datos incompletos." if needs_review else ""),
    )
    log_wire_audit(
        "SYSTEM",
        "Correo TEC-WIRE",
        "EMAIL_ORDER_CREATED",
        "WireWorkOrder",
        order.ticket_number,
        property_id=order.property_id,
        details=f"Correo de {sender_email} procesado -> {ticket} (revisión manual: {needs_review})",
    )
    db.session.commit()
    return {"status": inbound.status, "inbound_id": inbound.id, "order_id": order.id, "ticket_number": ticket}


def poll_inbound_imap_mailbox():
    """
    Lee correos no leídos vía IMAP de la casilla configurada (ej. solicitudes.cableado@theexcellencecollection.com).
    No inventa credenciales: solo ejecuta si `enabled=True` y `imap_server`, `imap_user`, `imap_password` existen.
    """
    if app is None:
        return {"skipped": True, "reason": "App no inicializada"}
    with app.app_context():
        cfg = get_wire_inbound_email_settings()
        if not cfg.get("enabled") or not cfg.get("imap_server") or not cfg.get("imap_user") or not cfg.get("imap_password"):
            return {"skipped": True, "reason": "Recepción IMAP no habilitada o credenciales incompletas"}

        processed = 0
        duplicates = 0
        errors = []
        mail = None
        try:
            if cfg.get("imap_ssl", True):
                mail = imaplib.IMAP4_SSL(cfg["imap_server"], cfg["imap_port"])
            else:
                mail = imaplib.IMAP4(cfg["imap_server"], cfg["imap_port"])
            mail.login(cfg["imap_user"], cfg["imap_password"])
            mail.select(cfg.get("folder", "INBOX"))
            status, messages = mail.search(None, "UNSEEN")
            if status != "OK":
                return {"processed": 0, "duplicates": 0, "errors": ["No se pudo consultar la bandeja IMAP"]}

            for num in messages[0].split():
                try:
                    _, msg_data = mail.fetch(num, "(RFC822)")
                    raw_email = msg_data[0][1]
                    msg = email.message_from_bytes(raw_email)
                    msg_id = (msg.get("Message-ID") or "").strip()
                    sender = _decode_mime_header(msg.get("From"))
                    subject = _decode_mime_header(msg.get("Subject"))

                    body_parts = []
                    attachments = []
                    if msg.is_multipart():
                        for part in msg.walk():
                            cdisp = str(part.get("Content-Disposition") or "")
                            ctype = part.get_content_type()
                            if "attachment" in cdisp.lower() or part.get_filename():
                                fname = _decode_mime_header(part.get_filename()) or "adjunto.bin"
                                payload = part.get_payload(decode=True) or b""
                                if payload:
                                    attachments.append((fname, payload, ctype))
                            elif ctype == "text/plain":
                                payload = part.get_payload(decode=True)
                                if payload:
                                    body_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
                    else:
                        payload = msg.get_payload(decode=True)
                        if payload:
                            body_parts.append(payload.decode(msg.get_content_charset() or "utf-8", errors="replace"))

                    res = process_inbound_email_payload(msg_id, sender, subject, "\n".join(body_parts), attachments)
                    if res.get("status") == "DUPLICATE":
                        duplicates += 1
                    else:
                        processed += 1
                except Exception as ex_msg:
                    errors.append(str(ex_msg))
            mail.logout()
        except Exception as e:
            errors.append(f"Error IMAP: {e}")
            if mail:
                try:
                    mail.logout()
                except Exception:
                    pass

        return {"processed": processed, "duplicates": duplicates, "errors": errors}
