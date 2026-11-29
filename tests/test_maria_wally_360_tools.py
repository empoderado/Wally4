from __future__ import annotations

from datetime import date
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import pandas as pd

from agents.intent_router import detect_intent
from agents.sql_agent import parse_query_context
from agents.temporal_agent import resolve_date_range
from agents.wally_tools import (
    consultar_auditoria_cambios,
    consultar_colaboradores_turnos,
    consultar_crm_clientes,
    consultar_precios_y_basicos,
    consultar_presupuesto_cumplimiento,
    consultar_rotacion_inventario,
    consultar_trafico_y_conversion,
    execute_tool_call,
)
from orchestration.maria_orchestrator import answer, answer_with_artifacts
from services.local_store import connect, init_store, is_safe_local_select, read_sql_readonly
from services.maria_ai import run_agentic_turn


class MariaWally360ToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_sqlite_path = os.environ.get("WALLY_AGENT_SQLITE_PATH")
        self.previous_mock = os.environ.get("USE_MOCK_DATA")
        self.previous_env = os.environ.get("APP_ENV")
        os.environ["WALLY_AGENT_SQLITE_PATH"] = str(Path(self.temp_dir.name) / "maria_360_test.sqlite")
        os.environ["APP_ENV"] = "development"
        os.environ["USE_MOCK_DATA"] = "yes"
        init_store()

    def tearDown(self) -> None:
        if self.previous_sqlite_path is None:
            os.environ.pop("WALLY_AGENT_SQLITE_PATH", None)
        else:
            os.environ["WALLY_AGENT_SQLITE_PATH"] = self.previous_sqlite_path
        if self.previous_mock is None:
            os.environ.pop("USE_MOCK_DATA", None)
        else:
            os.environ["USE_MOCK_DATA"] = self.previous_mock
        if self.previous_env is None:
            os.environ.pop("APP_ENV", None)
        else:
            os.environ["APP_ENV"] = self.previous_env
        self.temp_dir.cleanup()

    def test_readonly_sqlite_guardrail_blocks_mutations(self) -> None:
        self.assertTrue(is_safe_local_select("SELECT * FROM pto_sucursal"))
        self.assertFalse(is_safe_local_select("DELETE FROM pto_sucursal"))
        self.assertFalse(is_safe_local_select("UPDATE pto_sucursal SET valor_presupuesto = 0"))
        self.assertFalse(is_safe_local_select("DROP TABLE pto_sucursal"))
        with self.assertRaises(PermissionError):
            read_sql_readonly("DELETE FROM pto_sucursal")

    def test_flexible_temporal_agent_ranges(self) -> None:
        ref_today = date(2026, 10, 22)
        r_7d = resolve_date_range("ventas de los ultimos 7 dias", today=ref_today)
        self.assertEqual(r_7d.start, date(2026, 10, 16))
        self.assertEqual(r_7d.end, date(2026, 10, 22))

        r_iso = resolve_date_range("ventas del 2026-10-01 al 2026-10-15", today=ref_today)
        self.assertEqual(r_iso.start, date(2026, 10, 1))
        self.assertEqual(r_iso.end, date(2026, 10, 15))

        r_prev_month = resolve_date_range("ventas del mes pasado", today=ref_today)
        self.assertEqual(r_prev_month.start, date(2026, 9, 1))
        self.assertEqual(r_prev_month.end, date(2026, 9, 30))

        r_span = resolve_date_range("ventas del 5 al 12 de octubre", today=ref_today)
        self.assertEqual(r_span.start, date(2026, 10, 5))
        self.assertEqual(r_span.end, date(2026, 10, 12))

    def test_intent_router_detects_all_new_wally_domains(self) -> None:
        self.assertEqual(detect_intent("Precio de la referencia S506345"), "price_lookup")
        self.assertEqual(detect_intent("Catalogo de referencias basicas"), "price_lookup")
        self.assertEqual(detect_intent("Cumplimiento de presupuesto del mes en Oakland"), "budget_compliance")
        self.assertEqual(detect_intent("Trafico de camaras y tasa de conversion hoy"), "traffic_conversion")
        self.assertEqual(detect_intent("Diagnostico 360 de tienda Oakland"), "store_diagnostic_360")
        self.assertEqual(detect_intent("Resumen de cartera CRM y clientes en riesgo"), "crm_analysis")
        self.assertEqual(detect_intent("Rotacion de inventario por embarque"), "rotation_analysis")
        self.assertEqual(detect_intent("Cumplimiento de pedidos confirmados"), "orders_compliance")
        self.assertEqual(detect_intent("Sugerencias de traslado FIFO"), "transfer_suggestions")
        self.assertEqual(detect_intent("Auditoria de cambios de vendedor del mes"), "audit_alerts")
        self.assertEqual(detect_intent("Colaboradores y turnos activos en Oakland"), "staff_shifts")
        self.assertEqual(detect_intent("Dame el briefing ejecutivo de hoy"), "executive_briefing")

    def test_price_and_budget_and_traffic_tools_work_in_readonly_mode(self) -> None:
        conn = connect()
        try:
            conn.execute(
                """
                INSERT INTO pto_sucursal
                (codigo_sucursal, nombre_sucursal, fecha, unidades, valor_presupuesto, anio, mes, dia, dia_semana, semana_mes, semana_inicio, semana_fin, created_at, updated_at)
                VALUES ('1', 'OAKLAND', '2026-10-22', 100, 50000, 2026, 10, 22, 'jueves', 4, '2026-10-19', '2026-10-25', '2026-10-22', '2026-10-22')
                """
            )
            conn.execute(
                """
                INSERT INTO ulucu_traffic_records
                (device_sn, sucursal, fecha, hora, entradas, salidas, conteo_neto, hombres, mujeres, sincronizado_en)
                VALUES ('CAM-01', 'OAKLAND', '2026-10-22', 14, 200, 185, 15, 60, 140, '2026-10-22T14:05:00')
                """
            )
            conn.commit()
        finally:
            conn.close()

        price_res = consultar_precios_y_basicos(parse_query_context("precio de la referencia S506345"))
        self.assertIn("S506345", price_res.answer)
        self.assertIn("Q 899", price_res.answer)

        pto_res = consultar_presupuesto_cumplimiento(date(2026, 10, 22), date(2026, 10, 22), "hoy", branch="OAKLAND")
        self.assertIn("OAKLAND", pto_res.answer)
        self.assertIn("50", pto_res.answer)

        with patch("services.db.get_dreler_db_connection", side_effect=RuntimeError("mock")):
            traf_res = consultar_trafico_y_conversion(date(2026, 10, 22), date(2026, 10, 22), "hoy", branch="OAKLAND")
        self.assertIn("OAKLAND", traf_res.answer)
        self.assertIn("200", traf_res.answer)

        crm_res = consultar_crm_clientes(date(2026, 10, 1), date(2026, 10, 22), "mes actual")
        self.assertIn("Resumen de Cartera CRM", crm_res.answer)

        rot_res = consultar_rotacion_inventario(reference="S506345")
        self.assertIn("Rotación Derivada", rot_res.answer)

        aud_res = consultar_auditoria_cambios(date(2026, 10, 1), date(2026, 10, 22), "mes actual")
        self.assertIn("Auditoría de Cambios", aud_res.answer)

        staff_res = consultar_colaboradores_turnos()
        self.assertIn("Colaboradores y Turnos", staff_res.answer)

    @patch("services.maria_ai.requests.post")
    @patch("services.maria_ai._settings")
    def test_agentic_tool_calling_turn(self, settings: Mock, post: Mock) -> None:
        settings.return_value = {
            "provider": "openai",
            "model": "gpt-5.6",
            "api_key": "test-key",
            "base_url": "https://api.openai.com/v1",
            "personality": "Responde en espanol.",
            "backup_model": "gpt-4.1-mini",
            "backup_api_key": "",
            "backup_base_url": "https://api.openai.com/v1",
        }
        first_resp = Mock()
        first_resp.raise_for_status.return_value = None
        first_resp.json.return_value = {
            "output": [
                {
                    "type": "function_call",
                    "name": "get_price_and_basicos",
                    "arguments": '{"reference": "S506345"}',
                }
            ]
        }
        second_resp = Mock()
        second_resp.raise_for_status.return_value = None
        second_resp.json.return_value = {
            "output_text": "La referencia S506345 tiene un precio oficial de Q 899.00."
        }
        post.side_effect = [first_resp, second_resp]

        text, df, title = run_agentic_turn(question="Dime cuanto cuesta la S506345")
        self.assertEqual(text, "La referencia S506345 tiene un precio oficial de Q 899.00.")
        self.assertIsNotNone(df)
        self.assertIn("price", title)


if __name__ == "__main__":
    unittest.main()
