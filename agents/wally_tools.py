from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd

from agents.analytical_agent import try_result as try_analytical_result
from agents.kpi_agent import (
    KpiResult,
    best_customer,
    inventory_by_branch,
    inventory_by_shipment,
    inventory_reference,
    sales_by_branch,
    sales_by_line,
    sales_by_seller,
    sales_by_shipment,
    sales_summary,
    sales_year_comparison,
)
from agents.sql_agent import QueryContext, extract_branch, extract_reference
from agents.temporal_agent import resolve_date_range
from services import db
from services.formatting import money, number, percent
from services.local_store import get_param, read_sql_readonly


def consultar_precios_y_basicos(
    context: QueryContext,
    question: str = "",
) -> KpiResult:
    """Consulta precios oficiales en dbo.VwRef_Precio, existencia actual y catalogo de basicos (solo lectura)."""
    reference = context.reference
    branch = context.branch
    normalized = (question or "").lower()
    wants_basicos = any(term in normalized for term in ["basico", "basicos", "básico", "básicos", "never out"])

    try:
        df_basicos = read_sql_readonly(
            "SELECT UPPER(TRIM(referencia)) AS Referencia, nombre_basico AS NombreBasico FROM referencia_basicos"
        )
    except Exception:
        df_basicos = pd.DataFrame(columns=["Referencia", "NombreBasico"])

    if reference:
        df_price = db.read_sql(
            f"SELECT Referencia, Precio FROM {db.VIEW_REF_PRECIO} WHERE UPPER(LTRIM(RTRIM(Referencia))) = ?",
            [reference],
            apply_branch_filter=False,
        )
        inv_filters = ["Referencia = ?"]
        inv_params: list[Any] = [reference]
        if branch:
            inv_filters.append("Sucursal = ?")
            inv_params.append(branch)
        df_inv = db.read_sql(
            f"""
            SELECT
                Sucursal,
                Referencia,
                MAX(DescripcionArticulo) AS Descripcion,
                MAX(Linea) AS Linea,
                SUM(ISNULL(ExistenciaFisica, 0)) AS ExistenciaFisica,
                SUM(ISNULL(ExistenciaDisponible, 0)) AS ExistenciaDisponible
            FROM {db.VIEW_EXISTENCIA}
            WHERE {" AND ".join(inv_filters)}
            GROUP BY Sucursal, Referencia
            ORDER BY ExistenciaDisponible DESC
            """,
            inv_params,
        )
        precio_val = float(df_price["Precio"].iloc[0]) if not df_price.empty and pd.notna(df_price["Precio"].iloc[0]) else 0.0
        es_basico = ""
        if not df_basicos.empty and reference in set(df_basicos["Referencia"].astype(str)):
            nombre_b = df_basicos.loc[df_basicos["Referencia"] == reference, "NombreBasico"].iloc[0]
            es_basico = f" | Básico: **Sí ({nombre_b})**"

        if precio_val <= 0 and df_inv.empty:
            return KpiResult(pd.DataFrame(), f"No encontré precio ni existencia para la referencia **{reference}**.")

        lines = [f"**Precio y disponibilidad de referencia {reference}{' en ' + branch if branch else ''}**"]
        if precio_val > 0:
            lines.append(f"\n1. **Precio de lista oficial:** {money(precio_val)}{es_basico}")
        else:
            lines.append(f"\n1. **Precio de lista oficial:** Sin registro en vista de precios{es_basico}")

        if not df_inv.empty:
            total_disp = df_inv["ExistenciaDisponible"].sum()
            total_fis = df_inv["ExistenciaFisica"].sum()
            raw_desc = df_inv["Descripcion"].iloc[0] if "Descripcion" in df_inv.columns else None
            raw_linea = df_inv["Linea"].iloc[0] if "Linea" in df_inv.columns else None
            desc = str(raw_desc).strip() if pd.notna(raw_desc) and str(raw_desc).strip() else str(reference)
            linea = str(raw_linea).strip() if pd.notna(raw_linea) and str(raw_linea).strip() else "General"
            lines.append(f"\n2. **Producto:** {desc} ({linea}) | Disponible total: **{number(total_disp)}** unid. (Física: {number(total_fis)})")
            for idx, row in df_inv.head(context.limit).iterrows():
                lines.append(
                    f"\n   - **{row['Sucursal']}**: Disponible {number(row['ExistenciaDisponible'])} | Física {number(row['ExistenciaFisica'])}"
                )
            df_inv["PrecioListaQ"] = precio_val
            return KpiResult(df_inv, "\n".join(lines))

        return KpiResult(df_price, "\n".join(lines))

    if wants_basicos and not df_basicos.empty:
        refs = df_basicos["Referencia"].dropna().unique().tolist()[:50]
        lit = db.sql_literal_list(refs)
        branch_clause = f"AND Sucursal = '{branch}'" if branch else ""
        df_inv = db.read_sql(
            f"""
            SELECT
                Referencia,
                SUM(ISNULL(ExistenciaFisica, 0)) AS ExistenciaFisica,
                SUM(ISNULL(ExistenciaDisponible, 0)) AS ExistenciaDisponible
            FROM {db.VIEW_EXISTENCIA}
            WHERE Referencia IN ({lit}) {branch_clause}
            GROUP BY Referencia
            """
        )
        df_price = db.read_sql(
            f"SELECT Referencia, Precio FROM {db.VIEW_REF_PRECIO} WHERE Referencia IN ({lit})",
            apply_branch_filter=False,
        )
        merged = df_basicos.merge(df_inv, on="Referencia", how="left").merge(df_price, on="Referencia", how="left").fillna(0)
        merged = merged.sort_values("ExistenciaDisponible", ascending=False).reset_index(drop=True)
        lines = [f"**Catálogo de Referencias Básicas{' en ' + branch if branch else ''} ({len(merged)} referencias)**"]
        for idx, row in merged.head(context.limit).iterrows():
            lines.append(
                f"\n{idx + 1}. **{row['Referencia']}** ({row['NombreBasico']}) | "
                f"Precio: {money(row['Precio'])} | Disponible: {number(row['ExistenciaDisponible'])}"
            )
        return KpiResult(merged, "\n".join(lines))

    df_top_prices = db.read_sql(
        f"SELECT TOP ({int(context.limit)}) Referencia, Precio FROM {db.VIEW_REF_PRECIO} ORDER BY Precio DESC",
        apply_branch_filter=False,
    )
    if df_top_prices.empty:
        return KpiResult(df_top_prices, "Indica el código de referencia para consultar su precio (ej. *precio de la referencia S506345*).")
    lines = ["**Consulta de Precios por Referencia (Top referencias activas)**"]
    for idx, row in df_top_prices.iterrows():
        lines.append(f"\n{idx + 1}. **{row['Referencia']}**: {money(row['Precio'])}")
    lines.append("\n*Tip: Puedes preguntar por una referencia específica, ej. 'precio de la referencia S506345'.*")
    return KpiResult(df_top_prices, "\n".join(lines))


