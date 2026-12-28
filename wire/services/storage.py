"""
Almacenamiento protegido y versionado de evidencias y documentos para TEC-WIRE.
- Archivos guardados fuera de `static/` en `wire_uploads/`.
- Validación estricta de extensión, tamaño y contenido.
- Conservación obligatoria de versiones anteriores (nunca sobrescribe evidencias previas).
- Validación de completitud de evidencias obligatorias antes de permitir envío a validación.
"""
import hashlib
import mimetypes
import os
import uuid
from datetime import datetime
from werkzeug.utils import secure_filename
from wire.context import db, uploads_dir
from wire.constants import (
    ALLOWED_UPLOAD_EXTENSIONS,
    ALLOWED_IMAGE_EXTENSIONS,
    MAX_UPLOAD_SIZE_BYTES,
    FILE_CATEGORIES,
)
from wire.models import WireOrderFile


def _get_extension(filename):
    if not filename or "." not in filename:
        return ""
    return filename.rsplit(".", 1)[1].strip().lower()


def validate_upload(file_storage, require_image=False):
    if not file_storage or not file_storage.filename:
        return False, "Archivo vacío o sin nombre."
    ext = _get_extension(file_storage.filename)
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        return False, f"Extensión '.{ext}' no permitida."
    if require_image and ext not in ALLOWED_IMAGE_EXTENSIONS:
        return False, f"Esta evidencia requiere una imagen válida ({', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))})."

    file_storage.stream.seek(0, os.SEEK_END)
    size = file_storage.stream.tell()
    file_storage.stream.seek(0)
    if size <= 0:
        return False, "El archivo está vacío (0 bytes)."
    if size > MAX_UPLOAD_SIZE_BYTES:
        return False, f"El archivo supera el límite permitido de {MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)} MB."
    return True, size


def save_order_file(
    order,
    file_bytes,
    original_filename,
    category="OTHER",
    uploaded_by_type="INTERNAL",
    uploaded_by_name="Sistema",
    notes="",
    version_group=None,
    mime_type=None,
):
    """
    Almacena un archivo en `wire_uploads/<año>/<ticket>/` con versionado automático.
    Conserva todas las versiones anteriores marcándolas `is_current=False`.
    """
    if category not in FILE_CATEGORIES:
        category = "OTHER"

    safe_orig = secure_filename(original_filename or "archivo.bin") or f"archivo_{uuid.uuid4().hex[:6]}.bin"
    ext = _get_extension(safe_orig)
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise ValueError(f"Extensión '.{ext}' no permitida.")
    if len(file_bytes) > MAX_UPLOAD_SIZE_BYTES:
        raise ValueError("El archivo supera el tamaño máximo permitido.")

    vgroup = (version_group or f"{category}:{safe_orig.lower()}").strip()
    prev_versions = WireOrderFile.query.filter_by(order_id=order.id, version_group=vgroup).order_by(WireOrderFile.version_number.desc()).all()
    next_version = (prev_versions[0].version_number + 1) if prev_versions else 1
    for pv in prev_versions:
        pv.is_current = False

    year_folder = str(datetime.utcnow().year)
    rel_dir = os.path.join(year_folder, secure_filename(order.ticket_number))
    abs_dir = os.path.join(uploads_dir, rel_dir)
    os.makedirs(abs_dir, exist_ok=True)

    stored_name = f"v{next_version}_{uuid.uuid4().hex[:10]}_{safe_orig}"
    rel_path = os.path.join(rel_dir, stored_name)
    abs_path = os.path.join(uploads_dir, rel_path)

    with open(abs_path, "wb") as f:
        f.write(file_bytes)

    digest = hashlib.sha256(file_bytes).hexdigest()
    detected_mime = mime_type or mimetypes.guess_type(safe_orig)[0] or "application/octet-stream"

    record = WireOrderFile(
        order_id=order.id,
        category=category,
        version_group=vgroup,
        version_number=next_version,
        is_current=True,
        original_filename=original_filename or safe_orig,
        stored_path=rel_path,
        mime_type=detected_mime,
        size_bytes=len(file_bytes),
        sha256=digest,
        notes=(notes or "").strip(),
        uploaded_by_type=uploaded_by_type,
        uploaded_by_name=uploaded_by_name,
    )
    db.session.add(record)
    db.session.flush()
    return record


def save_uploaded_filestorage(
    order,
    file_storage,
    category="OTHER",
    uploaded_by_type="INTERNAL",
    uploaded_by_name="Sistema",
    notes="",
    version_group=None,
    require_image=False,
):
    ok, res = validate_upload(file_storage, require_image=require_image)
    if not ok:
        raise ValueError(res)
    data = file_storage.read()
    return save_order_file(
        order=order,
        file_bytes=data,
        original_filename=file_storage.filename,
        category=category,
        uploaded_by_type=uploaded_by_type,
        uploaded_by_name=uploaded_by_name,
        notes=notes,
        version_group=version_group,
        mime_type=file_storage.mimetype,
    )


def get_abs_file_path(file_record):
    abs_path = os.path.abspath(os.path.join(uploads_dir, file_record.stored_path))
    # Protección contra path traversal
    if not abs_path.startswith(os.path.abspath(uploads_dir)):
        raise ValueError("Ruta de archivo inválida.")
    return abs_path


def check_mandatory_evidences_for_validation(order):
    """
    Valida que la orden tenga TODOS los datos y evidencias obligatorias antes de pasar a 'En validación'.
    Retorna (True, []) o (False, [lista_de_faltantes]).
    """
    missing = []
    current_files = [f for f in order.files if f.is_current]

    if order.order_type == "INST":
        det = order.installation_detail
        if not det:
            missing.append("Detalle técnico de instalación no registrado.")
        else:
            if not det.actual_points_installed or int(det.actual_points_installed) <= 0:
                missing.append("Cantidad real de puntos instalados.")
            if not (det.installed_points_ids or "").strip():
                missing.append("Identificación de los puntos instalados.")
            if not (det.execution_description or "").strip():
                missing.append("Descripción del trabajo de instalación realizado.")
            if not (det.responsible_technician or "").strip():
                missing.append("Nombre del técnico responsable.")
        installed_photos = [f for f in current_files if f.category == "EVIDENCE_INSTALLED" and f.mime_type.startswith("image/")]
        if not installed_photos:
            missing.append("Al menos una fotografía de los puntos instalados.")
    else:
        det = order.repair_detail
        if not det:
            missing.append("Detalle técnico de reparación no registrado.")
        else:
            if not (det.affected_point_id or "").strip():
                missing.append("Identificación del punto afectado.")
            if not (det.diagnosis or "").strip():
                missing.append("Diagnóstico técnico de la avería.")
            if not (det.work_performed or "").strip():
                missing.append("Descripción del trabajo realizado.")
            if not (det.materials_used or "").strip():
                missing.append("Materiales utilizados.")
            if not (det.responsible_technician or "").strip():
                missing.append("Nombre del técnico responsable.")
        before_photos = [f for f in current_files if f.category == "EVIDENCE_BEFORE" and f.mime_type.startswith("image/")]
        after_photos = [f for f in current_files if f.category == "EVIDENCE_AFTER" and f.mime_type.startswith("image/")]
        if not before_photos:
            missing.append("Al menos una fotografía del ANTES de la reparación.")
        if not after_photos:
            missing.append("Al menos una fotografía del DESPUÉS de la reparación.")

    return len(missing) == 0, missing
