"""
Suite integral de pruebas funcionales para TEC-PURCHASES:
- Los 16 escenarios funcionales obligatorios.
- Gestión multi-hotel (HOTEL + AÑO + MES) y aislamiento estricto por propiedad.
- Exportación Excel con formato oficial de referencia, logo dinámico proporcional
  por hotel, banda vertical del mes, enlaces CLICK REFERENCIA, nombre exacto
  TEC-PURCHASES_NOMBRE-HOTEL_MES_AÑO.xlsx y ausencia total de la leyenda roja.
- Asignación manual de hotel a registros históricos sin hotel y carga de logo.
- No-regresión de rutas TEC-INVENTORY, TEC-RADIOS y TEC-WIRE.
"""
import base64
from datetime import datetime
from io import BytesIO
import json
import os
import shutil
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

from openpyxl import load_workbook
from PIL import Image as PILImage

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

TZ_RD = ZoneInfo("America/Santo_Domingo")


def make_test_png_bytes(size=(80, 80), color=(37, 99, 235)):
    buf = BytesIO()
    img = PILImage.new("RGB", size, color=color)
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_logo_data_url(size=(400, 100), color=(180, 140, 90)):
    raw = make_test_png_bytes(size=size, color=color)
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


class TecPurchasesFunctionalTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="tec_purchases_mh_test_")
        cls.test_db = os.path.join(cls.tmpdir, "test_inventory.db")
        cls.test_photos = os.path.join(cls.tmpdir, "photos")
        cls.test_exports = os.path.join(cls.tmpdir, "exports")
        os.makedirs(cls.test_photos, exist_ok=True)
        os.makedirs(cls.test_exports, exist_ok=True)

        os.environ["DATABASE_URI"] = "sqlite:///" + cls.test_db

        import app as main_app
        import purchases.context as tp_ctx
        import purchases.routes_api as tp_api
        import purchases.services.excel_service as tp_excel
        from purchases.migrations import ensure_purchases_tables
        from purchases.models import TpUserHotelAccess

        cls.main_app = main_app
        cls.app = main_app.app
        cls.db = main_app.db
        cls.User = main_app.User
        cls.Hotel = main_app.Hotel

        cls.app.config["TESTING"] = True
        tp_ctx.photos_dir = cls.test_photos
        tp_ctx.exports_dir = cls.test_exports
        tp_api.photos_dir = cls.test_photos
        tp_excel.exports_dir = cls.test_exports

        with cls.app.app_context():
            cls.db.create_all()
            ensure_purchases_tables()

            # Crear 3 propiedades de prueba con logos distintos (proporción 4:1 vs 2:1)
            h_carmen = cls.Hotel(
                name="Excellence El Carmen",
                sigla="XEC",
                logo=make_logo_data_url(size=(400, 100), color=(200, 155, 100)),
            )
            h_oyster = cls.Hotel(
                name="Excellence Oyster Bay",
                sigla="EOB",
                logo=make_logo_data_url(size=(240, 120), color=(30, 100, 180)),
            )
            h_laurel = cls.Hotel(
                name="Excellence El Laurel",
                sigla="EEL",
                logo="",  # Sin logo inicial para probar carga dinámica en Configuración
            )
            cls.db.session.add_all([h_carmen, h_oyster, h_laurel])
            cls.db.session.flush()
            cls.h_carmen_id = h_carmen.id
            cls.h_oyster_id = h_oyster.id
            cls.h_laurel_id = h_laurel.id

            admin = cls.User(username="tp_admin", role="Admin")
            admin.set_password("Admin123!")

            std_user1 = cls.User(
                username="tp_user_carmen",
                role="Personalizado",
                permissions=json.dumps(["tec-purchases", "tec-purchases:role:standard"]),
            )
            std_user1.set_password("User123!")

            std_user2 = cls.User(
                username="tp_user_oyster",
                role="Personalizado",
                permissions=json.dumps(["tec-purchases", "tec-purchases:role:standard"]),
            )
            std_user2.set_password("User123!")

            std_user_carmen2 = cls.User(
                username="tp_user_carmen2",
                role="Personalizado",
                permissions=json.dumps(["tec-purchases", "tec-purchases:role:standard"]),
            )
            std_user_carmen2.set_password("User123!")

            no_access = cls.User(
                username="only_radios",
                role="Personalizado",
                permissions=json.dumps(["tec-radios"]),
            )
            no_access.set_password("Radio123!")

            cls.db.session.add_all([admin, std_user1, std_user2, std_user_carmen2, no_access])
            cls.db.session.flush()

            # Asignar propiedades a cada usuario estándar
            cls.db.session.add_all([
                TpUserHotelAccess(user_id=std_user1.id, hotel_id=h_carmen.id, is_default=True),
                TpUserHotelAccess(user_id=std_user_carmen2.id, hotel_id=h_carmen.id, is_default=True),
                TpUserHotelAccess(user_id=std_user2.id, hotel_id=h_oyster.id, is_default=True),
            ])
            cls.db.session.commit()

    @classmethod
    def tearDownClass(cls):
        cls.app.config.pop("TP_NOW_OVERRIDE", None)
        with cls.app.app_context():
            cls.db.session.remove()
            cls.db.engine.dispose()
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def _login(self, username, password):
        client = self.app.test_client()
        res = client.post("/api/login", json={"username": username, "password": password})
        self.assertEqual(res.status_code, 200, f"Error login {username}: {res.get_data(as_text=True)}")
        return client

    def _set_now(self, year, month, day, hour=10, minute=0):
        self.app.config["TP_NOW_OVERRIDE"] = datetime(year, month, day, hour, minute, tzinfo=TZ_RD)

    # -------------------------------------------------------------------------
    # PRUEBAS 1, 2, 3 + AISLAMIENTO MULTI-HOTEL (HOTEL + AÑO + MES)
    # -------------------------------------------------------------------------
    def test_01_02_03_multihotel_monthly_isolation_and_previous_year(self):
        carmen_cli = self._login("tp_user_carmen", "User123!")
        oyster_cli = self._login("tp_user_oyster", "User123!")

        # Escenario 3: Histórico Enero 2026 en El Carmen (hotel auto-completado)
        self._set_now(2026, 1, 2)
        r_2026 = carmen_cli.post(
            "/api/purchases/periods/2026/1/items",
            json={
                "quantity_requested": 4,
                "description": "Patch Panel 24 puertos Cat6A (Histórico 2026)",
                "usage": "Rack principal edificio A",
                "reference_url": "https://example.com/patch-panel-24",
                "recommended_provider": "Cecomsa",
            },
        )
        self.assertEqual(r_2026.status_code, 201)
        self.assertEqual(r_2026.get_json()["item"]["hotel_id"], self.h_carmen_id)

        # Escenario 1: Registrar artículos en Enero 2027 para Excellence El Carmen
        self._set_now(2027, 1, 3)
        r_c1 = carmen_cli.post(
            "/api/purchases/periods/2027/1/items",
            data={
                "quantity_requested": "10",
                "description": "Switch PoE 24 Puertos Gigabit",
                "usage": "Expansión red Wi-Fi Lobby",
                "reference_url": "https://store.ui.com/switch-24-poe",
                "observation": "Prioridad alta",
                "recommended_provider": "NETSOL",
                "photo": (BytesIO(make_test_png_bytes()), "switch.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(r_c1.status_code, 201, r_c1.get_data(as_text=True))
        c1_item = r_c1.get_json()["item"]
        self.assertEqual(c1_item["hotel_id"], self.h_carmen_id)
        self.assertEqual(c1_item["hotel_name"], "Excellence El Carmen")
        self.assertEqual(c1_item["requested_by_name"], "tp_user_carmen")
        self.assertTrue(c1_item["has_photo"])
        self.assertEqual(carmen_cli.get(c1_item["photo_url"]).status_code, 200)
        # Usuario de Oyster Bay NO puede ver la foto de El Carmen
        self.assertEqual(oyster_cli.get(c1_item["photo_url"]).status_code, 403)

        r_c2 = carmen_cli.post(
            "/api/purchases/periods/2027/1/items",
            json={
                "quantity_requested": 8,
                "description": "Access Point Wi-Fi 6 Interior",
                "usage": "Habitaciones bloque C",
                "reference_url": "https://store.ui.com/u6-pro",
                "recommended_provider": "ESTEL",
            },
        )
        self.assertEqual(r_c2.status_code, 201)

        # Registrar artículo en el MISMO MES (Enero 2027) pero para Excellence Oyster Bay
        r_o1 = oyster_cli.post(
            "/api/purchases/periods/2027/1/items",
            json={
                "quantity_requested": 12,
                "description": "Teléfono IP Habitaciones Oyster Bay",
                "usage": "Reemplazo bloque playa",
                "reference_url": "https://example.com/ip-phone",
                "recommended_provider": "JMQ",
            },
        )
        self.assertEqual(r_o1.status_code, 201)
        self.assertEqual(r_o1.get_json()["item"]["hotel_id"], self.h_oyster_id)

        # Verificar aislamiento estricto entre propiedades:
        # El Carmen no puede consultar ni crear en Oyster Bay
        self.assertEqual(
            carmen_cli.get(f"/api/purchases/periods/2027/1?hotel_id={self.h_oyster_id}").status_code,
            403,
        )
        self.assertEqual(
            carmen_cli.post(
                "/api/purchases/periods/2027/1/items",
                json={"hotel_id": self.h_oyster_id, "quantity_requested": 1, "description": "Intruso", "usage": "No permitido"},
            ).status_code,
            403,
        )

        # Escenario 2: Febrero 2027 en El Carmen
        self._set_now(2027, 2, 2)
        r_feb = carmen_cli.post(
            "/api/purchases/periods/2027/2/items",
            json={
                "quantity_requested": 15,
                "description": "Bobina Cable UTP Cat6 Exterior",
                "usage": "Enlace cámaras perimetrales",
            },
        )
        self.assertEqual(r_feb.status_code, 201)

        # Comprobar que Enero 2027 El Carmen solo tiene sus 2 artículos (ninguno de Oyster Bay ni de Febrero)
        jan_carmen = carmen_cli.get(f"/api/purchases/periods/2027/1?hotel_id={self.h_carmen_id}").get_json()
        descs_carmen = [i["description"] for i in jan_carmen["items"]]
        self.assertEqual(len(descs_carmen), 2)
        self.assertNotIn("Teléfono IP Habitaciones Oyster Bay", descs_carmen)
        self.assertNotIn("Bobina Cable UTP Cat6 Exterior", descs_carmen)

        # Comprobar que Enero 2027 Oyster Bay solo tiene su artículo
        jan_oyster = oyster_cli.get(f"/api/purchases/periods/2027/1?hotel_id={self.h_oyster_id}").get_json()
        self.assertEqual([i["description"] for i in jan_oyster["items"]], ["Teléfono IP Habitaciones Oyster Bay"])

        # Comprobar Febrero 2027 El Carmen
        feb_carmen = carmen_cli.get(f"/api/purchases/periods/2027/2?hotel_id={self.h_carmen_id}").get_json()
        self.assertEqual([i["description"] for i in feb_carmen["items"]], ["Bobina Cable UTP Cat6 Exterior"])

        # Comprobar Enero 2026 (año anterior)
        jan2026 = carmen_cli.get(f"/api/purchases/periods/2026/1?hotel_id={self.h_carmen_id}").get_json()
        self.assertEqual(len(jan2026["items"]), 1)
        self.assertFalse(jan2026["period"]["registration_open"])

    # -------------------------------------------------------------------------
    # PRUEBAS 4 y 5: Día 5 abierto, Día 6 cerrado automáticamente
    # -------------------------------------------------------------------------
    def test_04_05_calendar_day5_open_day6_closed(self):
        carmen_cli = self._login("tp_user_carmen", "User123!")

        self._set_now(2027, 3, 5, 23, 30)
        r_day5 = carmen_cli.post(
            "/api/purchases/periods/2027/3/items",
            json={"quantity_requested": 6, "description": "UPS 1500VA Rackeable", "usage": "Respaldo IDF 2"},
        )
        self.assertEqual(r_day5.status_code, 201)
        self.assertEqual(r_day5.get_json()["item"]["status"], "Pedido abierto")

        self._set_now(2027, 3, 6, 0, 5)
        r_day6 = carmen_cli.post(
            "/api/purchases/periods/2027/3/items",
            json={"quantity_requested": 2, "description": "Intento día 6", "usage": "Rechazado"},
        )
        self.assertEqual(r_day6.status_code, 403)

        mar_data = carmen_cli.get(f"/api/purchases/periods/2027/3?hotel_id={self.h_carmen_id}").get_json()
        self.assertFalse(mar_data["can_add_item"])
        self.assertEqual(mar_data["items"][0]["status"], "Pedido cerrado")

    # -------------------------------------------------------------------------
    # PRUEBAS 6 y 7 + EXCEL CON FORMATO DE REFERENCIA, LOGO DINÁMICO Y SIN LEYENDA ROJA
    # -------------------------------------------------------------------------
    def test_06_07_excel_reference_format_dynamic_logo_and_send(self):
        admin_cli = self._login("tp_admin", "Admin123!")
        carmen_cli = self._login("tp_user_carmen", "User123!")
        oyster_cli = self._login("tp_user_oyster", "User123!")

        self._set_now(2027, 1, 7)

        # 1. Exportar Excellence El Carmen — Enero 2027
        exp_c = admin_cli.post("/api/purchases/periods/2027/1/export", json={"hotel_id": self.h_carmen_id})
        self.assertEqual(exp_c.status_code, 201, exp_c.get_data(as_text=True))
        exp_c_info = exp_c.get_json()["export"]
        self.assertEqual(exp_c_info["filename"], "TEC-PURCHASES_EXCELLENCE-EL-CARMEN_ENERO_2027.xlsx")
        self.assertEqual(exp_c_info["items_count"], 2)

        # Oyster Bay user NO puede descargar la exportación de El Carmen
        self.assertEqual(oyster_cli.get(exp_c_info["download_url"]).status_code, 403)

        dl_c = admin_cli.get(exp_c_info["download_url"])
        self.assertEqual(dl_c.status_code, 200)
        wb_c = load_workbook(BytesIO(dl_c.data))
        ws_c = wb_c.active

        # Verificar encabezados fila 6 exactos
        headers = [ws_c.cell(row=6, column=col).value for col in range(1, 11)]
        self.assertEqual(
            headers,
            [
                "STATUS",
                None,  # Banda vertical del mes
                "CANTIDAD",
                "DESCRIPCIÓN",
                "USO",
                "REFERENCIA",
                "OBSERVACIÓN",
                "PROVEEDOR RECOMENDADO",
                "PROVEEDOR COTIZADO",
                "SOLICITADO POR",
            ],
        )
        # Verificar banda vertical del mes en columna B (E\nN\nE\nR\nO)
        self.assertEqual(ws_c.cell(row=7, column=2).value, "E\nN\nE\nR\nO")
        # Verificar que solo contiene los 2 artículos de El Carmen (ninguno de Oyster Bay)
        c_descs = [ws_c.cell(row=7, column=4).value, ws_c.cell(row=8, column=4).value]
        self.assertIn("Switch PoE 24 Puertos Gigabit", c_descs)
        self.assertIn("Access Point Wi-Fi 6 Interior", c_descs)
        self.assertNotIn("Teléfono IP Habitaciones Oyster Bay", c_descs)
        # Verificar texto CLICK REFERENCIA + hipervínculo clicable
        self.assertEqual(ws_c.cell(row=7, column=6).value, "CLICK REFERENCIA")
        self.assertIsNotNone(ws_c.cell(row=7, column=6).hyperlink)
        # Verificar logo oficial incrustado de El Carmen (relación de aspecto 4:1 -> width/height ~ 4.0)
        self.assertEqual(len(ws_c._images), 1)
        logo_c = ws_c._images[0]
        self.assertAlmostEqual(logo_c.width / logo_c.height, 4.0, delta=0.2)

        # Verificar que NO existe la leyenda del recuadro rojo en ninguna celda
        all_texts = " ".join(
            str(cell.value)
            for row in ws_c.iter_rows(min_row=1, max_row=15, min_col=1, max_col=10)
            for cell in row
            if cell.value
        ).lower()
        for forbidden in ("aplazado para el", "en espera de la aprobacion de direccion", "pospuesto", "llegó a almacén y fue entregado"):
            self.assertNotIn(forbidden, all_texts)

        # 2. Exportar Excellence Oyster Bay — Enero 2027 (logo distinto proporción 2:1, sin datos de El Carmen)
        exp_o = admin_cli.post("/api/purchases/periods/2027/1/export", json={"hotel_id": self.h_oyster_id})
        self.assertEqual(exp_o.status_code, 201)
        exp_o_info = exp_o.get_json()["export"]
        self.assertEqual(exp_o_info["filename"], "TEC-PURCHASES_EXCELLENCE-OYSTER-BAY_ENERO_2027.xlsx")
        self.assertEqual(exp_o_info["items_count"], 1)

        wb_o = load_workbook(BytesIO(admin_cli.get(exp_o_info["download_url"]).data))
        ws_o = wb_o.active
        self.assertEqual(ws_o.cell(row=7, column=4).value, "Teléfono IP Habitaciones Oyster Bay")
        self.assertIsNone(ws_o.cell(row=8, column=4).value)
        self.assertEqual(len(ws_o._images), 1)
        logo_o = ws_o._images[0]
        self.assertAlmostEqual(logo_o.width / logo_o.height, 2.0, delta=0.2)

        # 3. Enviar a Compras solo Excellence El Carmen Enero 2027 (Oyster Bay sigue independiente!)
        send_c = admin_cli.post("/api/purchases/periods/2027/1/send-to-purchasing", json={"hotel_id": self.h_carmen_id})
        self.assertEqual(send_c.status_code, 200)
        self.assertTrue(send_c.get_json()["period"]["is_frozen"])
        # Oyster Bay aún no ha sido enviado a Compras
        oyster_state = admin_cli.get(f"/api/purchases/periods/2027/1?hotel_id={self.h_oyster_id}").get_json()
        self.assertFalse(oyster_state["period"]["is_frozen"])

        # 4. Probar carga de logo oficial para Excellence El Laurel
        up_logo = admin_cli.post(
            f"/api/purchases/hotels/{self.h_laurel_id}/logo",
            data={"logo": (BytesIO(make_test_png_bytes(size=(300, 100), color=(20, 120, 60))), "laurel.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(up_logo.status_code, 200)
        self.assertTrue(up_logo.get_json()["hotel"]["has_logo"])
        self.assertEqual(admin_cli.get(f"/api/purchases/hotels/{self.h_laurel_id}/logo").status_code, 200)

    # -------------------------------------------------------------------------
    # PRUEBAS 8..15: Aprobaciones parciales y Recepciones múltiples
    # -------------------------------------------------------------------------
    def test_08_to_15_approvals_and_multiple_receptions(self):
        admin_cli = self._login("tp_admin", "Admin123!")
        jan_items = admin_cli.get(f"/api/purchases/periods/2027/1?hotel_id={self.h_carmen_id}").get_json()["items"]
        item_10 = next(i for i in jan_items if i["quantity_requested"] == 10)
        item_8 = next(i for i in jan_items if i["quantity_requested"] == 8)

        # Solicitar 10 y aprobar 6 -> 4 no aprobadas
        r_p = admin_cli.post(
            f"/api/purchases/items/{item_10['id']}/approve",
            json={"quoted_provider": "NETSOL Dominicana", "quantity_approved": 6, "approval_date": "2027-01-22", "observation": "Presupuesto"},
        )
        self.assertEqual(r_p.status_code, 200)
        it10 = r_p.get_json()["item"]
        self.assertEqual(it10["quantity_requested"], 10)
        self.assertEqual(it10["quantity_approved"], 6)
        self.assertEqual(it10["quantity_not_approved"], 4)
        self.assertEqual(it10["status"], "Aprobado parcialmente")

        # Aprobar 8 -> 1ra recepción 5 (quedan 3) -> sobre-recepción 4 rechazada -> 2da recepción 3 -> Recibido completo
        self.assertEqual(
            admin_cli.post(
                f"/api/purchases/items/{item_8['id']}/approve",
                json={"quoted_provider": "ESTEL", "quantity_approved": 8, "approval_date": "2027-01-22"},
            ).status_code,
            200,
        )
        r1 = admin_cli.post(
            f"/api/purchases/items/{item_8['id']}/receptions",
            json={"reception_date": "2027-01-26", "received_by": "Carlos", "quantity_received": 5},
        )
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r1.get_json()["item"]["quantity_pending"], 3)
        self.assertEqual(r1.get_json()["item"]["status"], "Recepción parcial")

        # Rechazar exceso
        self.assertEqual(
            admin_cli.post(
                f"/api/purchases/items/{item_8['id']}/receptions",
                json={"reception_date": "2027-01-27", "received_by": "Carlos", "quantity_received": 4},
            ).status_code,
            400,
        )

        # Completar 3 restantes
        r2 = admin_cli.post(
            f"/api/purchases/items/{item_8['id']}/receptions",
            json={"reception_date": "2027-01-28", "received_by": "María", "quantity_received": 3},
        )
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(r2.get_json()["item"]["status"], "Recibido completo")
        self.assertEqual(len(r2.get_json()["item"]["receptions"]), 2)

    # -------------------------------------------------------------------------
    # PRUEBA 16 + ASIGNACIÓN MANUAL DE HISTÓRICO SIN HOTEL + NO REGRESIÓN
    # -------------------------------------------------------------------------
    def test_16_closed_period_unassigned_historical_and_non_regression(self):
        carmen_cli = self._login("tp_user_carmen", "User123!")
        carmen2_cli = self._login("tp_user_carmen2", "User123!")
        admin_cli = self._login("tp_admin", "Admin123!")
        no_access_cli = self._login("only_radios", "Radio123!")

        self.assertEqual(no_access_cli.get("/api/purchases/context").status_code, 403)

        # Período cerrado no modificable por usuario estándar
        self._set_now(2027, 1, 10)
        jan_items = carmen_cli.get(f"/api/purchases/periods/2027/1?hotel_id={self.h_carmen_id}").get_json()["items"]
        self.assertEqual(
            carmen_cli.put(f"/api/purchases/items/{jan_items[0]['id']}", json={"description": "Hack"}).status_code,
            403,
        )

        # Usuario del mismo hotel no puede editar artículo de otro usuario en período abierto
        self._set_now(2027, 4, 2)
        r_apr = carmen_cli.post(
            "/api/purchases/periods/2027/4/items",
            json={"quantity_requested": 3, "description": "Conector RJ45", "usage": "Mantenimiento"},
        )
        self.assertEqual(r_apr.status_code, 201)
        apr_id = r_apr.get_json()["item"]["id"]
        self.assertEqual(carmen2_cli.put(f"/api/purchases/items/{apr_id}", json={"quantity_requested": 9}).status_code, 403)

        # Probar asignación manual de hotel a un registro histórico sin hotel conservando aprobaciones/recepciones
        from purchases.models import TpPeriod, TpItem
        with self.app.app_context():
            p_old = TpPeriod(hotel_id=None, hotel_name="", year=2025, month=11, status="closed_registration")
            self.db.session.add(p_old)
            self.db.session.flush()
            it_old = TpItem(
                period_id=p_old.id,
                hotel_id=None,
                hotel_name="",
                year=2025,
                month=11,
                item_code="TP-2025-11-9999",
                quantity_requested=5,
                description="Artículo histórico sin hotel",
                usage="Registro antiguo",
                requested_by_name="historico",
                status="Pedido cerrado",
            )
            self.db.session.add(it_old)
            self.db.session.commit()
            old_id = it_old.id

        unassigned = admin_cli.get("/api/purchases/items/unassigned-hotel").get_json()["items"]
        self.assertTrue(any(x["id"] == old_id for x in unassigned))

        assign_res = admin_cli.post(
            f"/api/purchases/items/{old_id}/assign-hotel",
            json={"hotel_id": self.h_laurel_id},
        )
        self.assertEqual(assign_res.status_code, 200)
        self.assertEqual(assign_res.get_json()["item"]["hotel_id"], self.h_laurel_id)
        self.assertEqual(assign_res.get_json()["item"]["hotel_name"], "Excellence El Laurel")

        # No-regresión de rutas TEC
        for route in ("/dashboard", "/inventario", "/radios", "/wire/dashboard", "/purchases/monthly", "/purchases/dashboard", "/purchases/approvals", "/purchases/receptions", "/purchases/history", "/purchases/settings"):
            self.assertEqual(admin_cli.get(route).status_code, 200, f"Fallo en {route}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
