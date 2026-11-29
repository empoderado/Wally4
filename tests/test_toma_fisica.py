import os
import tempfile
import unittest
from pathlib import Path
import pandas as pd
from unittest.mock import patch

from services import toma_fisica, exports
from services.env import load_app_env
from services.local_store import init_store


class TestTomaFisica(unittest.TestCase):
    def setUp(self):
        load_app_env()
        self._tmpdir = tempfile.TemporaryDirectory()
        self._tmp_db = str(Path(self._tmpdir.name) / "test_toma_fisica.sqlite")
        self._env_patch = patch.dict(os.environ, {"WALLY_AGENT_SQLITE_PATH": self._tmp_db})
        self._env_patch.start()
        init_store()

    def tearDown(self):
        self._env_patch.stop()
        self._tmpdir.cleanup()

    def test_toma_fisica_session_lifecycle(self):
        # 1. Crear sesión
        id_sesion = toma_fisica.create_session(
            sucursal="MAJADAS",
            auditor_principal="Juan Auditor",
            testigo="Pedro Testigo",
            fecha_auditoria="2026-09-02",
            notas="Prueba de toma física",
        )
        self.assertTrue(id_sesion.startswith("AUD-MAJADA"))

        # 2. Verificar encabezado
        header = toma_fisica.get_session_header(id_sesion)
        self.assertIsNotNone(header)
        self.assertEqual(header["sucursal"], "MAJADAS")
        self.assertEqual(header["auditor_principal"], "Juan Auditor")
        self.assertEqual(header["testigo"], "Pedro Testigo")
        self.assertEqual(header["estado"], "EN_PROCESO")
        self.assertIsNone(header["hora_cierre"])

        # 3. Finalizar sesión
        finished = toma_fisica.finish_session(id_sesion, notas="Concluida exitosamente")
        self.assertTrue(finished)

        header_fin = toma_fisica.get_session_header(id_sesion)
        self.assertEqual(header_fin["estado"], "FINALIZADA")
        self.assertIsNotNone(header_fin["hora_cierre"])

    def test_toma_fisica_multiterminal_scanning(self):
        id_sesion = toma_fisica.create_session(
            sucursal="MAJADAS",
            auditor_principal="Maria Auditora",
            testigo="Carlos Testigo",
        )

        # Dispositivo 1 (Escáner de Código de Barras)
        scan1 = toma_fisica.record_scan(
            id_sesion=id_sesion,
            dispositivo_id="Laptop-01",
            cod_barras="7701234567890",
            cantidad=2,
            ref_override="REF001",
            talla_override="M",
            color_override="NEGRO",
        )
        self.assertEqual(scan1["metodo"], "ESCANER")
        self.assertEqual(scan1["cantidad"], 2)

        # Dispositivo 2 (Escáner del mismo producto en otra laptop)
        scan2 = toma_fisica.record_scan(
            id_sesion=id_sesion,
            dispositivo_id="Laptop-02",
            cod_barras="7701234567890",
            cantidad=3,
            ref_override="REF001",
            talla_override="M",
            color_override="NEGRO",
        )
        self.assertEqual(scan2["cantidad"], 3)

        # Dispositivo 2 (Ingreso Manual sin código de barras)
        manual1 = toma_fisica.record_manual_entry(
            id_sesion=id_sesion,
            dispositivo_id="Laptop-02",
            referencia="REF002",
            talla="S",
            color="BLANCO",
            cantidad=1,
        )
        self.assertEqual(manual1["metodo"], "MANUAL")

        # Verificar historial completo
        scans_df = toma_fisica.get_session_scans(id_sesion)
        self.assertEqual(len(scans_df), 3)

    def test_toma_fisica_comparison_and_adjustments(self):
        id_sesion = toma_fisica.create_session(
            sucursal="MAJADAS",
            auditor_principal="Auditor Test",
            testigo="Testigo Test",
        )

        # Simular lecturas
        toma_fisica.record_scan(
            id_sesion=id_sesion,
            dispositivo_id="Laptop-01",
            cod_barras="11111",
            cantidad=5,
            ref_override="CAMISA01",
            talla_override="M",
            color_override="AZUL",
        )
        toma_fisica.record_manual_entry(
            id_sesion=id_sesion,
            dispositivo_id="Laptop-02",
            referencia="PANTALON01",
            talla="32",
            color="NEGRO",
            cantidad=2,
        )

        mock_theoretical = pd.DataFrame([
            {"Referencia": "CAMISA01", "Talla": "M", "Color": "AZUL", "CodBarras": "11111", "ExistenciaTeorica": 3},
            {"Referencia": "PANTALON01", "Talla": "32", "Color": "NEGRO", "CodBarras": "22222", "ExistenciaTeorica": 4},
        ])

        with patch("services.toma_fisica.get_theoretical_stock", return_value=mock_theoretical):
            df_comp, metricas = toma_fisica.calculate_inventory_comparison(id_sesion)

            self.assertEqual(metricas["total_fisico"], 7)
            self.assertEqual(metricas["total_teorico"], 7)
            self.assertEqual(metricas["total_sobrantes"], 2)
            self.assertEqual(metricas["total_faltantes"], 2)

            doc_sob, doc_fal = toma_fisica.generate_adjustment_documents(id_sesion)
            self.assertEqual(len(doc_sob), 1)
            self.assertEqual(doc_sob.iloc[0]["CantidadAjuste"], 2)
            self.assertEqual(doc_sob.iloc[0]["TipoMovimiento"], "ENTRADA_AJUSTE_SOBRANTE")

            self.assertEqual(len(doc_fal), 1)
            self.assertEqual(doc_fal.iloc[0]["CantidadAjuste"], 2)
            self.assertEqual(doc_fal.iloc[0]["TipoMovimiento"], "SALIDA_AJUSTE_FALTANTE")

    def test_toma_fisica_parcial_vs_completa(self):
        id_comp = toma_fisica.create_session(
            sucursal="MAJADAS",
            auditor_principal="Auditor Full",
            testigo="Testigo Full",
            tipo_inventario="COMPLETA",
        )
        toma_fisica.record_scan(
            id_sesion=id_comp,
            dispositivo_id="Laptop-01",
            cod_barras="11111",
            cantidad=5,
            ref_override="CAMISA01",
            talla_override="M",
            color_override="AZUL",
        )

        id_parc = toma_fisica.create_session(
            sucursal="MAJADAS",
            auditor_principal="Auditor Part",
            testigo="Testigo Part",
            tipo_inventario="PARCIAL",
        )
        toma_fisica.record_scan(
            id_sesion=id_parc,
            dispositivo_id="Laptop-01",
            cod_barras="11111",
            cantidad=5,
            ref_override="CAMISA01",
            talla_override="M",
            color_override="AZUL",
        )

        mock_theoretical = pd.DataFrame([
            {"Referencia": "CAMISA01", "Talla": "M", "Color": "AZUL", "CodBarras": "11111", "ExistenciaTeorica": 5},
            {"Referencia": "UNSCAN_REF", "Talla": "L", "Color": "ROJO", "CodBarras": "99999", "ExistenciaTeorica": 10},
        ])

        with patch("services.toma_fisica.get_theoretical_stock", return_value=mock_theoretical):
            df_c, met_c = toma_fisica.calculate_inventory_comparison(id_comp)
            df_p, met_p = toma_fisica.calculate_inventory_comparison(id_parc)

            self.assertEqual(met_c["total_items"], 2)
            self.assertEqual(met_c["total_faltantes"], 10)

            self.assertEqual(met_p["total_items"], 1)
            self.assertEqual(met_p["total_faltantes"], 0)

    def test_toma_fisica_export_generators(self):
        id_sesion = toma_fisica.create_session(
            sucursal="MAJADAS",
            auditor_principal="Auditor Export",
            testigo="Testigo Export",
        )

        toma_fisica.record_manual_entry(
            id_sesion=id_sesion,
            dispositivo_id="Laptop-01",
            referencia="BLUSA01",
            talla="S",
            color="ROJO",
            cantidad=4,
        )

        excel_tf = exports.export_toma_fisica_excel(id_sesion)
        self.assertIsInstance(excel_tf, bytes)
        self.assertGreater(len(excel_tf), 0)

        pdf_tf = exports.export_toma_fisica_pdf(id_sesion)
        self.assertIsInstance(pdf_tf, bytes)
        self.assertTrue(pdf_tf.startswith(b"%PDF"))

        excel_da = exports.export_documentos_ajuste_excel(id_sesion)
        self.assertIsInstance(excel_da, bytes)
        self.assertGreater(len(excel_da), 0)

        pdf_da = exports.export_documentos_ajuste_pdf(id_sesion)
        self.assertIsInstance(pdf_da, bytes)
        self.assertTrue(pdf_da.startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