def consultar_presupuesto_cumplimiento(
    start_date: date,
    end_date: date,
    label: str,
    branch: str | None = None,
    by_seller: bool = False,
    by_line: bool = False,
    limit: int = 10,
) -> KpiResult:
    """Cruza en modo solo lectura las tablas locales de presupuesto con las ventas reales de WallyBD."""
    start_str = start_date.strftime("%Y-%m-%d")
    end_str = end_date.strftime("%Y-%m-%d")

    if by_seller:
        branch_pto = "AND UPPER(TRIM(nombre_sucursal)) = ?" if branch else ""
        params_pto = [start_str, end_str, branch.upper()] if branch else [start_str, end_str]
        df_pto = read_sql_readonly(
            f"""
            SELECT
                UPPER(TRIM(nombre_sucursal)) AS Sucursal,
                UPPER(TRIM(nombre_vendedor)) AS Vendedor,
                SUM(COALESCE(vr_presupuesto, 0)) AS PresupuestoQ,
                SUM(COALESCE(unidades, 0)) AS MetaUnidades
            FROM pto_vendedor
            WHERE fecha BETWEEN ? AND ? {branch_pto}
            GROUP BY UPPER(TRIM(nombre_sucursal)), UPPER(TRIM(nombre_vendedor))
            """,
            params_pto,
        )
        sales_filters = ["Fecha >= ? AND Fecha < DATEADD(day, 1, ?)", "Trn = 'FV'", "Vendedor IS NOT NULL"]
        sales_params: list[Any] = [start_date, end_date]
        if branch:
            sales_filters.append("Sucursal = ?")
            sales_params.append(branch)
        df_sales = db.read_sql(
            f"""
            SELECT
                Sucursal,
                Vendedor,
                SUM(ISNULL(VentaNetaQ, 0)) AS VentaRealQ,
                SUM(ISNULL(Unidades, 0)) AS UnidadesReales
            FROM {db.VIEW_VENTAS}
            WHERE {" AND ".join(sales_filters)}
            GROUP BY Sucursal, Vendedor
            """,
            sales_params,
        )
        if not df_sales.empty:
            df_sales["Sucursal"] = df_sales["Sucursal"].astype(str).str.strip().str.upper()
            df_sales["Vendedor"] = df_sales["Vendedor"].astype(str).str.strip().str.upper()
            if "VentaRealQ" not in df_sales.columns and "VentaNetaQ" in df_sales.columns:
                df_sales["VentaRealQ"] = df_sales["VentaNetaQ"]
            if "UnidadesReales" not in df_sales.columns and "Unidades" in df_sales.columns:
                df_sales["UnidadesReales"] = df_sales["Unidades"]
        if df_pto.empty:
            return KpiResult(
                df_sales,
                f"No hay presupuesto por asesora cargado en SQLite local para **{label} [{start_date}; {end_date}]**.",
            )
        merged = pd.merge(df_pto, df_sales, on=["Sucursal", "Vendedor"], how="left").fillna(0)
        merged["CumplimientoPct"] = merged.apply(
            lambda r: (r["VentaRealQ"] / r["PresupuestoQ"]) if r["PresupuestoQ"] > 0 else 0.0, axis=1
        )
        merged = merged.sort_values(["CumplimientoPct", "VentaRealQ"], ascending=[False, False]).reset_index(drop=True)
        lines = [f"**Cumplimiento de Presupuesto por Asesora{' en ' + branch if branch else ''} {label} [{start_date}; {end_date}]**"]
        for idx, row in merged.head(limit).iterrows():
            lines.append(
                f"\n{idx + 1}. **{row['Vendedor']}** ({row['Sucursal']})\n"
                f"   Venta Real: {money(row['VentaRealQ'])} | Meta: {money(row['PresupuestoQ'])} | "
                f"Cumplimiento: **{percent(row['CumplimientoPct'])}** | Unid: {number(row['UnidadesReales'])}/{number(row['MetaUnidades'])}"
            )
        return KpiResult(merged, "\n".join(lines))

    if by_line:
        branch_pto = "AND UPPER(TRIM(sucursal)) = ?" if branch else ""
        params_pto = [start_str, end_str, branch.upper()] if branch else [start_str, end_str]
        df_pto = read_sql_readonly(
            f"""
            SELECT
                UPPER(TRIM(linea)) AS Linea,
                SUM(COALESCE(venta_q, 0)) AS PresupuestoQ,
                SUM(COALESCE(unidades, 0)) AS MetaUnidades
            FROM pto_linea_sucursal
            WHERE fecha BETWEEN ? AND ? {branch_pto}
            GROUP BY UPPER(TRIM(linea))
            """,
            params_pto,
        )
        sales_filters = ["Fecha >= ? AND Fecha < DATEADD(day, 1, ?)", "Trn = 'FV'"]
        sales_params = [start_date, end_date]
        if branch:
            sales_filters.append("Sucursal = ?")
            sales_params.append(branch)
        df_sales = db.read_sql(
            f"""
            SELECT
                Linea,
                SUM(ISNULL(VentaNetaQ, 0)) AS VentaRealQ,
                SUM(ISNULL(Unidades, 0)) AS UnidadesReales
            FROM {db.VIEW_VENTAS}
            WHERE {" AND ".join(sales_filters)}
            GROUP BY Linea
            """,
            sales_params,
        )
        if not df_sales.empty:
            df_sales["Linea"] = df_sales["Linea"].astype(str).str.strip().str.upper()
            if "VentaRealQ" not in df_sales.columns and "VentaNetaQ" in df_sales.columns:
                df_sales["VentaRealQ"] = df_sales["VentaNetaQ"]
            if "UnidadesReales" not in df_sales.columns and "Unidades" in df_sales.columns:
                df_sales["UnidadesReales"] = df_sales["Unidades"]
        if df_pto.empty:
            return KpiResult(
                df_sales,
                f"No hay presupuesto por línea cargado para **{label} [{start_date}; {end_date}]**.",
            )
        merged = pd.merge(df_pto, df_sales, on="Linea", how="left").fillna(0)
        merged["CumplimientoPct"] = merged.apply(
            lambda r: (r["VentaRealQ"] / r["PresupuestoQ"]) if r["PresupuestoQ"] > 0 else 0.0, axis=1
        )
        merged = merged.sort_values("VentaRealQ", ascending=False).reset_index(drop=True)
        lines = [f"**Cumplimiento de Presupuesto por Línea{' en ' + branch if branch else ''} {label} [{start_date}; {end_date}]**"]
        for idx, row in merged.head(limit).iterrows():
            lines.append(
                f"\n{idx + 1}. **{row['Linea']}**: Real {money(row['VentaRealQ'])} vs Meta {money(row['PresupuestoQ'])} "
                f"(**{percent(row['CumplimientoPct'])}**) | Unid {number(row['UnidadesReales'])}/{number(row['MetaUnidades'])}"
            )
        return KpiResult(merged, "\n".join(lines))

    # Presupuesto por Sucursal
    branch_pto = "AND UPPER(TRIM(nombre_sucursal)) = ?" if branch else ""
    params_pto = [start_str, end_str, branch.upper()] if branch else [start_str, end_str]
    df_pto = read_sql_readonly(
        f"""
        SELECT
            UPPER(TRIM(nombre_sucursal)) AS Sucursal,
            SUM(COALESCE(valor_presupuesto, 0)) AS PresupuestoQ,
            SUM(COALESCE(unidades, 0)) AS MetaUnidades
        FROM pto_sucursal
        WHERE fecha BETWEEN ? AND ? {branch_pto}
        GROUP BY UPPER(TRIM(nombre_sucursal))
        """,
        params_pto,
    )
    if df_pto.empty:
        # Intentar tabla meta_sucursal mensual
        df_pto = read_sql_readonly(
            """
            SELECT
                UPPER(TRIM(sucursal)) AS Sucursal,
                SUM(COALESCE(meta_venta_q, 0)) AS PresupuestoQ,
                SUM(COALESCE(meta_unidades, 0)) AS MetaUnidades
            FROM meta_sucursal
            WHERE anio = ? AND mes = ?
            GROUP BY UPPER(TRIM(sucursal))
            """,
            (start_date.year, start_date.month),
        )
        if branch and not df_pto.empty:
            df_pto = df_pto[df_pto["Sucursal"] == branch.upper()].reset_index(drop=True)

    sales_filters = ["Fecha >= ? AND Fecha < DATEADD(day, 1, ?)", "Trn = 'FV'"]
    sales_params = [start_date, end_date]
    if branch:
        sales_filters.append("Sucursal = ?")
        sales_params.append(branch)
    df_sales = db.read_sql(
        f"""
        SELECT
            Sucursal,
            SUM(ISNULL(VentaNetaQ, 0)) AS VentaRealQ,
            SUM(ISNULL(Unidades, 0)) AS UnidadesReales,
            COUNT(DISTINCT CASE WHEN Trn = 'FV' THEN Numero END) AS Facturas
        FROM {db.VIEW_VENTAS}
        WHERE {" AND ".join(sales_filters)}
        GROUP BY Sucursal
        """,
        sales_params,
    )
    if not df_sales.empty and "Sucursal" in df_sales.columns:
        df_sales["Sucursal"] = df_sales["Sucursal"].astype(str).str.strip().str.upper()
        if "VentaRealQ" not in df_sales.columns and "VentaNetaQ" in df_sales.columns:
            df_sales["VentaRealQ"] = df_sales["VentaNetaQ"]
        if "UnidadesReales" not in df_sales.columns and "Unidades" in df_sales.columns:
            df_sales["UnidadesReales"] = df_sales["Unidades"]
    if df_pto.empty and df_sales.empty:
        return KpiResult(pd.DataFrame(), f"No encontré datos de presupuesto ni ventas para {label} [{start_date}; {end_date}].")

    if df_pto.empty:
        total_real = df_sales["VentaRealQ"].sum()
        return KpiResult(
            df_sales,
            f"**Presupuesto {label} [{start_date}; {end_date}]**\n\n"
            f"No hay presupuesto cargado en `pto_sucursal` para este rango de fechas. "
            f"La venta real acumulada del periodo es **{money(total_real)}**.",
        )

    merged = pd.merge(df_pto, df_sales, on="Sucursal", how="outer").fillna(0)
    merged["DiferenciaQ"] = merged["VentaRealQ"] - merged["PresupuestoQ"]
    merged["CumplimientoPct"] = merged.apply(
        lambda r: (r["VentaRealQ"] / r["PresupuestoQ"]) if r["PresupuestoQ"] > 0 else 0.0, axis=1
    )
    merged = merged.sort_values(["PresupuestoQ", "VentaRealQ"], ascending=[False, False]).reset_index(drop=True)

    total_pto = merged["PresupuestoQ"].sum()
    total_real = merged["VentaRealQ"].sum()
    total_unid_pto = merged["MetaUnidades"].sum()
    total_unid_real = merged["UnidadesReales"].sum()
    total_cumpl = (total_real / total_pto) if total_pto > 0 else 0.0

    lines = [f"**Cumplimiento de Presupuesto{' de ' + branch if branch else ' por Sucursal'} {label} [{start_date}; {end_date}]**"]
    for idx, row in merged.head(limit).iterrows():
        lines.append(
            f"\n{idx + 1}. **{row['Sucursal']}**\n"
            f"   Venta Real: {money(row['VentaRealQ'])} | Presupuesto: {money(row['PresupuestoQ'])} | "
            f"Cumplimiento: **{percent(row['CumplimientoPct'])}** | Dif: {money(row['DiferenciaQ'])} | "
            f"Unid: {number(row['UnidadesReales'])}/{number(row['MetaUnidades'])}"
        )
    lines.append(
        f"\n**Total Consolidado:** Venta Real {money(total_real)} vs Presupuesto {money(total_pto)} "
        f"(**{percent(total_cumpl)}**) | Unid {number(total_unid_real)}/{number(total_unid_pto)}"
    )
    return KpiResult(merged, "\n".join(lines))


