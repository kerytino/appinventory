"""
Generador de documentos PDF corporativos de TEC-WIRE (ReportLab + Pillow).
Paleta corporativa The Excellence Collection:
- Arena: #D7C3A5
- Terracota: #C89B87
- Marfil: #F5F3EF
- Carbón: #292929
- Gris secundario: #777777
"""
import os
from io import BytesIO
from datetime import datetime
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    Image,
    KeepTogether,
    HRFlowable,
)
from wire.context import basedir
from wire.constants import MODULE_NAME, COMPANY_NAME, MODULE_DESCRIPTION
from wire.services.storage import get_abs_file_path, save_order_file

C_SAND = colors.HexColor("#D7C3A5")
C_CLAY = colors.HexColor("#C89B87")
C_IVORY = colors.HexColor("#F5F3EF")
C_CHARCOAL = colors.HexColor("#292929")
C_MUTED = colors.HexColor("#777777")


def _load_logo(max_w=130, max_h=42):
    logo_path = os.path.join(basedir, "static", "img", "logo.png")
    if not os.path.exists(logo_path):
        return None
    try:
        with open(logo_path, "rb") as f:
            buf = BytesIO(f.read())
        pil = PILImage.open(buf)
        w, h = pil.size
        aspect = w / float(h) if h else 1.0
        draw_h = min(max_h, float(h))
        draw_w = draw_h * aspect
        if draw_w > max_w:
            draw_w = max_w
            draw_h = draw_w / aspect
        buf.seek(0)
        return Image(buf, width=draw_w, height=draw_h)
    except Exception:
        return None


def _load_evidence_thumb(file_record, max_w=160, max_h=115):
    try:
        abs_path = get_abs_file_path(file_record)
        if not os.path.exists(abs_path):
            return None
        with open(abs_path, "rb") as f:
            buf = BytesIO(f.read())
        pil = PILImage.open(buf)
        if pil.mode not in ("RGB", "RGBA"):
            pil = pil.convert("RGB")
        out_buf = BytesIO()
        pil.save(out_buf, format="PNG")
        w, h = pil.size
        aspect = w / float(h) if h else 1.0
        draw_w = min(max_w, float(w))
        draw_h = draw_w / aspect
        if draw_h > max_h:
            draw_h = max_h
            draw_w = draw_h * aspect
        out_buf.seek(0)
        return Image(out_buf, width=draw_w, height=draw_h)
    except Exception:
        return None


