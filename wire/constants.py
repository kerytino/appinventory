"""
Constantes oficiales del módulo TEC-WIRE (The Excellence Collection).
"""

MODULE_NAME = "TEC-WIRE"
COMPANY_NAME = "THE EXCELLENCE COLLECTION"
MODULE_DESCRIPTION = "Gestión de instalaciones y reparaciones de cableado"
DEFAULT_TIMEZONE = "America/Santo_Domingo"

ORDER_TYPE_INST = "INST"
ORDER_TYPE_REP = "REP"
VALID_ORDER_TYPES = (ORDER_TYPE_INST, ORDER_TYPE_REP)

# Catálogos oficiales de Instalaciones
INSTALLATION_CABLING_TYPES = [
    "Cableado UTP (Datos)",
    "Cableado UTP (WiFi)",
    "Cableado UTP (VoIP)",
    "Cableado UTP (TV)",
    "Cableado UTP (CCTV)",
    "Fibra óptica",
    "Otros",
]

# Catálogos oficiales de Reparaciones
REPAIR_SERVICES = [
    "Datos",
    "WiFi",
    "Telefonía / VoIP",
    "Televisión",
    "CCTV",
    "Fibra óptica",
    "Otros",
]

REPAIR_FAULT_TYPES = [
    "Cable cortado o dañado",
    "Punto sin conexión",
    "Intermitencia",
    "Conector defectuoso",
    "Problema de canalización",
    "Problema de fibra óptica",
    "Otros",
]

# Estados oficiales por tipo de orden
INSTALLATION_STATUSES = [
    "Pendiente",
    "En revisión",
    "Asignado",
    "En proceso",
    "Instalación realizada",
    "En validación",
    "Requiere corrección",
    "Cerrado",
    "Cancelado",
]

REPAIR_STATUSES = [
    "Pendiente",
    "Asignado",
    "En proceso",
    "Reparación realizada",
    "En validación",
    "Requiere corrección",
    "Cerrado",
    "Cancelado",
]

CLOSED_STATUSES = ("Cerrado", "Cancelado")

# Transiciones permitidas para portal de proveedores (nunca puede cerrar definitivamente ni cancelar)
PROVIDER_ALLOWED_TRANSITIONS = {
    ORDER_TYPE_INST: {
        "Asignado": ["En proceso"],
        "En proceso": ["Instalación realizada", "En validación"],
        "Instalación realizada": ["En validación"],
        "Requiere corrección": ["En proceso", "Instalación realizada", "En validación"],
    },
    ORDER_TYPE_REP: {
        "Asignado": ["En proceso"],
        "En proceso": ["Reparación realizada", "En validación"],
        "Reparación realizada": ["En validación"],
        "Requiere corrección": ["En proceso", "Reparación realizada", "En validación"],
    },
}

# SLA inicial por prioridad (1 a 5)
DEFAULT_SLA_BY_PRIORITY = {
    1: {"label": "Prioridad 1 - Muy Baja", "response_hours": 24, "resolution_hours": 120, "preventive_alert_pct": 80},
    2: {"label": "Prioridad 2 - Baja", "response_hours": 12, "resolution_hours": 72, "preventive_alert_pct": 80},
    3: {"label": "Prioridad 3 - Media", "response_hours": 8, "resolution_hours": 48, "preventive_alert_pct": 80},
    4: {"label": "Prioridad 4 - Alta", "response_hours": 4, "resolution_hours": 24, "preventive_alert_pct": 80},
    5: {"label": "Prioridad 5 - Crítica", "response_hours": 1, "resolution_hours": 8, "preventive_alert_pct": 75},
}

# Reglas configurables de asignación automática de proveedores
ASSIGNMENT_RULES = {
    "priority": "Prioridad configurada del proveedor",
    "least_load": "Menor carga activa de órdenes",
    "round_robin": "Distribución rotativa equilibrada",
}

# Categorías de archivos adjuntos / evidencias
FILE_CATEGORIES = (
    "INITIAL_PHOTO",
    "INITIAL_DOC",
    "EVIDENCE_BEFORE",
    "EVIDENCE_AFTER",
    "EVIDENCE_INSTALLED",
    "CLOSURE_PDF",
    "EMAIL_ATTACHMENT",
    "OTHER",
)

ALLOWED_UPLOAD_EXTENSIONS = {
    "jpg", "jpeg", "png", "webp", "gif",
    "pdf", "doc", "docx", "xls", "xlsx", "csv", "txt"
}
ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif"}
MAX_UPLOAD_SIZE_BYTES = 15 * 1024 * 1024  # 15 MB por archivo

# Roles internos dentro de TEC-WIRE
WIRE_INTERNAL_ROLES = {
    "admin": "Administrador TEC-WIRE",
    "telecom": "Telecomunicaciones (Gestión y Validación)",
    "property_user": "Usuario de Propiedad (Solicitante / Consulta)",
    "viewer": "Consulta TEC-WIRE (Solo Lectura)",
}
