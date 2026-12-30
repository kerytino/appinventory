"""
Generación del documento Excel (.xlsx) para Compras según formato de referencia oficial TEC:
- Logo oficial dinámico del hotel recuperado automáticamente desde `Hotel.logo`
  (manteniendo proporciones originales, sin deformaciones y nunca usando un logo genérico).
- Identificación limpia del hotel y período (Mes y Año), SIN la leyenda de estados del recuadro rojo.
- Banda vertical del mes en columna B combinada verticalmente (ej. E-N-E-R-O).
- Columnas exactas de referencia:
  STATUS | [MES] | CANTIDAD | DESCRIPCIÓN | USO | REFERENCIA | OBSERVACIÓN |
  PROVEEDOR RECOMENDADO | PROVEEDOR COTIZADO | SOLICITADO POR
- Enlaces clicables "CLICK REFERENCIA" en columna REFERENCIA.
- Nombre oficial del archivo: TEC-PURCHASES_NOMBRE-HOTEL_MES_AÑO.xlsx
"""
import base64
import io
import json
import os
import re
import unicodedata
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.drawing.image import Image as XLImage
from PIL import Image as PILImage

from purchases.context import db, exports_dir
from purchases.constants import MONTH_NAMES_ES
from purchases.models import TpExportDocument
from purchases.services.calendar_service import get_now, get_calendar_config


# Columnas del formato oficial de referencia (A..J)
EXCEL_HEADERS = [
    "STATUS",
    "",  # Columna B: banda vertical del mes (E N E R O)
    "CANTIDAD",
    "DESCRIPCIÓN",
    "USO",
    "REFERENCIA",
    "OBSERVACIÓN",
    "PROVEEDOR RECOMENDADO",
    "PROVEEDOR COTIZADO",
    "SOLICITADO POR",
]

COLUMN_WIDTHS = {
    1: 20,  # A: STATUS
    2: 5.5, # B: Banda vertical del mes
    3: 11,  # C: CANTIDAD
    4: 38,  # D: DESCRIPCIÓN
    5: 30,  # E: USO
    6: 22,  # F: REFERENCIA ("CLICK REFERENCIA")
    7: 26,  # G: OBSERVACIÓN
    8: 25,  # H: PROVEEDOR RECOMENDADO
    9: 23,  # I: PROVEEDOR COTIZADO
    10: 20, # J: SOLICITADO POR
}

STATUS_FILL_COLORS = {
    "Pedido abierto": "E0F2FE",
    "Pedido cerrado": "E2E8F0",
    "Enviado a Compras": "EDE9FE",
    "En cotización": "FEF3C7",
    "Pendiente de aprobación": "FFEDD5",
    "Aprobado": "DCFCE7",
    "Aprobado parcialmente": "FEF9C3",
    "No aprobado": "F48B8B",
    "Pendiente de recepción": "DBEAFE",
    "Recepción parcial": "E0E7FF",
    "Recibido completo": "BBF7D0",
}


def sanitize_hotel_slug(hotel_name):
    """Convierte el nombre del hotel en un segmento limpio para nombre de archivo (ej. EXCELLENCE-OYSTER-BAY)."""
    raw = (hotel_name or "HOTEL").strip().upper()
    norm = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Z0-9]+", "-", norm).strip("-")
    return slug or "HOTEL"


def build_official_excel_filename(hotel_name, year, month):
    """Retorna exactamente: TEC-PURCHASES_NOMBRE-HOTEL_MES_AÑO.xlsx"""
    hotel_slug = sanitize_hotel_slug(hotel_name)
    month_name = MONTH_NAMES_ES.get(int(month), str(month))
    return f"TEC-PURCHASES_{hotel_slug}_{month_name}_{int(year)}.xlsx"


def decode_hotel_logo_bytes(logo_value):
    """Decodifica el logo almacenado en `Hotel.logo` (Data URL base64 o base64 plano) a bytes."""
    if not logo_value or not isinstance(logo_value, str):
        return None
    raw = logo_value.strip()
    if not raw:
        return None
    if "," in raw and raw.lower().startswith("data:"):
        raw = raw.split(",", 1)[1].strip()
    try:
        return base64.b64decode(raw)
    except Exception:
        return None


def _prepare_hotel_logo_image(logo_value, max_width=310, max_height=82):
    """
    Prepara el logo oficial del hotel preservando estrictamente sus proporciones originales
    sin deformaciones, listo para incrustar en el encabezado del Excel.
    """
    img_bytes = decode_hotel_logo_bytes(logo_value)
    if not img_bytes:
        return None
    try:
        with PILImage.open(io.BytesIO(img_bytes)) as img:
            # Recortar márgenes transparentes excesivos para una presentación más nítida
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                bbox = rgba.getbbox()
                if bbox:
                    rgba = rgba.crop(bbox)
                bg = PILImage.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                clean = bg
            else:
                clean = img.convert("RGB")

            orig_w, orig_h = clean.size
            if orig_w <= 0 or orig_h <= 0:
                return None

            scale = min(max_width / float(orig_w), max_height / float(orig_h), 1.0)
            target_w = max(1, int(round(orig_w * scale)))
            target_h = max(1, int(round(orig_h * scale)))

            # Guardar en alta nitidez y asignar dimensiones proporcionales exactas al XLImage
            buf = io.BytesIO()
            clean.save(buf, format="PNG")
            buf.seek(0)
            xl_img = XLImage(buf)
            xl_img.width = target_w
            xl_img.height = target_h
            return xl_img
    except Exception:
        return None


