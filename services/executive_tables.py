from __future__ import annotations

from html import escape

import pandas as pd
import streamlit as st

from services.formatting import money, number


def _format_pct(value: float | int | None) -> str:
    if value is None or pd.isna(value):
        return '<span class="wally-var-na">-</span>'
    try:
        pct = float(value)
    except Exception:
        return '<span class="wally-var-na">-</span>'
    text = f"{pct:,.2f}%".replace(",", "X").replace(".", ",").replace("X", ".")
    if pct > 0:
        return f'<span class="wally-var-pos">&#9650; {text}</span>'
    if pct < 0:
        return f'<span class="wally-var-neg">&#9660; {text}</span>'
    return '<span class="wally-var-neu">0,00%</span>'


def _money(value: float | int | None) -> str:
    return escape(money(value))


def _usd(value: float | int | None) -> str:
    return escape(f"US$ {number(value)}")


def _num(value: float | int | None) -> str:
    if isinstance(value, str) and not value.strip():
        return ""
    return escape(number(value))


def mock_hourly_comparison_data() -> list[dict]:
    return [
        {
            "RangoHora": "8 - 9",
            "Historico2023Unid": 120,
            "Historico2023VentaNeta": 3500,
            "Historico2024Unid": 140,
            "Historico2024VentaNeta": 4100,
            "AnioAnteriorUnid": 155,
            "AnioAnteriorVentaNeta": 4850,
            "HoyUnid": 170,
            "HoyVentaNeta": 5300,
            "PromHistoricoUnid": 138.33,
            "PromHistoricoVentaNeta": 4150,
            "VariacionUnidPct": 9.68,
            "VariacionVentaPct": 9.28,
            "VariacionPromUnidPct": 22.89,
            "VariacionPromVentaPct": 27.71,
        }
    ]


def _append_total(rows: pd.DataFrame) -> pd.DataFrame:
    total = {
        "RangoHora": "Total Acumulado",
        "Historico2023Unid": rows["Historico2023Unid"].sum(),
        "Historico2023VentaNeta": rows["Historico2023VentaNeta"].sum(),
        "Historico2024Unid": rows["Historico2024Unid"].sum(),
        "Historico2024VentaNeta": rows["Historico2024VentaNeta"].sum(),
        "AnioAnteriorUnid": rows["AnioAnteriorUnid"].sum(),
        "AnioAnteriorVentaNeta": rows["AnioAnteriorVentaNeta"].sum(),
        "HoyUnid": rows["HoyUnid"].sum(),
        "HoyVentaNeta": rows["HoyVentaNeta"].sum(),
        "PromHistoricoUnid": rows["PromHistoricoUnid"].sum(),
        "PromHistoricoVentaNeta": rows["PromHistoricoVentaNeta"].sum(),
    }
    total["VariacionUnidPct"] = (
        ((total["HoyUnid"] - total["AnioAnteriorUnid"]) / total["AnioAnteriorUnid"]) * 100
        if total["AnioAnteriorUnid"]
        else 0
    )
    total["VariacionVentaPct"] = (
        ((total["HoyVentaNeta"] - total["AnioAnteriorVentaNeta"]) / total["AnioAnteriorVentaNeta"]) * 100
        if total["AnioAnteriorVentaNeta"]
        else 0
    )
    total["VariacionPromUnidPct"] = (
        ((total["HoyUnid"] - total["PromHistoricoUnid"]) / total["PromHistoricoUnid"]) * 100
        if total["PromHistoricoUnid"]
        else 0
    )
    total["VariacionPromVentaPct"] = (
        ((total["HoyVentaNeta"] - total["PromHistoricoVentaNeta"]) / total["PromHistoricoVentaNeta"]) * 100
        if total["PromHistoricoVentaNeta"]
        else 0
    )
    return pd.concat([rows, pd.DataFrame([total])], ignore_index=True)


def _row_html(row: pd.Series) -> str:
    row_class = "wally-total-row" if str(row["RangoHora"]) == "Total Acumulado" else ""
    return (
        f'<tr class="{row_class}">'
        f'<td class="wally-hour">{escape(str(row["RangoHora"]))}</td>'
        f'<td>{_num(row["Historico2023Unid"])}</td><td>{_money(row["Historico2023VentaNeta"])}</td>'
        f'<td>{_num(row["Historico2024Unid"])}</td><td>{_money(row["Historico2024VentaNeta"])}</td>'
        f'<td>{_num(row["AnioAnteriorUnid"])}</td><td>{_money(row["AnioAnteriorVentaNeta"])}</td>'
        f'<td>{_num(row["PromHistoricoUnid"])}</td><td>{_money(row["PromHistoricoVentaNeta"])}</td>'
        f'<td>{_num(row["HoyUnid"])}</td><td>{_money(row["HoyVentaNeta"])}</td>'
        f'<td>{_format_pct(row["VariacionUnidPct"])}</td><td>{_format_pct(row["VariacionVentaPct"])}</td>'
        "</tr>"
    )


