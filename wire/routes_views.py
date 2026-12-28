"""
Rutas de vistas HTML internas del módulo TEC-WIRE (todas bajo el prefijo /wire/).
Reutilizan la sesión interna y base.html sin alterar TEC-INVENTORY ni TEC-RADIOS.
"""
from flask import Blueprint, render_template, redirect, make_response
from wire.auth import get_internal_user, user_has_wire_access, get_wire_role, is_wire_telecom
from wire.constants import MODULE_NAME, MODULE_DESCRIPTION

wire_views_bp = Blueprint("wire_views", __name__, url_prefix="/wire")


def _render_wire_page(active_section, page_title, order_id=None):
    user = get_internal_user()
    if not user:
        return redirect("/dashboard")
    if not user_has_wire_access(user):
        return make_response(
            render_template(
                "wire/wire_shell.html",
                wire_access_denied=True,
                wire_section=active_section,
                wire_page_title=page_title,
                wire_role="none",
                wire_is_telecom=False,
                wire_module_name=MODULE_NAME,
                wire_module_desc=MODULE_DESCRIPTION,
                wire_order_id=order_id,
                current_user=user,
            ),
            403,
        )

    role = get_wire_role(user)
    resp = make_response(
        render_template(
            "wire/wire_shell.html",
            wire_access_denied=False,
            wire_section=active_section,
            wire_page_title=page_title,
            wire_role=role,
            wire_is_telecom=is_wire_telecom(user),
            wire_module_name=MODULE_NAME,
            wire_module_desc=MODULE_DESCRIPTION,
            wire_order_id=order_id,
            current_user=user,
        )
    )
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@wire_views_bp.route("")
@wire_views_bp.route("/")
def wire_root():
    return redirect("/wire/dashboard")


@wire_views_bp.route("/dashboard")
def wire_dashboard():
    return _render_wire_page("dashboard", "Dashboard TEC-WIRE")


@wire_views_bp.route("/installations")
def wire_installations():
    return _render_wire_page("installations", "Nuevas Instalaciones")


@wire_views_bp.route("/repairs")
def wire_repairs():
    return _render_wire_page("repairs", "Reparaciones de Cableado")


@wire_views_bp.route("/orders")
def wire_orders():
    return _render_wire_page("orders", "Órdenes de Trabajo")


@wire_views_bp.route("/orders/<int:order_id>")
def wire_order_detail(order_id):
    return _render_wire_page("order_detail", f"Expediente de Orden #{order_id}", order_id=order_id)


@wire_views_bp.route("/providers")
def wire_providers():
    return _render_wire_page("providers", "Proveedores TEC-WIRE")


@wire_views_bp.route("/properties")
def wire_properties():
    return _render_wire_page("properties", "Propiedades")


@wire_views_bp.route("/departments")
def wire_departments():
    return _render_wire_page("departments", "Departamentos")


@wire_views_bp.route("/reports")
def wire_reports():
    return _render_wire_page("reports", "Reportes y Estadísticas")


@wire_views_bp.route("/settings")
def wire_settings():
    return _render_wire_page("settings", "Configuración TEC-WIRE")


@wire_views_bp.route("/audit")
def wire_audit():
    return _render_wire_page("audit", "Auditoría TEC-WIRE")
