"""
Contexto compartido para inyección limpia de dependencias desde app.py
sin importaciones circulares ni doble carga de __main__.
"""
import os

app = None
db = None
User = None
Hotel = None
load_email_settings = None
send_email_alert = None
basedir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
uploads_dir = os.path.join(basedir, 'wire_uploads')
backups_dir = os.path.join(basedir, 'backups')


def init_context(flask_app, sqla_db, user_model, hotel_model, email_loader=None, email_sender=None):
    global app, db, User, Hotel, load_email_settings, send_email_alert, basedir, uploads_dir, backups_dir
    app = flask_app
    db = sqla_db
    User = user_model
    Hotel = hotel_model
    load_email_settings = email_loader
    send_email_alert = email_sender
    basedir = os.path.abspath(os.path.dirname(flask_app.root_path if os.path.isfile(flask_app.root_path) else os.path.join(flask_app.root_path, 'app.py')))
    uploads_dir = os.path.join(basedir, 'wire_uploads')
    backups_dir = os.path.join(basedir, 'backups')
    os.makedirs(uploads_dir, exist_ok=True)
