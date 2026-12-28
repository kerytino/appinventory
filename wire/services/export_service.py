"""
Exportación de reportes TEC-WIRE a Excel (.xlsx vía openpyxl, con respaldo CSV si openpyxl no está instalado)
y PDF corporativo.
"""
import csv
from io import BytesIO, StringIO
from datetime import datetime


def build_report_excel_bytes(orders_dicts, report_title="Reporte TEC-WIRE"):
    """
    Retorna (bytes_content, mimetype, extension).
    Usa openpyxl para generar .xlsx corporativo; si no estuviera instalado aún, cae con seguridad a CSV UTF-8 BOM.
    """
    headers = [
        "Ticket",
        "Módulo",
        "Propiedad",
        "Código Propiedad",
        "Departamento",
        "Solicitante",
        "Correo Solicitante",
        "Ubicación",
        "Ubicación Específica",
        "Prioridad",
        "Estado",
        "Proveedor Asignado",
        "Fecha Creación",
        "Fecha Asignación",
        "Fecha Programada",
        "Límite SLA Resolución",
        "Estado SLA",
        "Fecha Cierre",
        "Validador",
        "Detalle / Tipo Cableado",
        "Descripción",
    ]

    def row_for(o):
        detail_str = ""
        if o.get("order_type") == "INST" and o.get("installation_detail"):
            d = o["installation_detail"]
            detail_str = f"{', '.join(d.get('cabling_types') or [])} | Est: {d.get('estimated_points')} / Real: {d.get('actual_points_installed') or '-'}"
        elif o.get("order_type") == "REP" and o.get("repair_detail"):
            d = o["repair_detail"]
            detail_str = f"Punto: {d.get('affected_point_id')} | Servicio: {d.get('affected_service')} | Avería: {d.get('fault_type')}"
        return [
            o.get("ticket_number", ""),
            "Instalación" if o.get("order_type") == "INST" else "Reparación",
            o.get("property_name", ""),
            o.get("property_code", ""),
            o.get("department_name", ""),
            o.get("requester_name", ""),
            o.get("requester_email", ""),
            o.get("location", ""),
            o.get("specific_location", ""),
            o.get("priority", ""),
            o.get("status", ""),
            o.get("assigned_provider_name", ""),
            o.get("created_at", ""),
            o.get("assigned_at", ""),
            o.get("scheduled_date", ""),
            o.get("sla_resolution_due_at", ""),
            (o.get("sla_summary") or {}).get("label", ""),
            o.get("closed_at", ""),
            o.get("validated_by_name", ""),
            detail_str,
            (o.get("description") or "").replace("\n", " "),
        ]

    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "TEC-WIRE Reporte"

        # Título corporativo
        ws.merge_cells("A1:U1")
        ws["A1"] = f"THE EXCELLENCE COLLECTION — TEC-WIRE | {report_title} ({datetime.now().strftime('%Y-%m-%d %H:%M')})"
        ws["A1"].font = Font(name="Calibri", size=12, bold=True, color="FFFFFF")
        ws["A1"].fill = PatternFill("solid", fgColor="292929")
        ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[1].height = 28

        hdr_fill = PatternFill("solid", fgColor="D7C3A5")
        hdr_font = Font(name="Calibri", size=10, bold=True, color="292929")
        thin_side = Side(border_style="thin", color="D7C3A5")
        border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=2, column=col_idx)
            cell.fill = hdr_fill
            cell.font = hdr_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = border
        ws.row_dimensions[2].height = 22

        for o in orders_dicts:
            ws.append(row_for(o))

        # Ajuste de ancho de columnas
        for col in ws.columns:
            col_letter = col[0].column_letter
            max_len = 12
            for cell in col[1:]:
                val = str(cell.value or "")
                if len(val) > max_len:
                    max_len = min(len(val) + 3, 45)
                cell.border = border
            ws.column_dimensions[col_letter].width = max_len

        ws.freeze_panes = "A3"
        out = BytesIO()
        wb.save(out)
        return out.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"
    except ImportError:
        sio = StringIO()
        writer = csv.writer(sio)
        writer.writerow(headers)
        for o in orders_dicts:
            writer.writerow(row_for(o))
        return sio.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8", "csv"