def consultar_trafico_y_conversion(
    start_date: date,
    end_date: date,
    label: str,
    branch: str | None = None,
) -> KpiResult:
    """Consulta trafico de camaras ULUCU y tasa de conversion en modo solo lectura."""
    start_str = start_date.strftime("%Y-%m-%d")
    end_str = end_date.strftime("%Y-%m-%d")
    branch_clause = "AND UPPER(TRIM(sucursal)) = ?" if branch else ""
    params = [start_str, end_str, branch.upper()] if branch else [start_str, end_str]

    df_traffic = pd.DataFrame()
    try:
        from services.db import get_dreler_db_connection

        conn_sql = get_dreler_db_connection()
        try:
            df_traffic = pd.read_sql(
                f"""
                SELECT
                    UPPER(LTRIM(RTRIM(sucursal))) AS Sucursal,
                    SUM(ISNULL(entradas, 0)) AS Entradas,
                    SUM(ISNULL(hombres, 0)) AS Hombres,
                    SUM(ISNULL(mujeres, 0)) AS Mujeres,
                    SUM(ISNULL(salidas, 0)) AS Salidas
                FROM dbo.ulucu_traffic_records
                WHERE fecha BETWEEN ? AND ? {branch_clause}
                GROUP BY UPPER(LTRIM(RTRIM(sucursal)))
                """,
                conn_sql,
                params=params,
            )
        finally:
            conn_sql.close()
    except Exception:
        pass

    if df_traffic.empty:
        try:
            df_traffic = read_sql_readonly(
                f"""
                SELECT
                    UPPER(TRIM(sucursal)) AS Sucursal,
                    SUM(COALESCE(entradas, 0)) AS Entradas,
                    SUM(COALESCE(hombres, 0)) AS Hombres,
                    SUM(COALESCE(mujeres, 0)) AS Mujeres,
                    SUM(COALESCE(salidas, 0)) AS Salidas
                FROM ulucu_traffic_records
                WHERE fecha BETWEEN ? AND ? {branch_clause}
                GROUP BY UPPER(TRIM(sucursal))
                """,
                params,
            )
        except Exception:
            df_traffic = pd.DataFrame()

    if df_traffic.empty:
        return KpiResult(
            df_traffic,
            f"No encontré registros de tráfico de cámaras sincronizados para **{label} [{start_date}; {end_date}]**"
            + (f" en **{branch}**." if branch else "."),
        )

    sales_filters = ["Fecha >= ? AND Fecha < DATEADD(day, 1, ?)", "Trn = 'FV'"]
    sales_params: list[Any] = [start_date, end_date]
    if branch:
        sales_filters.append("Sucursal = ?")
        sales_params.append(branch)
    df_sales = db.read_sql(
        f"""
        SELECT
            Sucursal,
            SUM(ISNULL(VentaNetaQ, 0)) AS VentaNetaQ,
            SUM(ISNULL(Unidades, 0)) AS Unidades,
            COUNT(DISTINCT CASE WHEN Trn = 'FV' THEN Numero END) AS Facturas
        FROM {db.VIEW_VENTAS}
        WHERE {" AND ".join(sales_filters)}
        GROUP BY Sucursal
        """,
        sales_params,
    )
    if not df_sales.empty and "Sucursal" in df_sales.columns:
        df_sales["Sucursal"] = df_sales["Sucursal"].astype(str).str.strip().str.upper()

    merged = pd.merge(df_traffic, df_sales, on="Sucursal", how="left").fillna(0)
    merged["ConversionTotalPct"] = merged.apply(
        lambda r: (r["Facturas"] / r["Entradas"]) if r["Entradas"] > 0 else 0.0, axis=1
    )
    merged["ConversionMujeresPct"] = merged.apply(
        lambda r: (r["Facturas"] / r["Mujeres"]) if r["Mujeres"] > 0 else 0.0, axis=1
    )
    merged["VentaPorVisitanteQ"] = merged.apply(
        lambda r: (r["VentaNetaQ"] / r["Entradas"]) if r["Entradas"] > 0 else 0.0, axis=1
    )
    merged = merged.sort_values("Entradas", ascending=False).reset_index(drop=True)

    tot_ent = merged["Entradas"].sum()
    tot_muj = merged["Mujeres"].sum()
    tot_hom = merged["Hombres"].sum()
    tot_fact = merged["Facturas"].sum()
    tot_venta = merged["VentaNetaQ"].sum()
    tot_conv_m = (tot_fact / tot_muj) if tot_muj > 0 else 0.0
    tot_conv_all = (tot_fact / tot_ent) if tot_ent > 0 else 0.0

    lines = [f"**Tráfico de Cámaras y Conversión{' en ' + branch if branch else ''} {label} [{start_date}; {end_date}]**"]
    for idx, row in merged.iterrows():
        lines.append(
            f"\n{idx + 1}. **{row['Sucursal']}**\n"
            f"   Visitantes: **{number(row['Entradas'])}** (Mujeres: {number(row['Mujeres'])} | Hombres: {number(row['Hombres'])}) | "
            f"Facturas: {number(row['Facturas'])} | Conv. Mujeres: **{percent(row['ConversionMujeresPct'])}** "
            f"(Conv. Total: {percent(row['ConversionTotalPct'])}) | Venta/Visitante: {money(row['VentaPorVisitanteQ'])}"
        )
    lines.append(
        f"\n**Total:** Visitantes {number(tot_ent)} (Mujeres {number(tot_muj)}, Hombres {number(tot_hom)}) | "
        f"Facturas {number(tot_fact)} | Conv. Mujeres **{percent(tot_conv_m)}** (Global {percent(tot_conv_all)}) | Venta {money(tot_venta)}"
    )
    return KpiResult(merged, "\n".join(lines))


