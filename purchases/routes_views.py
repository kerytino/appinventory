"""
Rutas de vistas HTML del módulo TEC-PURCHASES (/purchases/...).
Reutiliza la sesión existente de TEC y templates/base.html.
"""
from flask import Blueprint, render_template, redirect, make_response
from purchases.auth import (
    get_current_purchases_user,
    user_has_purchases_access,
    get_purchases_role,
    is_purchases_admin,
)
from purchases.constants import MODULE_NAME, MODULE_DESCRIPTION

purchases_views_bp = Blueprint("purchases_views", __name__, url_prefix="/purchases")


def _render_purchases_page(active_section, page_title):
    user = get_current_purchases_user()
    if not user:
        return redirect("/dashboard")

    if not user_has_purchases_access(user):
        return make_response(
            render_template(
                "purchases/purchases_shell.html",
                tp_access_denied=True,
                tp_section=active_section,
                tp_page_title=page_title,
                tp_role="none",
                tp_is_admin=False,
                tp_module_name=MODULE_NAME,
                tp_module_desc=MODULE_DESCRIPTION,
                current_user=user,
            ),
            403,
        )

    role = get_purchases_role(user)
    is_admin = is_purchases_admin(user)

    if active_section == "settings" and not is_admin:
        return redirect("/purchases/monthly")

    resp = make_response(
        render_template(
            "purchases/purchases_shell.html",
            tp_access_denied=False,
            tp_section=active_section,
            tp_page_title=page_title,
            tp_role=role,
            tp_is_admin=is_admin,
            tp_module_name=MODULE_NAME,
            tp_module_desc=MODULE_DESCRIPTION,
            current_user=user,
        )
    )
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@purchases_views_bp.route("")
@purchases_views_bp.route("/")
def purchases_root():
    # La sección principal de TEC-PURCHASES es "Pedidos por mes"
    return redirect("/purchases/monthly")


@purchases_views_bp.route("/dashboard")
def purchases_dashboard():
    return _render_purchases_page("dashboard", "Dashboard")


@purchases_views_bp.route("/monthly")
def purchases_monthly():
    return _render_purchases_page("monthly", "Pedidos por Mes")


@purchases_views_bp.route("/approvals")
def purchases_approvals():
    return _render_purchases_page("approvals", "Aprobaciones")


@purchases_views_bp.route("/receptions")
def purchases_receptions():
    return _render_purchases_page("receptions", "Recepciones")


@purchases_views_bp.route("/history")
def purchases_history():
    return _render_purchases_page("history", "Historial y Auditoría")


@purchases_views_bp.route("/settings")
def purchases_settings():
    return _render_purchases_page("settings", "Configuración")
