from __future__ import annotations

import pandas as pd

from modules.dashboard_wally import _render_branch_table, _render_traffic_branch_table


def _row(branch: str, margin_pct: float) -> dict[str, object]:
    venta = 1000.0
    return {
        "Ranking": 1,
        "Sucursal": branch,
        "Unidades": 10,
        "VentaNetaQ": venta,
        "Facturas": 5,
        "Upt": 2.0,
        "FactProm": 200.0,
        "VrPromedioUnidad": 100.0,
        "MargenQ": venta * margin_pct,
        "%Margen": margin_pct,
        "DescuentoQ": 100.0,
        "%Desc": 0.10,
        "%VentaSuc": 0.50,
        "SemÃ¡foro": "Rojo" if margin_pct < 0.55 else "Amarillo",
    }


def test_branch_table_highlights_only_margins_below_54_percent() -> None:
    html = _render_branch_table(pd.DataFrame([_row("BAJO", 0.5399), _row("LIMITE", 0.54)]))

    low_cell = "<td class='wally-margin-column wally-margin-low'>53,99%</td>"
    threshold_cell = "<td class='wally-margin-column'>54,00%</td>"

    assert low_cell in html
    assert threshold_cell in html


def test_branch_table_renders_grouped_headers_and_total() -> None:
    html = _render_branch_table(pd.DataFrame([_row("CENTRAL", 0.60)]))

    assert "<th class='wally-group' colspan='2'>Ventas</th>" in html
    assert "<th class='wally-group' colspan='4'>KPIS</th>" in html
    assert "<th class='wally-group wally-margin-group' colspan='2'>Margen</th>" in html
    assert "<tr class='wally-total'>" in html
    assert "<td class='wally-branch-name'>Total</td>" in html


def test_traffic_branch_table_excludes_sales_and_ticket_columns_and_fits_text() -> None:
    df = pd.DataFrame(
        [
            {
                "Ranking": 1,
                "Sucursal": "MIRAFLORES",
                "Tráfico (Personas)": 259,
                "Hombres": 72,
                "Mujeres": 182,
                "Desconocido": 5,
                "Facturas (Transacciones)": 34,
                "Tasa Conversión (%)": 18.68,
                "Venta Total (Q)": 16068.93,
                "Venta por Visitante (Q)": 62.04,
                "Ticket Promedio (Q)": 472.62,
            }
        ]
    )
    html = _render_traffic_branch_table(df)

    assert "wally-traffic-wrap" in html
    assert "wally-traffic-summary" in html
    assert "<th class='wally-group wally-margin-group' colspan='2'>Indicadores de Conversión</th>" in html
    assert "<th>Tasa Conversión (%)</th>" in html or "<th class='wally-margin-column'>Tasa Conversión (%)</th>" in html
    assert "<th>Venta / Visitante Q</th>" in html
    assert "Venta Total Q" not in html
    assert "Ticket Promedio Q" not in html
    assert "16.068,93" not in html
    assert "472,62" not in html