def consultar_diagnostico_360(
    start_date: date,
    end_date: date,
    label: str,
    branch: str | None = None,
) -> KpiResult:
    """Calcula el Score de Salud 360° de una sucursal o de todas las sucursales en modo solo lectura."""
    from modules.diagnostico_tienda import _calculate_store_health_score, _load_store_diagnostic_data

    branches = [branch] if branch else ["OAKLAND", "PRADERA", "MAJADAS", "CHIQUIMULA", "NARANJO MALL", "AMERICAS", "ESCUINTLA", "VIDERE", "BASSHERT"]
    rows = []
    for b in branches:
        try:
            data = _load_store_diagnostic_data(b, start_date, end_date)
            score, badge_text, _, detail_msg = _calculate_store_health_score(data)
            sales_df = data["sales"]
            inv_df = data["inventory"]
            crm_df = data["crm"]
            venta = float(sales_df["VentaNetaQ"].iloc[0]) if not sales_df.empty and pd.notna(sales_df["VentaNetaQ"].iloc[0]) else 0.0
            unidades = float(sales_df["Unidades"].iloc[0]) if not sales_df.empty and pd.notna(sales_df["Unidades"].iloc[0]) else 0.0
            facturas = float(sales_df["Facturas"].iloc[0]) if not sales_df.empty and pd.notna(sales_df["Facturas"].iloc[0]) else 0.0
            upt = unidades / facturas if facturas > 0 else 0.0
            stock_disp = float(inv_df["StockDisponible"].iloc[0]) if not inv_df.empty and pd.notna(inv_df["StockDisponible"].iloc[0]) else 0.0
            stock_old = float(inv_df["StockAntiguo90Dias"].iloc[0]) if not inv_df.empty and pd.notna(inv_df["StockAntiguo90Dias"].iloc[0]) else 0.0
            riesgo_crm = int(crm_df["ClientesEnRiesgo"].iloc[0]) if not crm_df.empty and pd.notna(crm_df["ClientesEnRiesgo"].iloc[0]) else 0
            if venta == 0 and stock_disp == 0 and not branch:
                continue
            rows.append(
                {
                    "Sucursal": b,
                    "Score360": score,
                    "Estado": badge_text,
                    "VentaNetaQ": venta,
                    "VentaAnioPrevioQ": float(data.get("sales_prev", 0.0)),
                    "UPT": round(upt, 2),
                    "StockDisponible": stock_disp,
                    "StockAntiguo90d": stock_old,
                    "ClientesEnRiesgo": riesgo_crm,
                    "Diagnostico": detail_msg,
                }
            )
        except Exception:
            continue

    df = pd.DataFrame(rows)
    if df.empty:
        return KpiResult(df, f"No pude calcular el Diagnóstico 360° para {label} [{start_date}; {end_date}].")

    df = df.sort_values(["Score360", "VentaNetaQ"], ascending=[False, False]).reset_index(drop=True)
    lines = [f"**Diagnóstico Ejecutivo 360°{' de ' + branch if branch else ' por Tienda'} {label} [{start_date}; {end_date}]**"]
    for idx, row in df.iterrows():
        lines.append(
            f"\n{idx + 1}. **{row['Sucursal']}** - **{row['Score360']}/100 pts** ({row['Estado']})\n"
            f"   Venta: {money(row['VentaNetaQ'])} (Año ant: {money(row['VentaAnioPrevioQ'])}) | "
            f"UPT: {number(row['UPT'], 2)} | Stock Disp: {number(row['StockDisponible'])} (>90d: {number(row['StockAntiguo90d'])}) | "
            f"CRM en Riesgo: {number(row['ClientesEnRiesgo'])}\n"
            f"   *Lectura:* {row['Diagnostico']}"
        )
    return KpiResult(df, "\n".join(lines))


