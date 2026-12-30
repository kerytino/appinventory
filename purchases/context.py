"""
Contexto compartido del módulo TEC-PURCHASES.
Enlaza la app Flask, SQLAlchemy y modelos existentes de TEC (User, Hotel, Provider).
"""
import os

app = None
db = None
User = None
Hotel = None
Provider = None
log_global_activity = None

basedir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
uploads_root = os.path.join(basedir, "uploads", "tec_purchases")
photos_dir = os.path.join(uploads_root, "photos")
exports_dir = os.path.join(uploads_root, "exports")
backups_dir = os.path.join(basedir, "backups")


def init_context(flask_app, sqla_db, user_model, hotel_model=None, provider_model=None, activity_logger=None):
    global app, db, User, Hotel, Provider, log_global_activity
    app = flask_app
    db = sqla_db
    User = user_model
    Hotel = hotel_model
    Provider = provider_model
    log_global_activity = activity_logger

    os.makedirs(photos_dir, exist_ok=True)
    os.makedirs(exports_dir, exist_ok=True)
    os.makedirs(backups_dir, exist_ok=True)