def build_order_closure_pdf_bytes(order):
    """Genera el acta PDF corporativa completa de cierre / expediente de una orden TEC-WIRE."""
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=34,
        rightMargin=34,
        topMargin=28,
        bottomMargin=28,
    )
    styles = getSampleStyleSheet()

    st_company = ParagraphStyle("Comp", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, textColor=C_CLAY)
    st_title = ParagraphStyle("Title", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=C_CHARCOAL)
    st_sub = ParagraphStyle("Sub", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=C_MUTED)
    st_ticket = ParagraphStyle("Ticket", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=12, alignment=TA_RIGHT, textColor=C_CHARCOAL)
    st_sec = ParagraphStyle("Sec", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=10, textColor=C_CHARCOAL, spaceBefore=8, spaceAfter=4)
    st_lbl = ParagraphStyle("Lbl", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, textColor=C_MUTED)
    st_val = ParagraphStyle("Val", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=C_CHARCOAL, leading=11)
    st_small = ParagraphStyle("Small", parent=styles["Normal"], fontName="Helvetica", fontSize=7.5, textColor=C_MUTED, leading=10)

    story = []

    # 1. Encabezado corporativo
    logo = _load_logo()
    order_type_lbl = "ACTA DE INSTALACIÓN DE CABLEADO" if order.order_type == "INST" else "ACTA DE REPARACIÓN DE CABLEADO"
    left_hdr = [
        Paragraph(COMPANY_NAME, st_company),
        Paragraph(f"{MODULE_NAME} — {order_type_lbl}", st_title),
        Paragraph(MODULE_DESCRIPTION, st_sub),
    ]
    right_hdr = [
        Paragraph(f"ORDEN: {order.ticket_number}", st_ticket),
        Paragraph(f"Estado: <b>{order.status}</b>", ParagraphStyle("R2", parent=st_sub, alignment=TA_RIGHT)),
        Paragraph(f"Emitido: {datetime.now().strftime('%Y-%m-%d %H:%M')}", ParagraphStyle("R3", parent=st_small, alignment=TA_RIGHT)),
    ]
    if logo:
        hdr_tbl = Table([[logo, left_hdr, right_hdr]], colWidths=[115, 285, 144])
    else:
        hdr_tbl = Table([[left_hdr, right_hdr]], colWidths=[390, 154])
    hdr_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BACKGROUND", (0, 0), (-1, -1), C_IVORY),
        ("BOX", (0, 0), (-1, -1), 1, C_SAND),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(hdr_tbl)
    story.append(Spacer(1, 10))

    # 2. Datos Generales
    prop_name = order.property_obj.name if order.property_obj else "N/A"
    dept_name = order.department_obj.name if order.department_obj else (order.department_other or "N/A")
    prov_name = order.provider_obj.name if order.provider_obj else "Sin asignar"
    sla_sum = order.get_sla_status_summary()

    story.append(Paragraph("1. DATOS GENERALES DE LA ORDEN", st_sec))
    meta_rows = [
        [Paragraph("Propiedad:", st_lbl), Paragraph(prop_name, st_val), Paragraph("Departamento:", st_lbl), Paragraph(dept_name, st_val)],
        [Paragraph("Solicitante:", st_lbl), Paragraph(order.requester_name, st_val), Paragraph("Correo:", st_lbl), Paragraph(order.requester_email or "N/A", st_val)],
        [Paragraph("Ubicación:", st_lbl), Paragraph(order.location or "N/A", st_val), Paragraph("Ubicación Específica:", st_lbl), Paragraph(order.specific_location or "N/A", st_val)],
        [Paragraph("Prioridad:", st_lbl), Paragraph(f"Prioridad {order.priority} / 5", st_val), Paragraph("Proveedor:", st_lbl), Paragraph(prov_name, st_val)],
        [Paragraph("Creación:", st_lbl), Paragraph(order.created_at.strftime("%Y-%m-%d %H:%M") if order.created_at else "", st_val), Paragraph("Cierre / Validación:", st_lbl), Paragraph(order.closed_at.strftime("%Y-%m-%d %H:%M") if order.closed_at else "Pendiente", st_val)],
        [Paragraph("SLA Resolución:", st_lbl), Paragraph(f"{order.sla_resolution_hours}h — {sla_sum['label']}", st_val), Paragraph("Validador Telecom:", st_lbl), Paragraph(order.validated_by_name or "Pendiente", st_val)],
    ]
    meta_tbl = Table(meta_rows, colWidths=[95, 177, 100, 172])
    meta_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, C_SAND),
        ("BACKGROUND", (0, 0), (0, -1), C_IVORY),
        ("BACKGROUND", (2, 0), (2, -1), C_IVORY),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(meta_tbl)
    story.append(Spacer(1, 8))

    # 3. Detalle técnico y trabajo ejecutado
    story.append(Paragraph("2. DETALLE TÉCNICO Y EJECUCIÓN", st_sec))
    tech_rows = [[Paragraph("Descripción de solicitud:", st_lbl), Paragraph((order.description or "").replace("\n", "<br/>"), st_val)]]
    if order.order_type == "INST" and order.installation_detail:
        d = order.installation_detail
        types_str = ", ".join(d.get_cabling_types())
        if d.cabling_types_other:
            types_str += f" ({d.cabling_types_other})"
        tech_rows.extend([
            [Paragraph("Tipos de cableado:", st_lbl), Paragraph(types_str or "N/A", st_val)],
            [Paragraph("Puntos estimados / reales:", st_lbl), Paragraph(f"Estimados: {d.estimated_points} | Instalados reales: {d.actual_points_installed or 'N/A'}", st_val)],
            [Paragraph("Identificación de puntos:", st_lbl), Paragraph(d.installed_points_ids or "N/A", st_val)],
            [Paragraph("Trabajo realizado:", st_lbl), Paragraph((d.execution_description or "N/A").replace("\n", "<br/>"), st_val)],
            [Paragraph("Técnico responsable:", st_lbl), Paragraph(d.responsible_technician or "N/A", st_val)],
        ])
    elif order.order_type == "REP" and order.repair_detail:
        d = order.repair_detail
        tech_rows.extend([
            [Paragraph("Punto afectado:", st_lbl), Paragraph(d.affected_point_id or "N/A", st_val)],
            [Paragraph("Tipo cableado / Servicio:", st_lbl), Paragraph(f"{d.cabling_type} / {d.affected_service}", st_val)],
            [Paragraph("Tipo de avería:", st_lbl), Paragraph(f"{d.fault_type} {('(' + d.fault_type_other + ')') if d.fault_type_other else ''}", st_val)],
            [Paragraph("Diagnóstico:", st_lbl), Paragraph((d.diagnosis or "N/A").replace("\n", "<br/>"), st_val)],
            [Paragraph("Trabajo realizado:", st_lbl), Paragraph((d.work_performed or "N/A").replace("\n", "<br/>"), st_val)],
            [Paragraph("Materiales utilizados:", st_lbl), Paragraph((d.materials_used or "N/A").replace("\n", "<br/>"), st_val)],
            [Paragraph("Técnico responsable:", st_lbl), Paragraph(d.responsible_technician or "N/A", st_val)],
        ])
    if order.closure_notes:
        tech_rows.append([Paragraph("Observaciones de cierre:", st_lbl), Paragraph(order.closure_notes.replace("\n", "<br/>"), st_val)])

    tech_tbl = Table(tech_rows, colWidths=[140, 404])
    tech_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, C_SAND),
        ("BACKGROUND", (0, 0), (0, -1), C_IVORY),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(tech_tbl)
    story.append(Spacer(1, 8))

    # 4. Evidencias fotográficas
    img_files = [f for f in order.files if f.is_current and f.mime_type.startswith("image/")]
    if img_files:
        story.append(Paragraph("3. EVIDENCIAS FOTOGRÁFICAS", st_sec))
        row_cells = []
        grid_rows = []
        for f_rec in img_files[:9]:
            thumb = _load_evidence_thumb(f_rec)
            if thumb:
                caption = Paragraph(f"<b>{f_rec.category}</b> (v{f_rec.version_number})<br/>{f_rec.original_filename}", st_small)
                row_cells.append([thumb, Spacer(1, 3), caption])
                if len(row_cells) == 3:
                    grid_rows.append(row_cells)
                    row_cells = []
        if row_cells:
            while len(row_cells) < 3:
                row_cells.append("")
            grid_rows.append(row_cells)
        if grid_rows:
            ev_tbl = Table(grid_rows, colWidths=[181, 181, 181])
            ev_tbl.setStyle(TableStyle([
                ("BOX", (0, 0), (-1, -1), 0.5, C_SAND),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, C_SAND),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]))
            story.append(ev_tbl)
            story.append(Spacer(1, 8))

    # 5. Historial de estados
    if order.status_history:
        story.append(Paragraph("4. HISTORIAL DE TRANSICIONES", st_sec))
        hist_rows = [[
            Paragraph("<b>Fecha</b>", st_lbl),
            Paragraph("<b>Transición</b>", st_lbl),
            Paragraph("<b>Responsable</b>", st_lbl),
            Paragraph("<b>Detalle</b>", st_lbl),
        ]]
        for h in list(reversed(order.status_history))[:25]:
            trans = f"{h.from_status} → {h.to_status}" if h.from_status else h.to_status
            hist_rows.append([
                Paragraph(h.created_at.strftime("%Y-%m-%d %H:%M") if h.created_at else "", st_small),
                Paragraph(trans, st_small),
                Paragraph(f"{h.actor_name} ({h.actor_type})", st_small),
                Paragraph(h.comment or "", st_small),
            ])
        hist_tbl = Table(hist_rows, colWidths=[88, 128, 118, 210], repeatRows=1)
        hist_tbl.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, C_SAND),
            ("BACKGROUND", (0, 0), (-1, 0), C_IVORY),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(hist_tbl)
        story.append(Spacer(1, 14))

    # 6. Firmas
    sig_style = ParagraphStyle("Sig", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8, alignment=TA_CENTER, textColor=C_CHARCOAL)
    sigs = Table([[
        [Spacer(1, 18), HRFlowable(width="80%", thickness=0.6, color=C_CHARCOAL), Paragraph(f"Solicitante<br/>{order.requester_name}", sig_style)],
        [Spacer(1, 18), HRFlowable(width="80%", thickness=0.6, color=C_CHARCOAL), Paragraph(f"Proveedor<br/>{prov_name}", sig_style)],
        [Spacer(1, 18), HRFlowable(width="80%", thickness=0.6, color=C_CHARCOAL), Paragraph(f"Validación Telecomunicaciones<br/>{order.validated_by_name or 'Pendiente'}", sig_style)],
    ]], colWidths=[181, 181, 182])
    sigs.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    story.append(KeepTogether(sigs))

    doc.build(story)
    return buf.getvalue()