def render_hourly_comparison_table(df: pd.DataFrame, years: dict[str, int]) -> None:
    if df.empty:
        st.info("No hay datos por hora para el rango consultado.")
        return

    rows = _append_total(df.copy())
    body_html = "".join(_row_html(row) for _, row in rows.iterrows())
    html = (
        "<style>"
        ".wally-hour-table-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:12px}"
        "table.wally-hour-table{width:auto;min-width:0;border-collapse:separate;border-spacing:0;font-size:.74rem;color:#0f172a;table-layout:auto}"
        ".wally-hour-table th,.wally-hour-table td{padding:6px 7px;border-right:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;white-space:nowrap;line-height:1.15}"
        ".wally-hour-table thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:800;letter-spacing:0}"
        ".wally-hour-table thead tr:nth-child(2) th{background:#f8fafc;color:#334155;text-align:center;font-weight:760}"
        ".wally-hour-table .head-hist{background:#edf2f7!important;color:#0f172a!important}"
        ".wally-hour-table .head-prev{background:#dbeafe!important;color:#1e3a8a!important}"
        ".wally-hour-table .head-prom{background:#fef3c7!important;color:#92400e!important}"
        ".wally-hour-table .head-today{background:#dcfce7!important;color:#14532d!important}"
        ".wally-hour-table .head-var{background:#f8fafc!important;color:#0f172a!important}"
        ".wally-hour-table td{text-align:right;background:#fff}"
        ".wally-hour-table th:not(:first-child),.wally-hour-table td:not(:first-child){min-width:64px;max-width:92px}"
        ".wally-hour-table td:nth-child(3),.wally-hour-table td:nth-child(5),.wally-hour-table td:nth-child(7),.wally-hour-table td:nth-child(9){min-width:78px;max-width:98px}"
        ".wally-hour-table .wally-hour{min-width:58px;max-width:70px;text-align:center;font-weight:720;color:#334155;background:#f8fafc;position:sticky;left:0;z-index:1}"
        ".wally-hour-table .wally-total-row td{background:#fff7ed;color:#7c2d12;font-weight:850}"
        ".wally-var-pos{color:#047857;font-weight:850}.wally-var-neg{color:#dc2626;font-weight:850}.wally-var-neu{color:#64748b;font-weight:850}.wally-var-na{color:#94a3b8;font-weight:850}"
        "</style>"
        '<div class="wally-hour-table-wrap"><table class="wally-hour-table"><thead>'
        "<tr>"
        '<th rowspan="2">Rango Hora</th>'
        f'<th class="head-hist" colspan="2">{years["hist_1"]}</th>'
        f'<th class="head-hist" colspan="2">{years["hist_2"]}</th>'
        f'<th class="head-prev" colspan="2">{years["previous"]}</th>'
        '<th class="head-prom" colspan="2">PromHistorico</th>'
        f'<th class="head-today" colspan="2">Hoy {years["current"]}</th>'
        f'<th class="head-var" colspan="2">Variaci&oacute;n vs {years["previous"]}</th>'
        "</tr>"
        "<tr><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid %</th><th>Venta %</th></tr>"
        f"</thead><tbody>{body_html}</tbody></table></div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def mock_daily_comparison_data() -> list[dict]:
    return [
        {
            "Dia": 1,
            "Historico2023Unid": 120,
            "Historico2023VentaNeta": 3500,
            "Historico2024Unid": 140,
            "Historico2024VentaNeta": 4100,
            "AnioAnteriorUnid": 155,
            "AnioAnteriorVentaNeta": 4850,
            "PromHistoricoUnid": 138.33,
            "PromHistoricoVentaNeta": 4150,
            "HoyUnid": 170,
            "HoyVentaNeta": 5300,
            "VariacionUnidPct": 9.68,
            "VariacionVentaPct": 9.28,
            "VariacionPromUnidPct": 22.89,
            "VariacionPromVentaPct": 27.71,
        }
    ]


def _append_daily_total(rows: pd.DataFrame) -> pd.DataFrame:
    total = {
        "Dia": "Total acumulado",
        "Historico2023Unid": rows["Historico2023Unid"].sum(),
        "Historico2023VentaNeta": rows["Historico2023VentaNeta"].sum(),
        "Historico2024Unid": rows["Historico2024Unid"].sum(),
        "Historico2024VentaNeta": rows["Historico2024VentaNeta"].sum(),
        "AnioAnteriorUnid": rows["AnioAnteriorUnid"].sum(),
        "AnioAnteriorVentaNeta": rows["AnioAnteriorVentaNeta"].sum(),
        "PromHistoricoUnid": rows["PromHistoricoUnid"].sum(),
        "PromHistoricoVentaNeta": rows["PromHistoricoVentaNeta"].sum(),
        "HoyUnid": rows["HoyUnid"].sum(),
        "HoyVentaNeta": rows["HoyVentaNeta"].sum(),
    }
    total["VariacionUnidPct"] = (
        ((total["HoyUnid"] - total["AnioAnteriorUnid"]) / total["AnioAnteriorUnid"]) * 100
        if total["AnioAnteriorUnid"]
        else None
    )
    total["VariacionVentaPct"] = (
        ((total["HoyVentaNeta"] - total["AnioAnteriorVentaNeta"]) / total["AnioAnteriorVentaNeta"]) * 100
        if total["AnioAnteriorVentaNeta"]
        else None
    )
    total["VariacionPromUnidPct"] = (
        ((total["HoyUnid"] - total["PromHistoricoUnid"]) / total["PromHistoricoUnid"]) * 100
        if total["PromHistoricoUnid"]
        else None
    )
    total["VariacionPromVentaPct"] = (
        ((total["HoyVentaNeta"] - total["PromHistoricoVentaNeta"]) / total["PromHistoricoVentaNeta"]) * 100
        if total["PromHistoricoVentaNeta"]
        else None
    )
    return pd.concat([rows, pd.DataFrame([total])], ignore_index=True)


def _daily_row_html(row: pd.Series) -> str:
    row_class = "wally-total-row" if str(row["Dia"]) == "Total acumulado" else ""
    return (
        f'<tr class="{row_class}">'
        f'<td class="wally-hour">{escape(str(row["Dia"]))}</td>'
        f'<td>{_num(row["Historico2023Unid"])}</td><td>{_money(row["Historico2023VentaNeta"])}</td>'
        f'<td>{_num(row["Historico2024Unid"])}</td><td>{_money(row["Historico2024VentaNeta"])}</td>'
        f'<td>{_num(row["AnioAnteriorUnid"])}</td><td>{_money(row["AnioAnteriorVentaNeta"])}</td>'
        f'<td>{_num(row["PromHistoricoUnid"])}</td><td>{_money(row["PromHistoricoVentaNeta"])}</td>'
        f'<td>{_num(row["HoyUnid"])}</td><td>{_money(row["HoyVentaNeta"])}</td>'
        f'<td>{_format_pct(row["VariacionUnidPct"])}</td><td>{_format_pct(row["VariacionVentaPct"])}</td>'
        "</tr>"
    )


def _branch_range_total(rows: pd.DataFrame, best_year: int, years: dict[str, int]) -> pd.DataFrame:
    total = {
        "Ranking": "",
        "Sucursal": "Total",
        "Historico2023Unid": rows["Historico2023Unid"].sum(),
        "Historico2023VentaNeta": rows["Historico2023VentaNeta"].sum(),
        "Historico2024Unid": rows["Historico2024Unid"].sum(),
        "Historico2024VentaNeta": rows["Historico2024VentaNeta"].sum(),
        "AnioAnteriorUnid": rows["AnioAnteriorUnid"].sum(),
        "AnioAnteriorVentaNeta": rows["AnioAnteriorVentaNeta"].sum(),
        "HoyUnid": rows["HoyUnid"].sum(),
        "HoyVentaNeta": rows["HoyVentaNeta"].sum(),
    }
    
    if best_year == years["hist_1"]:
        best_unid = total["Historico2023Unid"]
        best_venta = total["Historico2023VentaNeta"]
    elif best_year == years["hist_2"]:
        best_unid = total["Historico2024Unid"]
        best_venta = total["Historico2024VentaNeta"]
    else: # years["previous"]
        best_unid = total["AnioAnteriorUnid"]
        best_venta = total["AnioAnteriorVentaNeta"]

    total["VariacionUnidPct"] = (
        ((total["HoyUnid"] - best_unid) / best_unid) * 100
        if best_unid
        else None
    )
    total["VariacionVentaPct"] = (
        ((total["HoyVentaNeta"] - best_venta) / best_venta) * 100
        if best_venta
        else None
    )
    return pd.concat([rows, pd.DataFrame([total])], ignore_index=True)


def _branch_range_row_html(row: pd.Series) -> str:
    row_class = "wally-total-row" if str(row["Sucursal"]).strip().lower() == "total" else ""
    return (
        f'<tr class="{row_class}">'
        f'<td class="wally-rank">{escape(str(row["Ranking"]))}</td>'
        f'<td class="wally-branch">{escape(str(row["Sucursal"]))}</td>'
        f'<td>{_num(row["Historico2023Unid"])}</td><td>{_money(row["Historico2023VentaNeta"])}</td>'
        f'<td>{_num(row["Historico2024Unid"])}</td><td>{_money(row["Historico2024VentaNeta"])}</td>'
        f'<td>{_num(row["AnioAnteriorUnid"])}</td><td>{_money(row["AnioAnteriorVentaNeta"])}</td>'
        f'<td>{_num(row["HoyUnid"])}</td><td>{_money(row["HoyVentaNeta"])}</td>'
        f'<td>{_format_pct(row["VariacionUnidPct"])}</td><td>{_format_pct(row["VariacionVentaPct"])}</td>'
        "</tr>"
    )


def render_branch_range_comparison_table(df: pd.DataFrame, years: dict[str, int], best_year: int) -> None:
    if df.empty:
        st.info("No hay datos por sucursal para el rango consultado.")
        return

    rows = _branch_range_total(df.copy(), best_year, years)
    body_html = "".join(_branch_range_row_html(row) for _, row in rows.iterrows())
    html = (
        "<style>"
        ".wally-range-table-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:12px}"
        "table.wally-range-table{width:auto;min-width:0;border-collapse:separate;border-spacing:0;font-size:.74rem;color:#0f172a;table-layout:auto}"
        ".wally-range-table th,.wally-range-table td{padding:6px 8px;border-right:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;white-space:nowrap;line-height:1.15}"
        ".wally-range-table thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:800;letter-spacing:0}"
        ".wally-range-table thead tr:nth-child(2) th{background:#f8fafc;color:#334155;text-align:center;font-weight:760}"
        ".wally-range-table .head-hist{background:#edf2f7!important;color:#0f172a!important}"
        ".wally-range-table .head-prev{background:#dbeafe!important;color:#1e3a8a!important}"
        ".wally-range-table .head-today{background:#dcfce7!important;color:#14532d!important}"
        ".wally-range-table .head-var{background:#f8fafc!important;color:#0f172a!important}"
        ".wally-range-table td{text-align:right;background:#fff}"
        ".wally-range-table .wally-rank{min-width:48px;text-align:center;color:#334155;background:#f8fafc;position:sticky;left:0;z-index:1}"
        ".wally-range-table .wally-branch{min-width:130px;text-align:left;font-weight:720;color:#334155;background:#fff;position:sticky;left:50px;z-index:1}"
        ".wally-range-table .wally-total-row td{background:#fff7ed;color:#7c2d12;font-weight:850}"
        ".wally-range-table th:not(:first-child),.wally-range-table td:not(:first-child){min-width:68px;max-width:104px}"
        ".wally-var-pos{color:#047857;font-weight:850}.wally-var-neg{color:#dc2626;font-weight:850}.wally-var-neu{color:#64748b;font-weight:850}.wally-var-na{color:#94a3b8;font-weight:850}"
        "</style>"
        '<div class="wally-range-table-wrap"><table class="wally-range-table"><thead>'
        "<tr>"
        '<th rowspan="2">Ranking</th>'
        '<th rowspan="2">Sucursal</th>'
        f'<th class="head-hist" colspan="2">{years["hist_1"]}</th>'
        f'<th class="head-hist" colspan="2">{years["hist_2"]}</th>'
        f'<th class="head-prev" colspan="2">{years["previous"]}</th>'
        f'<th class="head-today" colspan="2">Hoy {years["current"]}</th>'
        f'<th class="head-var" colspan="2">Variaci&oacute;n vs {best_year}</th>'
        "</tr>"
        "<tr><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid %</th><th>Venta %</th></tr>"
        f"</thead><tbody>{body_html}</tbody></table></div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def render_branch_today_comparison_table(df: pd.DataFrame, years: dict[str, int], best_year: int) -> None:
    if df.empty:
        st.info("No hay datos por sucursal para el dia de hoy.")
        return

    rows = _branch_today_total(df.copy(), best_year, years)
    body_html = "".join(_branch_range_row_html(row) for _, row in rows.iterrows())
    html = (
        "<style>"
        ".wally-range-table-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:12px}"
        "table.wally-range-table{width:auto;min-width:0;border-collapse:separate;border-spacing:0;font-size:.74rem;color:#0f172a;table-layout:auto}"
        ".wally-range-table th,.wally-range-table td{padding:6px 8px;border-right:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;white-space:nowrap;line-height:1.15}"
        ".wally-range-table thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:800;letter-spacing:0}"
        ".wally-range-table thead tr:nth-child(2) th{background:#f8fafc;color:#334155;text-align:center;font-weight:760}"
        ".wally-range-table .head-hist{background:#edf2f7!important;color:#0f172a!important}"
        ".wally-range-table .head-prev{background:#dbeafe!important;color:#1e3a8a!important}"
        ".wally-range-table .head-today{background:#dcfce7!important;color:#14532d!important}"
        ".wally-range-table .head-var{background:#fef3c7!important;color:#92400e!important}"
        ".wally-range-table td{text-align:right;background:#fff}"
        ".wally-range-table .wally-rank{min-width:48px;text-align:center;color:#334155;background:#f8fafc;position:sticky;left:0;z-index:1}"
        ".wally-range-table .wally-branch{min-width:130px;text-align:left;font-weight:720;color:#334155;background:#fff;position:sticky;left:50px;z-index:1}"
        ".wally-range-table .wally-total-row td{background:#fff7ed;color:#7c2d12;font-weight:850}"
        ".wally-range-table th:not(:first-child),.wally-range-table td:not(:first-child){min-width:68px;max-width:104px}"
        ".wally-var-pos{color:#047857;font-weight:850}.wally-var-neg{color:#dc2626;font-weight:850}.wally-var-neu{color:#64748b;font-weight:850}.wally-var-na{color:#94a3b8;font-weight:850}"
        "</style>"
        '<div class="wally-range-table-wrap"><table class="wally-range-table"><thead>'
        "<tr>"
        '<th rowspan="2">Ranking</th>'
        '<th rowspan="2">Sucursal</th>'
        f'<th class="head-hist" colspan="2">{years["hist_1"]}</th>'
        f'<th class="head-hist" colspan="2">{years["hist_2"]}</th>'
        f'<th class="head-prev" colspan="2">{years["previous"]}</th>'
        f'<th class="head-today" colspan="2">Hoy {years["current"]}</th>'
        f'<th class="head-var" colspan="2">Variaci&oacute;n vs {best_year}</th>'
        "</tr>"
        "<tr><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid %</th><th>Venta %</th></tr>"
        f"</thead><tbody>{body_html}</tbody></table></div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def _branch_today_total(rows: pd.DataFrame, best_year: int, years: dict[str, int]) -> pd.DataFrame:
    total = {
        "Ranking": "",
        "Sucursal": "Total",
        "Historico2023Unid": rows["Historico2023Unid"].sum(),
        "Historico2023VentaNeta": rows["Historico2023VentaNeta"].sum(),
        "Historico2024Unid": rows["Historico2024Unid"].sum(),
        "Historico2024VentaNeta": rows["Historico2024VentaNeta"].sum(),
        "AnioAnteriorUnid": rows["AnioAnteriorUnid"].sum(),
        "AnioAnteriorVentaNeta": rows["AnioAnteriorVentaNeta"].sum(),
        "HoyUnid": rows["HoyUnid"].sum(),
        "HoyVentaNeta": rows["HoyVentaNeta"].sum(),
    }
    
    if best_year == years["hist_1"]:
        best_unid = total["Historico2023Unid"]
        best_venta = total["Historico2023VentaNeta"]
    elif best_year == years["hist_2"]:
        best_unid = total["Historico2024Unid"]
        best_venta = total["Historico2024VentaNeta"]
    else: # years["previous"]
        best_unid = total["AnioAnteriorUnid"]
        best_venta = total["AnioAnteriorVentaNeta"]

    total["VariacionUnidPct"] = (
        ((total["HoyUnid"] - best_unid) / best_unid) * 100
        if best_unid
        else None
    )
    total["VariacionVentaPct"] = (
        ((total["HoyVentaNeta"] - best_venta) / best_venta) * 100
        if best_venta
        else None
    )
    return pd.concat([rows, pd.DataFrame([total])], ignore_index=True)


def _shipment_row_html(row: pd.Series) -> str:
    row_class = "wally-total-row" if str(row["Embarque"]).strip().lower() == "total" else ""
    return (
        f'<tr class="{row_class}">'
        f'<td class="wally-shipment">{escape(str(row["Embarque"]))}</td>'
        f'<td class="wally-date">{escape(str(row["Fecha Entrada Dia 1"]))}</td>'
        f'<td>{_num(row["TVida"])}</td>'
        f'<td>{_num(row["Entrada"])}</td>'
        f'<td>{_num(row["Existencia Fisica"])}</td>'
        f'<td>{_num(row["Unidades Facturadas"])}</td>'
        f'<td>{_format_pct(row["%Rotacion"])}</td>'
        "</tr>"
    )


def _append_shipment_total(rows: pd.DataFrame) -> pd.DataFrame:
    total = {
        "Embarque": "Total",
        "Fecha Entrada Dia 1": "",
        "TVida": "",
        "Entrada": rows["Entrada"].sum(),
        "Existencia Fisica": rows["Existencia Fisica"].sum(),
        "Unidades Facturadas": rows["Unidades Facturadas"].sum(),
    }
    total["%Rotacion"] = (
        (total["Unidades Facturadas"] / total["Entrada"]) * 100
        if total["Entrada"]
        else None
    )
    return pd.concat([rows, pd.DataFrame([total])], ignore_index=True)


def render_shipment_summary_table(df: pd.DataFrame) -> None:
    if df.empty:
        st.info("No hay datos de embarques para mostrar.")
        return

    rows = _append_shipment_total(df.copy())
    body_html = "".join(_shipment_row_html(row) for _, row in rows.iterrows())
    html = (
        "<style>"
        ".wally-shipment-table-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:12px}"
        "table.wally-shipment-table{width:auto;min-width:0;border-collapse:separate;border-spacing:0;font-size:.76rem;color:#0f172a;table-layout:auto}"
        ".wally-shipment-table th,.wally-shipment-table td{padding:7px 9px;border-right:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;white-space:nowrap;line-height:1.15}"
        ".wally-shipment-table thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:800;letter-spacing:0}"
        ".wally-shipment-table thead tr:nth-child(2) th{background:#f8fafc;color:#334155;text-align:center;font-weight:760}"
        ".wally-shipment-table .head-stock{background:#dcfce7!important;color:#14532d!important}"
        ".wally-shipment-table .head-sales{background:#dbeafe!important;color:#1e3a8a!important}"
        ".wally-shipment-table .head-rotation{background:#fef3c7!important;color:#92400e!important}"
        ".wally-shipment-table td{text-align:right;background:#fff}"
        ".wally-shipment-table .wally-shipment{min-width:78px;text-align:left;font-weight:800;color:#334155;background:#f8fafc;position:sticky;left:0;z-index:1}"
        ".wally-shipment-table .wally-date{text-align:center;color:#334155}"
        ".wally-shipment-table .wally-total-row td{background:#fff7ed;color:#7c2d12;font-weight:850}"
        ".wally-var-pos{color:#047857;font-weight:850}.wally-var-neg{color:#dc2626;font-weight:850}.wally-var-neu{color:#64748b;font-weight:850}.wally-var-na{color:#94a3b8;font-weight:850}"
        "</style>"
        '<div class="wally-shipment-table-wrap"><table class="wally-shipment-table"><thead>'
        "<tr>"
        '<th rowspan="2">Embarque</th>'
        '<th rowspan="2">Fecha entrada dia 1</th>'
        '<th rowspan="2">TVida</th>'
        '<th class="head-stock" colspan="2">Inventario</th>'
        '<th class="head-sales" colspan="1">Facturacion desde dia 1</th>'
        '<th class="head-rotation" colspan="1">Rotacion</th>'
        "</tr>"
        "<tr><th>Entrada</th><th>Existencia Fisica</th><th>Unidades Facturadas</th><th>%Rotacion</th></tr>"
        f"</thead><tbody>{body_html}</tbody></table></div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def _performance_pct(value: float | int | None) -> str:
    if value is None or pd.isna(value):
        return ""
    return f"{float(value):,.2f}%".replace(",", "X").replace(".", ",").replace("X", ".")


def _budget_performance_pct(value: float | int | None) -> str:
    text = _performance_pct(value)
    if not text:
        return ""
    try:
        pct = float(value)
    except Exception:
        return text
    if pct >= 100:
        return f'<span class="wally-budget-ok">{escape(text)}</span>'
    return text


def _line_performance_total(rows: pd.DataFrame) -> pd.DataFrame:
    total = {
        "Linea": "TOTAL",
        "StockDisenos": rows["StockDisenos"].sum() if "StockDisenos" in rows.columns else 0,
        "StockUnidades": rows["StockUnidades"].sum(),
        "VentasUnidades": rows["VentasUnidades"].sum(),
        "VentaQ": rows["VentaQ"].sum(),
        "VentaDolar": rows["VentaDolar"].sum(),
        "PresupuestoUnidades": rows["PresupuestoUnidades"].sum(),
        "PresupuestoVenta": rows["PresupuestoVenta"].sum(),
    }
    total["PorcVenta"] = 100 if total["VentaQ"] else 0
    total["CumplUnidades"] = (
        (total["VentasUnidades"] / total["PresupuestoUnidades"]) * 100
        if total["PresupuestoUnidades"]
        else None
    )
    total["CumplVenta"] = (
        (total["VentaQ"] / total["PresupuestoVenta"]) * 100
        if total["PresupuestoVenta"]
        else None
    )
    return pd.concat([rows, pd.DataFrame([total])], ignore_index=True)


def _line_performance_row_html(row: pd.Series) -> str:
    row_class = "wally-total-row" if str(row["Linea"]).strip().upper() == "TOTAL" else ""
    stock_disenos = row.get("StockDisenos", 0)
    return (
        f'<tr class="{row_class}">'
        f'<td class="wally-line">{escape(str(row["Linea"]))}</td>'
        f'<td>{_num(stock_disenos)}</td>'
        f'<td>{_num(row["StockUnidades"])}</td>'
        f'<td>{_num(row["VentasUnidades"])}</td>'
        f'<td>{_money(row["VentaQ"])}</td>'
        f'<td>{_usd(row["VentaDolar"])}</td>'
        f'<td>{_performance_pct(row["PorcVenta"])}</td>'
        f'<td>{_num(row["PresupuestoUnidades"])}</td>'
        f'<td>{_money(row["PresupuestoVenta"])}</td>'
        f'<td>{_budget_performance_pct(row["CumplUnidades"])}</td>'
        f'<td>{_budget_performance_pct(row["CumplVenta"])}</td>'
        "</tr>"
    )


def render_line_performance_table(df: pd.DataFrame) -> None:
    if df.empty:
        st.info("No hay datos de presupuesto por linea para el rango seleccionado.")
        return

    rows = _line_performance_total(df.copy())
    body_html = "".join(_line_performance_row_html(row) for _, row in rows.iterrows())
    html = (
        "<style>"
        ".wally-line-performance-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:18px}"
        "table.wally-line-performance{width:auto;min-width:0;border-collapse:separate;border-spacing:0;font-size:.74rem;color:#0f172a;table-layout:auto}"
        ".wally-line-performance th,.wally-line-performance td{padding:6px 7px;border-right:1px solid #d8dee8;border-bottom:1px solid #d8dee8;white-space:nowrap;line-height:1.15}"
        ".wally-line-performance thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:850}"
        ".wally-line-performance thead tr:nth-child(2) th{background:#dff3fb;color:#0f172a;text-align:center;font-weight:800}"
        ".wally-line-performance .head-stock{background:#edf2f7!important;color:#0f172a!important}"
        ".wally-line-performance .head-sales{background:#dbeafe!important;color:#1e3a8a!important}"
        ".wally-line-performance .head-budget{background:#fef3c7!important;color:#92400e!important}"
        ".wally-line-performance .head-compliance{background:#dcfce7!important;color:#14532d!important}"
        ".wally-line-performance td{text-align:right;background:#fff}"
        ".wally-line-performance .wally-line{min-width:92px;text-align:left;font-weight:800;color:#334155;background:#f8fafc;position:sticky;left:0;z-index:1}"
        ".wally-line-performance th:not(:first-child),.wally-line-performance td:not(:first-child){min-width:58px;max-width:98px}"
        ".wally-line-performance .wally-total-row td{background:#fff7ed;color:#7c2d12;font-weight:900}"
        ".wally-line-performance .wally-budget-ok{color:#047857;font-weight:900}"
        "</style>"
        '<div class="wally-line-performance-wrap"><table class="wally-line-performance"><thead>'
        "<tr>"
        '<th rowspan="2">LINEA</th>'
        '<th class="head-stock" colspan="2">Stock</th>'
        '<th class="head-sales" colspan="4">VENTAS</th>'
        '<th class="head-budget" colspan="2">Presupuesto</th>'
        '<th class="head-compliance" colspan="2">Cumplimiento</th>'
        "</tr>"
        "<tr><th class=\"head-stock\">Diseños</th><th class=\"head-stock\">Unidades</th><th>Unidades</th><th>VentaQ</th><th>VentaDolar</th><th>%Venta</th><th>Unidades</th><th>Venta</th><th>Unidades</th><th>Venta</th></tr>"
        f"</thead><tbody>{body_html}</tbody></table></div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def render_subline_performance_table(df: pd.DataFrame) -> None:
    if df.empty:
        st.info("No hay datos de existencias y ventas por sublinea para el rango seleccionado.")
        return

    rows = _subline_performance_total(df.copy())
    body_html = "".join(_subline_performance_row_html(row) for _, row in rows.iterrows())
    html = (
        "<style>"
        ".wally-subline-performance-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:18px}"
        "table.wally-subline-performance{width:auto;min-width:0;border-collapse:separate;border-spacing:0;font-size:.74rem;color:#0f172a;table-layout:auto}"
        ".wally-subline-performance th,.wally-subline-performance td{padding:6px 7px;border-right:1px solid #d8dee8;border-bottom:1px solid #d8dee8;white-space:nowrap;line-height:1.15;min-width:58px;max-width:98px}"
        ".wally-subline-performance thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:850}"
        ".wally-subline-performance thead tr:nth-child(2) th{background:#dff3fb;color:#0f172a;text-align:center;font-weight:800}"
        ".wally-subline-performance .head-stock{background:#edf2f7!important;color:#0f172a!important}"
        ".wally-subline-performance .head-sales{background:#dbeafe!important;color:#1e3a8a!important}"
        ".wally-subline-performance .head-budget{background:#fef3c7!important;color:#92400e!important}"
        ".wally-subline-performance .head-compliance{background:#dcfce7!important;color:#14532d!important}"
        ".wally-subline-performance td{text-align:right;background:#fff}"
        ".wally-subline-performance .wally-line{min-width:150px;max-width:220px;text-align:left;font-weight:800;color:#334155;background:#f8fafc;position:sticky;left:0;z-index:1}"
        ".wally-subline-performance .wally-subline{min-width:130px;max-width:220px;text-align:left;font-weight:720;color:#334155;background:#fff;position:sticky;left:150px;z-index:1}"
        ".wally-subline-performance .wally-subtotal-row td{background:#f8fafc;font-weight:800;border-top:1.5px solid #cbd5e1;border-bottom:1.5px solid #cbd5e1}"
        ".wally-subline-performance .wally-subtotal-row .wally-line{background:#edf2f7;color:#0f172a}"
        ".wally-subline-performance .wally-subtotal-row .wally-subline{background:#f8fafc;color:#0f172a}"
        ".wally-subline-performance .wally-total-row td{background:#fff7ed;color:#7c2d12;font-weight:900}"
        ".wally-subline-performance .wally-budget-ok{color:#047857;font-weight:900}"
        "</style>"
        '<div class="wally-subline-performance-wrap"><table class="wally-subline-performance"><thead>'
        "<tr>"
        '<th rowspan="2" class="wally-line">LINEA</th>'
        '<th rowspan="2" class="wally-subline">SUBLINEA</th>'
        '<th class="head-stock" colspan="2">Stock</th>'
        '<th class="head-sales" colspan="4">VENTAS</th>'
        '<th class="head-budget" colspan="2">Presupuesto</th>'
        '<th class="head-compliance" colspan="2">Cumplimiento</th>'
        "</tr>"
        "<tr><th class=\"head-stock\">Diseños</th><th class=\"head-stock\">Unidades</th><th>Unidades</th><th>VentaQ</th><th>VentaDolar</th><th>%Venta</th><th>Unidades</th><th>Venta</th><th>Unidades</th><th>Venta</th></tr>"
        f"</thead><tbody>{body_html}</tbody></table></div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def _subline_performance_total(rows: pd.DataFrame) -> pd.DataFrame:
    sublines_only = rows[rows["Sublinea"] != "Subtotal"]
    subtotals_only = rows[rows["Sublinea"] == "Subtotal"]
    
    total = {
        "Linea": "TOTAL",
        "Sublinea": "",
        "StockDisenos": sublines_only["StockDisenos"].sum() if "StockDisenos" in sublines_only.columns else 0,
        "StockUnidades": sublines_only["StockUnidades"].sum(),
        "VentasUnidades": sublines_only["VentasUnidades"].sum(),
        "VentaQ": sublines_only["VentaQ"].sum(),
        "VentaDolar": sublines_only["VentaDolar"].sum(),
        "PresupuestoUnidades": subtotals_only["PresupuestoUnidades"].sum(),
        "PresupuestoVenta": subtotals_only["PresupuestoVenta"].sum(),
    }
    total["PorcVenta"] = 100 if total["VentaQ"] else 0
    total["CumplUnidades"] = (
        (total["VentasUnidades"] / total["PresupuestoUnidades"]) * 100
        if total["PresupuestoUnidades"]
        else None
    )
    total["CumplVenta"] = (
        (total["VentaQ"] / total["PresupuestoVenta"]) * 100
        if total["PresupuestoVenta"]
        else None
    )
    return pd.concat([rows, pd.DataFrame([total])], ignore_index=True)


def _subline_performance_row_html(row: pd.Series) -> str:
    sub_val = str(row["Sublinea"]).strip()
    is_subtotal = (sub_val == "Subtotal")
    is_total = (str(row["Linea"]).strip().upper() == "TOTAL")
    
    if is_total:
        row_class = "wally-total-row"
    elif is_subtotal:
        row_class = "wally-subtotal-row"
    else:
        row_class = ""
        
    stock_disenos = row.get("StockDisenos", 0)
    return (
        f'<tr class="{row_class}">'
        f'<td class="wally-line">{escape(str(row["Linea"]))}</td>'
        f'<td class="wally-subline">{escape(str(row["Sublinea"]))}</td>'
        f'<td>{_num(stock_disenos)}</td>'
        f'<td>{_num(row["StockUnidades"])}</td>'
        f'<td>{_num(row["VentasUnidades"])}</td>'
        f'<td>{_money(row["VentaQ"])}</td>'
        f'<td>{_usd(row["VentaDolar"])}</td>'
        f'<td>{_performance_pct(row["PorcVenta"])}</td>'
        f'<td>{_num(row["PresupuestoUnidades"])}</td>'
        f'<td>{_money(row["PresupuestoVenta"])}</td>'
        f'<td>{_budget_performance_pct(row["CumplUnidades"])}</td>'
        f'<td>{_budget_performance_pct(row["CumplVenta"])}</td>'
        "</tr>"
    )


def render_daily_comparison_table(df: pd.DataFrame, years: dict[str, int]) -> None:
    if df.empty:
        st.info("No hay datos diarios para el rango consultado.")
        return

    rows = _append_daily_total(df.copy())
    body_html = "".join(_daily_row_html(row) for _, row in rows.iterrows())
    html = (
        "<style>"
        ".wally-hour-table-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:12px}"
        "table.wally-hour-table{width:auto;min-width:0;border-collapse:separate;border-spacing:0;font-size:.74rem;color:#0f172a;table-layout:auto}"
        ".wally-hour-table th,.wally-hour-table td{padding:6px 7px;border-right:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;white-space:nowrap;line-height:1.15}"
        ".wally-hour-table thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:800;letter-spacing:0}"
        ".wally-hour-table thead tr:nth-child(2) th{background:#f8fafc;color:#334155;text-align:center;font-weight:760}"
        ".wally-hour-table .head-hist{background:#edf2f7!important;color:#0f172a!important}"
        ".wally-hour-table .head-prev{background:#dbeafe!important;color:#1e3a8a!important}"
        ".wally-hour-table .head-prom{background:#fef3c7!important;color:#92400e!important}"
        ".wally-hour-table .head-today{background:#dcfce7!important;color:#14532d!important}"
        ".wally-hour-table .head-var{background:#f8fafc!important;color:#0f172a!important}"
        ".wally-hour-table td{text-align:right;background:#fff}"
        ".wally-hour-table th:not(:first-child),.wally-hour-table td:not(:first-child){min-width:64px;max-width:92px}"
        ".wally-hour-table td:nth-child(3),.wally-hour-table td:nth-child(5),.wally-hour-table td:nth-child(7),.wally-hour-table td:nth-child(9){min-width:78px;max-width:98px}"
        ".wally-hour-table .wally-hour{min-width:52px;max-width:74px;text-align:center;font-weight:720;color:#334155;background:#f8fafc;position:sticky;left:0;z-index:1}"
        ".wally-hour-table .wally-total-row td{background:#fff7ed;color:#7c2d12;font-weight:850}"
        ".wally-var-pos{color:#047857;font-weight:850}.wally-var-neg{color:#dc2626;font-weight:850}.wally-var-neu{color:#64748b;font-weight:850}.wally-var-na{color:#94a3b8;font-weight:850}"
        "</style>"
        '<div class="wally-hour-table-wrap"><table class="wally-hour-table"><thead>'
        "<tr>"
        '<th rowspan="2">Dia</th>'
        f'<th class="head-hist" colspan="2">{years["hist_1"]}</th>'
        f'<th class="head-hist" colspan="2">{years["hist_2"]}</th>'
        f'<th class="head-prev" colspan="2">{years["previous"]}</th>'
        '<th class="head-prom" colspan="2">PromHistorico</th>'
        f'<th class="head-today" colspan="2">Hoy {years["current"]}</th>'
        f'<th class="head-var" colspan="2">Variaci&oacute;n vs {years["previous"]}</th>'
        "</tr>"
        "<tr><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid</th><th>Venta Neta</th><th>Unid %</th><th>Venta %</th></tr>"
        f"</thead><tbody>{body_html}</tbody></table></div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def render_shipment_summary_table_style_daily(df: pd.DataFrame) -> None:
    if df.empty:
        st.info("No hay datos de embarques para mostrar.")
        return

    rows = _append_shipment_total(df.copy())
    body_html = "".join(_shipment_row_html_style_daily(row) for _, row in rows.iterrows())
    html = (
        "<style>"
        ".wally-ship-daily-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:12px}"
        "table.wally-ship-daily{width:auto;min-width:0;border-collapse:separate;border-spacing:0;font-size:.74rem;color:#0f172a;table-layout:auto}"
        ".wally-ship-daily th,.wally-ship-daily td{padding:6px 7px;border-right:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;white-space:nowrap;line-height:1.15}"
        ".wally-ship-daily thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:800;letter-spacing:0}"
        ".wally-ship-daily thead tr:nth-child(2) th{color:#334155;text-align:center;font-weight:760;background:#f8fafc}"
        ".wally-ship-daily td{text-align:right;background:#fff}"
        ".wally-ship-daily .col-embarque{min-width:110px;text-align:center}"
        ".wally-ship-daily .col-fecha{min-width:145px;text-align:center}"
        ".wally-ship-daily .col-tvida{min-width:65px;text-align:right}"
        ".wally-ship-daily .col-entrada{min-width:85px;text-align:right}"
        ".wally-ship-daily .col-existencia{min-width:125px;text-align:right}"
        ".wally-ship-daily .col-facturadas{min-width:150px;text-align:right}"
        ".wally-ship-daily .col-rotacion{min-width:100px;text-align:right}"
        ".wally-ship-daily td.col-embarque{text-align:center}"
        ".wally-ship-daily td.col-fecha{text-align:center}"
        ".wally-ship-daily .head-stock{background:#dcfce7!important;color:#14532d!important}"
        ".wally-ship-daily .head-sales{background:#dbeafe!important;color:#1e3a8a!important}"
        ".wally-ship-daily .head-rotation{background:#fef3c7!important;color:#92400e!important}"
        ".wally-ship-daily .wally-shipment{font-weight:720;color:#334155;background:#f8fafc;position:sticky;left:0;z-index:1}"
        ".wally-ship-daily .wally-date{color:#334155}"
        ".wally-ship-daily .wally-total-row td{background:#fff7ed;color:#7c2d12;font-weight:850}"
        ".wally-var-pos{color:#047857;font-weight:850}.wally-var-neg{color:#dc2626;font-weight:850}.wally-var-neu{color:#64748b;font-weight:850}.wally-var-na{color:#94a3b8;font-weight:850}"
        "</style>"
        '<div class="wally-ship-daily-wrap"><table class="wally-ship-daily"><thead>'
        "<tr>"
        '<th class="col-embarque" rowspan="2">Embarque</th>'
        '<th class="col-fecha" rowspan="2">Fecha entrada dia 1</th>'
        '<th class="col-tvida" rowspan="2">TVida</th>'
        '<th class="head-stock" colspan="2">Inventario</th>'
        '<th class="head-sales" colspan="1">Facturacion desde dia 1</th>'
        '<th class="head-rotation" colspan="1">Rotacion</th>'
        "</tr>"
        '<tr><th class="col-entrada">Entrada</th><th class="col-existencia">Existencia Fisica</th><th class="col-facturadas">Unidades Facturadas</th><th class="col-rotacion">%Rotacion</th></tr>'
        f"</thead><tbody>{body_html}</tbody></table></div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def _shipment_row_html_style_daily(row: pd.Series) -> str:
    row_class = "wally-total-row" if str(row["Embarque"]).strip().lower() == "total" else ""
    return (
        f'<tr class="{row_class}">'
        f'<td class="wally-shipment col-embarque">{escape(str(row["Embarque"]))}</td>'
        f'<td class="wally-date col-fecha">{escape(str(row["Fecha Entrada Dia 1"]))}</td>'
        f'<td class="col-tvida">{_num(row["TVida"])}</td>'
        f'<td class="col-entrada">{_num(row["Entrada"])}</td>'
        f'<td class="col-existencia">{_num(row["Existencia Fisica"])}</td>'
        f'<td class="col-facturadas">{_num(row["Unidades Facturadas"])}</td>'
        f'<td class="col-rotacion">{_format_pct(row["%Rotacion"])}</td>'
        "</tr>"
    )


def render_branch_stock_executive_table(df: pd.DataFrame) -> None:
    if df.empty:
        st.info("No hay datos de existencia por sucursal para mostrar.")
        return

    table_df = df.copy()
    if "Ranking" not in table_df.columns:
        table_df.insert(0, "Ranking", range(1, len(table_df) + 1))

    total_exist = int(table_df["Existencia"].sum()) if "Existencia" in table_df.columns else 0

    rows_html = []
    for _, row in table_df.iterrows():
        rank = row["Ranking"]
        sucursal = escape(str(row["Sucursal"]))
        exist = _num(row["Existencia"])
        rows_html.append(
            f'<tr>'
            f'<td class="wally-rank">{rank}</td>'
            f'<td class="wally-branch">{sucursal}</td>'
            f'<td class="wally-stock">{exist}</td>'
            f'</tr>'
        )

    rows_html.append(
        f'<tr class="wally-total-row">'
        f'<td class="wally-rank">-</td>'
        f'<td class="wally-branch">Total</td>'
        f'<td class="wally-stock">{_num(total_exist)}</td>'
        f'</tr>'
    )

    body_html = "".join(rows_html)
    html = (
        "<style>"
        ".wally-branch-stock-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:12px}"
        "table.wally-branch-stock-table{width:auto;min-width:380px;border-collapse:separate;border-spacing:0;font-size:.78rem;color:#0f172a;table-layout:auto}"
        ".wally-branch-stock-table th,.wally-branch-stock-table td{padding:7px 14px;border-right:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;white-space:nowrap;line-height:1.2}"
        ".wally-branch-stock-table thead tr th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:800!important;letter-spacing:0}"
        ".wally-branch-stock-table .wally-rank{width:60px;text-align:center;color:#334155;background:#f8fafc;font-weight:700}"
        ".wally-branch-stock-table .wally-branch{min-width:160px;text-align:left;font-weight:720;color:#0f172a;background:#fff}"
        ".wally-branch-stock-table .wally-stock{min-width:140px;text-align:right;font-weight:800;color:#0f172a;background:#fff}"
        ".wally-branch-stock-table .wally-total-row td{background:#fff7ed!important;color:#7c2d12!important;font-weight:850!important}"
        "</style>"
        '<div class="wally-branch-stock-wrap"><table class="wally-branch-stock-table"><thead>'
        "<tr>"
        '<th>Ranking</th>'
        '<th>Sucursal</th>'
        '<th>Existencia</th>'
        "</tr>"
        f"</thead><tbody>{body_html}</tbody></table></div>"
    )
    st.markdown(html, unsafe_allow_html=True)


EXCLUDED_MATRIX_SUCURSALES = {
    "BASSHERT",
    "BASHHERT",
    "BOD. MAYORISTA",
    "BOD. IMPERFECTOS",
    "UNIFORMES",
    "ON-LINE",
    "ARREGLOS",
    "CONTRA ENTREGA ONL",
}


def render_branch_line_matrix_executive_table(df: pd.DataFrame) -> None:
    if df.empty or "Sucursal" not in df.columns or "Linea" not in df.columns or "ExistFisica" not in df.columns:
        st.info("No hay datos para generar la matriz de existencias por sucursal y línea.")
        return

    filtered_df = df[~df["Sucursal"].astype(str).str.strip().str.upper().isin(EXCLUDED_MATRIX_SUCURSALES)]
    if filtered_df.empty:
        st.info("No hay datos para mostrar en la matriz.")
        return

    pivot = filtered_df.pivot_table(
        index="Linea",
        columns="Sucursal",
        values="ExistFisica",
        aggfunc="sum",
        fill_value=0,
    )
    if pivot.empty:
        st.info("No hay datos para mostrar en la matriz.")
        return

    col_totals = pivot.sum(axis=0).sort_values(ascending=False)
    branch_order = [str(b) for b in col_totals.index if str(b).strip()]
    pivot = pivot[branch_order]

    pivot["Total Linea"] = pivot.sum(axis=1)
    pivot = pivot.sort_values(by="Total Linea", ascending=False)

    num_branches = len(branch_order)

    header_html = (
        "<thead>"
        "<tr>"
        '<th rowspan="2" class="wally-line-head">L&iacute;nea</th>'
        f'<th colspan="{num_branches}" class="wally-branch-group">Sucursal</th>'
        '<th rowspan="2" class="wally-total-head">Total L&iacute;nea</th>'
        "</tr>"
        "<tr>"
        + "".join(f'<th class="wally-branch-col">{escape(str(b))}</th>' for b in branch_order)
        + "</tr>"
        "</thead>"
    )

    rows_html = []
    for line_name, row in pivot.iterrows():
        cells = [f'<td class="wally-line-name">{escape(str(line_name))}</td>']
        for b in branch_order:
            val = int(row[b])
            cell_class = "wally-zero-cell" if val == 0 else "wally-val-cell"
            cells.append(f'<td class="{cell_class}">{_num(val)}</td>')
        cells.append(f'<td class="wally-row-total">{_num(int(row["Total Linea"]))}</td>')
        rows_html.append(f'<tr>{"".join(cells)}</tr>')

    total_cells = ['<td class="wally-line-name">Total sucursal</td>']
    for b in branch_order:
        total_cells.append(f'<td>{_num(int(col_totals[b]))}</td>')
    total_general = int(pivot["Total Linea"].sum())
    total_cells.append(f'<td>{_num(total_general)}</td>')
    rows_html.append(f'<tr class="wally-total-row">{"".join(total_cells)}</tr>')

    body_html = "".join(rows_html)

    html = (
        "<style>"
        ".wally-matrix-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:14px}"
        "table.wally-matrix-table{width:auto;min-width:100%;border-collapse:separate;border-spacing:0;font-size:.78rem;color:#0f172a;table-layout:auto}"
        ".wally-matrix-table th,.wally-matrix-table td{padding:7px 12px;border-right:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;white-space:nowrap;line-height:1.2}"
        ".wally-matrix-table thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:800!important;letter-spacing:0}"
        ".wally-matrix-table thead tr:first-child th.wally-branch-group{background:#0f1f33!important;color:#60a5fa!important;font-size:.85rem;letter-spacing:.05em;text-transform:uppercase}"
        ".wally-matrix-table thead tr:nth-child(2) th{background:#f1f5f9!important;color:#0f172a!important;text-align:center;font-weight:760;font-size:.76rem}"
        ".wally-matrix-table .wally-line-name{min-width:140px;text-align:left;font-weight:750;color:#0f172a;background:#fff;position:sticky;left:0;z-index:1}"
        ".wally-matrix-table td{text-align:right;background:#fff}"
        ".wally-matrix-table td.wally-zero-cell{color:#94a3b8;font-weight:400}"
        ".wally-matrix-table td.wally-val-cell{color:#0f172a;font-weight:700}"
        ".wally-matrix-table td.wally-row-total{background:#f8fafc;color:#1e3a8a;font-weight:850}"
        ".wally-matrix-table .wally-total-row td{background:#fff7ed!important;color:#7c2d12!important;font-weight:850!important}"
        "</style>"
        f'<div class="wally-matrix-wrap"><table class="wally-matrix-table">{header_html}<tbody>{body_html}</tbody></table></div>'
    )
    st.markdown(html, unsafe_allow_html=True)


def render_single_line_subline_matrix_executive_table(df: pd.DataFrame, line_token: str, line_label: str) -> None:
    if df.empty or "Sucursal" not in df.columns or "Linea" not in df.columns or "Sublinea" not in df.columns or "ExistFisica" not in df.columns:
        st.info(f"No hay datos para generar la matriz de existencias para {line_label}.")
        return

    filtered = df[~df["Sucursal"].astype(str).str.strip().str.upper().isin(EXCLUDED_MATRIX_SUCURSALES)].copy()
    line_mask = filtered["Linea"].astype(str).str.strip().str.upper().str.contains(line_token.upper())
    filtered = filtered[line_mask]

    if filtered.empty:
        st.info(f"No hay existencias de {line_label} para mostrar en la matriz.")
        return

    pivot = filtered.pivot_table(
        index="Sublinea",
        columns="Sucursal",
        values="ExistFisica",
        aggfunc="sum",
        fill_value=0,
    )
    if pivot.empty:
        st.info(f"No hay datos para mostrar en la matriz de sublíneas de {line_label}.")
        return

    col_totals = pivot.sum(axis=0).sort_values(ascending=False)
    branch_order = [str(b) for b in col_totals.index if str(b).strip()]
    pivot = pivot[branch_order]

    pivot["Total"] = pivot.sum(axis=1)
    pivot = pivot.sort_values(by="Total", ascending=False)

    num_branches = len(branch_order)

    header_html = (
        "<thead>"
        "<tr>"
        '<th rowspan="2" class="wally-subline-head">Subl&iacute;nea</th>'
        f'<th colspan="{num_branches}" class="wally-branch-group">Sucursal</th>'
        '<th rowspan="2" class="wally-total-head">Total</th>'
        "</tr>"
        "<tr>"
        + "".join(f'<th class="wally-branch-col">{escape(str(b))}</th>' for b in branch_order)
        + "</tr>"
        "</thead>"
    )

    rows_html = []
    for subline_name, row in pivot.iterrows():
        cells = [f'<td class="wally-subline-name">{escape(str(subline_name))}</td>']
        for b in branch_order:
            val = int(row[b])
            cell_class = "wally-zero-cell" if val == 0 else "wally-val-cell"
            cells.append(f'<td class="{cell_class}">{_num(val)}</td>')
        cells.append(f'<td class="wally-row-total">{_num(int(row["Total"]))}</td>')
        rows_html.append(f'<tr>{"".join(cells)}</tr>')

    total_cells = ['<td class="wally-subline-name">Total sucursal</td>']
    for b in branch_order:
        total_cells.append(f'<td>{_num(int(col_totals[b]))}</td>')
    total_general = int(pivot["Total"].sum())
    total_cells.append(f'<td>{_num(total_general)}</td>')
    rows_html.append(f'<tr class="wally-total-row">{"".join(total_cells)}</tr>')

    body_html = "".join(rows_html)

    html = (
        "<style>"
        ".wally-single-subline-matrix-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:14px}"
        "table.wally-single-subline-matrix-table{width:auto;min-width:100%;border-collapse:separate;border-spacing:0;font-size:.78rem;color:#0f172a;table-layout:auto}"
        ".wally-single-subline-matrix-table th,.wally-single-subline-matrix-table td{padding:7px 12px;border-right:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;white-space:nowrap;line-height:1.2}"
        ".wally-single-subline-matrix-table thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:800!important;letter-spacing:0}"
        ".wally-single-subline-matrix-table thead tr:first-child th.wally-branch-group{background:#0f1f33!important;color:#60a5fa!important;font-size:.85rem;letter-spacing:.05em;text-transform:uppercase}"
        ".wally-single-subline-matrix-table thead tr:nth-child(2) th{background:#f1f5f9!important;color:#0f172a!important;text-align:center;font-weight:760;font-size:.76rem}"
        ".wally-single-subline-matrix-table .wally-subline-name{min-width:150px;text-align:left;font-weight:750;color:#0f172a;background:#fff;position:sticky;left:0;z-index:1}"
        ".wally-single-subline-matrix-table td{text-align:right;background:#fff}"
        ".wally-single-subline-matrix-table td.wally-zero-cell{color:#94a3b8;font-weight:400}"
        ".wally-single-subline-matrix-table td.wally-val-cell{color:#0f172a;font-weight:700}"
        ".wally-single-subline-matrix-table td.wally-row-total{background:#f8fafc;color:#1e3a8a;font-weight:850}"
        ".wally-single-subline-matrix-table .wally-total-row td{background:#fff7ed!important;color:#7c2d12!important;font-weight:850!important}"
        "</style>"
        f'<div class="wally-single-subline-matrix-wrap"><table class="wally-single-subline-matrix-table">{header_html}<tbody>{body_html}</tbody></table></div>'
    )
    st.markdown(html, unsafe_allow_html=True)


def render_basico_branch_matrix_executive_table(df: pd.DataFrame) -> None:
    from services.local_store import get_basicos_dict, get_fulfillment_by_reference

    basicos_map = get_basicos_dict()
    if not basicos_map:
        st.info("No hay referencias básicas registradas aún en el sistema. Ingrese a Configuración ➔ Importar Básicos para registrarlas.")
        return

    all_basico_names = sorted(set(basicos_map.values()))

    ful_df = get_fulfillment_by_reference()
    ful_by_basico = {}
    if not ful_df.empty:
        ful_df["ReferenciaClean"] = ful_df["Referencia"].astype(str).str.strip().str.upper()
        ful_df["Basico"] = ful_df["ReferenciaClean"].map(basicos_map)
        valid_ful = ful_df[ful_df["Basico"].notna() & (ful_df["Basico"] != "")]
        if not valid_ful.empty:
            for bas_name, grp in valid_ful.groupby("Basico"):
                ful_by_basico[bas_name] = {
                    "Pedido": int(grp["Pedido"].sum()),
                    "Liberado": int(grp["Liberado"].sum()),
                }

    filtered = pd.DataFrame()
    if not df.empty and "Sucursal" in df.columns and "Referencia" in df.columns and "ExistFisica" in df.columns:
        filtered = df[~df["Sucursal"].astype(str).str.strip().str.upper().isin(EXCLUDED_MATRIX_SUCURSALES)].copy()
        filtered["ReferenciaClean"] = filtered["Referencia"].astype(str).str.strip().str.upper()
        filtered["Basico"] = filtered["ReferenciaClean"].map(basicos_map)
        filtered = filtered[filtered["Basico"].notna() & (filtered["Basico"] != "")].copy()

    ingresado_by_basico = {}
    if not filtered.empty and "Entradas" in filtered.columns:
        ing_grp = filtered.groupby("Basico")["Entradas"].sum()
        ingresado_by_basico = {b: int(v) for b, v in ing_grp.items()}

    if not filtered.empty:
        pivot = filtered.pivot_table(
            index="Basico",
            columns="Sucursal",
            values="ExistFisica",
            aggfunc="sum",
            fill_value=0,
        )
    else:
        pivot = pd.DataFrame()

    pivot = pivot.reindex(index=all_basico_names, fill_value=0)

    if not pivot.empty and len(pivot.columns) > 0:
        col_totals = pivot.sum(axis=0).sort_values(ascending=False)
        branch_order = [str(b) for b in col_totals.index if str(b).strip()]
        pivot = pivot[branch_order]
    else:
        col_totals = pd.Series(dtype=int)
        branch_order = []

    pivot["Total Básico"] = pivot.sum(axis=1)

    pivot["_ped"] = [ful_by_basico.get(b, {}).get("Pedido", 0) for b in pivot.index]
    pivot = pivot.sort_values(by=["Total Básico", "_ped"], ascending=[False, False])
    pivot = pivot.drop(columns=["_ped"])

    num_branches = len(branch_order)

    header_html = (
        "<thead>"
        "<tr>"
        '<th rowspan="2" class="wally-subline-head">B&aacute;sico</th>'
        f'<th colspan="{num_branches + 1}" class="wally-branch-group">Existencia F&iacute;sica por Sucursal Activa</th>'
        '<th colspan="8" class="wally-fulfillment-group">Flujo y Cumplimiento de Pedidos</th>'
        "</tr>"
        "<tr>"
        + "".join(f'<th class="wally-branch-col">{escape(str(b))}</th>' for b in branch_order)
        + '<th class="wally-total-head">Total B&aacute;sico</th>'
        '<th class="wally-ful-col">Pedido</th>'
        '<th class="wally-ful-col">Liberado</th>'
        '<th class="wally-ful-col">Tr&aacute;nsito</th>'
        '<th class="wally-ful-col">Ingresado</th>'
        '<th class="wally-ful-col">PendLiberar</th>'
        '<th class="wally-ful-col">PendIngresar</th>'
        '<th class="wally-pct-col">%CumpLiberado</th>'
        '<th class="wally-pct-col">%CumpIngresado</th>'
        + "</tr>"
        "</thead>"
    )

    tot_pedido = 0
    tot_liberado = 0
    tot_ingresado = 0

    rows_html = []
    for basico_name, row in pivot.iterrows():
        f_info = ful_by_basico.get(basico_name, {"Pedido": 0, "Liberado": 0})
        ped = f_info["Pedido"]
        lib = f_info["Liberado"]
        ing = ingresado_by_basico.get(basico_name, 0)

        tra = max(0, lib - ing)
        pend_lib = max(0, ped - lib)
        pend_ing = max(0, ped - ing)

        cump_lib = (lib / ped * 100.0) if ped > 0 else 0.0
        cump_ing = (ing / ped * 100.0) if ped > 0 else 0.0

        tot_pedido += ped
        tot_liberado += lib
        tot_ingresado += ing

        cells = [
            f'<td class="wally-subline-name">{escape(str(basico_name))}</td>',
        ]
        for b in branch_order:
            val = int(row[b])
            cell_class = "wally-zero-cell" if val == 0 else "wally-val-cell"
            cells.append(f'<td class="{cell_class}">{_num(val)}</td>')

        cells.append(f'<td class="wally-row-total">{_num(int(row["Total Básico"]))}</td>')

        cells.extend([
            f'<td class="{"wally-zero-cell" if ped == 0 else "wally-ful-cell"}">{_num(ped)}</td>',
            f'<td class="{"wally-zero-cell" if lib == 0 else "wally-ful-cell"}">{_num(lib)}</td>',
            f'<td class="{"wally-zero-cell" if tra == 0 else "wally-ful-cell"}">{_num(tra)}</td>',
            f'<td class="{"wally-zero-cell" if ing == 0 else "wally-ful-cell"}">{_num(ing)}</td>',
            f'<td class="{"wally-zero-cell" if pend_lib == 0 else "wally-ful-cell"}">{_num(pend_lib)}</td>',
            f'<td class="{"wally-zero-cell" if pend_ing == 0 else "wally-ful-cell"}">{_num(pend_ing)}</td>',
            f'<td class="wally-pct-cell">{cump_lib:.1f}%</td>',
            f'<td class="wally-pct-cell">{cump_ing:.1f}%</td>',
        ])
        rows_html.append(f'<tr>{"".join(cells)}</tr>')

    tot_tra = max(0, tot_liberado - tot_ingresado)
    tot_pend_lib = max(0, tot_pedido - tot_liberado)
    tot_pend_ing = max(0, tot_pedido - tot_ingresado)
    tot_cump_lib = (tot_liberado / tot_pedido * 100.0) if tot_pedido > 0 else 0.0
    tot_cump_ing = (tot_ingresado / tot_pedido * 100.0) if tot_pedido > 0 else 0.0

    total_cells = [
        '<td class="wally-subline-name">Total sucursal</td>',
    ]
    for b in branch_order:
        total_cells.append(f'<td>{_num(int(col_totals[b]))}</td>')

    total_general = int(pivot["Total Básico"].sum())
    total_cells.append(f'<td>{_num(total_general)}</td>')

    total_cells.extend([
        f'<td>{_num(tot_pedido)}</td>',
        f'<td>{_num(tot_liberado)}</td>',
        f'<td>{_num(tot_tra)}</td>',
        f'<td>{_num(tot_ingresado)}</td>',
        f'<td>{_num(tot_pend_lib)}</td>',
        f'<td>{_num(tot_pend_ing)}</td>',
        f'<td>{tot_cump_lib:.1f}%</td>',
        f'<td>{tot_cump_ing:.1f}%</td>',
    ])
    rows_html.append(f'<tr class="wally-total-row">{"".join(total_cells)}</tr>')

    body_html = "".join(rows_html)

    html = (
        "<style>"
        ".wally-single-subline-matrix-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:14px}"
        "table.wally-single-subline-matrix-table{width:auto;min-width:100%;border-collapse:separate;border-spacing:0;font-size:.78rem;color:#0f172a;table-layout:auto}"
        ".wally-single-subline-matrix-table th,.wally-single-subline-matrix-table td{padding:7px 12px;border-right:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;white-space:nowrap;line-height:1.2}"
        ".wally-single-subline-matrix-table thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:800!important;letter-spacing:0}"
        ".wally-single-subline-matrix-table thead tr:first-child th.wally-branch-group{background:#0f1f33!important;color:#60a5fa!important;font-size:.85rem;letter-spacing:.05em;text-transform:uppercase}"
        ".wally-single-subline-matrix-table thead tr:first-child th.wally-fulfillment-group{background:#0f1f33!important;color:#38bdf8!important;font-size:.85rem;letter-spacing:.05em;text-transform:uppercase}"
        ".wally-single-subline-matrix-table thead tr:nth-child(2) th{background:#f1f5f9!important;color:#0f172a!important;text-align:center;font-weight:760;font-size:.76rem}"
        ".wally-single-subline-matrix-table .wally-subline-name{min-width:150px;text-align:left;font-weight:750;color:#0f172a;background:#fff;position:sticky;left:0;z-index:1}"
        ".wally-single-subline-matrix-table td{text-align:right;background:#fff}"
        ".wally-single-subline-matrix-table td.wally-zero-cell{color:#94a3b8;font-weight:400}"
        ".wally-single-subline-matrix-table td.wally-val-cell{color:#0f172a;font-weight:700}"
        ".wally-single-subline-matrix-table td.wally-ful-cell{background:#f8fafc;color:#1e293b;font-weight:600}"
        ".wally-single-subline-matrix-table td.wally-pct-cell{background:#f1f5f9;color:#0369a1;font-weight:700}"
        ".wally-single-subline-matrix-table td.wally-row-total{background:#f8fafc;color:#1e3a8a;font-weight:850}"
        ".wally-single-subline-matrix-table .wally-total-row td{background:#fff7ed!important;color:#7c2d12!important;font-weight:850!important}"
        "</style>"
        f'<div class="wally-single-subline-matrix-wrap"><table class="wally-single-subline-matrix-table">{header_html}<tbody>{body_html}</tbody></table></div>'
    )
    st.markdown(html, unsafe_allow_html=True)


def render_basico_color_branch_matrix_executive_table(df: pd.DataFrame) -> None:
    from services.local_store import get_basicos_dict, get_fulfillment_by_reference

    basicos_map = get_basicos_dict()
    if not basicos_map:
        st.info("No hay referencias básicas registradas aún en el sistema. Ingrese a Configuración ➔ Importar Básicos para registrarlas.")
        return

    all_basico_names = sorted(set(basicos_map.values()))

    basico_to_refs = {}
    for ref, b_name in basicos_map.items():
        basico_to_refs.setdefault(b_name, set()).add(ref)

    ful_df = get_fulfillment_by_reference()
    ful_by_bas_col = {}
    ful_refs_by_bas_col = {}
    if not ful_df.empty:
        ful_df["ReferenciaClean"] = ful_df["Referencia"].astype(str).str.strip().str.upper()
        ful_df["Basico"] = ful_df["ReferenciaClean"].map(basicos_map)
        ful_df["ColorClean"] = ful_df["Color"].astype(str).str.strip().str.upper()
        valid_ful = ful_df[ful_df["Basico"].notna() & (ful_df["Basico"] != "")]
        if not valid_ful.empty:
            for (b_name, c_name), grp in valid_ful.groupby(["Basico", "ColorClean"]):
                ful_by_bas_col[(b_name, c_name)] = {
                    "Pedido": int(grp["Pedido"].sum()),
                    "Liberado": int(grp["Liberado"].sum()),
                }
                ful_refs_by_bas_col[(b_name, c_name)] = set(grp["ReferenciaClean"].unique())

    filtered = pd.DataFrame()
    if not df.empty and "Sucursal" in df.columns and "Referencia" in df.columns and "Color" in df.columns and "ExistFisica" in df.columns:
        filtered = df[~df["Sucursal"].astype(str).str.strip().str.upper().isin(EXCLUDED_MATRIX_SUCURSALES)].copy()
        filtered["ReferenciaClean"] = filtered["Referencia"].astype(str).str.strip().str.upper()
        filtered["Basico"] = filtered["ReferenciaClean"].map(basicos_map)
        filtered["ColorClean"] = filtered["Color"].astype(str).str.strip().str.upper()
        filtered = filtered[filtered["Basico"].notna() & (filtered["Basico"] != "")].copy()

    ingresado_by_bas_col = {}
    if not filtered.empty and "Entradas" in filtered.columns:
        ing_grp = filtered.groupby(["Basico", "ColorClean"])["Entradas"].sum()
        ingresado_by_bas_col = {k: int(v) for k, v in ing_grp.items()}

    inv_pairs = set(filtered[["Basico", "ColorClean"]].itertuples(index=False, name=None)) if not filtered.empty else set()
    ful_pairs = set(ful_by_bas_col.keys())
    ing_pairs = set(ingresado_by_bas_col.keys())
    all_pairs = sorted(inv_pairs.union(ful_pairs).union(ing_pairs))

    basicos_in_pairs = set(b for b, c in all_pairs)
    for b in all_basico_names:
        if b not in basicos_in_pairs:
            all_pairs.append((b, "SIN REGISTRO"))

    all_pairs = sorted(all_pairs, key=lambda x: (x[0], x[1]))

    if not filtered.empty:
        pivot = filtered.pivot_table(
            index=["Basico", "ColorClean"],
            columns="Sucursal",
            values="ExistFisica",
            aggfunc="sum",
            fill_value=0,
        )
    else:
        pivot = pd.DataFrame()

    pivot = pivot.reindex(index=pd.MultiIndex.from_tuples(all_pairs, names=["Basico", "ColorClean"]), fill_value=0)

    ref_map = {}
    if not filtered.empty:
        grouped_refs = filtered.groupby(["Basico", "ColorClean"])["ReferenciaClean"].unique()
        for (bas_name, col_name), ref_arr in grouped_refs.items():
            refs_set = set(str(r) for r in ref_arr if str(r).strip())
            refs_set.update(ful_refs_by_bas_col.get((bas_name, col_name), set()))
            ref_map[(bas_name, col_name)] = ", ".join(sorted(refs_set))

    for (bas_name, col_name) in all_pairs:
        if (bas_name, col_name) not in ref_map:
            if col_name == "SIN REGISTRO":
                reg_refs = sorted(basico_to_refs.get(bas_name, []))
                ref_map[(bas_name, col_name)] = f"Referencias registradas en básico: {', '.join(reg_refs)}" if reg_refs else "Sin referencias"
            else:
                refs_set = ful_refs_by_bas_col.get((bas_name, col_name), set())
                ref_map[(bas_name, col_name)] = ", ".join(sorted(refs_set)) if refs_set else "Sin referencias registradas"

    if not pivot.empty and len(pivot.columns) > 0:
        col_totals = pivot.sum(axis=0).sort_values(ascending=False)
        branch_order = [str(b) for b in col_totals.index if str(b).strip()]
        pivot = pivot[branch_order]
    else:
        col_totals = pd.Series(dtype=int)
        branch_order = []

    num_branches = len(branch_order)

    header_html = (
        "<thead>"
        "<tr>"
        '<th rowspan="2" class="wally-subline-head">B&aacute;sico</th>'
        '<th rowspan="2" class="wally-color-head">Color</th>'
        f'<th colspan="{num_branches + 1}" class="wally-branch-group">Existencia F&iacute;sica por Sucursal Activa</th>'
        '<th colspan="8" class="wally-fulfillment-group">Flujo y Cumplimiento de Pedidos</th>'
        "</tr>"
        "<tr>"
        + "".join(f'<th class="wally-branch-col">{escape(str(b))}</th>' for b in branch_order)
        + '<th class="wally-total-head">Total</th>'
        '<th class="wally-ful-col">Pedido</th>'
        '<th class="wally-ful-col">Liberado</th>'
        '<th class="wally-ful-col">Tr&aacute;nsito</th>'
        '<th class="wally-ful-col">Ingresado</th>'
        '<th class="wally-ful-col">PendLiberar</th>'
        '<th class="wally-ful-col">PendIngresar</th>'
        '<th class="wally-pct-col">%CumpLiberado</th>'
        '<th class="wally-pct-col">%CumpIngresado</th>'
        + "</tr>"
        "</thead>"
    )

    rows_html = []
    basico_groups = pivot.groupby(level="Basico", sort=False)
    group_totals = {bas_name: grp.sum().sum() for bas_name, grp in basico_groups}
    sorted_basicos = sorted(group_totals.keys(), key=lambda k: (group_totals[k], k), reverse=True)

    tot_gen_ped = 0
    tot_gen_lib = 0
    tot_gen_ing = 0

    for basico_name in sorted_basicos:
        grp = pivot.loc[basico_name]
        grp_totals = grp.sum(axis=1).sort_values(ascending=False)

        sub_ped = 0
        sub_lib = 0
        sub_ing = 0

        for color_name in grp_totals.index:
            row = grp.loc[color_name]
            row_total = int(row.sum())

            f_info = ful_by_bas_col.get((basico_name, color_name), {"Pedido": 0, "Liberado": 0})
            ped = f_info["Pedido"]
            lib = f_info["Liberado"]
            ing = ingresado_by_bas_col.get((basico_name, color_name), 0)

            tra = max(0, lib - ing)
            pend_lib = max(0, ped - lib)
            pend_ing = max(0, ped - ing)

            cump_lib = (lib / ped * 100.0) if ped > 0 else 0.0
            cump_ing = (ing / ped * 100.0) if ped > 0 else 0.0

            sub_ped += ped
            sub_lib += lib
            sub_ing += ing

            refs_str = ref_map.get((basico_name, color_name), "")
            title_attr = f'title="Referencias incluidas: {escape(refs_str)}"' if refs_str else 'title="Sin referencias registradas"'

            cells = [
                f'<td class="wally-subline-name">{escape(str(basico_name))}</td>',
                f'<td class="wally-color-name" {title_attr}>{escape(str(color_name))}</td>',
            ]
            for b in branch_order:
                val = int(row[b])
                cell_class = "wally-zero-cell" if val == 0 else "wally-val-cell"
                cells.append(f'<td class="{cell_class}">{_num(val)}</td>')

            cells.append(f'<td class="wally-row-total">{_num(row_total)}</td>')

            cells.extend([
                f'<td class="{"wally-zero-cell" if ped == 0 else "wally-ful-cell"}">{_num(ped)}</td>',
                f'<td class="{"wally-zero-cell" if lib == 0 else "wally-ful-cell"}">{_num(lib)}</td>',
                f'<td class="{"wally-zero-cell" if tra == 0 else "wally-ful-cell"}">{_num(tra)}</td>',
                f'<td class="{"wally-zero-cell" if ing == 0 else "wally-ful-cell"}">{_num(ing)}</td>',
                f'<td class="{"wally-zero-cell" if pend_lib == 0 else "wally-ful-cell"}">{_num(pend_lib)}</td>',
                f'<td class="{"wally-zero-cell" if pend_ing == 0 else "wally-ful-cell"}">{_num(pend_ing)}</td>',
                f'<td class="wally-pct-cell">{cump_lib:.1f}%</td>',
                f'<td class="wally-pct-cell">{cump_ing:.1f}%</td>',
            ])
            rows_html.append(f'<tr>{"".join(cells)}</tr>')

        tot_gen_ped += sub_ped
        tot_gen_lib += sub_lib
        tot_gen_ing += sub_ing

        # Subtotal Row for this Basico
        subtotal_series = grp.sum(axis=0)
        subtotal_grand = int(subtotal_series.sum())

        sub_tra = max(0, sub_lib - sub_ing)
        sub_pend_lib = max(0, sub_ped - sub_lib)
        sub_pend_ing = max(0, sub_ped - sub_ing)
        sub_cump_lib = (sub_lib / sub_ped * 100.0) if sub_ped > 0 else 0.0
        sub_cump_ing = (sub_ing / sub_ped * 100.0) if sub_ped > 0 else 0.0

        sub_cells = [
            f'<td class="wally-subtotal-label" colspan="2">Subtotal {escape(str(basico_name))}</td>',
        ]
        for b in branch_order:
            sub_val = int(subtotal_series[b])
            sub_cells.append(f'<td>{_num(sub_val)}</td>')

        sub_cells.append(f'<td>{_num(subtotal_grand)}</td>')

        sub_cells.extend([
            f'<td>{_num(sub_ped)}</td>',
            f'<td>{_num(sub_lib)}</td>',
            f'<td>{_num(sub_tra)}</td>',
            f'<td>{_num(sub_ing)}</td>',
            f'<td>{_num(sub_pend_lib)}</td>',
            f'<td>{_num(sub_pend_ing)}</td>',
            f'<td>{sub_cump_lib:.1f}%</td>',
            f'<td>{sub_cump_ing:.1f}%</td>',
        ])
        rows_html.append(f'<tr class="wally-subtotal-row">{"".join(sub_cells)}</tr>')

    # General Total Row
    tot_gen_tra = max(0, tot_gen_lib - tot_gen_ing)
    tot_gen_pend_lib = max(0, tot_gen_ped - tot_gen_lib)
    tot_gen_pend_ing = max(0, tot_gen_ped - tot_gen_ing)
    tot_gen_cump_lib = (tot_gen_lib / tot_gen_ped * 100.0) if tot_gen_ped > 0 else 0.0
    tot_gen_cump_ing = (tot_gen_ing / tot_gen_ped * 100.0) if tot_gen_ped > 0 else 0.0

    total_cells = [
        '<td class="wally-subline-name" colspan="2">Total general sucursal</td>',
    ]
    for b in branch_order:
        total_cells.append(f'<td>{_num(int(col_totals[b]))}</td>')

    total_general = int(pivot.sum().sum())
    total_cells.append(f'<td>{_num(total_general)}</td>')

    total_cells.extend([
        f'<td>{_num(tot_gen_ped)}</td>',
        f'<td>{_num(tot_gen_lib)}</td>',
        f'<td>{_num(tot_gen_tra)}</td>',
        f'<td>{_num(tot_gen_ing)}</td>',
        f'<td>{_num(tot_gen_pend_lib)}</td>',
        f'<td>{_num(tot_gen_pend_ing)}</td>',
        f'<td>{tot_gen_cump_lib:.1f}%</td>',
        f'<td>{tot_gen_cump_ing:.1f}%</td>',
    ])
    rows_html.append(f'<tr class="wally-total-row">{"".join(total_cells)}</tr>')

    body_html = "".join(rows_html)

    html = (
        "<style>"
        ".wally-basico-color-matrix-wrap{width:max-content;max-width:100%;overflow-x:auto;border:1px solid #d8dee8;border-radius:8px;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.045);margin-bottom:14px}"
        "table.wally-basico-color-matrix-table{width:auto;min-width:100%;border-collapse:separate;border-spacing:0;font-size:.78rem;color:#0f172a;table-layout:auto}"
        ".wally-basico-color-matrix-table th,.wally-basico-color-matrix-table td{padding:7px 12px;border-right:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;white-space:nowrap;line-height:1.2}"
        ".wally-basico-color-matrix-table thead tr:first-child th{background:#0f1f33!important;color:#ffffff!important;text-align:center;font-weight:800!important;letter-spacing:0}"
        ".wally-basico-color-matrix-table thead tr:first-child th.wally-branch-group{background:#0f1f33!important;color:#60a5fa!important;font-size:.85rem;letter-spacing:.05em;text-transform:uppercase}"
        ".wally-basico-color-matrix-table thead tr:first-child th.wally-fulfillment-group{background:#0f1f33!important;color:#38bdf8!important;font-size:.85rem;letter-spacing:.05em;text-transform:uppercase}"
        ".wally-basico-color-matrix-table thead tr:nth-child(2) th{background:#f1f5f9!important;color:#0f172a!important;text-align:center;font-weight:760;font-size:.76rem}"
        ".wally-basico-color-matrix-table .wally-subline-name{min-width:140px;text-align:left;font-weight:750;color:#0f172a;background:#fff;position:sticky;left:0;z-index:1}"
        ".wally-basico-color-matrix-table .wally-color-name{min-width:120px;text-align:left;font-weight:600;color:#1e40af;background:#fff;cursor:help}"
        ".wally-basico-color-matrix-table .wally-color-name:hover{background:#f0f9ff!important;text-decoration:underline}"
        ".wally-basico-color-matrix-table td{text-align:right;background:#fff}"
        ".wally-basico-color-matrix-table td.wally-zero-cell{color:#94a3b8;font-weight:400}"
        ".wally-basico-color-matrix-table td.wally-val-cell{color:#0f172a;font-weight:700}"
        ".wally-basico-color-matrix-table td.wally-ful-cell{background:#f8fafc;color:#1e293b;font-weight:600}"
        ".wally-basico-color-matrix-table td.wally-pct-cell{background:#f1f5f9;color:#0369a1;font-weight:700}"
        ".wally-basico-color-matrix-table td.wally-row-total{background:#f8fafc;color:#1e3a8a;font-weight:850}"
        ".wally-basico-color-matrix-table .wally-subtotal-row td{background:#eff6ff!important;color:#1e40af!important;font-weight:800!important;text-align:right}"
        ".wally-basico-color-matrix-table .wally-subtotal-row td.wally-subtotal-label{text-align:left!important;font-weight:850!important}"
        ".wally-basico-color-matrix-table .wally-total-row td{background:#fff7ed!important;color:#7c2d12!important;font-weight:850!important}"
        "</style>"
        f'<div class="wally-basico-color-matrix-wrap"><table class="wally-basico-color-matrix-table">{header_html}<tbody>{body_html}</tbody></table></div>'
    )
    st.markdown(html, unsafe_allow_html=True)



