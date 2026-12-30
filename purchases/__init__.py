"""
Punto de integración oficial del módulo TEC-PURCHASES en la aplicación TEC.
"""
from purchases.context import init_context


def register_purchases_module(
    flask_app,
    sqla_db,
    user_model,
    hotel_model=None,
    provider_model=None,
    activity_logger=None,
):
    """
    Inicializa contexto compartido, registra blueprints HTML/API de TEC-PURCHASES,
    ejecuta respaldo de seguridad, crea/actualiza tablas `tp_*` y migra registros
    históricos de forma idempotente y segura.
    """
    init_context(
        flask_app=flask_app,
        sqla_db=sqla_db,
        user_model=user_model,
        hotel_model=hotel_model,
        provider_model=provider_model,
        activity_logger=activity_logger,
    )

    from purchases import models as _tp_models  # noqa: F401
    from purchases.migrations import ensure_purchases_tables
    from purchases.routes_views import purchases_views_bp
    from purchases.routes_api import purchases_api_bp

    if "purchases_views" not in flask_app.blueprints:
        flask_app.register_blueprint(purchases_views_bp)
    if "purchases_api" not in flask_app.blueprints:
        flask_app.register_blueprint(purchases_api_bp)

    ensure_purchases_tables()


def register_purchases_scheduler_jobs(scheduler):
    """Registra el job de sincronización y cierre automático mensual por calendario."""
    from purchases.services.calendar_service import run_period_calendar_sync_job

    scheduler.add_job(
        func=run_period_calendar_sync_job,
        trigger="interval",
        minutes=15,
        id="tec_purchases_calendar_sync_job",
        name="TEC-PURCHASES Control Automático de Períodos Mensuales",
        replace_existing=True,
    )
    print("[TEC-PURCHASES] Job de control automático de períodos (15m) registrado en APScheduler.")