def consultar_crm_clientes(
    start_date: date,
    end_date: date,
    label: str,
    branch: str | None = None,
    limit: int = 10,
) -> KpiResult:
    """Consulta indicadores de CRM (dbo.VwClienteResumenCRM) y estado de gestiones en modo solo lectura."""
    kpis = db.get_crm_kpis(start_date, end_date, branch or "")
    where_clause = "DiasSinCompra >= 61"
    if branch:
        safe_b = branch.replace("'", "''")
        where_clause += f" AND UPPER(LTRIM(RTRIM(SucursalPreferida))) = '{safe_b.upper()}'"

    df_candidates = db.read_sql(
        f"""
        SELECT TOP ({int(limit)})
            Cliente,
            NitDpi,
            SucursalPreferida AS Sucursal,
            VendedorUltimaFactura AS UltimaAsesora,
            DiasSinCompra,
            SegmentoSinCompra,
            VentaNetaTotal,
            FacturasTotales
        FROM {db.VIEW_CRM}
        WHERE {where_clause}
        ORDER BY VentaNetaTotal DESC, DiasSinCompra DESC
        """
    )

    try:
        df_gest = read_sql_readonly(
            """
            SELECT estado AS Estado, COUNT(*) AS Cantidad
            FROM crm_asignaciones
            GROUP BY estado
            """
        )
        gest_summary = ", ".join(f"{r['Estado']}: {r['Cantidad']}" for _, r in df_gest.iterrows()) if not df_gest.empty else "Sin asignaciones registradas"
    except Exception:
        gest_summary = "Sin asignaciones registradas"

    lines = [
        f"**Resumen de Cartera CRM{' en ' + branch if branch else ''}**",
        f"\n- **Total Clientes Registrados:** {number(kpis['total'])}"
        f"\n- **Clientes Activos (<=60 días):** {number(kpis['activos'])}"
        f"\n- **Clientes en Riesgo (61-120 días):** {number(kpis['riesgo'])}"
        f"\n- **Clientes Inactivos (>120 días):** {number(kpis['inactivos'])}"
        f"\n- **Clientes Nuevos en el periodo ({label}):** {number(kpis['nuevos'])}"
        f"\n- **Estado de asignaciones CRM local:** {gest_summary}",
    ]
    if not df_candidates.empty:
        lines.append(f"\n**Top {len(df_candidates)} Clientes de Alto Valor por Recuperar (>60 días sin compra):**")
        for idx, row in df_candidates.iterrows():
            suc = row.get("Sucursal") if "Sucursal" in row and pd.notna(row.get("Sucursal")) else row.get("SucursalPreferida", "General")
            asesora = row.get("UltimaAsesora") if "UltimaAsesora" in row and pd.notna(row.get("UltimaAsesora")) else row.get("VendedorUltimaFactura", "Sin asignar")
            lines.append(
                f"\n{idx + 1}. **{row['Cliente']}** ({suc}) | "
                f"Venta Histórica: {money(row['VentaNetaTotal'])} | Facturas: {number(row['FacturasTotales'])} | "
                f"Días sin compra: **{number(row['DiasSinCompra'])}** ({row['SegmentoSinCompra']}) | Asesora: {asesora}"
            )
    return KpiResult(df_candidates, "\n".join(lines))


def consultar_rotacion_inventario(
    branch: str | None = None,
    reference: str | None = None,
    limit: int = 10,
) -> KpiResult:
    """Cruza dbo.VwEntradasInventario, dbo.VwExistencia y dbo.VwFacturaConImpuesto para calcular rotacion."""
    b_filter_ent = f"AND Sucursal = '{branch}'" if branch else ""
    b_filter_ex = f"AND Sucursal = '{branch}'" if branch else ""
    b_filter_ven = f"AND Sucursal = '{branch}'" if branch else ""
    ref_filter = f"AND Referencia = '{reference}'" if reference else ""

    group_col = "Referencia" if reference else "CodEmbarqueAbreviado"
    query = f"""
        WITH Entradas AS (
            SELECT
                {group_col} AS Clave,
                SUM(ISNULL(UnidadesEntrada, 0)) AS UnidadesEntrada,
                MIN(CAST(FechaEntrada AS date)) AS PrimeraEntrada
            FROM {db.VIEW_ENTRADAS}
            WHERE {group_col} IS NOT NULL {b_filter_ent} {ref_filter}
            GROUP BY {group_col}
        ),
        Existencia AS (
            SELECT
                {group_col} AS Clave,
                SUM(ISNULL(ExistenciaFisica, 0)) AS StockActual,
                MIN(ISNULL(TVida, 0)) AS TVidaDias
            FROM {db.VIEW_EXISTENCIA}
            WHERE {group_col} IS NOT NULL {b_filter_ex} {ref_filter}
            GROUP BY {group_col}
        ),
        Ventas AS (
            SELECT
                {group_col} AS Clave,
                SUM(ISNULL(Unidades, 0)) AS UnidadesVendidas,
                SUM(ISNULL(VentaNetaQ, 0)) AS VentaNetaQ
            FROM {db.VIEW_VENTAS}
            WHERE Trn = 'FV' AND {group_col} IS NOT NULL {b_filter_ven} {ref_filter}
            GROUP BY {group_col}
        )
        SELECT TOP ({int(limit)})
            COALESCE(e.Clave, x.Clave) AS Grupo,
            ISNULL(e.UnidadesEntrada, 0) AS UnidadesEntrada,
            ISNULL(v.UnidadesVendidas, 0) AS UnidadesVendidas,
            ISNULL(x.StockActual, 0) AS StockActual,
            ISNULL(x.TVidaDias, 0) AS TVidaDias,
            ISNULL(v.VentaNetaQ, 0) AS VentaNetaQ,
            CASE
                WHEN ISNULL(e.UnidadesEntrada, 0) > 0
                THEN CAST(ISNULL(v.UnidadesVendidas, 0) AS float) / NULLIF(e.UnidadesEntrada, 0)
                ELSE 0
            END AS PorcRotacion
        FROM Entradas e
        FULL OUTER JOIN Existencia x ON e.Clave = x.Clave
        LEFT JOIN Ventas v ON COALESCE(e.Clave, x.Clave) = v.Clave
        WHERE ISNULL(e.UnidadesEntrada, 0) > 0 OR ISNULL(x.StockActual, 0) > 0
        ORDER BY StockActual DESC, UnidadesVendidas DESC
    """
    df = db.read_sql(query)
    if df.empty:
        return KpiResult(df, "No encontré datos de entradas y rotación para los filtros indicados.")

    if "Grupo" not in df.columns:
        df["Grupo"] = df["Referencia"] if "Referencia" in df.columns else df.get("CodEmbarqueAbreviado", "General")
    for col, fallback in [
        ("UnidadesEntrada", "Entradas"),
        ("UnidadesVendidas", "Unidades"),
        ("StockActual", "ExistenciaFisica"),
        ("TVidaDias", "TVida"),
        ("VentaNetaQ", "Venta"),
    ]:
        if col not in df.columns:
            df[col] = df[fallback] if fallback in df.columns else 0
    if "PorcRotacion" not in df.columns:
        df["PorcRotacion"] = df.apply(
            lambda r: (float(r["UnidadesVendidas"]) / float(r["UnidadesEntrada"])) if float(r.get("UnidadesEntrada", 0) or 0) > 0 else 0.0,
            axis=1,
        )

    label_tipo = f"Referencia {reference}" if reference else "por Embarque"
    lines = [f"**Rotación Derivada e Inventario ({label_tipo}{' en ' + branch if branch else ''})**"]
    for idx, row in df.iterrows():
        lines.append(
            f"\n{idx + 1}. **{row['Grupo']}**: Rotación **{percent(row['PorcRotacion'])}** | "
            f"Entradas: {number(row['UnidadesEntrada'])} | Vendidas: {number(row['UnidadesVendidas'])} | "
            f"Stock Actual: {number(row['StockActual'])} | TVida: {number(row['TVidaDias'])} días | Venta: {money(row['VentaNetaQ'])}"
        )
    return KpiResult(df, "\n".join(lines))


