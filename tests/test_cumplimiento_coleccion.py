from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

import pandas as pd
from modules import cumplimiento_coleccion
from services.local_store import init_store
from app import ROLE_PAGES


class TestCumplimientoColeccion(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_sqlite_path = os.environ.get("WALLY_AGENT_SQLITE_PATH")
        os.environ["WALLY_AGENT_SQLITE_PATH"] = str(Path(self.temp_dir.name) / "test_cumplimiento.sqlite")
        os.environ["USE_MOCK_DATA"] = "yes"
        os.environ["APP_ENV"] = "development"
        init_store()

    def tearDown(self) -> None:
        if self.previous_sqlite_path is None:
            os.environ.pop("WALLY_AGENT_SQLITE_PATH", None)
        else:
            os.environ["WALLY_AGENT_SQLITE_PATH"] = self.previous_sqlite_path
        self.temp_dir.cleanup()

    def test_calculate_fulfillment_metrics_basic(self) -> None:
        df = pd.DataFrame([
            {
                "Coleccion": "VERANO 2026",
                "UnidadesPedido": 1000,
                "UnidadesEmbarcadas": 800,
                "UnidadesIngresadas": 600,
            }
        ])
        res = cumplimiento_coleccion._calculate_fulfillment_metrics(df)
        self.assertEqual(res.loc[0, "PorcEmbarcado"], 80.0)
        self.assertEqual(res.loc[0, "PorcIngresado"], 60.0)
        self.assertEqual(res.loc[0, "PendienteLiberar"], 200)
        self.assertEqual(res.loc[0, "EnTransitoPendiente"], 200)
        self.assertEqual(res.loc[0, "Sobreembarque"], 0)
        self.assertEqual(res.loc[0, "Sobreentrada"], 0)

    def test_overdelivery_rule_max_100_percent(self) -> None:
        """Verifica que sobreentregas no eleven el % sobre 100% (Sección 10.1)."""
        df = pd.DataFrame([
            {
                "Coleccion": "OTOÑO 2026",
                "UnidadesPedido": 100,
                "UnidadesEmbarcadas": 120, # Sobreembarque = 20
                "UnidadesIngresadas": 110, # Sobreentrada = 10
            }
        ])
        res = cumplimiento_coleccion._calculate_fulfillment_metrics(df)
        self.assertEqual(res.loc[0, "PorcEmbarcado"], 100.0)
        self.assertEqual(res.loc[0, "PorcIngresado"], 100.0)
        self.assertEqual(res.loc[0, "Sobreembarque"], 20)
        self.assertEqual(res.loc[0, "Sobreentrada"], 0)

    def test_role_pages_has_cumplimiento(self) -> None:
        self.assertIn("Cumplimiento de Pedidos", ROLE_PAGES["SuperAdministrador"])
        self.assertIn("Cumplimiento de Pedidos", ROLE_PAGES["Propietario"])
        self.assertNotIn("Cumplimiento de Pedidos", ROLE_PAGES["Encargado Tienda"])

    def test_mock_data_structure(self) -> None:
        data = cumplimiento_coleccion._get_mock_orders_data()
        self.assertFalse(data.empty)
        self.assertIn("PorcEmbarcado", data.columns)
        self.assertIn("PorcIngresado", data.columns)
        self.assertIn("EstadoFulfillment", data.columns)

    def test_save_initial_order_returns_diagnostic_dict(self) -> None:
        df_order = pd.DataFrame([
            {"IdAgrupadorColeccion": 86, "Coleccion": "COL 26-03", "idSucursal": 2, "Sucursal": "OAKLAND", "Referencia": "S0134A", "Total": 10},
            {"IdAgrupadorColeccion": 86, "Coleccion": "COL 26-03", "idSucursal": 3, "Sucursal": "PRADERA", "Referencia": "S0135A", "Total": 15},
        ])
        diag = cumplimiento_coleccion._save_initial_order("COL 26-03", "PED-TEST-DIAG-01", "STF GROUP S.A.", df_order)
        self.assertIsInstance(diag, dict)
        self.assertTrue(diag["success"])
        self.assertEqual(diag["total_filas_guardadas"], 2)
        self.assertEqual(diag["total_unidades"], 25)
        self.assertEqual(diag["total_sucursales"], 2)
        self.assertEqual(diag["incidencias_count"], 0)

    def test_save_shipment_order_returns_diagnostic_dict(self) -> None:
        df_order = pd.DataFrame([
            {"IdAgrupadorColeccion": 86, "Coleccion": "COL 26-03", "idSucursal": 2, "Sucursal": "OAKLAND", "Referencia": "S0134A", "Total": 10},
        ])
        cumplimiento_coleccion._save_initial_order("COL 26-03", "PED-TEST-EMB-01", "STF GROUP S.A.", df_order)

        df_emb = pd.DataFrame([
            {"Coleccion": "COL 26-03", "idSucursal": 2, "Sucursal": "OAKLAND", "Referencia": "S0134A", "Total": 8},
        ])
        diag = cumplimiento_coleccion._save_shipment_order("PED-TEST-EMB-01", "LIB-TEST-01", df_emb)
        self.assertIsInstance(diag, dict)
        self.assertTrue(diag["success"])
        self.assertEqual(diag["total_filas_guardadas"], 1)
        self.assertEqual(diag["total_unidades"], 8)
        self.assertIn("OAKLAND", diag["lista_sucursales"])

    def test_validate_upload_excel_store_aliases_and_headers(self) -> None:
        # Test file with title in row 0, followed by header with synonyms and accented aliases
        raw_data = [
            ["REPORTE EMBARQUE OCTUBRE", None, None],
            ["Estilo", "Tienda", "Cant"],
            ["S029251", "NARANJO", 10],
            ["S0429", "PARQUE LAS AMÉRICAS", "5.0"],
            ["S0457", "PRADERA CONCEPCIÓN", 8],
        ]
        df_raw = pd.DataFrame(raw_data[1:], columns=raw_data[0])
        val = cumplimiento_coleccion.validate_upload_excel(df_raw, is_shipment=True)
        self.assertTrue(val["es_valido"])
        self.assertEqual(val["total_filas_validas"], 3)
        self.assertEqual(val["total_unidades"], 23)
        self.assertIn("NARANJOS", val["lista_sucursales"])
        self.assertIn("PARQUE LAS AMERICAS", val["lista_sucursales"])
        self.assertIn("PRADERA CONCEPCION", val["lista_sucursales"])

    def test_shipment_upload_idempotency(self) -> None:
        df_order = pd.DataFrame([
            {"IdAgrupadorColeccion": 86, "Coleccion": "COL 26-03", "idSucursal": 2, "Sucursal": "OAKLAND", "Referencia": "S0134A", "Total": 20},
        ])
        cumplimiento_coleccion._save_initial_order("COL 26-03", "PED-TEST-IDEM-01", "STF GROUP S.A.", df_order)

        df_emb = pd.DataFrame([
            {"Coleccion": "COL 26-03", "idSucursal": 2, "Sucursal": "OAKLAND", "Referencia": "S0134A", "Total": 10},
        ])
        diag1 = cumplimiento_coleccion._save_shipment_order("LIB-IDEM-01", df_emb)
        self.assertEqual(diag1["total_unidades"], 10)

    def test_ddp_discounts_transit_immediately(self) -> None:
        # Ref 1: 10 liberadas, 10 ingresadas por DDP -> Transito 0
        # Ref 2: 10 liberadas, 6 ingresadas por DDP -> Transito 4
        # Ref 3: 0 liberadas, 5 ingresadas DDP directo -> Transito 0
        df = pd.DataFrame([
            {"ReferenciaSTF": "REF1", "UnidadesPedido": 10, "UnidadesEmbarcadasManual": 10, "UnidadesEmbarcadas": 10, "UnidadesIngresadas": 10},
            {"ReferenciaSTF": "REF2", "UnidadesPedido": 10, "UnidadesEmbarcadasManual": 10, "UnidadesEmbarcadas": 10, "UnidadesIngresadas": 6},
            {"ReferenciaSTF": "REF3", "UnidadesPedido": 10, "UnidadesEmbarcadasManual": 0, "UnidadesEmbarcadas": 5, "UnidadesIngresadas": 5},
        ])
        res = cumplimiento_coleccion._calculate_fulfillment_metrics(df)
        self.assertEqual(res.loc[0, "EnTransitoPendiente"], 0)
        self.assertEqual(res.loc[1, "EnTransitoPendiente"], 4)
        self.assertEqual(res.loc[2, "EnTransitoPendiente"], 0)


if __name__ == "__main__":
    unittest.main()
