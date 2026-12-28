"""
Suite integral de pruebas automatizadas para TEC-WIRE y no-regresión de
TEC-INVENTORY y TEC-RADIOS.
Usa una base de datos SQLite temporal en memoria/disco para no alterar `inventory.db`.
"""
from io import BytesIO
import json
import os
import shutil
import sys
import tempfile
import unittest
from PIL import Image as PILImage

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def make_test_png_bytes():
    buf = BytesIO()
    img = PILImage.new("RGB", (64, 64), color=(200, 155, 135))
    img.save(buf, format="PNG")
    return buf.getvalue()


class TecWireIntegrationTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="tec_wire_test_")
        cls.test_db = os.path.join(cls.tmpdir, "test_inventory.db")
        cls.test_uploads = os.path.join(cls.tmpdir, "wire_uploads")
        os.makedirs(cls.test_uploads, exist_ok=True)

        # Configurar BD aislada antes de importar app.py para jamás tocar inventory.db
        os.environ["DATABASE_URI"] = "sqlite:///" + cls.test_db

        import app as main_app
        import wire.context as wire_ctx
        from wire.migrations import ensure_wire_tables

        cls.main_app = main_app
        cls.app = main_app.app
        cls.db = main_app.db
        cls.User = main_app.User
        cls.Hotel = main_app.Hotel

        cls.app.config["TESTING"] = True
        wire_ctx.uploads_dir = cls.test_uploads

        with cls.app.app_context():
            cls.db.create_all()
            ensure_wire_tables()

            # Crear usuarios de prueba: Admin Telecom y Usuario Propiedad A
            admin = cls.User(username="telecom_admin", role="Admin")
            admin.set_password("Admin123!")
            prop_user = cls.User(
                username="prop_user_a",
                role="Personalizado",
                permissions=json.dumps(["tec-wire", "tec-wire:role:property_user"]),
            )
            prop_user.set_password("Prop123!")
            cls.db.session.add_all([admin, prop_user])
            cls.db.session.commit()
            cls.admin_id = admin.id
            cls.prop_user_id = prop_user.id

    @classmethod
    def tearDownClass(cls):
        with cls.app.app_context():
            cls.db.session.remove()
            cls.db.engine.dispose()
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def login_internal(self, client, username, password):
        res = client.post("/api/login", json={"username": username, "password": password})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res

    def test_01_navigation_and_non_regression(self):
        client = self.app.test_client()
        self.login_internal(client, "telecom_admin", "Admin123!")

        # TEC-INVENTORY y TEC-RADIOS siguen funcionando
        r_inv = client.get("/dashboard")
        self.assertEqual(r_inv.status_code, 200)
        html = r_inv.get_data(as_text=True)
        # Orden exacto en barra superior: TEC-INVENTORY -> TEC-RADIOS -> TEC-WIRE
        idx_inv = html.index("TEC-INVENTORY")
        idx_rad = html.index("TEC-RADIOS")
        idx_wire = html.index("TEC-WIRE")
        self.assertTrue(idx_inv < idx_rad < idx_wire)

        self.assertEqual(client.get("/api/devices").status_code, 200)
        self.assertEqual(client.get("/radios").status_code, 200)

        # Todas las rutas principales de TEC-WIRE responden 200
        for route in [
            "/wire/dashboard",
            "/wire/installations",
            "/wire/repairs",
            "/wire/orders",
            "/wire/providers",
            "/wire/properties",
            "/wire/departments",
            "/wire/reports",
            "/wire/settings",
            "/wire/audit",
        ]:
            r = client.get(route)
            self.assertEqual(r.status_code, 200, f"Falló ruta {route}")

    def test_02_full_lifecycle_installation_repair_portal_sla_pdf_excel(self):
        admin_client = self.app.test_client()
        self.login_internal(admin_client, "telecom_admin", "Admin123!")

        # 1. Crear dos propiedades dinámicas
        r_p1 = admin_client.post("/wire/api/properties", json={"name": "Excellence Punta Cana", "code": "XPC"})
        self.assertEqual(r_p1.status_code, 201)
        prop1_id = r_p1.get_json()["id"]

        r_p2 = admin_client.post("/wire/api/properties", json={"name": "Finest Punta Cana", "code": "FPC"})
        self.assertEqual(r_p2.status_code, 201)
        prop2_id = r_p2.get_json()["id"]

        # Asociar prop_user_a únicamente a prop1
        r_u = admin_client.post(
            f"/wire/api/properties/{prop1_id}/users",
            json={"users": [{"user_id": self.prop_user_id, "assigned": True, "wire_role": "property_user"}]},
        )
        self.assertEqual(r_u.status_code, 200)

        # 2. Crear departamento
        r_dep = admin_client.post("/wire/api/departments", json={"property_id": prop1_id, "name": "Sistemas", "code": "SIS"})
        self.assertEqual(r_dep.status_code, 201)
        dept1_id = r_dep.get_json()["id"]

        # 3. Crear dos proveedores y cuentas del portal independiente
        r_prov1 = admin_client.post(
            "/wire/api/providers",
            json={
                "name": "NetCable Dominicana",
                "email": "ops@netcable.example",
                "assignment_priority": 1,
                "authorized_modules": ["INST", "REP"],
                "authorized_services": ["Cableado UTP (Datos)", "Datos", "WiFi"],
                "property_ids": [prop1_id],
            },
        )
        self.assertEqual(r_prov1.status_code, 201)
        prov1_id = r_prov1.get_json()["id"]

        r_prov2 = admin_client.post(
            "/wire/api/providers",
            json={
                "name": "FiberPro Caribbean",
                "email": "ops@fiberpro.example",
                "assignment_priority": 2,
                "authorized_modules": ["INST", "REP"],
                "property_ids": [prop2_id],
            },
        )
        self.assertEqual(r_prov2.status_code, 201)
        prov2_id = r_prov2.get_json()["id"]

        self.assertEqual(
            admin_client.post(
                f"/wire/api/providers/{prov1_id}/users",
                json={"username": "prov1_tech", "email": "t1@netcable.example", "full_name": "Carlos Méndez", "password": "Vendor123!"},
            ).status_code,
            201,
        )
        self.assertEqual(
            admin_client.post(
                f"/wire/api/providers/{prov2_id}/users",
                json={"username": "prov2_tech", "email": "t2@fiberpro.example", "full_name": "Luis Peña", "password": "Vendor123!"},
            ).status_code,
            201,
        )

        # 4. Validar campo Otros obligatorio en instalación
        r_bad_inst = admin_client.post(
            "/wire/api/installations",
            json={
                "property_id": prop1_id,
                "department_id": dept1_id,
                "requester_name": "Ana López",
                "requester_email": "ana@theexcellencecollection.com",
                "location": "Lobby",
                "cabling_types": ["Otros"],
                "estimated_points": 2,
                "priority": 4,
                "description": "Prueba campo otros vacío",
            },
        )
        self.assertEqual(r_bad_inst.status_code, 400)

        # 5. Crear instalación válida -> genera INST-AÑO-00001 y auto-asigna a prov1
        r_inst = admin_client.post(
            "/wire/api/installations",
            json={
                "property_id": prop1_id,
                "department_id": dept1_id,
                "requester_name": "Ana López",
                "requester_email": "ana@theexcellencecollection.com",
                "location": "Edificio 1",
                "specific_location": "Recepción VIP",
                "cabling_types": ["Cableado UTP (Datos)", "Otros"],
                "cabling_types_other": "Canaleta industrial",
                "estimated_points": 4,
                "priority": 4,
                "description": "Instalación de 4 puntos de red estructurada Cat6A",
            },
        )
        self.assertEqual(r_inst.status_code, 201, r_inst.get_data(as_text=True))
        inst_order = r_inst.get_json()["order"]
        self.assertTrue(inst_order["ticket_number"].startswith("INST-"))
        self.assertEqual(inst_order["assigned_provider_id"], prov1_id)
        self.assertEqual(inst_order["status"], "Asignado")
        inst_id = inst_order["id"]

        # 6. Crear reparación válida -> genera REP-AÑO-00001
        r_rep = admin_client.post(
            "/wire/api/repairs",
            json={
                "property_id": prop1_id,
                "department_id": dept1_id,
                "requester_name": "Ana López",
                "location": "Restaurante Grill",
                "affected_point_id": "P-GRILL-04",
                "cabling_type": "Cableado UTP (Datos)",
                "affected_service": "Datos",
                "fault_type": "Punto sin conexión",
                "priority": 5,
                "description": "Caja POS sin enlace Ethernet",
            },
        )
        self.assertEqual(r_rep.status_code, 201)
        rep_order = r_rep.get_json()["order"]
        self.assertTrue(rep_order["ticket_number"].startswith("REP-"))
        self.assertEqual(rep_order["assigned_provider_id"], prov1_id)
        rep_id = rep_order["id"]

        # 7. Aislamiento por propiedad para usuario interno prop_user_a
        prop_client = self.app.test_client()
        self.login_internal(prop_client, "prop_user_a", "Prop123!")
        self.assertEqual(prop_client.get(f"/wire/api/orders/{inst_id}").status_code, 200)
        # Crear orden en prop2 y verificar que prop_user_a NO puede verla
        r_p2_ord = admin_client.post(
            "/wire/api/repairs",
            json={
                "property_id": prop2_id,
                "requester_name": "Admin",
                "location": "Spa",
                "affected_point_id": "SPA-01",
                "cabling_type": "Fibra óptica",
                "affected_service": "WiFi",
                "fault_type": "Intermitencia",
                "priority": 3,
                "description": "Enlace intermitente",
            },
        )
        p2_ord_id = r_p2_ord.get_json()["order"]["id"]
        self.assertEqual(prop_client.get(f"/wire/api/orders/{p2_ord_id}").status_code, 403)

        # 8. Portal independiente de proveedores y aislamiento estricto
        prov1_client = self.app.test_client()
        self.assertEqual(prov1_client.post("/wire/portal/login", json={"username": "prov1_tech", "password": "Vendor123!"}).status_code, 200)
        # Proveedor NO tiene acceso a API interna
        self.assertEqual(prov1_client.get("/wire/api/orders").status_code, 401)
        # Proveedor 2 NO puede ver órdenes del Proveedor 1
        prov2_client = self.app.test_client()
        self.assertEqual(prov2_client.post("/wire/portal/login", json={"username": "prov2_tech", "password": "Vendor123!"}).status_code, 200)
        self.assertEqual(prov2_client.get(f"/wire/portal/api/orders/{inst_id}").status_code, 404)

        # Proveedor 1 acepta instalación
        self.assertEqual(prov1_client.post(f"/wire/portal/api/orders/{inst_id}/accept", json={"scheduled_date": "2026-12-29T10:00"}).status_code, 200)
        # Proveedor 1 NO puede cerrar definitivamente
        self.assertEqual(prov1_client.post(f"/wire/portal/api/orders/{inst_id}/status", json={"status": "Cerrado"}).status_code, 403)
        # Proveedor 1 NO puede enviar a validación sin evidencias obligatorias
        r_block = prov1_client.post(f"/wire/portal/api/orders/{inst_id}/status", json={"status": "En validación"})
        self.assertEqual(r_block.status_code, 400)
        self.assertTrue(len(r_block.get_json().get("missing", [])) > 0)

        # Registrar ejecución técnica + subir evidencia v1 y v2 (conserva v1!)
        self.assertEqual(
            prov1_client.post(
                f"/wire/portal/api/orders/{inst_id}/execution",
                json={
                    "actual_points_installed": 4,
                    "installed_points_ids": "P-01, P-02, P-03, P-04",
                    "execution_description": "Tendido Cat6A certificado Fluke",
                    "responsible_technician": "Carlos Méndez",
                },
            ).status_code,
            200,
        )
        png = make_test_png_bytes()
        r_f1 = prov1_client.post(
            f"/wire/portal/api/orders/{inst_id}/files",
            data={"category": "EVIDENCE_INSTALLED", "file": (BytesIO(png), "puntos.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_f1.status_code, 201)
        f1_id = r_f1.get_json()["id"]
        r_f2 = prov1_client.post(
            f"/wire/portal/api/orders/{inst_id}/files",
            data={"category": "EVIDENCE_INSTALLED", "file": (BytesIO(png), "puntos.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_f2.status_code, 201)
        self.assertEqual(r_f2.get_json()["version_number"], 2)

        # Protección de archivos: sin auth -> 403, prov2 -> 403, prov1 -> 200
        anon_client = self.app.test_client()
        self.assertEqual(anon_client.get(f"/wire/api/files/{f1_id}").status_code, 403)
        self.assertEqual(prov2_client.get(f"/wire/portal/api/files/{f1_id}").status_code, 403)
        self.assertEqual(prov1_client.get(f"/wire/portal/api/files/{f1_id}").status_code, 200)

        # Ahora sí permite enviar a validación
        self.assertEqual(prov1_client.post(f"/wire/portal/api/orders/{inst_id}/status", json={"status": "En validación"}).status_code, 200)

        # 9. Validación de Telecomunicaciones: devolver exige motivo obligatorio
        self.assertEqual(admin_client.post(f"/wire/api/orders/{inst_id}/validate", json={"action": "RETURN_CORRECTION", "reason": ""}).status_code, 400)
        self.assertEqual(admin_client.post(f"/wire/api/orders/{inst_id}/validate", json={"action": "RETURN_CORRECTION", "reason": "Etiquetar faceplate P-04"}).status_code, 200)
        self.assertEqual(prov1_client.post(f"/wire/portal/api/orders/{inst_id}/status", json={"status": "En validación"}).status_code, 200)

        # Pausar y reanudar SLA en reparación
        self.assertEqual(admin_client.post(f"/wire/api/orders/{rep_id}/sla/pause", json={"reason": ""}).status_code, 400)
        self.assertEqual(admin_client.post(f"/wire/api/orders/{rep_id}/sla/pause", json={"reason": "Esperando acceso a habitación ocupada"}).status_code, 200)
        self.assertEqual(admin_client.post(f"/wire/api/orders/{rep_id}/sla/resume").status_code, 200)

        # Aprobar y cerrar definitivamente instalación -> genera PDF corporativo
        r_close = admin_client.post(f"/wire/api/orders/{inst_id}/validate", json={"action": "APPROVE_CLOSE", "reason": "Certificación validada OK"})
        self.assertEqual(r_close.status_code, 200, r_close.get_data(as_text=True))
        closed_ord = r_close.get_json()["order"]
        self.assertEqual(closed_ord["status"], "Cerrado")
        self.assertIsNotNone(closed_ord["closure_pdf_file_id"])

        # Descargar PDF y exportar reportes Excel/PDF
        r_pdf = admin_client.get(f"/wire/api/orders/{inst_id}/pdf")
        self.assertEqual(r_pdf.status_code, 200)
        self.assertTrue(r_pdf.data.startswith(b"%PDF"))

        r_xlsx = admin_client.get("/wire/api/reports/export?format=xlsx")
        self.assertEqual(r_xlsx.status_code, 200)
        r_rpdf = admin_client.get("/wire/api/reports/export?format=pdf")
        self.assertEqual(r_rpdf.status_code, 200)
        self.assertTrue(r_rpdf.data.startswith(b"%PDF"))

        # 10. Procesamiento de correo entrante + anti-duplicados
        r_em1 = admin_client.post(
            "/wire/api/settings/inbound-simulate",
            json={
                "message_id": "<test-msg-001@theexcellencecollection.com>",
                "sender": "gerente@theexcellencecollection.com",
                "subject": "Solicitud de reparación urgente XPC",
                "body": "Necesitamos reparación de cable cortado en recepción XPC prioridad 5.",
            },
        )
        self.assertEqual(r_em1.status_code, 201)
        r_em_dup = admin_client.post(
            "/wire/api/settings/inbound-simulate",
            json={
                "message_id": "<test-msg-001@theexcellencecollection.com>",
                "sender": "gerente@theexcellencecollection.com",
                "subject": "Solicitud de reparación urgente XPC",
                "body": "Necesitamos reparación de cable cortado en recepción XPC prioridad 5.",
            },
        )
        self.assertEqual(r_em_dup.get_json()["status"], "DUPLICATE")

        # 11. Auditoría y Dashboard
        r_dash = admin_client.get("/wire/api/dashboard")
        self.assertEqual(r_dash.status_code, 200)
        self.assertGreaterEqual(r_dash.get_json()["kpis"]["closed_orders"], 1)
        r_aud = admin_client.get("/wire/api/audit")
        self.assertEqual(r_aud.status_code, 200)
        self.assertGreaterEqual(len(r_aud.get_json()), 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