def consultar_cumplimiento_pedidos(
    branch: str | None = None,
    limit: int = 10,
) -> KpiResult:
    """Consulta en modo solo lectura el estado de pedidos, embarques y conciliacion."""
    branch_clause = "WHERE UPPER(TRIM(pd.sucursal)) = ?" if branch else ""
    params = [branch.upper()] if branch else []
    try:
        df_orders = read_sql_readonly(
            f"""
            SELECT
                p.numero_pedido AS NumeroPedido,
                p.estado AS EstadoPedido,
                UPPER(TRIM(pd.sucursal)) AS Sucursal,
                COUNT(DISTINCT pd.referencia_stf) AS Referencias,
                SUM(COALESCE(pd.cantidad_pedida, 0)) AS UnidadesPedidas,
                SUM(COALESCE(pd.cantidad_pedida, 0) * COALESCE(pd.valor_unitario, 0)) AS ValorPedidoUSD
            FROM orders_pedido p
            LEFT JOIN orders_pedido_detalle pd ON p.id = pd.id_pedido
            {branch_clause}
            GROUP BY p.numero_pedido, p.estado, UPPER(TRIM(pd.sucursal))
            ORDER BY p.id DESC
            LIMIT {int(limit)}
            """,
            params,
        )
        df_inc = read_sql_readonly(
            "SELECT tipo_incidencia, severidad, descripcion, estado FROM orders_incidencia WHERE estado = 'ABIERTA' ORDER BY id DESC LIMIT 5"
        )
    except Exception:
        df_orders = pd.DataFrame()
        df_inc = pd.DataFrame()

    if df_orders.empty:
        return consultar_rotacion_inventario(branch=branch, limit=limit)

    lines = [f"**Cumplimiento de Pedidos y Liberaciones{' en ' + branch if branch else ''}**"]
    for idx, row in df_orders.iterrows():
        lines.append(
            f"\n{idx + 1}. **Pedido {row['NumeroPedido']}** ({row['EstadoPedido']}) | Sucursal: {row['Sucursal'] or 'General'} | "
            f"Refs: {number(row['Referencias'])} | Unid. Pedidas: {number(row['UnidadesPedidas'])}"
        )
    if not df_inc.empty:
        lines.append(f"\n**Incidencias Abiertas ({len(df_inc)}):**")
        for _, inc in df_inc.iterrows():
            lines.append(f"\n- [{inc['severidad']}] **{inc['tipo_incidencia']}**: {inc['descripcion']}")
    return KpiResult(df_orders, "\n".join(lines))


def consultar_traslados_sugeridos(
    branch: str | None = None,
    limit: int = 12,
) -> KpiResult:
    """Ejecuta el motor FIFO de traslados en modo solo lectura para sugerir redistribucion de stock."""
    from services.transfers import (
        generate_fifo_xl,
        load_branch_priorities,
        load_inventory,
        load_reference_rotation,
        official_branches,
    )

    inv = load_inventory()
    if inv.empty:
        return KpiResult(inv, "No hay inventario disponible para calcular sugerencias de traslado.")

    branches = official_branches()
    priorities = load_branch_priorities(branches)
    if priorities.empty or (priorities["Prioridad"] > 0).sum() < 2:
        priorities = pd.DataFrame(
            [{"Sucursal": b, "Prioridad": idx + 1} for idx, b in enumerate(branches[:8])]
        )
    rot = load_reference_rotation()
    dest = [branch] if branch else None
    suggestions = generate_fifo_xl(inv, priorities, max_units=max(limit * 3, 30), destination_branches=dest, rotation_metrics=rot)

    if suggestions.empty or "CANTIDAD" not in suggestions.columns:
        return KpiResult(pd.DataFrame(), f"No se detectaron necesidades urgentes de traslado FIFO{' hacia ' + branch if branch else ''}.")

    valid = suggestions[pd.to_numeric(suggestions["CANTIDAD"], errors="coerce").fillna(0) > 0].copy()
    if valid.empty:
        return KpiResult(pd.DataFrame(), f"No hay sugerencias de traslado FIFO activas{' para ' + branch if branch else ''}.")

    summary_cols = ["EMB", "Linea", "Referencia", "Color", "Talla", "ORIGEN TIENDA QUE DESPACHA", "DESTINO TIENDA QUE RECIBE", "CANTIDAD"]
    visible = valid[summary_cols].head(limit).reset_index(drop=True)
    total_units = pd.to_numeric(valid["CANTIDAD"], errors="coerce").fillna(0).sum()

    lines = [f"**Sugerencias de Traslado FIFO (Solo Lectura){' hacia ' + branch if branch else ''}**"]
    for idx, row in visible.iterrows():
        lines.append(
            f"\n{idx + 1}. Ref **{row['Referencia']}** ({row['Linea']} | Color {row['Color']} | Talla {row['Talla']} | Emb {row['EMB']})\n"
            f"   Despacha: **{row['ORIGEN TIENDA QUE DESPACHA']}** -> Recibe: **{row['DESTINO TIENDA QUE RECIBE']}** | Cantidad: **{number(row['CANTIDAD'])}** unid."
        )
    lines.append(f"\n**Total sugerido en corrida FIFO:** {number(total_units)} unidades en {len(valid)} movimientos.")
    return KpiResult(visible, "\n".join(lines))


def consultar_auditoria_cambios(
    start_date: date,
    end_date: date,
    label: str,
    branch: str | None = None,
    limit: int = 10,
) -> KpiResult:
    """Consulta la vista dbo.vw_AuditoriaCambioVendedor en modo solo lectura."""
    filters = ["Fecha >= ? AND Fecha < DATEADD(day, 1, ?)"]
    params: list[Any] = [start_date, end_date]
    if branch:
        filters.append("Sucursal = ?")
        params.append(branch)

    where_sql = " AND ".join(filters)
    df_sum = db.read_sql(
        f"""
        SELECT
            COUNT_BIG(*) AS Documentos,
            SUM(CASE WHEN FlagCambioVendedor = 1 THEN 1 ELSE 0 END) AS CambiosVendedor,
            SUM(CASE WHEN FlagCambioPosteriorPago = 1 THEN 1 ELSE 0 END) AS CambiosPosteriorPago,
            SUM(CASE WHEN FlagCambioPosteriorCierre = 1 THEN 1 ELSE 0 END) AS CambiosPosteriorCierre,
            SUM(CASE WHEN FlagCambioTardio = 1 THEN 1 ELSE 0 END) AS CambiosTardios,
            SUM(CASE WHEN FlagPosibleNotaCredito = 1 THEN 1 ELSE 0 END) AS PosiblesNotasCredito,
            SUM(ISNULL(Total, 0)) AS MontoAuditado
        FROM {db.VIEW_AUDITORIA_CAMBIO_VENDEDOR}
        WHERE {where_sql}
        """,
        params,
    )

    if df_sum.empty:
        return KpiResult(df_sum, f"No encontré registros de auditoría para {label} [{start_date}; {end_date}].")

    row = df_sum.iloc[0]
    docs = int(row.get("Documentos", 0) or 0)
    cambios_vend = int(row.get("CambiosVendedor", 0) or 0)
    post_pago = int(row.get("CambiosPosteriorPago", 0) or 0)
    post_cierre = int(row.get("CambiosPosteriorCierre", 0) or 0)
    tardios = int(row.get("CambiosTardios", 0) or 0)
    notas_cred = int(row.get("PosiblesNotasCredito", 0) or 0)
    monto = float(row.get("MontoAuditado", 0.0) or 0.0)

    lines = [
        f"**Auditoría de Cambios de Vendedor y Cajas{' en ' + branch if branch else ''} {label} [{start_date}; {end_date}]**",
        f"\n1. **Documentos auditados:** {number(docs)} (Monto: {money(monto)})",
        f"\n2. **Cambios de vendedor detectados:** {number(cambios_vend)}",
        f"\n3. **Cambios posteriores al pago:** {number(post_pago)}",
        f"\n4. **Cambios posteriores al cierre:** {number(post_cierre)}",
        f"\n5. **Cambios tardíos:** {number(tardios)}",
        f"\n6. **Posibles notas de crédito / reversos:** {number(notas_cred)}",
    ]
    return KpiResult(df_sum, "\n".join(lines))