def generate_and_store_closure_pdf(order, validator_name):
    pdf_bytes = build_order_closure_pdf_bytes(order)
    fname = f"TEC-WIRE_{order.ticket_number}_Acta_Cierre.pdf"
    file_rec = save_order_file(
        order=order,
        file_bytes=pdf_bytes,
        original_filename=fname,
        category="CLOSURE_PDF",
        uploaded_by_type="INTERNAL",
        uploaded_by_name=validator_name,
        notes="Acta corporativa de validación y cierre TEC-WIRE",
        version_group=f"CLOSURE_PDF:{order.ticket_number}",
        mime_type="application/pdf",
    )
    order.closure_pdf_file_id = file_rec.id
    return file_rec


def build_report_pdf_bytes(orders_dicts, title="Reporte Operativo TEC-WIRE", filters_summary=""):
    """Genera PDF apaisado corporativo para exportación de reportes filtrados."""
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(letter), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    styles = getSampleStyleSheet()
    st_title = ParagraphStyle("RT", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=14, textColor=C_CHARCOAL)
    st_sub = ParagraphStyle("RS", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=C_MUTED)
    st_cell = ParagraphStyle("RC", parent=styles["Normal"], fontName="Helvetica", fontSize=7.5, leading=9.5, textColor=C_CHARCOAL)
    st_hdr = ParagraphStyle("RH", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.5, textColor=C_CHARCOAL)

    story = [
        Paragraph(f"{COMPANY_NAME} — {MODULE_NAME}", ParagraphStyle("C1", parent=st_sub, fontName="Helvetica-Bold", textColor=C_CLAY)),
        Paragraph(title, st_title),
        Paragraph(f"Generado: {datetime.now().strftime('%Y-%m-%d %H:%M')} | Registros: {len(orders_dicts)} {(' | ' + filters_summary) if filters_summary else ''}", st_sub),
        Spacer(1, 10),
    ]

    headers = ["Ticket", "Tipo", "Propiedad", "Depto.", "Ubicación", "Prior.", "Proveedor", "Estado", "SLA", "Creación"]
    rows = [[Paragraph(h, st_hdr) for h in headers]]
    for o in orders_dicts:
        sla_lbl = (o.get("sla_summary") or {}).get("label", "")
        rows.append([
            Paragraph(str(o.get("ticket_number", "")), st_cell),
            Paragraph("Instalación" if o.get("order_type") == "INST" else "Reparación", st_cell),
            Paragraph(str(o.get("property_name", "")), st_cell),
            Paragraph(str(o.get("department_name", "")), st_cell),
            Paragraph(str(o.get("location", "")), st_cell),
            Paragraph(f"P{o.get('priority', '')}", st_cell),
            Paragraph(str(o.get("assigned_provider_name", "")), st_cell),
            Paragraph(str(o.get("status", "")), st_cell),
            Paragraph(sla_lbl, st_cell),
            Paragraph(str(o.get("created_at", ""))[:16], st_cell),
        ])

    tbl = Table(rows, colWidths=[86, 58, 98, 72, 95, 32, 86, 76, 68, 73], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, C_SAND),
        ("BACKGROUND", (0, 0), (-1, 0), C_IVORY),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(tbl)
    doc.build(story)
    return buf.getvalue()
