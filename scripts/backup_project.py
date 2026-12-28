"""
Utilidad corporativa de respaldo y restauración para The Excellence Collection
(TEC-INVENTORY, TEC-RADIOS y TEC-WIRE).

Características:
- Respaldo online consistente de SQLite (`inventory.db`) mediante `sqlite3.Connection.backup()`.
- Copia del código fuente (`app.py`, `wire/`, `templates/`, `static/`, `scripts/`, `requirements.txt`, `*.json`).
- Copia de documentos/evidencias (`wire_uploads/`).
- Manifiesto JSON con hashes SHA-256 para verificación de integridad.
- Restauración documentada y segura (crea respaldo de seguridad previo antes de restaurar).

Uso:
  Crear respaldo:
    python scripts/backup_project.py --tag pre_tec_wire
  Listar respaldos:
    python scripts/backup_project.py --list
  Restaurar respaldo:
    python scripts/backup_project.py --restore backups/backup_pre_tec_wire_YYYYMMDD_HHMMSS
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
BACKUPS_ROOT = os.path.join(BASE_DIR, 'backups')

CODE_DIRS = ['templates', 'static', 'wire', 'scripts']
DATA_DIRS = ['wire_uploads']
ROOT_FILES_EXT = ('.py', '.json', '.txt', '.bat', '.md', '.gitignore')
EXCLUDE_DIRS = {'.venv', 'venv', '__pycache__', '.git', 'backups', 'scratch'}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def backup_sqlite(src_db, dst_db):
    src_conn = sqlite3.connect(src_db)
    try:
        dst_conn = sqlite3.connect(dst_db)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def copy_tree_clean(src, dst):
    if not os.path.exists(src):
        return 0
    count = 0
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
        rel = os.path.relpath(root, src)
        target_dir = dst if rel == '.' else os.path.join(dst, rel)
        os.makedirs(target_dir, exist_ok=True)
        for fname in files:
            if fname.endswith(('.pyc', '.pyo')):
                continue
            s_file = os.path.join(root, fname)
            d_file = os.path.join(target_dir, fname)
            shutil.copy2(s_file, d_file)
            count += 1
    return count


def create_backup(tag='manual'):
    os.makedirs(BACKUPS_ROOT, exist_ok=True)
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    safe_tag = ''.join(c if c.isalnum() or c in ('-', '_') else '_' for c in (tag or 'manual'))
    backup_name = f"backup_{safe_tag}_{ts}"
    backup_dir = os.path.join(BACKUPS_ROOT, backup_name)
    code_dir = os.path.join(backup_dir, 'code')
    db_dir = os.path.join(backup_dir, 'database')
    docs_dir = os.path.join(backup_dir, 'documents')

    os.makedirs(code_dir, exist_ok=True)
    os.makedirs(db_dir, exist_ok=True)
    os.makedirs(docs_dir, exist_ok=True)

    manifest = {
        'backup_name': backup_name,
        'tag': safe_tag,
        'created_at': datetime.now().isoformat(),
        'base_dir': BASE_DIR,
        'database': None,
        'code_files_count': 0,
        'document_files_count': 0,
    }

    # 1. Respaldo consistente de SQLite
    src_db = os.path.join(BASE_DIR, 'inventory.db')
    if os.path.exists(src_db):
        dst_db = os.path.join(db_dir, 'inventory.db')
        backup_sqlite(src_db, dst_db)
        manifest['database'] = {
            'file': 'database/inventory.db',
            'size_bytes': os.path.getsize(dst_db),
            'sha256': sha256_file(dst_db),
        }

    # 2. Respaldo de archivos raíz y carpetas de código
    code_count = 0
    for item in os.listdir(BASE_DIR):
        full = os.path.join(BASE_DIR, item)
        if os.path.isfile(full) and (item.endswith(ROOT_FILES_EXT) or item == '.gitignore'):
            if item == '.env':
                continue  # No duplicar secretos de entorno en texto plano sin autorización
            shutil.copy2(full, os.path.join(code_dir, item))
            code_count += 1

    for dname in CODE_DIRS:
        code_count += copy_tree_clean(os.path.join(BASE_DIR, dname), os.path.join(code_dir, dname))
    manifest['code_files_count'] = code_count

    # 3. Respaldo de documentos / evidencias
    docs_count = 0
    for dname in DATA_DIRS:
        docs_count += copy_tree_clean(os.path.join(BASE_DIR, dname), os.path.join(docs_dir, dname))
    manifest['document_files_count'] = docs_count

    with open(os.path.join(backup_dir, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    print(f"[OK] Respaldo creado exitosamente en: {backup_dir}")
    print(f"     Archivos de codigo: {code_count} | Documentos: {docs_count}")
    if manifest['database']:
        print(f"     Base de datos: inventory.db ({manifest['database']['size_bytes']} bytes, sha256={manifest['database']['sha256'][:12]}...)")
    return backup_dir


def list_backups():
    if not os.path.exists(BACKUPS_ROOT):
        print("No existen respaldos aún.")
        return
    entries = sorted(os.listdir(BACKUPS_ROOT), reverse=True)
    for e in entries:
        mpath = os.path.join(BACKUPS_ROOT, e, 'manifest.json')
        if os.path.exists(mpath):
            with open(mpath, 'r', encoding='utf-8') as f:
                m = json.load(f)
            print(f"- {e} | Fecha: {m.get('created_at')} | Código: {m.get('code_files_count')} | Docs: {m.get('document_files_count')}")


def restore_backup(backup_path, restore_code=True, restore_db=True, restore_docs=True):
    abs_backup = backup_path if os.path.isabs(backup_path) else os.path.join(BASE_DIR, backup_path)
    if not os.path.isdir(abs_backup):
        print(f"[ERROR] No existe la carpeta de respaldo: {abs_backup}")
        sys.exit(1)

    print("[INFO] Creando respaldo de seguridad previo a la restauración...")
    create_backup(tag='pre_restore_safety')

    if restore_db:
        src_db = os.path.join(abs_backup, 'database', 'inventory.db')
        if os.path.exists(src_db):
            dst_db = os.path.join(BASE_DIR, 'inventory.db')
            backup_sqlite(src_db, dst_db)
            print("[OK] Base de datos inventory.db restaurada.")

    if restore_code:
        src_code = os.path.join(abs_backup, 'code')
        if os.path.isdir(src_code):
            copy_tree_clean(src_code, BASE_DIR)
            print("[OK] Archivos de código restaurados.")

    if restore_docs:
        src_docs = os.path.join(abs_backup, 'documents')
        if os.path.isdir(src_docs):
            copy_tree_clean(src_docs, BASE_DIR)
            print("[OK] Documentos y evidencias restaurados.")

    print("[OK] Restauración completada. Reinicia el servidor Flask.")


def main():
    parser = argparse.ArgumentParser(description='Respaldo y restauración de The Excellence Collection')
    parser.add_argument('--tag', default='manual', help='Etiqueta del respaldo')
    parser.add_argument('--list', action='store_true', help='Listar respaldos disponibles')
    parser.add_argument('--restore', help='Ruta del respaldo a restaurar')
    parser.add_argument('--db-only', action='store_true', help='Al restaurar, solo restaurar inventory.db')
    args = parser.parse_args()

    if args.list:
        list_backups()
    elif args.restore:
        restore_backup(args.restore, restore_code=not args.db_only, restore_db=True, restore_docs=not args.db_only)
    else:
        create_backup(tag=args.tag)


if __name__ == '__main__':
    main()