def consultar_colaboradores_turnos(
    branch: str | None = None,
    limit: int = 25,
) -> KpiResult:
    """Consulta la plantilla de colaboradores y turnos en dbo.VwColaboradoresTurno (solo lectura)."""
    where_sql = "WHERE UPPER(LTRIM(RTRIM(CAST(Sucursal AS varchar(250))))) = ?" if branch else ""
    params = [branch.upper()] if branch else []
    df = db.read_sql(
        f"""
        SELECT
            CODIGO,
            Nombre,
            Cargo,
            Sucursal,
            Turno,
            Activo
        FROM {db.VIEW_COLABORADORES_TURNO}
        {where_sql}
        ORDER BY Activo DESC, Sucursal ASC, Nombre ASC
        """,
        params,
        apply_branch_filter=False,
    )
    if df.empty:
        return KpiResult(df, f"No encontré colaboradores registrados{' en ' + branch if branch else ''}.")

    activos = df[df["Activo"].fillna(False).astype(bool)] if "Activo" in df.columns else df
    lines = [
        f"**Colaboradores y Turnos{' en ' + branch if branch else ''}** "
        f"(Activos: **{len(activos)}** de {len(df)} registrados)"
    ]
    for idx, (_, row) in enumerate(activos.head(limit).iterrows(), start=1):
        nombre = str(row["Nombre"]).strip() if pd.notna(row.get("Nombre")) else "Sin nombre"
        cargo = str(row["Cargo"]).strip() if pd.notna(row.get("Cargo")) and str(row["Cargo"]).strip() else "Sin cargo"
        sucursal = str(row["Sucursal"]).strip() if pd.notna(row.get("Sucursal")) and str(row["Sucursal"]).strip() else "General"
        turno = str(row["Turno"]).strip() if pd.notna(row.get("Turno")) and str(row["Turno"]).strip() else "Diurno"
        lines.append(
            f"\n{idx}. **{nombre}** | {cargo} | {sucursal} | Turno: **{turno}**"
        )
    return KpiResult(activos if not activos.empty else df, "\n".join(lines))


def consultar_briefing_ejecutivo(
    start_date: date,
    end_date: date,
    label: str,
    branch: str | None = None,
) -> KpiResult:
    """Genera un Briefing Ejecutivo 360° consolidando Ventas, Presupuesto, Trafico, Inventario y Auditoria."""
    sales_res = sales_summary(start_date, end_date, label, branch)
    top_branches_res = sales_by_branch(start_date, end_date, label, limit=5) if not branch else None
    pto_res = consultar_presupuesto_cumplimiento(start_date, end_date, label, branch=branch, limit=5)
    traffic_res = consultar_trafico_y_conversion(start_date, end_date, label, branch=branch)
    audit_res = consultar_auditoria_cambios(start_date, end_date, label, branch=branch, limit=5)

    sections = [
        f"# 📊 Briefing Ejecutivo 360° de Wally ({label} [{start_date}; {end_date}])",
        sales_res.answer,
    ]
    if top_branches_res and not top_branches_res.dataframe.empty:
        sections.append(top_branches_res.answer)
    if not pto_res.dataframe.empty:
        sections.append(pto_res.answer)
    if not traffic_res.dataframe.empty:
        sections.append(traffic_res.answer)
    if not audit_res.dataframe.empty:
        sections.append(audit_res.answer)

    return KpiResult(sales_res.dataframe, "\n\n---\n\n".join(sections))


