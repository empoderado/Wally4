import unittest
from datetime import date
import pandas as pd
from modules import diagnostico_tienda


class TestDiagnosticoTienda(unittest.TestCase):
    def test_calculate_store_health_score_optimo(self):
        mock_data = {
            "sales": pd.DataFrame([{"VentaNetaQ": 100000, "Unidades": 500, "Facturas": 200, "MargenConIVA": 40000}]),
            "sales_prev": 80000.0,
            "daily": pd.DataFrame(),
            "lines": pd.DataFrame(),
            "advisors": pd.DataFrame(),
            "inventory": pd.DataFrame([{"StockDisponible": 1000, "StockFisico": 1000, "StockAntiguo90Dias": 100}]),
            "top_stock": pd.DataFrame(),
            "crm": pd.DataFrame([{"TotalClientes": 500, "ClientesActivos": 300, "ClientesEnRiesgo": 50, "ClientesInactivos": 150}]),
            "num_days": 30,
        }
        score, badge, color, msg = diagnostico_tienda._calculate_store_health_score(mock_data)
        self.assertGreaterEqual(score, 80)
        self.assertIn("ÓPTIMA", badge)

    def test_calculate_store_health_score_critico(self):
        mock_data = {
            "sales": pd.DataFrame([{"VentaNetaQ": 30000, "Unidades": 100, "Facturas": 100, "MargenConIVA": 5000}]),
            "sales_prev": 60000.0,
            "daily": pd.DataFrame(),
            "lines": pd.DataFrame(),
            "advisors": pd.DataFrame(),
            "inventory": pd.DataFrame([{"StockDisponible": 2000, "StockFisico": 2000, "StockAntiguo90Dias": 1200}]),
            "top_stock": pd.DataFrame(),
            "crm": pd.DataFrame([{"TotalClientes": 500, "ClientesActivos": 50, "ClientesEnRiesgo": 250, "ClientesInactivos": 200}]),
            "num_days": 30,
        }
        score, badge, color, msg = diagnostico_tienda._calculate_store_health_score(mock_data)
        self.assertLess(score, 60)
        self.assertIn("CRÍTICA", badge)


if __name__ == "__main__":
    unittest.main()
