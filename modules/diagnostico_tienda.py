from __future__ import annotations

from datetime import date, timedelta
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from modules.gerencia import (
    _load_line_performance,
    _load_range_year_comparison,
    _load_subline_performance,
    render_line_performance_table,
    render_subline_performance_table,
)
from modules.gerencia_asesores import _build_block
from services import charts, db
from services.branches import sort_branches
from services.catalog import get_code
from services.local_store import get_param
from services.ui import (
    ai_insight_box,
    code_footer,
    display_table,
    metric_card,
    page_footer,
    page_title,
    section_title,
    warning_box,
)


STORE_METROS_CUADRADOS = {
    "MAJADAS": 120.0,
    "MIRAFLORES": 110.0,
    "OAKLAND": 130.0,
    "NARANJO MALL": 95.0,
    "PRADERA": 105.0,
    "ESCUINTLA": 115.0,
    "CHIQUIMULA": 125.0,
    "BASSHERT": 85.0,
    "AMERICAS": 90.0,
    "LAS AMERICAS": 90.0,
    "ARREGLOS": 0.0,
    "UNIFORMES": 0.0,
    "ONLINE": 0.0,
    "ON-LINE": 0.0,
    "CONTRA ENTREGA ONL": 0.0,
    "Bod. Imperfectos": 0.0,
    "Bod. Mayorista": 0.0,
    "PRESTAMO MODELOS": 0.0,
}


def _default_business_date() -> date:
    return date.today()


def _safe_float(val) -> float:
    if val is None or pd.isna(val):
        return 0.0
    try:
        return float(val)
    except (ValueError, TypeError):
        return 0.0


def _get_store_m2(branch: str) -> float:
    param_val = get_param(f"m2_{branch.lower().replace(' ', '_')}", "")
    if param_val is not None and str(param_val).strip() != "":
        try:
            return float(param_val)
        except ValueError:
            pass
    return STORE_METROS_CUADRADOS.get(branch.upper().strip(), 0.0)


@st.cache_data(ttl=600, show_spinner=False)
def _load_branches() -> list[str]:
    if st.session_state.get("authenticated") and st.session_state.get("user_role") == "Encargado Tienda":
        assigned_branch = st.session_state.get("user_branch")
        if assigned_branch:
            return [assigned_branch]
            
    try:
        branches = db.distinct_values("dbo.VwExistencia", "Sucursal")
        clean_branches = [b for b in branches if b and str(b).strip().lower() not in {"total", "total acumulado"}]
        return sort_branches(clean_branches)
    except Exception:
        return sort_branches(["OAKLAND", "CHIQUIMULA", "PRADERA", "MAJADAS", "LAS AMERICAS", "VIDERE", "ESCUINTLA", "BASSHERT"])