OPENAI_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "get_sales_summary",
        "description": "Obtiene el resumen de ventas (Venta Neta Q, Unidades, Facturas, Ticket Promedio, UPT, Margen) para un periodo y sucursal opcional.",
        "parameters": {
            "type": "object",
            "properties": {
                "period_text": {"type": "string", "description": "Texto del periodo, ej. 'hoy', 'ayer', 'mes actual', 'semana pasada', 'ultimos 7 dias', '2026-10-01 a 2026-10-15'."},
                "branch": {"type": "string", "description": "Sucursal opcional (ej. OAKLAND, PRADERA, MAJADAS, CHIQUIMULA, NARANJO MALL, AMERICAS, ESCUINTLA, VIDERE, ON-LINE, BASSHERT)."},
            },
            "required": ["period_text"],
        },
    },
    {
        "type": "function",
        "name": "get_sales_by_dimension",
        "description": "Obtiene el ranking o desglose de ventas por sucursal, vendedor/asesora, linea, embarque, cliente, color, talla o referencia.",
        "parameters": {
            "type": "object",
            "properties": {
                "dimension": {
                    "type": "string",
                    "enum": ["sucursal", "vendedor", "linea", "embarque", "cliente", "referencia", "color", "talla", "comparativo_anual"],
                },
                "period_text": {"type": "string", "description": "Texto del periodo en espanol."},
                "branch": {"type": "string", "description": "Filtro opcional de sucursal."},
                "limit": {"type": "integer", "description": "Cantidad maxima de filas (default 10)."},
                "ascending": {"type": "boolean", "description": "True para ver los peores/menores vendedores."},
            },
            "required": ["dimension", "period_text"],
        },
    },
    {
        "type": "function",
        "name": "get_inventory",
        "description": "Consulta el inventario / existencias fisicas y disponibles por sucursal, embarque o referencia especifica.",
        "parameters": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["por_sucursal", "por_embarque", "por_referencia"]},
                "reference": {"type": "string", "description": "Codigo de referencia (ej. S506345)."},
                "branch": {"type": "string", "description": "Sucursal opcional."},
                "limit": {"type": "integer", "description": "Limite de resultados."},
            },
            "required": ["scope"],
        },
    },
    {
        "type": "function",
        "name": "get_price_and_basicos",
        "description": "Consulta el precio de lista oficial de una referencia en VwRef_Precio, su disponibilidad y el catalogo de prendas basicas.",
        "parameters": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Codigo de referencia opcional (ej. S506345)."},
                "branch": {"type": "string", "description": "Sucursal opcional."},
                "only_basicos": {"type": "boolean", "description": "True si pregunta por el catalogo de referencias basicas."},
            },
            "required": [],
        },
    },
    {
        "type": "function",
        "name": "get_budget_compliance",
        "description": "Consulta el presupuesto / metas de ventas y unidades y el porcentaje de cumplimiento real por sucursal, asesora o linea.",
        "parameters": {
            "type": "object",
            "properties": {
                "period_text": {"type": "string", "description": "Periodo a evaluar, ej. 'mes actual', 'hoy', 'esta semana'."},
                "branch": {"type": "string", "description": "Sucursal opcional."},
                "group_by": {"type": "string", "enum": ["sucursal", "vendedor", "linea"]},
            },
            "required": ["period_text"],
        },
    },
    {
        "type": "function",
        "name": "get_traffic_and_conversion",
        "description": "Consulta el conteo de trafico peatonal de camaras ULUCU (visitantes, mujeres, hombres) y tasa de conversion de facturas.",
        "parameters": {
            "type": "object",
            "properties": {
                "period_text": {"type": "string", "description": "Periodo a consultar, ej. 'hoy', 'ayer', 'mes actual'."},
                "branch": {"type": "string", "description": "Sucursal opcional."},
            },
            "required": ["period_text"],
        },
    },
    {
        "type": "function",
        "name": "get_store_diagnostic_360",
        "description": "Calcula el Score de Salud 360 (0-100 pts, estado semaforo Optima/Atencion/Critica) evaluando crecimiento de ventas, UPT, inventario antiguo >90d y clientes CRM en riesgo.",
        "parameters": {
            "type": "object",
            "properties": {
                "period_text": {"type": "string", "description": "Periodo a evaluar, ej. 'mes actual'."},
                "branch": {"type": "string", "description": "Sucursal opcional (si se omite evalua todas las tiendas)."},
            },
            "required": ["period_text"],
        },
    },
    {
        "type": "function",
        "name": "get_crm_insights",
        "description": "Consulta indicadores de CRM (clientes totales, activos, en riesgo 61-120d, inactivos >120d, clientes nuevos y top clientes por recuperar).",
        "parameters": {
            "type": "object",
            "properties": {
                "period_text": {"type": "string", "description": "Periodo para clientes nuevos, ej. 'mes actual'."},
                "branch": {"type": "string", "description": "Sucursal preferida opcional."},
                "limit": {"type": "integer", "description": "Limite de clientes a listar."},
            },
            "required": [],
        },
    },
    {
        "type": "function",
        "name": "get_rotation_and_orders",
        "description": "Consulta rotacion derivada (% rotacion entradas vs ventas, TVida), cumplimiento de pedidos y sugerencias de traslado FIFO.",
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["rotacion", "pedidos", "traslados_fifo"]},
                "branch": {"type": "string", "description": "Sucursal opcional."},
                "reference": {"type": "string", "description": "Referencia opcional."},
                "limit": {"type": "integer", "description": "Limite de filas."},
            },
            "required": ["mode"],
        },
    },
    {
        "type": "function",
        "name": "get_audit_and_staff",
        "description": "Consulta auditoria de cambios de vendedor (post-pago, post-cierre, notas de credito) o plantilla de colaboradores y turnos.",
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["auditoria", "colaboradores_turnos"]},
                "period_text": {"type": "string", "description": "Periodo para auditoria, ej. 'mes actual', 'hoy'."},
                "branch": {"type": "string", "description": "Sucursal opcional."},
            },
            "required": ["mode"],
        },
    },
]


def execute_tool_call(name: str, arguments: dict[str, Any]) -> KpiResult:
    """Ejecuta una herramienta de solo lectura solicitada por el agente IA."""
    period_text = str(arguments.get("period_text") or "mes actual")
    dates = resolve_date_range(period_text)
    raw_branch = str(arguments.get("branch") or "").strip()
    branch = extract_branch(raw_branch.lower()) or (raw_branch.upper() if raw_branch else None)
    raw_ref = str(arguments.get("reference") or "").strip()
    reference = extract_reference(raw_ref) or (raw_ref.upper() if raw_ref else None)
    limit = max(1, min(int(arguments.get("limit") or 10), 25))

    if name == "get_sales_summary":
        return sales_summary(dates.start, dates.end, dates.label, branch)

    if name == "get_sales_by_dimension":
        dim = str(arguments.get("dimension") or "sucursal").lower()
        ascending = bool(arguments.get("ascending", False))
        if dim == "sucursal":
            return sales_by_branch(dates.start, dates.end, dates.label, limit=limit)
        if dim == "vendedor":
            return sales_by_seller(dates.start, dates.end, dates.label, limit=limit, ascending=ascending, branch=branch)
        if dim == "linea":
            return sales_by_line(dates.start, dates.end, dates.label, limit=limit)
        if dim == "embarque":
            return sales_by_shipment(dates.start, dates.end, dates.label, limit=limit)
        if dim == "cliente":
            return best_customer(dates.start, dates.end, dates.label, limit=limit)
        if dim == "comparativo_anual":
            return sales_year_comparison()
        q = f"ventas por {dim} {period_text}" + (f" en {branch}" if branch else "")
        res = try_analytical_result(q)
        if res:
            return KpiResult(res.dataframe, res.answer)
        return sales_by_branch(dates.start, dates.end, dates.label, limit=limit)

    if name == "get_inventory":
        scope = str(arguments.get("scope") or "por_sucursal")
        if scope == "por_referencia" and reference:
            return inventory_reference(QueryContext(branch=branch, reference=reference, limit=limit))
        if scope == "por_embarque":
            return inventory_by_shipment(limit=limit)
        return inventory_by_branch(limit=limit)

    if name == "get_price_and_basicos":
        q = "basicos" if arguments.get("only_basicos") else f"precio {reference or ''}"
        return consultar_precios_y_basicos(QueryContext(branch=branch, reference=reference, limit=limit), question=q)

    if name == "get_budget_compliance":
        group_by = str(arguments.get("group_by") or "sucursal").lower()
        return consultar_presupuesto_cumplimiento(
            dates.start,
            dates.end,
            dates.label,
            branch=branch,
            by_seller=(group_by == "vendedor"),
            by_line=(group_by == "linea"),
            limit=limit,
        )

    if name == "get_traffic_and_conversion":
        return consultar_trafico_y_conversion(dates.start, dates.end, dates.label, branch=branch)

    if name == "get_store_diagnostic_360":
        return consultar_diagnostico_360(dates.start, dates.end, dates.label, branch=branch)

    if name == "get_crm_insights":
        return consultar_crm_clientes(dates.start, dates.end, dates.label, branch=branch, limit=limit)

    if name == "get_rotation_and_orders":
        mode = str(arguments.get("mode") or "rotacion").lower()
        if mode == "pedidos":
            return consultar_cumplimiento_pedidos(branch=branch, limit=limit)
        if mode == "traslados_fifo":
            return consultar_traslados_sugeridos(branch=branch, limit=limit)
        return consultar_rotacion_inventario(branch=branch, reference=reference, limit=limit)

    if name == "get_audit_and_staff":
        mode = str(arguments.get("mode") or "auditoria").lower()
        if mode == "colaboradores_turnos":
            return consultar_colaboradores_turnos(branch=branch, limit=limit)
        return consultar_auditoria_cambios(dates.start, dates.end, dates.label, branch=branch, limit=limit)

    return KpiResult(pd.DataFrame(), f"Herramienta no reconocida: {name}")
