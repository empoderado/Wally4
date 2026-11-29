from __future__ import annotations

from datetime import datetime
from html import escape

import pandas as pd
import plotly.express as px
import streamlit as st

from services import db
from services.calculations import kpis_sucursal
from services.charts import WALLY_COLORS, apply_chart_theme
from services.catalog import get_code
from services.exports import dataframe_to_excel_bytes, export_filename
from services.filters import date_sidebar
from services.formatting import money, number, percent
from services.report_controls import chart_type_control, color_picker, metric_control, render_custom_chart, top_n_control
from services.ui import code_footer, metric_card, page_title, section_title, warning_box


BRANCH_TABLE_COLUMNS = [
    "Ranking",
    "Sucursal",
    "Unidades",
    "VentaNetaQ",
    "Facturas",
    "Upt",
    "FactProm",
    "VrPromedioUnidad",
    "MargenQ",
    "%Margen",
    "DescuentoQ",
    "%Desc",
    "%VentaSuc",
    "Semáforo",
]

BRANCH_TABLE_LABELS = {
    "Ranking": "Ranking",
    "Sucursal": "Sucursal",
    "Unidades": "Unidades",
    "VentaNetaQ": "Venta Neta Q",
    "Facturas": "Facturas",
    "Upt": "UPT",
    "FactProm": "Ticket Promedio",
    "VrPromedioUnidad": "Vr Unidad Promedio",
    "MargenQ": "Margen Q",
    "%Margen": "% Margen",
    "DescuentoQ": "Descuento Q",
    "%Desc": "% Descuento",
    "%VentaSuc": "% Venta Sucursal",
    "Semáforo": "Semaforo",
}


@st.cache_data(ttl=300, show_spinner=False)
def _load_dashboard(start_date, end_date) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    start, end = db.date_params(start_date, end_date)
    summary = db.read_sql(
        f"""
        SELECT
            SUM(ISNULL(VentaNetaQ, 0)) AS VentaNetaQ,
            SUM(ISNULL(Unidades, 0)) AS Unidades,
            COUNT(DISTINCT CASE WHEN Trn = 'FV' THEN Numero END) AS Facturas,
            SUM(ISNULL(VentaBruta, 0)) AS VentaBruta,
            SUM(ISNULL(DescuentoValor, 0)) AS DescuentoQ,
            SUM(ISNULL(CostoTotal, 0)) AS CostoTotal,
            SUM(ISNULL(VentaNetaQ, 0)) / 1.12 - SUM(ISNULL(CostoTotal, 0)) AS MargenQ
        FROM {db.VIEW_VENTAS}
        WHERE Fecha >= ? AND Fecha < DATEADD(day, 1, ?)
        """,
        (start, end),
    )
    by_branch = db.read_sql(
        f"""
        SELECT
            Sucursal,
            SUM(ISNULL(VentaNetaQ, 0)) AS VentaNetaQ,
            SUM(ISNULL(Unidades, 0)) AS Unidades,
            COUNT(DISTINCT CASE WHEN Trn = 'FV' THEN Numero END) AS Facturas
            ,SUM(ISNULL(VentaBruta, 0)) AS VentaBruta
            ,SUM(ISNULL(DescuentoValor, 0)) AS DescuentoQ
            ,SUM(ISNULL(CostoTotal, 0)) AS CostoTotal
            ,SUM(ISNULL(VentaNetaQ, 0)) / 1.12 - SUM(ISNULL(CostoTotal, 0)) AS MargenQ
        FROM {db.VIEW_VENTAS}
        WHERE Fecha >= ? AND Fecha < DATEADD(day, 1, ?)
        GROUP BY Sucursal
        ORDER BY VentaNetaQ DESC
        """,
        (start, end),
    )
    by_hour = db.read_sql(
        f"""
        SELECT
            CASE
                WHEN DATEPART(hour, CAST(HoraDocumento AS time)) = 0 THEN 24
                ELSE DATEPART(hour, CAST(HoraDocumento AS time))
            END AS Hora,
            SUM(ISNULL(VentaNetaQ, 0)) AS VentaNetaQ,
            SUM(ISNULL(Unidades, 0)) AS Unidades
        FROM {db.VIEW_VENTAS}
        WHERE Fecha >= ? AND Fecha < DATEADD(day, 1, ?)
          AND (
                DATEPART(hour, CAST(HoraDocumento AS time)) BETWEEN 8 AND 23
                OR DATEPART(hour, CAST(HoraDocumento AS time)) = 0
          )
        GROUP BY
            CASE
                WHEN DATEPART(hour, CAST(HoraDocumento AS time)) = 0 THEN 24
                ELSE DATEPART(hour, CAST(HoraDocumento AS time))
            END
        ORDER BY Hora
        """,
        (start, end),
    )
    if by_hour.empty or "Hora" not in by_hour.columns:
        by_hour = pd.DataFrame({"Hora": list(range(8, 25)), "VentaNetaQ": 0, "Unidades": 0})
    else:
        by_hour = (
            by_hour.set_index("Hora")
            .reindex(range(8, 25), fill_value=0)
            .rename_axis("Hora")
            .reset_index()
        )
    by_hour["HoraLabel"] = by_hour["Hora"].map(lambda hour: "24:00" if int(hour) == 24 else f"{int(hour):02d}:00")
    return summary, by_branch, by_hour