@st.cache_data(ttl=600, show_spinner=False)
def _load_store_diagnostic_data(branch: str, start_date: date, end_date: date) -> dict:
    start_str, end_str = db.date_params(start_date, end_date)
    
    # 1. Ventas & KPIs de la tienda en el rango (incluyendo Venta Full Precio y Promoción)
    sql_sales = f"""
        SELECT 
            Sucursal,
            SUM(VentaNetaQ) AS VentaNetaQ,
            SUM(Unidades) AS Unidades,
            COUNT(DISTINCT Numero) AS Facturas,
            SUM(CostoTotal) AS CostoTotal,
            SUM(VentaNetaQ - CostoTotal) AS MargenConIVA,
            SUM((VentaNetaQ / 1.12) - CostoTotal) AS MargenSinIVA,
            AVG(DescuentoPct) AS DescuentoPromedioPct,
            SUM(CASE WHEN ISNULL(DescuentoPct, 0) = 0 AND ISNULL(DescuentoValor, 0) = 0 THEN VentaNetaQ ELSE 0 END) AS VentaFullPrecio,
            SUM(CASE WHEN ISNULL(DescuentoPct, 0) = 0 AND ISNULL(DescuentoValor, 0) = 0 THEN Unidades ELSE 0 END) AS UnidadesFullPrecio,
            SUM(CASE WHEN ISNULL(DescuentoPct, 0) > 0 OR ISNULL(DescuentoValor, 0) > 0 THEN VentaNetaQ ELSE 0 END) AS VentaPromocion,
            SUM(CASE WHEN ISNULL(DescuentoPct, 0) > 0 OR ISNULL(DescuentoValor, 0) > 0 THEN Unidades ELSE 0 END) AS UnidadesPromocion
        FROM dbo.VwFacturaConImpuesto
        WHERE FechaDocumento BETWEEN '{start_str}' AND '{end_str}'
          AND LOWER(RTRIM(LTRIM(Sucursal))) = LOWER(RTRIM(LTRIM('{branch}')))
        GROUP BY Sucursal
    """
    df_sales = db.read_sql(sql_sales, apply_branch_filter=False)

    num_days = (end_date - start_date).days + 1

    # 1b. Ventas periodo previo (mismo rango de días del año anterior: -1 año)
    try:
        prev_start_date = start_date.replace(year=start_date.year - 1)
    except ValueError:
        prev_start_date = start_date.replace(year=start_date.year - 1, day=28)

    try:
        prev_end_date = end_date.replace(year=end_date.year - 1)
    except ValueError:
        prev_end_date = end_date.replace(year=end_date.year - 1, day=28)

    prev_start_str, prev_end_str = db.date_params(prev_start_date, prev_end_date)
    sql_sales_prev = f"""
        SELECT SUM(VentaNetaQ) AS VentaNetaQ
        FROM dbo.VwFacturaConImpuesto
        WHERE FechaDocumento BETWEEN '{prev_start_str}' AND '{prev_end_str}'
          AND LOWER(RTRIM(LTRIM(Sucursal))) = LOWER(RTRIM(LTRIM('{branch}')))
    """
    df_sales_prev = db.read_sql(sql_sales_prev, apply_branch_filter=False)
    venta_prev = _safe_float(df_sales_prev["VentaNetaQ"].iloc[0]) if not df_sales_prev.empty else 0.0

    # 1c. Ventas diarias para tendencia
    sql_daily = f"""
        SELECT FechaDocumento AS Fecha, SUM(VentaNetaQ) AS VentaNetaQ, SUM(Unidades) AS Unidades
        FROM dbo.VwFacturaConImpuesto
        WHERE FechaDocumento BETWEEN '{start_str}' AND '{end_str}'
          AND LOWER(RTRIM(LTRIM(Sucursal))) = LOWER(RTRIM(LTRIM('{branch}')))
        GROUP BY FechaDocumento
        ORDER BY FechaDocumento
    """
    df_daily = db.read_sql(sql_daily, apply_branch_filter=False)

    # 1d. Venta por Línea de producto
    sql_lines = f"""
        SELECT Linea, SUM(VentaNetaQ) AS VentaNetaQ, SUM(Unidades) AS Unidades
        FROM dbo.VwFacturaConImpuesto
        WHERE FechaDocumento BETWEEN '{start_str}' AND '{end_str}'
          AND LOWER(RTRIM(LTRIM(Sucursal))) = LOWER(RTRIM(LTRIM('{branch}')))
        GROUP BY Linea
        ORDER BY VentaNetaQ DESC
    """
    df_lines = db.read_sql(sql_lines, apply_branch_filter=False)

    # 2. Desempeño de Asesoras en la tienda
    sql_advisors = f"""
        SELECT 
            Vendedor AS Asesora,
            SUM(VentaNetaQ) AS VentaTotal,
            SUM(Unidades) AS Unidades,
            COUNT(DISTINCT Numero) AS Facturas,
            CASE WHEN COUNT(DISTINCT Numero) > 0 THEN SUM(VentaNetaQ) / COUNT(DISTINCT Numero) ELSE 0 END AS TicketPromedio,
            CASE WHEN COUNT(DISTINCT Numero) > 0 THEN CAST(SUM(Unidades) AS FLOAT) / COUNT(DISTINCT Numero) ELSE 0 END AS UPT
        FROM dbo.VwFacturaConImpuesto
        WHERE FechaDocumento BETWEEN '{start_str}' AND '{end_str}'
          AND LOWER(RTRIM(LTRIM(Sucursal))) = LOWER(RTRIM(LTRIM('{branch}')))
          AND Vendedor IS NOT NULL AND RTRIM(LTRIM(Vendedor)) <> ''
        GROUP BY Vendedor
        ORDER BY VentaTotal DESC
    """
    df_advisors = db.read_sql(sql_advisors, apply_branch_filter=False)

    # 3. Salud e Inventario de la tienda
    sql_inv = f"""
        SELECT 
            SUM(ExistenciaDisponible) AS StockDisponible,
            SUM(ExistenciaFisica) AS StockFisico,
            COUNT(DISTINCT Referencia) AS ReferenciasTotal,
            COUNT(DISTINCT CodEmbarque) AS EmbarquesActivos,
            SUM(CASE WHEN DATEDIFF(day, FechaEntradaReferencia, GETDATE()) > 90 THEN ExistenciaDisponible ELSE 0 END) AS StockAntiguo90Dias
        FROM dbo.VwExistencia
        WHERE LOWER(RTRIM(LTRIM(Sucursal))) = LOWER(RTRIM(LTRIM('{branch}')))
    """
    df_inv = db.read_sql(sql_inv, apply_branch_filter=False)

    # 3b. Top 10 Referencias con mayor stock en tienda
    sql_top_stock = f"""
        SELECT TOP 10
            Referencia,
            DescripcionArticulo AS Producto,
            Linea,
            ExistenciaDisponible AS StockDisponible,
            DATEDIFF(day, FechaEntradaReferencia, GETDATE()) AS DiasEnTienda
        FROM dbo.VwExistencia
        WHERE LOWER(RTRIM(LTRIM(Sucursal))) = LOWER(RTRIM(LTRIM('{branch}')))
        ORDER BY ExistenciaDisponible DESC
    """
    df_top_stock = db.read_sql(sql_top_stock, apply_branch_filter=False)

    # 4. Salud de Clientes CRM y Clientes Nuevos en la tienda (centralizados)
    crm_kpis = db.get_crm_kpis(start_date, end_date, branch)
    df_crm = pd.DataFrame([
        {
            "TotalClientes": crm_kpis["total"],
            "ClientesActivos": crm_kpis["activos"],
            "ClientesEnRiesgo": crm_kpis["riesgo"],
            "ClientesInactivos": crm_kpis["inactivos"],
        }
    ])
    clientes_nuevos_count = crm_kpis["nuevos"]

    return {
        "sales": df_sales,
        "sales_prev": venta_prev,
        "daily": df_daily,
        "lines": df_lines,
        "advisors": df_advisors,
        "inventory": df_inv,
        "top_stock": df_top_stock,
        "crm": df_crm,
        "clientes_nuevos": clientes_nuevos_count,
        "num_days": num_days,
    }