def generate_period_excel(period, items, generated_by_user, hotel, period_state=None, is_official_submission=False):
    """
    Genera el archivo `.xlsx` oficial para un hotel y período específicos (HOTEL + AÑO + MES).
    Valida estrictamente que todos los artículos pertenezcan exclusivamente al hotel seleccionado.
    No modifica ni duplica artículos ni cantidades.
    """
    if hotel is None:
        raise ValueError("Debe seleccionarse un hotel válido para generar la exportación Excel.")

    # Garantía absoluta: nunca mezclar artículos de otro hotel en una misma exportación
    for it in items:
        if it.hotel_id != hotel.id:
            raise ValueError(
                f"Integridad de exportación violada: el artículo {it.item_code} no pertenece a {hotel.name}."
            )

    cfg = get_calendar_config()
    now_local = get_now(tz_name=cfg.get("timezone"))
    month_name = MONTH_NAMES_ES.get(int(period.month), str(period.month))

    # Nombre visible y de descarga exacto según especificación
    official_filename = build_official_excel_filename(hotel.name, period.year, period.month)
    # Nombre único en disco para conservar todas las versiones históricas sin sobrescribirse
    timestamp_tag = now_local.strftime("%Y%m%d_%H%M%S_%f")
    stored_filename = f"{os.path.splitext(official_filename)[0]}_{timestamp_tag}.xlsx"
    os.makedirs(exports_dir, exist_ok=True)
    file_path = os.path.join(exports_dir, stored_filename)

    wb = Workbook()
    ws = wb.active
    ws.title = f"{month_name[:12]} {period.year}"
    ws.views.sheetView[0].showGridLines = True

    # Estilos fieles al documento de referencia
    white_fill = PatternFill("solid", fgColor="FFFFFF")
    header_gray_fill = PatternFill("solid", fgColor="D9D9D9")

    hotel_fallback_font = Font(name="Calibri", size=18, bold=True, color="B5946B")
    meta_hotel_font = Font(name="Calibri", size=12, bold=True, color="1F2937")
    meta_period_font = Font(name="Calibri", size=11, bold=True, color="374151")
    meta_date_font = Font(name="Calibri", size=9, italic=True, color="6B7280")

    header_font = Font(name="Calibri", size=10, bold=True, color="000000")
    month_strip_font = Font(name="Calibri", size=10, bold=True, color="000000")
    cell_font = Font(name="Calibri", size=10, color="000000")
    bold_font = Font(name="Calibri", size=10, bold=True, color="000000")
    link_font = Font(name="Calibri", size=10, color="0563C1", underline="single")

    thin_black = Side(style="thin", color="000000")
    med_black = Side(style="medium", color="000000")

    table_border = Border(left=thin_black, right=thin_black, top=thin_black, bottom=thin_black)
    header_border = Border(left=thin_black, right=thin_black, top=med_black, bottom=med_black)

    # ==========================================================================
    # FILAS 1..5: ENCABEZADO CON LOGO OFICIAL DEL HOTEL + IDENTIFICACIÓN PERÍODO
    # (Sin leyenda del recuadro rojo)
    # ==========================================================================
    for r in range(1, 6):
        ws.row_dimensions[r].height = 19
        for c in range(1, 11):
            ws.cell(row=r, column=c).fill = white_fill

    # Insertar logo oficial del hotel (sin deformar) en zona izquierda-centro (C1)
    logo_img = _prepare_hotel_logo_image(getattr(hotel, "logo", None))
    if logo_img is not None:
        ws.add_image(logo_img, "C1")
    else:
        # Si el hotel aún no tiene logo cargado, mostrar el nombre del hotel (nunca un logo genérico ni de otro hotel)
        ws.merge_cells("C2:F4")
        ws["C2"] = hotel.name.upper()
        ws["C2"].font = hotel_fallback_font
        ws["C2"].alignment = Alignment(horizontal="center", vertical="center")

    # Identificación limpia del hotel y período en la zona derecha (H2:J4)
    ws.merge_cells("H2:J2")
    ws["H2"] = hotel.name.upper()
    ws["H2"].font = meta_hotel_font
    ws["H2"].alignment = Alignment(horizontal="right", vertical="center")

    ws.merge_cells("H3:J3")
    ws["H3"] = f"PERÍODO: {month_name} {period.year}"
    ws["H3"].font = meta_period_font
    ws["H3"].alignment = Alignment(horizontal="right", vertical="center")

    ws.merge_cells("H4:J4")
    ws["H4"] = f"Generado: {now_local.strftime('%d/%m/%Y %I:%M %p')}"
    ws["H4"].font = meta_date_font
    ws["H4"].alignment = Alignment(horizontal="right", vertical="center")

    # ==========================================================================
    # FILA 6: ENCABEZADOS DE LA TABLA (Gris #D9D9D9, texto negro negrita centrado)
    # ==========================================================================
    header_row = 6
    ws.row_dimensions[header_row].height = 24
    for col_idx, label in enumerate(EXCEL_HEADERS, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=label)
        cell.font = header_font
        cell.fill = header_gray_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = header_border

    # ==========================================================================
    # FILAS 7..N: ARTÍCULOS DEL PERÍODO PARA ESTE HOTEL
    # ==========================================================================
    start_data_row = 7
    snapshot_rows = []
    total_units = 0

    for idx, it in enumerate(items):
        r = start_data_row + idx
        qty = int(it.quantity_requested or 0)
        total_units += qty
        ref_url = (it.reference_url or "").strip()
        has_valid_url = ref_url.lower().startswith(("http://", "https://"))

        row_values = [
            it.status,
            None,  # Columna B se combina verticalmente para el nombre del mes
            qty,
            it.description or "",
            it.usage or "",
            "CLICK REFERENCIA" if has_valid_url else "",
            it.observation or "",
            it.recommended_provider or "",
            it.quoted_provider or "",
            (it.requested_by_name or "").upper(),
        ]

        for c_idx, val in enumerate(row_values, start=1):
            cell = ws.cell(row=r, column=c_idx, value=val)
            cell.border = table_border
            cell.font = cell_font
            cell.fill = white_fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

            if c_idx == 1:
                cell.font = bold_font
                bg = STATUS_FILL_COLORS.get(it.status)
                if bg:
                    cell.fill = PatternFill("solid", fgColor=bg)
            elif c_idx == 3:
                cell.number_format = "#,##0"
            elif c_idx == 6 and has_valid_url:
                cell.hyperlink = ref_url
                cell.font = link_font

        # Ajustar altura de fila proporcional a la longitud del texto para lectura clara
        max_len = max(len(it.description or ""), len(it.usage or ""), len(it.observation or ""))
        ws.row_dimensions[r].height = 34 if max_len > 60 else 22

        snapshot_rows.append(
            {
                "id": it.id,
                "item_code": it.item_code,
                "hotel_id": it.hotel_id,
                "hotel_name": hotel.name,
                "status": it.status,
                "quantity_requested": qty,
                "description": it.description,
                "usage": it.usage,
                "reference_url": ref_url,
                "observation": it.observation or "",
                "recommended_provider": it.recommended_provider or "",
                "quoted_provider": it.quoted_provider or "",
                "requested_by_name": it.requested_by_name or "",
            }
        )

    # Combinar verticalmente la columna B para mostrar el nombre del MES en vertical (E\nN\nE\nR\nO)
    last_data_row = start_data_row + len(items) - 1
    if items:
        if last_data_row > start_data_row:
            ws.merge_cells(start_row=start_data_row, start_column=2, end_row=last_data_row, end_column=2)
        month_cell = ws.cell(row=start_data_row, column=2, value="\n".join(list(month_name)))
        month_cell.font = month_strip_font
        month_cell.fill = header_gray_fill
        month_cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for rr in range(start_data_row, last_data_row + 1):
            c_b = ws.cell(row=rr, column=2)
            c_b.fill = header_gray_fill
            c_b.border = table_border

    # Anchos de columna fieles a la imagen de referencia
    for c_idx, width in COLUMN_WIDTHS.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = width

    # Filtros automáticos y paneles congelados
    filter_end_row = max(header_row, last_data_row)
    ws.auto_filter.ref = f"A{header_row}:J{filter_end_row}"
    ws.freeze_panes = f"A{start_data_row}"

    # Configuración de impresión horizontal profesional
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_LETTER
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = "1:6"

    wb.save(file_path)

    actor_name = getattr(generated_by_user, "username", str(generated_by_user or "Sistema"))
    export_doc = TpExportDocument(
        period_id=period.id,
        hotel_id=hotel.id,
        hotel_name=hotel.name,
        year=period.year,
        month=period.month,
        filename=official_filename,
        file_path=file_path,
        is_official_submission=bool(is_official_submission),
        items_count=len(items),
        total_units_requested=total_units,
        snapshot_json=json.dumps(snapshot_rows, ensure_ascii=False),
        generated_by_user_id=getattr(generated_by_user, "id", None),
        generated_by_name=actor_name,
        generated_at=datetime.utcnow(),
        sent_at=datetime.utcnow() if is_official_submission else None,
        sent_by=actor_name if is_official_submission else "",
    )
    db.session.add(export_doc)
    db.session.flush()
    return export_doc
