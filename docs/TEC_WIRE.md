# Documentación Técnica — Módulo `TEC-WIRE`

**Empresa:** THE EXCELLENCE COLLECTION  
**Módulo:** `TEC-WIRE` — *Gestión de instalaciones y reparaciones de cableado*

---

## 1. Resumen de Integración
`TEC-WIRE` se integra como el tercer módulo nativo de la plataforma corporativa, apareciendo en la barra superior en el orden oficial:
`[ TEC-INVENTORY ]` `[ TEC-RADIOS ]` `[ TEC-WIRE ]`

Se implementó como un paquete modular de Flask Blueprints (`wire/`) sobre la misma aplicación Flask y la misma base de datos SQLite (`inventory.db`), sin modificar ni eliminar funcionalidades de `TEC-INVENTORY` ni `TEC-RADIOS`.

---

## 2. Nuevas Rutas

### Entorno Interno (`/wire/*`)
- `/wire/dashboard` — Dashboard operativo con KPIs separados (Instalaciones / Reparaciones) y 7 gráficos en tiempo real.
- `/wire/installations` — Formulario y listado de Nuevas Instalaciones (`INST-AÑO-SECUENCIA`).
- `/wire/repairs` — Formulario y listado de Reparaciones (`REP-AÑO-SECUENCIA`).
- `/wire/orders` y `/wire/orders/<id>` — Centro de órdenes de trabajo y expediente completo (evidencias versionadas, SLA, asignación, validación, PDF).
- `/wire/providers` — Administración de empresas proveedoras, cuentas del portal y métricas SLA.
- `/wire/properties` — Administración dinámica de propiedades y usuarios autorizados.
- `/wire/departments` — Administración dinámica de departamentos por propiedad.
- `/wire/reports` — Reportes con 8 filtros y exportación a Excel (`.xlsx`) y PDF.
- `/wire/settings` — SLA por prioridad (1–5), calendario (`America/Santo_Domingo`), regla de asignación y buzón IMAP/SMTP.
- `/wire/audit` — Bitácora inmutable de auditoría.

### API Interna (`/wire/api/*`)
- `GET /wire/api/meta`, `GET /wire/api/dashboard`
- `GET/POST /wire/api/installations`, `GET/POST /wire/api/repairs`
- `GET /wire/api/orders`, `GET/PUT /wire/api/orders/<id>`
- `POST /wire/api/orders/<id>/assign`, `POST /wire/api/orders/<id>/auto-assign`
- `POST /wire/api/orders/<id>/status`, `POST /wire/api/orders/<id>/validate`
- `POST /wire/api/orders/<id>/sla/pause`, `POST /wire/api/orders/<id>/sla/resume`
- `POST /wire/api/orders/<id>/comments`, `POST /wire/api/orders/<id>/files`, `GET /wire/api/orders/<id>/pdf`
- `GET /wire/api/files/<file_id>` (descarga protegida con control de sesión y propiedad/proveedor)
- `GET/POST /wire/api/properties`, `PUT /wire/api/properties/<id>`, `GET/POST /wire/api/properties/<id>/users`
- `GET/POST /wire/api/departments`, `PUT/DELETE /wire/api/departments/<id>`
- `GET/POST /wire/api/providers`, `PUT/DELETE /wire/api/providers/<id>`, `GET/POST /wire/api/providers/<id>/users`, `PUT/DELETE /wire/api/provider-users/<id>`
- `GET /wire/api/reports`, `GET /wire/api/reports/export?format=xlsx|pdf`
- `GET/PUT /wire/api/settings`, `POST /wire/api/settings/poll-email`, `GET /wire/api/settings/inbound-emails`, `POST /wire/api/settings/run-sla-check`
- `GET/POST /wire/api/notifications`, `GET /wire/api/audit`, `GET/POST /wire/api/user-access/<user_id>`

### Portal Independiente de Proveedores (`/wire/portal/*`)
- `GET/POST /wire/portal/login`, `POST /wire/portal/logout`
- `GET /wire/portal/dashboard`, `GET /wire/portal/orders/<id>`
- `GET /wire/portal/api/me`, `GET /wire/portal/api/dashboard`, `GET /wire/portal/api/orders`, `GET /wire/portal/api/orders/<id>`
- `POST /wire/portal/api/orders/<id>/accept`, `POST /wire/portal/api/orders/<id>/reject`, `POST /wire/portal/api/orders/<id>/schedule`
- `POST /wire/portal/api/orders/<id>/execution`, `POST /wire/portal/api/orders/<id>/status`
- `POST /wire/portal/api/orders/<id>/comments`, `POST /wire/portal/api/orders/<id>/files`, `GET /wire/portal/api/files/<file_id>`
- `GET/POST /wire/portal/api/notifications`

---

## 3. Roles y Permisos
- **Internos (`User.permissions` + `wire_user_property_access`)**:
  - `admin` / `Admin` global: Control total y visibilidad de todas las propiedades.
  - `telecom` (`tec-wire:role:telecom`): Gestión de órdenes, asignaciones, validación/cierre, proveedores, configuración, auditoría y todas las propiedades.
  - `property_user` (`tec-wire:role:property_user`): Crea instalaciones/reparaciones y consulta únicamente sus propiedades autorizadas.
  - `viewer` (`tec-wire:role:viewer`): Solo lectura en sus propiedades autorizadas.
- **Externos (Portal Independiente de Proveedores — `wire_provider_user`)**:
  - Sesión aislada (`session['wire_vendor_user_id']`).
  - Solo visualiza órdenes asignadas a su empresa y propiedades autorizadas; no puede alterar la solicitud original, cambiar prioridades, reasignar, eliminar ni cerrar definitivamente.

---

## 4. Migraciones y Reversión
- La migración aditiva se ejecuta automáticamente al iniciar el servidor (`wire/migrations.py -> ensure_wire_tables()`), creando únicamente tablas con prefijo `wire_*` y respaldando primero `inventory.db` en `backups/pre_tec_wire_db_auto.db`.
- **Reversión limpia (sin afectar TEC-INVENTORY ni TEC-RADIOS)**:
  ```powershell
  .\.venv\Scripts\python.exe -c "from app import app; from wire.migrations import rollback_wire_tables; rollback_wire_tables()"
  ```

---

## 5. Procedimiento de Respaldo y Restauración
- **Crear respaldo completo** (código + `inventory.db` online + `wire_uploads/`):
  - Doble clic en `respaldar_proyecto.bat` o:
    ```powershell
    .\.venv\Scripts\python.exe scripts\backup_project.py --tag produccion
    ```
- **Listar respaldos**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\backup_project.py --list
  ```
- **Restaurar un respaldo** (genera automáticamente un respaldo de seguridad previo):
  ```powershell
  .\.venv\Scripts\python.exe scripts\backup_project.py --restore backups\backup_produccion_YYYYMMDD_HHMMSS
  ```

---

## 6. Ejecución y Pruebas Locales
1. Iniciar servidor (actualiza dependencias en `.venv` automáticamente si faltan `openpyxl` o `tzdata`):
   - Doble clic en `iniciar_servidor.bat` → abrir http://localhost:5000/wire/dashboard y http://localhost:5000/wire/portal/login.
2. Ejecutar pruebas integrales automatizadas (sin modificar `inventory.db`):
   - Doble clic en `ejecutar_pruebas_wire.bat` o:
     ```powershell
     .\.venv\Scripts\python.exe -m unittest tests\test_tec_wire.py -v
     ```