def _calculate_store_health_score(data: dict) -> tuple[int, str, str]:
    """Calcula un puntaje de salud de 0 a 100 y asigna estado semáforo usando parámetros configurables."""
    score_base = float(get_param("health_score_base", "70") or 70)
    score = score_base
    reasons = []

    # Cargar parámetros configurables
    sales_growth_high_pct = float(get_param("health_sales_growth_high_pct", "10.0") or 10.0)
    sales_growth_high_pts = float(get_param("health_sales_growth_high_pts", "15.0") or 15.0)
    sales_growth_med_pts = float(get_param("health_sales_growth_med_pts", "8.0") or 8.0)
    sales_drop_pts = float(get_param("health_sales_drop_pts", "10.0") or 10.0)

    upt_high_val = float(get_param("health_upt_high_val", "2.2") or 2.2)
    upt_high_pts = float(get_param("health_upt_high_pts", "10.0") or 10.0)
    upt_med_val = float(get_param("health_upt_med_val", "1.8") or 1.8)
    upt_med_pts = float(get_param("health_upt_med_pts", "5.0") or 5.0)
    upt_low_pts = float(get_param("health_upt_low_pts", "8.0") or 8.0)

    inv_old_good_pct = float(get_param("health_inv_old_good_pct", "20.0") or 20.0)
    inv_old_good_pts = float(get_param("health_inv_old_good_pts", "5.0") or 5.0)
    inv_old_bad_pct = float(get_param("health_inv_old_bad_pct", "35.0") or 35.0)
    inv_old_bad_pts = float(get_param("health_inv_old_bad_pts", "12.0") or 12.0)

    crm_risk_pct = float(get_param("health_crm_risk_pct", "30.0") or 30.0)
    crm_risk_pts = float(get_param("health_crm_risk_pts", "5.0") or 5.0)

    badge_optima_min = float(get_param("health_badge_optima_min", "80.0") or 80.0)
    badge_atencion_min = float(get_param("health_badge_atencion_min", "60.0") or 60.0)

    # 1. Evaluación de Ventas vs Periodo Previo
    sales_df = data["sales"]
    venta_actual = _safe_float(sales_df["VentaNetaQ"].iloc[0]) if not sales_df.empty else 0.0
    venta_prev = _safe_float(data["sales_prev"])

    if venta_prev > 0:
        pct_growth = ((venta_actual - venta_prev) / venta_prev) * 100
        if pct_growth >= sales_growth_high_pct:
            score += sales_growth_high_pts
        elif pct_growth >= 0:
            score += sales_growth_med_pts
        else:
            score -= sales_drop_pts
            reasons.append(f"Venta disminuyó {abs(pct_growth):.1f}% respecto al año anterior.")

    # 2. Evaluación de UPT (Venta Cruzada)
    unidades = _safe_float(sales_df["Unidades"].iloc[0]) if not sales_df.empty else 0.0
    facturas = _safe_float(sales_df["Facturas"].iloc[0]) if not sales_df.empty else 0.0
    upt = unidades / facturas if facturas > 0 else 0.0

    if upt >= upt_high_val:
        score += upt_high_pts
    elif upt >= upt_med_val:
        score += upt_med_pts
    else:
        score -= upt_low_pts
        reasons.append(f"UPT bajo ({upt:.2f} prendas/ticket). Meta sugerida: >= {upt_med_val:.1f}.")

    # 3. Evaluación de Antigüedad del Inventario (>90 días)
    inv_df = data["inventory"]
    if not inv_df.empty:
        stock_tot = _safe_float(inv_df["StockDisponible"].iloc[0])
        stock_old = _safe_float(inv_df["StockAntiguo90Dias"].iloc[0])
        if stock_tot > 0:
            pct_old = (stock_old / stock_tot) * 100
            if pct_old > inv_old_bad_pct:
                score -= inv_old_bad_pts
                reasons.append(f"{pct_old:.1f}% del inventario disponible tiene más de 90 días en tienda.")
            elif pct_old <= inv_old_good_pct:
                score += inv_old_good_pts

    # 4. Evaluación de CRM (Clientes en Riesgo)
    crm_df = data["crm"]
    if not crm_df.empty:
        tot_crm = _safe_float(crm_df["TotalClientes"].iloc[0])
        riesgo_crm = _safe_float(crm_df["ClientesEnRiesgo"].iloc[0])
        if tot_crm > 0 and (riesgo_crm / tot_crm * 100) > crm_risk_pct:
            score -= crm_risk_pts
            reasons.append(f"Alta proporción de clientes en riesgo de fuga ({int(riesgo_crm)} clientes).")

    score = int(round(max(0, min(100, score))))

    badge_optima_text = get_param("health_badge_optima_text", "🟢 TIENDA ÓPTIMA") or "🟢 TIENDA ÓPTIMA"
    badge_optima_color = get_param("health_badge_optima_color", "#27ae60") or "#27ae60"

    badge_atencion_text = get_param("health_badge_atencion_text", "🟡 TIENDA EN ATENCIÓN") or "🟡 TIENDA EN ATENCIÓN"
    badge_atencion_color = get_param("health_badge_atencion_color", "#d35400") or "#d35400"

    badge_critica_text = get_param("health_badge_critica_text", "🔴 TIENDA CRÍTICA") or "🔴 TIENDA CRÍTICA"
    badge_critica_color = get_param("health_badge_critica_color", "#c0392b") or "#c0392b"

    if score >= badge_optima_min:
        badge_text = badge_optima_text
        badge_color = badge_optima_color
    elif score >= badge_atencion_min:
        badge_text = badge_atencion_text
        badge_color = badge_atencion_color
    else:
        badge_text = badge_critica_text
        badge_color = badge_critica_color

    detail_msg = " | ".join(reasons) if reasons else "Desempeño equilibrado en ventas, rotación de stock y retención de clientes."
    return score, badge_text, badge_color, detail_msg