def _shift_year(value: datetime, years: int = -1) -> datetime:
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


def _load_summary_range(start_dt: datetime, end_dt: datetime) -> pd.DataFrame:
    return db.read_sql(
        f"""
        SELECT
            SUM(ISNULL(VentaNetaQ, 0)) AS VentaNetaQ,
            SUM(ISNULL(Unidades, 0)) AS Unidades,
            COUNT(DISTINCT CASE WHEN Trn = 'FV' THEN Numero END) AS Facturas,
            SUM(ISNULL(VentaBruta, 0)) AS VentaBruta,
            SUM(ISNULL(DescuentoValor, 0)) AS DescuentoQ,
            SUM(ISNULL(CostoTotal, 0)) AS CostoTotal,
            SUM(ISNULL(VentaNetaQ, 0)) / 1.12 - SUM(ISNULL(CostoTotal, 0)) AS MargenQ
        FROM {db.VIEW_VENTAS}
        WHERE Fecha >= ? AND Fecha <= ?
        """,
        (start_dt, end_dt),
    )


def _load_mtd_summary(month_start: datetime, current_dt: datetime) -> pd.DataFrame:
    return _load_summary_range(month_start, current_dt)


def _load_budget_for_range(start_str: str, end_str: str) -> tuple[float, float]:
    try:
        from services.branches import normalize_branch
        from services.local_store import connect

        conn = connect()
        try:
            user_branch = st.session_state.get("user_branch")
            user_role = st.session_state.get("user_role")
            if user_branch and user_role == "Encargado Tienda":
                norm_b = normalize_branch(user_branch)
                row = conn.execute(
                    """
                    SELECT COALESCE(SUM(valor_presupuesto), 0), COALESCE(SUM(unidades), 0)
                    FROM pto_sucursal
                    WHERE fecha BETWEEN ? AND ? AND UPPER(TRIM(nombre_sucursal)) = ?
                    """,
                    (start_str, end_str, norm_b),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT COALESCE(SUM(valor_presupuesto), 0), COALESCE(SUM(unidades), 0)
                    FROM pto_sucursal
                    WHERE fecha BETWEEN ? AND ?
                    """,
                    (start_str, end_str),
                ).fetchone()
        finally:
            conn.close()
        if row:
            return float(row[0] or 0.0), float(row[1] or 0.0)
    except Exception:
        pass
    return 0.0, 0.0


def _yoy_delta(current: float, previous: float, prev_year: int) -> tuple[str, bool | None]:
    if previous <= 0:
        return "", None
    diff_pct = (current - previous) / previous
    sign = "+" if diff_pct >= 0 else ""
    return f"{sign}{percent(diff_pct)} vs {prev_year}", diff_pct >= 0


def _render_kpi_cards(
    summary_df: pd.DataFrame,
    budget_q: float = 0.0,
    budget_u: float = 0.0,
    yoy_df: pd.DataFrame | None = None,
    prev_year: int | None = None,
    card_variant: str = "",
) -> None:
    if summary_df is None or summary_df.empty:
        venta = unidades = facturas = margen = 0.0
    else:
        row = summary_df.iloc[0].fillna(0)
        venta = float(row.get("VentaNetaQ", 0) or 0)
        unidades = float(row.get("Unidades", 0) or 0)
        facturas = float(row.get("Facturas", 0) or 0)
        margen = float(row.get("MargenQ", 0) or 0)
    ticket = venta / facturas if facturas else 0.0
    upt = unidades / facturas if facturas else 0.0
    vr_unidad = venta / unidades if unidades else 0.0

    y_venta = y_unidades = y_facturas = y_ticket = y_upt = y_vr = 0.0
    if yoy_df is not None and not yoy_df.empty:
        yrow = yoy_df.iloc[0].fillna(0)
        y_venta = float(yrow.get("VentaNetaQ", 0) or 0)
        y_unidades = float(yrow.get("Unidades", 0) or 0)
        y_facturas = float(yrow.get("Facturas", 0) or 0)
        y_ticket = y_venta / y_facturas if y_facturas else 0.0
        y_upt = y_unidades / y_facturas if y_facturas else 0.0
        y_vr = y_venta / y_unidades if y_unidades else 0.0

    ref_year = prev_year or (datetime.now().year - 1)

    if budget_q > 0:
        cumpl_q = venta / budget_q
        d_venta, p_venta = f"{percent(cumpl_q)} Pto", cumpl_q >= 1.0
    else:
        d_venta, p_venta = _yoy_delta(venta, y_venta, ref_year)

    if budget_u > 0:
        cumpl_u = unidades / budget_u
        d_unid, p_unid = f"{percent(cumpl_u)} Pto", cumpl_u >= 1.0
    else:
        d_unid, p_unid = _yoy_delta(unidades, y_unidades, ref_year)

    d_fact, p_fact = _yoy_delta(facturas, y_facturas, ref_year)
    d_tick, p_tick = _yoy_delta(ticket, y_ticket, ref_year)
    d_upt, p_upt = _yoy_delta(upt, y_upt, ref_year)
    d_vr, p_vr = _yoy_delta(vr_unidad, y_vr, ref_year)

    margen_pct = margen / (venta / 1.12) if venta else 0.0

    cols = st.columns(7)
    with cols[0]:
        metric_card("Venta Neta Q", money(venta), d_venta, positive=p_venta, card_variant=card_variant)
    with cols[1]:
        metric_card("Unidades", number(unidades), d_unid, positive=p_unid, card_variant=card_variant)
    with cols[2]:
        metric_card("Facturas", number(facturas), d_fact, positive=p_fact, card_variant=card_variant)
    with cols[3]:
        metric_card("Ticket Promedio", money(ticket), d_tick, positive=p_tick, card_variant=card_variant)
    with cols[4]:
        metric_card("UPT", number(upt, 2), d_upt, positive=p_upt, card_variant=card_variant)
    with cols[5]:
        metric_card("Vr Unidad Prom.", money(vr_unidad), d_vr, positive=p_vr, card_variant=card_variant)
    with cols[6]:
        metric_card("Margen", money(margen), percent(margen_pct), positive=margen_pct >= 0.54 if venta else (margen >= 0), card_variant=card_variant)


def _branch_table_css() -> None:
    st.markdown(
        """
        <style>
        .wally-branch-summary-wrap {
            width: 100%;
            overflow-x: auto;
            max-height: 520px;
            overflow-y: auto;
            border: 1px solid #cbd5e1;
            border-radius: 10px;
            background: #ffffff;
            box-shadow: 0 2px 10px rgba(15, 23, 42, .04);
        }
        table.wally-branch-summary {
            border-collapse: separate;
            border-spacing: 0;
            width: max-content;
            min-width: 100%;
            font-size: 12px;
            font-variant-numeric: tabular-nums;
        }
        table.wally-branch-summary th,
        table.wally-branch-summary td {
            border-right: 1px solid #cbd5e1;
            border-bottom: 1px solid #cbd5e1;
            padding: 6px 8px;
            white-space: nowrap;
        }
        table.wally-branch-summary thead th {
            position: sticky;
            top: 0;
            z-index: 3;
        }
        table.wally-branch-summary td.wally-branch-name {
            position: sticky;
            left: 0;
            z-index: 2;
        }
        table.wally-branch-summary th {
            background: #ffffff;
            color: #b91c1c;
            font-weight: 850;
            text-transform: uppercase;
            text-align: center;
            white-space: normal;
            line-height: 1.12;
            vertical-align: middle;
        }
        table.wally-branch-summary th.wally-group {
            background: #eef2ff;
            color: #111827;
            font-size: 13px;
        }
        table.wally-branch-summary th.wally-margin-group,
        table.wally-branch-summary th.wally-margin-column {
            background: #fff7ed;
            color: #9a3412;
        }
        table.wally-branch-summary td {
            text-align: right;
            color: #0f172a;
            background: #ffffff;
        }
        table.wally-branch-summary td.wally-branch-name {
            text-align: left;
            font-weight: 700;
        }
        table.wally-branch-summary td.wally-margin-column {
            background: #fffaf0;
        }
        table.wally-branch-summary td.wally-margin-low {
            color: #b91c1c;
            font-weight: 850;
        }
        table.wally-branch-summary tr.wally-alt td {
            background: #f8fafc;
        }
        table.wally-branch-summary tr.wally-alt td.wally-margin-column {
            background: #fff7ed;
        }
        table.wally-branch-summary tr.wally-total td {
            background: #e0f2fe;
            color: #0f172a;
            font-weight: 850;
            border-top: 2px solid #334155;
        }
        table.wally-branch-summary tr.wally-total td.wally-margin-column {
            background: #ffedd5;
        }
        table.wally-branch-summary tr.wally-total td.wally-margin-low {
            color: #b91c1c;
        }
        .wally-status {
            display: inline-block;
            min-width: 62px;
            padding: 2px 7px;
            border-radius: 999px;
            text-align: center;
            font-size: 10px;
            font-weight: 850;
            text-transform: uppercase;
        }
        .wally-status-green {
            background: #dcfce7;
            color: #166534;
        }
        .wally-status-yellow {
            background: #fef3c7;
            color: #92400e;
        }
        .wally-status-red {
            background: #fee2e2;
            color: #991b1b;
        }
        .wally-branch-summary-wrap.wally-traffic-wrap {
            width: fit-content;
            max-width: 100%;
        }
        table.wally-branch-summary.wally-traffic-summary {
            width: max-content;
            min-width: 0;
            table-layout: auto;
        }
        table.wally-branch-summary.wally-traffic-summary th,
        table.wally-branch-summary.wally-traffic-summary td {
            white-space: nowrap;
            width: auto;
            padding: 6px 10px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _branch_total_row(data: pd.DataFrame) -> dict[str, object]:
    unidades = float(data["Unidades"].sum())
    venta = float(data["VentaNetaQ"].sum())
    facturas = float(data["Facturas"].sum())
    margen = float(data["MargenQ"].sum())
    descuento = float(data["DescuentoQ"].sum())
    venta_bruta = sum(
        float(row["DescuentoQ"]) / float(row["%Desc"])
        for _, row in data.iterrows()
        if float(row.get("%Desc", 0) or 0) > 0
    )
    margen_pct = margen / (venta / 1.12) if venta else 0
    if margen_pct >= 0.60:
        semaforo = "Verde"
    elif margen_pct >= 0.55:
        semaforo = "Amarillo"
    else:
        semaforo = "Rojo"
    return {
        "Ranking": "",
        "Sucursal": "Total",
        "Unidades": unidades,
        "VentaNetaQ": venta,
        "Facturas": facturas,
        "Upt": unidades / facturas if facturas else 0,
        "FactProm": venta / facturas if facturas else 0,
        "VrPromedioUnidad": venta / unidades if unidades else 0,
        "MargenQ": margen,
        "%Margen": margen_pct,
        "DescuentoQ": descuento,
        "%Desc": descuento / venta_bruta if venta_bruta else 0,
        "%VentaSuc": 1 if venta else 0,
        "Semáforo": semaforo,
    }


def _branch_cell(column: str, value: object) -> str:
    if pd.isna(value) or value == "":
        return ""
    if column in {"VentaNetaQ", "FactProm", "VrPromedioUnidad", "MargenQ", "DescuentoQ"}:
        return money(value)
    if column in {"%Margen", "%Desc", "%VentaSuc"}:
        return percent(value)
    if column == "Upt":
        return number(value, 2)
    if column in {"Ranking", "Unidades", "Facturas"}:
        return number(value, 0)
    return str(value)


def _status_html(value: object) -> str:
    status = str(value or "").strip()
    status_class = {
        "Verde": "green",
        "Amarillo": "yellow",
        "Rojo": "red",
    }.get(status, "red")
    return f"<span class='wally-status wally-status-{status_class}'>{escape(status)}</span>"


def _render_branch_table(data: pd.DataFrame) -> str:
    if data.empty:
        return "<div class='wally-branch-summary-wrap'><p style='padding:12px'>No hay datos por sucursal para el periodo seleccionado.</p></div>"

    rows = data.copy()
    rows = pd.concat([rows, pd.DataFrame([_branch_total_row(rows)])], ignore_index=True)
    html = ["<div class='wally-branch-summary-wrap'><table class='wally-branch-summary'>"]
    html.append(
        "<thead><tr>"
        "<th class='wally-group' colspan='2'>Sucursal</th>"
        "<th class='wally-group' colspan='2'>Ventas</th>"
        "<th class='wally-group' colspan='4'>KPIS</th>"
        "<th class='wally-group wally-margin-group' colspan='2'>Margen</th>"
        "<th class='wally-group' colspan='2'>Descuento</th>"
        "<th class='wally-group' colspan='2'>Participacion</th>"
        "</tr><tr>"
    )
    for column in BRANCH_TABLE_COLUMNS:
        css_class = " class='wally-margin-column'" if column == "%Margen" else ""
        html.append(f"<th{css_class}>{escape(BRANCH_TABLE_LABELS[column])}</th>")
    html.append("</tr></thead><tbody>")

    last_index = len(rows) - 1
    for index, row in rows.iterrows():
        row_class = "wally-total" if index == last_index else ("wally-alt" if index % 2 else "")
        html.append(f"<tr class='{row_class}'>")
        for column in BRANCH_TABLE_COLUMNS:
            value = row.get(column, "")
            classes = []
            if column == "Sucursal":
                classes.append("wally-branch-name")
            if column == "%Margen":
                classes.append("wally-margin-column")
                try:
                    if float(value) < 0.54:
                        classes.append("wally-margin-low")
                except (TypeError, ValueError):
                    pass
            class_attr = f" class='{' '.join(classes)}'" if classes else ""
            content = _status_html(value) if column == "Semáforo" else escape(_branch_cell(column, value))
            html.append(f"<td{class_attr}>{content}</td>")
        html.append("</tr>")
    html.append("</tbody></table></div>")
    return "".join(html)


def _traffic_total_row(data: pd.DataFrame) -> dict[str, object]:
    traf = float(data["Tráfico (Personas)"].sum()) if "Tráfico (Personas)" in data else 0
    homb = float(data["Hombres"].sum()) if "Hombres" in data else 0
    muj = float(data["Mujeres"].sum()) if "Mujeres" in data else 0
    desc = float(data["Desconocido"].sum()) if "Desconocido" in data else 0
    sal = float(data["Salidas (Personas)"].sum()) if "Salidas (Personas)" in data else 0
    fact = float(data["Facturas (Transacciones)"].sum()) if "Facturas (Transacciones)" in data else 0
    vent = float(data["Venta Total (Q)"].sum()) if "Venta Total (Q)" in data else 0
    unid = float(data["Unidades Vendidas"].sum()) if "Unidades Vendidas" in data else 0
    
    tasa = (fact / muj * 100.0) if muj > 0 else 0.0
    v_vis = (vent / traf) if traf > 0 else 0.0
    ticket = (vent / fact) if fact > 0 else 0.0
    upt = (unid / fact) if fact > 0 else 0.0

    return {
        "Ranking": "",
        "Sucursal": "Total",
        "Tráfico (Personas)": traf,
        "Hombres": homb,
        "Mujeres": muj,
        "Desconocido": desc,
        "Salidas (Personas)": sal,
        "Facturas (Transacciones)": fact,
        "Tasa Conversión (%)": tasa,
        "Venta Total (Q)": vent,
        "Venta por Visitante (Q)": v_vis,
        "Ticket Promedio (Q)": ticket,
        "UPT (Unid/Ticket)": upt,
    }


def _render_traffic_branch_table(data: pd.DataFrame) -> str:
    if data.empty:
        return "<div class='wally-branch-summary-wrap wally-traffic-wrap'><p style='padding:12px'>No hay datos de tráfico por sucursal para el periodo seleccionado.</p></div>"

    rows = data.copy()
    if "Ranking" not in rows.columns:
        rows.insert(0, "Ranking", range(1, len(rows) + 1))
    
    total_row = _traffic_total_row(rows)
    rows = pd.concat([rows, pd.DataFrame([total_row])], ignore_index=True)
    
    html = ["<div class='wally-branch-summary-wrap wally-traffic-wrap'><table class='wally-branch-summary wally-traffic-summary'>"]
    html.append(
        "<thead><tr>"
        "<th class='wally-group' colspan='2'>Sucursal</th>"
        "<th class='wally-group' colspan='5'>Flujo de Tienda</th>"
        "<th class='wally-group wally-margin-group' colspan='2'>Indicadores de Conversión</th>"
        "</tr><tr>"
        "<th>Ranking</th>"
        "<th>Sucursal</th>"
        "<th>Tráfico (Personas)</th>"
        "<th>Hombres</th>"
        "<th>Mujeres</th>"
        "<th>Desconocido</th>"
        "<th>Facturas (Transacciones)</th>"
        "<th class='wally-margin-column'>Tasa Conversión (%)</th>"
        "<th>Venta / Visitante Q</th>"
        "</tr></thead><tbody>"
    )

    last_index = len(rows) - 1
    for index, row in rows.iterrows():
        row_class = "wally-total" if index == last_index else ("wally-alt" if index % 2 else "")
        html.append(f"<tr class='{row_class}'>")
        
        # Ranking
        rk = str(row.get("Ranking", ""))
        html.append(f"<td style='text-align:center;'>{escape(rk)}</td>")
        
        # Sucursal
        suc = str(row.get("Sucursal", ""))
        html.append(f"<td class='wally-branch-name'>{escape(suc)}</td>")
        
        # Tráfico (Personas)
        traf = float(row.get("Tráfico (Personas)", 0) or 0)
        html.append(f"<td>{number(traf, 0)}</td>")

        # Hombres
        homb = float(row.get("Hombres", 0) or 0)
        html.append(f"<td style='color:#1e40af;'>{number(homb, 0)}</td>")

        # Mujeres
        muj = float(row.get("Mujeres", 0) or 0)
        html.append(f"<td style='color:#9d174d;'>{number(muj, 0)}</td>")

        # Desconocido
        desc = float(row.get("Desconocido", 0) or 0)
        html.append(f"<td style='color:#6b7280;'>{number(desc, 0)}</td>")
        
        # Facturas
        fact = float(row.get("Facturas (Transacciones)", 0) or 0)
        html.append(f"<td>{number(fact, 0)}</td>")
        
        # Tasa Conversión (%)
        tasa = float(row.get("Tasa Conversión (%)", 0) or 0)
        tasa_val = tasa / 100.0
        html.append(f"<td class='wally-margin-column' style='font-weight:850; color:#0369a1;'>{percent(tasa_val)}</td>")
        
        # Venta por Visitante (Q)
        v_vis = float(row.get("Venta por Visitante (Q)", 0) or 0)
        html.append(f"<td>{money(v_vis)}</td>")
        
        html.append("</tr>")
        
    html.append("</tbody></table></div>")
    return "".join(html)


def render() -> None:
    _branch_table_css()
    page_title("Resumen Ventas", "Indicadores principales de ventas")
    start_date, end_date = date_sidebar()
    st.sidebar.markdown("### Personalización")
    dashboard_metric = metric_control(["VentaNetaQ", "Unidades", "Facturas"], "VentaNetaQ")
    dashboard_chart = chart_type_control("Barras verticales", ["Barras horizontales", "Barras verticales", "Dona"])
    dashboard_color = color_picker()
    dashboard_top_n = top_n_control(default=12, max_value=30)
    try:
        summary, by_branch, by_hour = _load_dashboard(start_date, end_date)
    except Exception as exc:
        st.error("No se pudo cargar el dashboard.")
        st.exception(exc)
        return

    if summary.empty:
        warning_box("No hay datos para el periodo seleccionado.")
        return

    # Barra visible de periodo activo y accesos rápidos (sin abrir sidebar)
    start_str = start_date.strftime("%Y-%m-%d")
    end_str = end_date.strftime("%Y-%m-%d")
    active_quick = st.session_state.get("wally_quick_period", "Hoy")
    bar_cols = st.columns([0.46, 0.135, 0.135, 0.135, 0.135], vertical_alignment="center")
    with bar_cols[0]:
        st.markdown(
            f"<div class='wally-filter-bar'>"
            f"<span class='wally-kpi-pill'>Periodo filtrado</span>"
            f"<span><strong>{start_date.strftime('%d/%m/%Y')}</strong> – <strong>{end_date.strftime('%d/%m/%Y')}</strong></span>"
            f"</div>",
            unsafe_allow_html=True,
        )
    quick_presets = ["Hoy", "Ayer", "Últimos 7 días", "Mes actual"]
    for idx, preset in enumerate(quick_presets, start=1):
        with bar_cols[idx]:
            btn_type = "primary" if active_quick == preset else "secondary"
            if st.button(preset, key=f"dash_quick_{preset}", use_container_width=True, type=btn_type):
                st.session_state["_wally_pending_quick_period"] = preset
                st.rerun()

    # Presupuesto y comparativo año anterior para R-DASH-01
    period_pto_q, period_pto_u = _load_budget_for_range(start_str, end_str)
    period_start_dt = datetime(start_date.year, start_date.month, start_date.day, 0, 0, 0)
    period_end_dt = datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59)
    try:
        yoy_period = _load_summary_range(_shift_year(period_start_dt, -1), _shift_year(period_end_dt, -1))
    except Exception:
        yoy_period = pd.DataFrame()

    _render_kpi_cards(
        summary,
        budget_q=period_pto_q,
        budget_u=period_pto_u,
        yoy_df=yoy_period,
        prev_year=start_date.year - 1,
    )
    code_footer(*get_code("dashboard", "report"))

    # R-DASH-02: Acumulado Mes Corriente (1 del mes -> fecha/hora actual del sistema)
    now_dt = datetime.now().replace(microsecond=0)
    month_start = now_dt.replace(day=1, hour=0, minute=0, second=0)
    try:
        mtd_summary = _load_mtd_summary(month_start, now_dt)
    except Exception as exc:
        mtd_summary = pd.DataFrame()
        st.warning(f"No se pudo cargar el acumulado del mes corriente: {exc}")

    mtd_pto_q, mtd_pto_u = _load_budget_for_range(month_start.strftime("%Y-%m-%d"), now_dt.strftime("%Y-%m-%d"))
    try:
        yoy_mtd = _load_summary_range(_shift_year(month_start, -1), _shift_year(now_dt, -1))
    except Exception:
        yoy_mtd = pd.DataFrame()

    st.markdown(
        f"<div class='wally-kpi-band-header'>"
        f"<span class='wally-kpi-pill wally-kpi-pill-mtd'>Acumulado Mes Corriente</span>"
        f"<span><strong>{month_start.strftime('%d/%m/%Y')}</strong> – <strong>{now_dt.strftime('%d/%m/%Y %H:%M')}</strong></span>"
        f"</div>",
        unsafe_allow_html=True,
    )
    _render_kpi_cards(
        mtd_summary,
        budget_q=mtd_pto_q,
        budget_u=mtd_pto_u,
        yoy_df=yoy_mtd,
        prev_year=now_dt.year - 1,
        card_variant="mtd",
    )
    code_footer(*get_code("dashboard", "mtd_report"))

    section_title("Resumen por Sucursal")
    kpis = kpis_sucursal(by_branch)
    st.markdown(_render_branch_table(kpis), unsafe_allow_html=True)
    code_footer(*get_code("dashboard", "branch_table"))

    # Reporte de Tráfico y Tasa de Conversión por Sucursal (Debajo de T-DASH-01)
    df_traffic_rep = pd.DataFrame()
    try:
        from services.traffic_service import get_conversion_rate_report
        df_traffic_rep = get_conversion_rate_report(start_str, end_str)
        if not df_traffic_rep.empty:
            section_title("Tráfico de Personas y Tasa de Conversión por Sucursal")
            st.markdown(_render_traffic_branch_table(df_traffic_rep), unsafe_allow_html=True)
            code_footer(*get_code("dashboard", "traffic_table"))
    except Exception as exc:
        st.warning(f"No se pudo cargar el reporte de tráfico de cámaras: {exc}")


    cols = st.columns(2)
    with cols[0]:
        section_title(f"{dashboard_metric} por Sucursal")
        if not by_branch.empty:
            render_custom_chart(by_branch, "Sucursal", dashboard_metric, dashboard_chart, dashboard_color, dashboard_top_n, height=380)
            code_footer(*get_code("dashboard", "branch_chart"))
    with cols[1]:
        section_title("Venta Neta Q por Hora")
        if not by_hour.empty:
            fig = px.line(by_hour, x="HoraLabel", y="VentaNetaQ", markers=True, color_discrete_sequence=[WALLY_COLORS[0]])
            fig.update_traces(line=dict(width=3), marker=dict(size=7))
            fig.update_xaxes(title_text="Hora", categoryorder="array", categoryarray=by_hour["HoraLabel"].tolist())
            fig.update_yaxes(title_text="Venta Neta Q")
            fig = apply_chart_theme(fig, 380)
            st.plotly_chart(fig, use_container_width=True)
            code_footer(*get_code("dashboard", "time_chart"))

    export_sheets = {
        "Resumen": summary,
        "Acumulado Mes": mtd_summary,
        "KPIS Sucursal": kpis,
        "Venta por Hora": by_hour,
    }
    if not df_traffic_rep.empty:
        export_sheets["Trafico Conversion"] = df_traffic_rep

    st.download_button(
        "Exportar resumen a Excel",
        dataframe_to_excel_bytes(export_sheets),
        file_name=export_filename("wally_dashboard"),
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
