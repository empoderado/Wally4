from __future__ import annotations

import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

from services.branches import normalize_branch
from services.env import load_app_env
from services.local_store import init_store
from services import traffic_service
from services.traffic_service import (
    save_camera_mapping,
    get_camera_mappings,
    delete_camera_mapping,
    sync_traffic_data,
    get_traffic_summary,
    get_conversion_rate_report,
)


class TestTrafficService(unittest.TestCase):

    def setUp(self):
        load_app_env()
        self._tmpdir = tempfile.TemporaryDirectory()
        self._tmp_db = str(Path(self._tmpdir.name) / "test_traffic.sqlite")
        self._env_patch = patch.dict(os.environ, {"WALLY_AGENT_SQLITE_PATH": self._tmp_db})
        self._env_patch.start()
        # Evitar escribir en SQL Server DrelerBD real durante pruebas unitarias
        self._dreler_patch = patch(
            "services.db.get_dreler_db_connection",
            side_effect=RuntimeError("DrelerBD disabled in unit tests"),
        )
        self._dreler_patch.start()
        init_store()

    def tearDown(self):
        if traffic_service._TRAFFIC_SCHEDULER is not None:
            try:
                if traffic_service._TRAFFIC_SCHEDULER.running:
                    traffic_service._TRAFFIC_SCHEDULER.shutdown(wait=False)
            except Exception:
                pass
            traffic_service._TRAFFIC_SCHEDULER = None
        self._dreler_patch.stop()
        self._env_patch.stop()
        self._tmpdir.cleanup()

    def test_via_majadas_branch_normalization(self):
        self.assertEqual(normalize_branch("VIA MAJADAS"), "MAJADAS")
        self.assertEqual(normalize_branch("VÍA MAJADAS"), "MAJADAS")

    def test_camera_mapping_crud(self):
        device_sn = "TEST-SN-999"
        store_name = "Oakland Mall Entrada Principal"
        branch = "OAKLAND"

        # Guardar mapeo
        save_camera_mapping(device_sn, store_name, branch)
        df_map = get_camera_mappings()
        self.assertFalse(df_map.empty)
        mapped_sns = df_map["Número de Serie (SN)"].tolist()
        self.assertIn(device_sn, mapped_sns)

        # Eliminar mapeo
        deleted = delete_camera_mapping(device_sn)
        self.assertTrue(deleted)

    def test_traffic_sync_and_summary(self):
        from services.traffic_service import save_traffic_records
        today_str = date.today().strftime("%Y-%m-%d")
        save_camera_mapping("TEST-SN-001", "Oakland ULUCU", "OAKLAND")

        mock_client = MagicMock()
        mock_client.is_configured = True
        mock_client.get_all_customer_list.return_value = [
            {
                "id": "det-1",
                "device_sn": "TEST-SN-001",
                "group_name": "Oakland",
                "arrive_time": f"{today_str} 10:15:00",
                "sex": "0",
            },
            {
                "id": "det-2",
                "device_sn": "TEST-SN-001",
                "group_name": "Oakland",
                "arrive_time": f"{today_str} 10:25:00",
                "sex": "1",
            },
        ]

        # Ejecutar sincronización con cliente simulado (sin golpear API real)
        res = sync_traffic_data(today_str, today_str, client=mock_client)
        self.assertTrue(res["success"])

        # Guardar registro de prueba para la fecha
        save_traffic_records([
            {"device_sn": "TEST-SN-001", "sucursal": "OAKLAND", "fecha": today_str, "hora": 10, "entradas": 100, "hombres": 40, "mujeres": 60}
        ])

        # Consultar resumen de tráfico
        df_summary = get_traffic_summary(today_str, today_str, sucursales=["OAKLAND"])
        self.assertFalse(df_summary.empty)
        self.assertIn("Entradas", df_summary.columns)

        # Consultar reporte de conversión
        df_conv = get_conversion_rate_report(today_str, today_str)
        self.assertFalse(df_conv.empty)
        self.assertIn("Tasa Conversión (%)", df_conv.columns)

    def test_scheduler_and_sync_log(self):
        from services.traffic_service import (
            log_sync_execution,
            get_sync_history,
            init_traffic_scheduler_5min,
            is_scheduler_running,
        )
        
        # Probar log de auditoría
        log_sync_execution(
            tipo_sync="TEST_RUN",
            fecha_inicio="2026-09-11",
            fecha_fin="2026-09-11",
            registros_procesados=10,
            estado="EXITOSO",
            detalle_error="Test manual log",
        )
        df_hist = get_sync_history(limit=5)
        self.assertFalse(df_hist.empty)
        self.assertIn("Test manual log", df_hist["Detalle / Mensaje"].tolist())

        # Probar inicio de scheduler
        active = init_traffic_scheduler_5min()
        self.assertTrue(active)
        self.assertTrue(is_scheduler_running())

    def test_local_sqlite_traffic_query(self):
        from services.traffic_service import save_traffic_records
        test_records = [
            {"device_sn": "CAM-TEST-888", "sucursal": "OAKLAND", "fecha": "2026-05-01", "hora": 10, "entradas": 500, "salidas": 450},
        ]
        save_traffic_records(test_records)
        df = get_traffic_summary("2026-05-01", "2026-05-01", sucursales=["OAKLAND"])
        self.assertFalse(df.empty)
        self.assertEqual(int(df["Entradas"].sum()), 500)



if __name__ == "__main__":
    unittest.main()