def render() -> None:
    page_title(
        "Diagnóstico Ejecutivo 360° de Tienda",
        "Evaluación estratégica integral de salud financiera, asesoras, inventarios y clientes a nivel directivo.",
    )

    branches = _load_branches()
    today = date.today()

    filter_cols = st.columns([1.2, 1.2, 1, 1, 0.8], vertical_alignment="bottom")
    with filter_cols[0]:
        selected_branch = st.selectbox("Seleccionar Tienda", options=branches, index=0, key="diag_store_select")
    with filter_cols[1]:
        preset_range = st.selectbox(
            "Rango de Análisis",
            ["Mes actual automático", "Últimos 30 días", "Rango personalizado"],
            index=0,
            key="diag_preset_range",
        )

    if preset_range == "Mes actual automático":
        start_date = today.replace(day=1)
        end_date = today
        with filter_cols[2]:
            st.date_input("Fecha inicio", value=start_date, key="diag_auto_start", disabled=True)
        with filter_cols[3]:
            st.date_input("Fecha fin", value=end_date, key="diag_auto_end", disabled=True)
    elif preset_range == "Últimos 30 días":
        start_date = today - timedelta(days=30)
        end_date = today
        with filter_cols[2]:
            st.date_input("Fecha inicio", value=start_date, key="diag_30_start", disabled=True)
        with filter_cols[3]:
            st.date_input("Fecha fin", value=end_date, key="diag_30_end", disabled=True)
    else:
        with filter_cols[2]:
            start_date = st.date_input("Fecha inicio", value=today.replace(day=1), key="diag_custom_start")
        with filter_cols[3]:
            end_date = st.date_input("Fecha fin", value=today, key="diag_custom_end")

    with filter_cols[4]:
        if st.button("🔄 Actualizar", key="diag_btn_refresh", use_container_width=True):
            db.clear_query_cache()
            st.rerun()

    if not selected_branch:
        warning_box("Por favor seleccione una tienda válida para generar el diagnóstico.")
        return

    try:
        data = _load_store_diagnostic_data(selected_branch, start_date, end_date)
    except Exception as exc:
        st.error(f"Error al cargar la información para el diagnóstico de {selected_branch}.")
        st.exception(exc)
        return

    score, health_badge, health_color, health_detail = _calculate_store_health_score(data)

    # Header Scorecard
    st.markdown(
        f"""<div class="wally-panel" style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;"><div><span class="wally-eyebrow">Diagnóstico Directivo 360°</span><h2 style="margin:0; font-size:1.4rem; font-weight:800;">Tienda: {escape(selected_branch)}</h2><div style="color:var(--wally-muted); font-size:0.85rem;">Periodo: {start_date.strftime('%d/%m/%Y')} al {end_date.strftime('%d/%m/%Y')} ({data['num_days']} días analizados)</div></div><div style="text-align:right;"><div style="font-size:0.75rem; font-weight:800; text-transform:uppercase; color:var(--wally-muted);">Score de Salud Global</div><div style="font-size:2.2rem; font-weight:900; color:var(--wally-ink); line-height:1;">{score} <span style="font-size:1rem; color:var(--wally-muted);">/ 100 pts</span></div><div class="wally-badge-live" style="font-size:0.85rem; margin-top:6px; background-color:{health_color}; color:#ffffff; padding:4px 14px; border-radius:20px; font-weight:800; display:inline-block; box-shadow:0 2px 8px rgba(0,0,0,0.15);">{escape(health_badge)}</div></div></div>""",
        unsafe_allow_html=True,
    )

    ai_insight_box(
        f"Diagnóstico Ejecutivo: {health_badge}",
        f"<strong>Resumen Directivo:</strong> {health_detail}",
    )

    # Extracción de Métricas Principales
    sales_df = data["sales"]
    venta_val = _safe_float(sales_df["VentaNetaQ"].iloc[0]) if not sales_df.empty else 0.0
    unidades_val = _safe_float(sales_df["Unidades"].iloc[0]) if not sales_df.empty else 0.0
    facturas_val = _safe_float(sales_df["Facturas"].iloc[0]) if not sales_df.empty else 0.0
    margen_con_iva = _safe_float(sales_df["MargenConIVA"].iloc[0]) if not sales_df.empty else 0.0
    venta_full = _safe_float(sales_df["VentaFullPrecio"].iloc[0]) if not sales_df.empty else 0.0
    venta_promo = _safe_float(sales_df["VentaPromocion"].iloc[0]) if not sales_df.empty else 0.0

    ticket_prom = venta_val / facturas_val if facturas_val > 0 else 0.0
    upt_val = unidades_val / facturas_val if facturas_val > 0 else 0.0
    store_m2 = _get_store_m2(selected_branch)
    venta_m2 = venta_val / store_m2 if store_m2 > 0 else 0.0

    inv_df = data["inventory"]
    stock_disp = _safe_float(inv_df["StockDisponible"].iloc[0]) if not inv_df.empty else 0.0
    stock_old90 = _safe_float(inv_df["StockAntiguo90Dias"].iloc[0]) if not inv_df.empty else 0.0

    crm_df = data["crm"]
    tot_clientes = _safe_float(crm_df["TotalClientes"].iloc[0]) if not crm_df.empty else 0.0
    clientes_activos = _safe_float(crm_df["ClientesActivos"].iloc[0]) if not crm_df.empty else 0.0

    unid_diarias = unidades_val / data["num_days"] if data["num_days"] > 0 else 0
    dias_cobertura = stock_disp / unid_diarias if unid_diarias > 0 else 0

    # Fila 1 de KPIs Ejecutivos
    kpi_cols = st.columns(4)
    with kpi_cols[0]:
        venta_prev = data["sales_prev"]
        delta_v = f"{((venta_val - venta_prev)/venta_prev)*100:+.1f}% vs periodo ext." if venta_prev > 0 else ""
        metric_card("Venta Neta Q", f"Q {venta_val:,.0f}", delta=delta_v, positive=(venta_val >= venta_prev), icon="💰")
    with kpi_cols[1]:
        metric_card("Eficiencia (UPT)", f"{upt_val:.2f} unid/fac", delta=f"Ticket: Q {ticket_prom:,.0f}", positive=(upt_val >= 2.0), icon="📈")
    with kpi_cols[2]:
        metric_card("Cobertura Stock", f"{dias_cobertura:.0f} días", delta=f"Disponible: {int(stock_disp):,} u", positive=(15 <= dias_cobertura <= 60), icon="📦")
    with kpi_cols[3]:
        pct_activos = (clientes_activos / tot_clientes * 100) if tot_clientes > 0 else 0
        metric_card("Fidelización CRM", f"{pct_activos:.1f}% Activos", delta=f"Total: {int(tot_clientes):,} clientes", positive=(pct_activos >= 50), icon="👥")

    # Fila 2 de Nuevos Indicadores Directivos (Ventas por m², Margen Bruto, Full Precio y Promoción)
    exchange_rate = float(get_param("tipo_cambio_usd", "7.8") or 7.8)
    if exchange_rate <= 0:
        exchange_rate = 7.8
    venta_m2_usd = (venta_m2 / exchange_rate) if store_m2 > 0 else 0.0

    kpi_cols2 = st.columns(4)
    with kpi_cols2[0]:
        if store_m2 > 0:
            metric_card(
                "Ventas por m²",
                f"Q {venta_m2:,.0f} / m²",
                delta=f"$ {venta_m2_usd:,.0f} / m²  ·  Área: {store_m2:.0f} m²",
                positive=True,
                icon="📏",
            )
        else:
            metric_card("Ventas por m²", "N/A (0 m²)", delta="Sin área m² registrada", positive=True, icon="📏")
    with kpi_cols2[1]:
        pct_margen = (margen_con_iva / venta_val * 100) if venta_val > 0 else 0.0
        metric_card("Margen Bruto", f"Q {margen_con_iva:,.0f}", delta=f"{pct_margen:.1f}% de la venta", positive=(pct_margen >= 40), icon="📊")
    with kpi_cols2[2]:
        pct_full = (venta_full / venta_val * 100) if venta_val > 0 else 0.0
        metric_card("Venta Full Precio", f"Q {venta_full:,.0f}", delta=f"{pct_full:.1f}% del total", positive=True, icon="🏷️")
    with kpi_cols2[3]:
        pct_promo = (venta_promo / venta_val * 100) if venta_val > 0 else 0.0
        metric_card("Venta Promoción", f"Q {venta_promo:,.0f}", delta=f"{pct_promo:.1f}% del total", positive=(pct_promo <= 35), icon="🎟️")

    # Pilar 1: CRM y Retención de Clientes
    section_title("Pilar 1: Comportamiento y Salud de la Base de Clientes")
    c_nuevos = int(data.get("clientes_nuevos", 0))
    if not crm_df.empty and tot_clientes > 0:
        c_act = _safe_float(crm_df["ClientesActivos"].iloc[0])
        c_riesgo = _safe_float(crm_df["ClientesEnRiesgo"].iloc[0])
        c_inact = _safe_float(crm_df["ClientesInactivos"].iloc[0])

        crm_cols = st.columns(4)
        with crm_cols[0]:
            metric_card("Clientes Nuevos", f"{c_nuevos:,}", delta=f"Rango: {start_date.strftime('%d/%m')} - {end_date.strftime('%d/%m')}", positive=True, icon="✨")
        with crm_cols[1]:
            metric_card("Clientes Activos (<=60d)", f"{int(c_act):,} clientes", delta=f"{(c_act/tot_clientes)*100:.1f}% de la base", positive=True, icon="🟢")
        with crm_cols[2]:
            metric_card("En Riesgo (61-120d)", f"{int(c_riesgo):,} clientes", delta=f"{(c_riesgo/tot_clientes)*100:.1f}% de la base", positive=False, icon="🟡")
        with crm_cols[3]:
            metric_card("Inactivos (>120d)", f"{int(c_inact):,} clientes", delta=f"{(c_inact/tot_clientes)*100:.1f}% de la base", positive=False, icon="🔴")

    # Pilar 2: Análisis Financiero y Tendencia de Ventas
    section_title("Pilar 2: Salud Financiera y Desempeño de Ventas")
    col_f1, col_f2 = st.columns([0.6, 0.4])
    with col_f1:
        st.markdown("##### Tendencia de Venta Diaria en Tienda")
        df_daily = data["daily"]
        if not df_daily.empty:
            fig_daily = go.Figure()
            fig_daily.add_trace(
                go.Scatter(
                    x=df_daily["Fecha"],
                    y=df_daily["VentaNetaQ"],
                    mode="lines+markers",
                    name="Venta Neta Q",
                    line=dict(color="#2563eb", width=3),
                    marker=dict(size=6),
                )
            )
            charts.apply_chart_theme(fig_daily, height=280)
            fig_daily.update_yaxes(tickprefix="Q ", tickformat=",")
            st.plotly_chart(fig_daily, use_container_width=True)
        else:
            warning_box("No hay registros diarios de venta en el rango seleccionado.")

    with col_f2:
        st.markdown("##### Venta Neta por Línea de Producto")
        df_lines = data["lines"]
        if not df_lines.empty:
            fig_lines = go.Figure(
                go.Pie(
                    labels=df_lines["Linea"],
                    values=df_lines["VentaNetaQ"],
                    hole=0.45,
                    textinfo="label+percent",
                    marker=dict(colors=charts.WALLY_COLORS),
                )
            )
            charts.apply_chart_theme(fig_lines, height=280)
            fig_lines.update_layout(showlegend=False)
            st.plotly_chart(fig_lines, use_container_width=True)
        else:
            st.info("Sin desglose por línea de producto.")

    # Integración Código: T-GER-05 - Análisis de desempeño comercial por línea (Sucursal Seleccionada)
    st.markdown(f"##### Código: T-GER-05 — Análisis de desempeño comercial por línea ({escape(selected_branch)})")
    try:
        line_perf_df = _load_line_performance(start_date, end_date, selected_branch)
        if not line_perf_df.empty:
            render_line_performance_table(line_perf_df)
        else:
            warning_box(f"No hay datos de desempeño por línea para {selected_branch} en el periodo seleccionado.")
    except Exception as exc:
        st.caption(f"No se pudo cargar T-GER-05 para {selected_branch}: {exc}")
    code_footer(*get_code("gerencia", "line_performance"))

    # Integración Código: T-GER-07 - Análisis de desempeño comercial por línea y sublínea (Sucursal Seleccionada)
    st.markdown(f"##### Código: T-GER-07 — Análisis de desempeño comercial por línea y sublínea ({escape(selected_branch)})")
    try:
        subline_perf_df = _load_subline_performance(start_date, end_date, selected_branch)
        if not subline_perf_df.empty:
            render_subline_performance_table(subline_perf_df)
        else:
            warning_box(f"No hay datos de desempeño por sublínea para {selected_branch} en el periodo seleccionado.")
    except Exception as exc:
        st.caption(f"No se pudo cargar T-GER-07 para {selected_branch}: {exc}")
    code_footer(*get_code("gerencia", "subline_performance"))

    # Integración Código: T-GER-04 — Comparativo 4 años rango fecha (Sucursal Seleccionada)
    st.markdown(f"##### Código: T-GER-04 — Comparativo 4 años rango fecha ({escape(selected_branch)})")
    try:
        range_year_df = _load_range_year_comparison(start_date, end_date, selected_branch)
        if not range_year_df.empty:
            display_table(range_year_df, height=240, show_total=False)
        else:
            warning_box(f"No hay datos comparativos interanuales para {selected_branch}.")
    except Exception as exc:
        st.caption(f"No se pudo cargar T-GER-04 para {selected_branch}: {exc}")
    code_footer(*get_code("gerencia", "range_year_table"))

    # Pilar 3: Rendimiento de Asesoras
    section_title("Pilar 3: Productividad del Equipo de Asesoras")
    df_advisors = data["advisors"]
    if not df_advisors.empty:
        st.markdown(f"##### Ranking de Asesoras en {escape(selected_branch)}")
        display_table(df_advisors)
    else:
        warning_box("No se registran transacciones por asesora en este periodo.")

    # Integración Código: T-ASE-01 — Detalle por sucursal, asesor, presupuesto y cumplimiento (Sucursal Seleccionada)
    st.markdown(f"##### Código: T-ASE-01 — Detalle por sucursal, asesor, presupuesto y cumplimiento ({escape(selected_branch)})")
    try:
        t_ase_df = _build_block(start_date, end_date, [selected_branch], [])
        if not t_ase_df.empty:
            display_table(t_ase_df, height=350, show_total=True)
        else:
            warning_box(f"No hay registros de presupuesto y cumplimiento de asesoras para {selected_branch}.")
    except Exception as exc:
        st.caption(f"No se pudo cargar T-ASE-01 para {selected_branch}: {exc}")
    code_footer(*get_code("asesores", "detail_table"))

    # Pilar 4: Diagnóstico de Inventario y Salud de Stock
    section_title("Pilar 4: Salud del Inventario y Antigüedad de Prendas")
    col_i1, col_i2 = st.columns([0.4, 0.6])
    with col_i1:
        st.markdown("##### Calidad del Stock en Tienda")
        stock_fresco = max(0, stock_disp - stock_old90)
        fig_stock = go.Figure(
            go.Pie(
                labels=["Stock Fresco (<90 días)", "Stock Antiguo (>90 días)"],
                values=[stock_fresco, stock_old90],
                marker=dict(colors=["#059669", "#be123c"]),
                hole=0.5,
            )
        )
        charts.apply_chart_theme(fig_stock, height=260)
        st.plotly_chart(fig_stock, use_container_width=True)

    with col_i2:
        st.markdown("##### Top 10 Referencias con Mayor Inventario Acumulado")
        df_top_stock = data["top_stock"]
        if not df_top_stock.empty:
            display_table(df_top_stock)
        else:
            st.info("Sin registros de inventario acumulado.")

    page_footer("Diagnostico 360° Tienda")
    code_footer("R-DIAG-360", "Diagnóstico Directivo 360° de Tiendas en WallyBD")
