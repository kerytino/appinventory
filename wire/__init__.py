"""
Punto de integración oficial del módulo TEC-WIRE en la aplicación Flask existente
de The Excellence Collection.
"""
from wire.context import init_context


def register_wire_module(flask_app, sqla_db, user_model, hotel_model, email_loader=None, email_sender=None):
    """
    Inicializa contexto compartido, registra blueprints de TEC-WIRE y Portal de Proveedores,
    y ejecuta la migración aditiva e idempotente de tablas `wire_*`.
    """
    init_context(
        flask_app=flask_app,
        sqla_db=sqla_db,
        user_model=user_model,
        hotel_model=hotel_model,
        email_loader=email_loader,
        email_sender=email_sender,
    )

    # Importar modelos y migraciones una vez inicializado el contexto compartido
    from wire import models as _wire_models  # noqa: F401
    from wire.migrations import ensure_wire_tables
    from wire.routes_views import wire_views_bp
    from wire.routes_api import wire_api_bp
    from wire.routes_portal import wire_portal_bp

    if "wire_views" not in flask_app.blueprints:
        flask_app.register_blueprint(wire_views_bp)
    if "wire_api" not in flask_app.blueprints:
        flask_app.register_blueprint(wire_api_bp)
    if "wire_portal" not in flask_app.blueprints:
        flask_app.register_blueprint(wire_portal_bp)

    ensure_wire_tables()


def register_wire_scheduler_jobs(scheduler):
    """Agrega al APScheduler existente los jobs de monitoreo SLA y polling IMAP de TEC-WIRE."""
    from wire.services.sla import run_sla_monitor_job
    from wire.services.email_service import poll_inbound_imap_mailbox

    scheduler.add_job(
        func=run_sla_monitor_job,
        trigger="interval",
        minutes=15,
        id="tec_wire_sla_monitor_job",
        name="TEC-WIRE Monitor de SLA y Alertas",
        replace_existing=True,
    )
    scheduler.add_job(
        func=poll_inbound_imap_mailbox,
        trigger="interval",
        minutes=5,
        id="tec_wire_imap_poll_job",
        name="TEC-WIRE Recepción de Solicitudes por Correo (IMAP)",
        replace_existing=True,
    )
    print("[TEC-WIRE] Jobs de SLA (15m) y correo IMAP (5m) registrados en APScheduler.")
