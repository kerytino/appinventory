"""
Constantes oficiales del módulo TEC-PURCHASES (The Excellence Collection).
"""

MODULE_NAME = "TEC-PURCHASES"
MODULE_DESCRIPTION = "Gestión mensual de solicitudes, aprobaciones y recepciones de compras"
DEFAULT_TIMEZONE = "America/Santo_Domingo"

MONTH_NAMES_ES = {
    1: "ENERO",
    2: "FEBRERO",
    3: "MARZO",
    4: "ABRIL",
    5: "MAYO",
    6: "JUNIO",
    7: "JULIO",
    8: "AGOSTO",
    9: "SEPTIEMBRE",
    10: "OCTUBRE",
    11: "NOVIEMBRE",
    12: "DICIEMBRE",
}

MONTH_NAMES_TITLE_ES = {
    1: "Enero",
    2: "Febrero",
    3: "Marzo",
    4: "Abril",
    5: "Mayo",
    6: "Junio",
    7: "Julio",
    8: "Agosto",
    9: "Septiembre",
    10: "Octubre",
    11: "Noviembre",
    12: "Diciembre",
}

# Estados posibles de un artículo (11 estados exactos, cada uno corresponde a su etapa actual)
ITEM_STATUS_OPEN = "Pedido abierto"
ITEM_STATUS_CLOSED = "Pedido cerrado"
ITEM_STATUS_SENT = "Enviado a Compras"
ITEM_STATUS_QUOTING = "En cotización"
ITEM_STATUS_PENDING_APPROVAL = "Pendiente de aprobación"
ITEM_STATUS_APPROVED = "Aprobado"
ITEM_STATUS_PARTIAL_APPROVED = "Aprobado parcialmente"
ITEM_STATUS_NOT_APPROVED = "No aprobado"
ITEM_STATUS_PENDING_RECEPTION = "Pendiente de recepción"
ITEM_STATUS_PARTIAL_RECEPTION = "Recepción parcial"
ITEM_STATUS_RECEIVED_COMPLETE = "Recibido completo"

ALL_ITEM_STATUSES = [
    ITEM_STATUS_OPEN,
    ITEM_STATUS_CLOSED,
    ITEM_STATUS_SENT,
    ITEM_STATUS_QUOTING,
    ITEM_STATUS_PENDING_APPROVAL,
    ITEM_STATUS_APPROVED,
    ITEM_STATUS_PARTIAL_APPROVED,
    ITEM_STATUS_NOT_APPROVED,
    ITEM_STATUS_PENDING_RECEPTION,
    ITEM_STATUS_PARTIAL_RECEPTION,
    ITEM_STATUS_RECEIVED_COMPLETE,
]

# Estados que permiten avanzar hacia aprobación
APPROVABLE_ITEM_STATUSES = {
    ITEM_STATUS_OPEN,
    ITEM_STATUS_CLOSED,
    ITEM_STATUS_SENT,
    ITEM_STATUS_QUOTING,
    ITEM_STATUS_PENDING_APPROVAL,
    ITEM_STATUS_APPROVED,
    ITEM_STATUS_PARTIAL_APPROVED,
    ITEM_STATUS_NOT_APPROVED,
    ITEM_STATUS_PENDING_RECEPTION,
}

# Estados generales de período mensual
PERIOD_STATUS_PENDING_OPEN = "pending_open"
PERIOD_STATUS_OPEN = "open"
PERIOD_STATUS_CLOSED_REGISTRATION = "closed_registration"
PERIOD_STATUS_SENT_TO_PURCHASING = "sent_to_purchasing"
PERIOD_STATUS_IN_QUOTING = "in_quoting"
PERIOD_STATUS_PENDING_APPROVAL = "pending_approval"
PERIOD_STATUS_IN_RECEPTION = "in_reception"
PERIOD_STATUS_COMPLETED = "completed"

PERIOD_STATUS_LABELS = {
    PERIOD_STATUS_PENDING_OPEN: "Pendiente de apertura",
    PERIOD_STATUS_OPEN: "Período abierto",
    PERIOD_STATUS_CLOSED_REGISTRATION: "Registro cerrado",
    PERIOD_STATUS_SENT_TO_PURCHASING: "Enviado a Compras",
    PERIOD_STATUS_IN_QUOTING: "En proceso de cotización",
    PERIOD_STATUS_PENDING_APPROVAL: "En aprobación de cotizaciones",
    PERIOD_STATUS_IN_RECEPTION: "En proceso de recepción",
    PERIOD_STATUS_COMPLETED: "Período completado",
}

DEFAULT_CALENDAR_CONFIG = {
    "timezone": DEFAULT_TIMEZONE,
    "registration_start_day": 1,
    "registration_end_day": 5,
    "quoting_start_day": 6,
    "quoting_end_day": 20,
    "approval_start_day": 21,
    "approval_end_day": 25,
    "followup_start_day": 26,
}

ALLOWED_PHOTO_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
MAX_PHOTO_SIZE_BYTES = 8 * 1024 * 1024  # 8 MB
