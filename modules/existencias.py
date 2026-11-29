from __future__ import annotations

import pandas as pd
import streamlit as st

from services import db
from services.catalog import get_code
from services.executive_tables import (
    render_basico_branch_matrix_executive_table,
    render_basico_color_branch_matrix_executive_table,
    render_branch_line_matrix_executive_table,
    render_branch_stock_executive_table,
    render_single_line_subline_matrix_executive_table,
)
from services.exports import dataframe_to_excel_bytes, export_filename
from services.filters import date_sidebar, optional_multiselect
from services.formatting import number
from services.inventory_summary import resumen_embarque
from services.report_controls import chart_type_control, color_picker, dimension_control, metric_control, render_custom_chart, top_n_control
from services.ui import code_footer, display_table, filter_dataframe, metric_card, page_title, section_title


def _ensure_columns(data, defaults):
    for column, default in defaults.items():
        if column not in data.columns:
            data[column] = default
    return data


def _view_columns(view_name: str) -> set[str]:
    try:
        sample = db.read_sql(f"SELECT TOP 0 * FROM {view_name}")
        return set(sample.columns)
    except Exception:
        return set()


def _line_group_expr(view_name: str) -> str:
    columns = _view_columns(view_name)
    if "Descripcion3Tabla4" in columns:
        return "UPPER(LTRIM(RTRIM(CAST(COALESCE(NULLIF(Descripcion3Tabla4, ''), Linea) AS varchar(250)))))"
    return "UPPER(LTRIM(RTRIM(CAST(Linea AS varchar(250)))))"


def _line_group_mapping(start_date, end_date) -> dict[str, str]:
    sales_expr = _line_group_expr(db.VIEW_VENTAS)
    frames = []
    try:
        frames.append(
            db.read_sql(
                f"""
                SELECT DISTINCT
                    UPPER(LTRIM(RTRIM(CAST(Linea AS varchar(250))))) AS LineaOriginal,
                    {sales_expr} AS LineaAgrupada
                FROM {db.VIEW_VENTAS}
                WHERE Fecha >= ? AND Fecha < DATEADD(day, 1, ?)
                  AND Linea IS NOT NULL
                  AND LTRIM(RTRIM(CAST(Linea AS varchar(250)))) <> ''
                """,
                db.date_params(start_date, end_date),
            )
        )
    except Exception:
        pass
    try:
        frames.append(
            db.read_sql(
                f"""
                SELECT DISTINCT
                    UPPER(LTRIM(RTRIM(CAST(Linea AS varchar(250))))) AS LineaOriginal,
                    {sales_expr} AS LineaAgrupada
                FROM {db.VIEW_VENTAS}
                WHERE Linea IS NOT NULL
                  AND LTRIM(RTRIM(CAST(Linea AS varchar(250)))) <> ''
                """
            )
        )
    except Exception:
        pass
    if not frames:
        return {}
    mapping = pd.concat(frames, ignore_index=True)
    if mapping.empty or "LineaOriginal" not in mapping.columns or "LineaAgrupada" not in mapping.columns:
        return {}
    mapping["LineaOriginal"] = mapping["LineaOriginal"].astype(str).str.strip().str.upper()
    mapping["LineaAgrupada"] = mapping["LineaAgrupada"].astype(str).str.strip().str.upper()
    mapping = mapping[(mapping["LineaOriginal"] != "") & (mapping["LineaAgrupada"] != "")]
    return dict(mapping.drop_duplicates("LineaOriginal")[["LineaOriginal", "LineaAgrupada"]].values)


def _group_line_value(value, mapping: dict[str, str]) -> str:
    normalized = str(value or "").strip().upper()
    return mapping.get(normalized, normalized)


def _get_reference_pricing_info(ref: str) -> dict:
    """
    Consulta el precio público, porcentaje de descuento parametrizado y valor neto de la referencia.
    ÚNICA FUENTE DE VERDAD PARA DESCUENTOS: Tabla de promociones activas vigentes (StudioF.dbo.Promocion).
    Si la referencia no tiene una promoción activa vigente hoy en la tabla de promociones,
    el porcentaje de descuento se fija estrictamente en 0% (Sin descuento / Precio Regular).
    """
    safe_ref = str(ref).strip().replace("'", "''")
    if not safe_ref:
        return {"precio_publico": 0.0, "pct_descuento": 0.0, "valor_neto": 0.0, "promocion_nombre": "Precio Regular"}

    # 1. ÚNICA FUENTE DE VERDAD PARA DESCUENTOS: Promoción Activa Vigente en StudioF (Stock y Ventas)
    pct_desc_promo = 0.0
    promocion_nombre = "Precio Regular"
    query_promo = f"""
    SELECT TOP 1
        p.Descripcion AS PromocionNombre,
        p.Valor AS PromocionValor
    FROM StudioF.dbo.PromocionArticuloAplica pa
    INNER JOIN StudioF.dbo.Promocion p ON pa.idPromocion = p.idPromocion
    WHERE p.FlagActivo = 1 
      AND GETDATE() >= p.FechaInicia 
      AND GETDATE() <= p.FechaFin
      AND (pa.Codigo LIKE '%{safe_ref}%' OR pa.Codigo = '{safe_ref}')
    ORDER BY p.Valor DESC, p.idPromocion DESC
    """
    try:
        df_promo = db.read_sql(query_promo)
        if not df_promo.empty and pd.notnull(df_promo.iloc[0]["PromocionValor"]):
            pct_desc_promo = float(df_promo.iloc[0]["PromocionValor"] or 0)
            promocion_nombre = str(df_promo.iloc[0]["PromocionNombre"] or "Promoción Activa")
    except Exception:
        pass

    # 2. Consultar únicamente el Precio Público de Lista (PrecioUnit)
    precio_pub = 0.0
    query_precio = f"""
    SELECT TOP 1
        UPPER(TRIM(Referencia)) AS Referencia,
        PrecioUnit AS PrecioPublico
    FROM {db.VIEW_VENTAS}
    WHERE Trn = 'FV' AND PrecioUnit > 0 AND (Referencia LIKE '%{safe_ref}%' OR NombreTallaColor LIKE '%{safe_ref}%')
    ORDER BY FechaDocumento DESC, Numero DESC
    """
    try:
        df_pricing = db.read_sql(query_precio)
        if not df_pricing.empty:
            precio_pub = float(df_pricing.iloc[0]["PrecioPublico"] or 0)
    except Exception:
        pass

    # Si no hay promoción activa en la tabla oficial, el descuento es ESTRUCTURALMENTE 0%
    pct_desc = pct_desc_promo if pct_desc_promo > 0 else 0.0
    valor_neto = precio_pub * (1.0 - (pct_desc / 100.0))

    return {
        "precio_publico": precio_pub,
        "pct_descuento": pct_desc,
        "valor_neto": valor_neto,
        "promocion_nombre": promocion_nombre if pct_desc > 0 else "Precio Regular"
    }


def render() -> None:
    is_lookup_mode = (st.query_params.get("mode") == "lookup")

    # Inyección CSS personalizada para Existencias Externa
    st.markdown(
        """
        <style>
        /* Campo de búsqueda de referencia: ancho para 20 caracteres y fuente de 20px */
        div[data-testid="stTextInput"] input {
            font-size: 20px !important;
            font-weight: 700 !important;
            height: 48px !important;
            color: #1e3a8a !important;
        }
        .ref-input-box div[data-testid="stTextInput"] {
            max-width: 250px !important;
            width: 250px !important;
        }
        /* Tamaño de fuente 14px en los títulos de columnas de la tabla T-EXI-01 */
        div[data-testid="stDataFrame"] div[role="columnheader"] span {
            font-size: 14px !important;
            font-weight: 700 !important;
        }
        div[data-testid="stDataFrame"] div[role="columnheader"] {
            font-size: 14px !important;
        }
        table.dataframe th {
            font-size: 14px !important;
            font-weight: 700 !important;
        }
        </style>
        """,
        unsafe_allow_html=True
    )

    if is_lookup_mode:
        page_title("Consulta de Existencias por Referencia", "Lectura bajo demanda de inventario disponible por referencia")
    else:
        page_title("Existencias", "Inventario fisico y disponible por sucursal, referencia, talla, color y embarque")
    code_footer(*get_code("existencias", "report"))
    start_date, end_date = date_sidebar()

    if is_lookup_mode:
        sucursales = []
        lineas = []
        embarques = []
        line_group_map = {}
        dimension = "Sucursal"
        metric = "ExistDisp"
        chart_type = "Barras verticales"
        custom_color = "#3b82f6"
        top_n = 15
    else:
        st.sidebar.markdown("### Filtros de existencia")
        try:
            line_group_map = _line_group_mapping(start_date, end_date)
            sucursales = optional_multiselect("Sucursal", db.distinct_values(db.VIEW_EXISTENCIA, "Sucursal"))
            raw_lineas = db.distinct_values(db.VIEW_EXISTENCIA, "Linea")
            grouped_lineas = sorted({_group_line_value(value, line_group_map) for value in raw_lineas if str(value).strip()})
            lineas = optional_multiselect("Linea", grouped_lineas)
            embarques = optional_multiselect("Embarque", db.distinct_values(db.VIEW_EXISTENCIA, "CodEmbarqueAbreviado"))
        except Exception as exc:
            st.error("No se pudieron cargar filtros de existencia.")
            st.exception(exc)
            return
        st.sidebar.markdown("### Personalización")
        dimension = dimension_control(["Sucursal", "Linea", "Embarque", "Referencia"], "Sucursal")
        metric = metric_control(["ExistDisp", "ExistFisica", "Entradas", "UnidFact", "%Rot", "TVida"], "ExistDisp")
        chart_type = chart_type_control("Barras verticales", ["Barras horizontales", "Barras verticales", "Dona"])
        custom_color = color_picker()
        top_n = top_n_control(default=15, max_value=50)

    clauses = []
    if sucursales:
        clauses.append(f"Sucursal IN ({db.sql_literal_list(sucursales)})")
    if embarques:
        clauses.append(f"CodEmbarqueAbreviado IN ({db.sql_literal_list(embarques)})")
    where = " AND ".join(clauses) if clauses else "1=1"
    try:
        data = db.read_sql(
            f"""
            WITH PreciosTallaColor AS
            (
                SELECT
                    NombreTallaColor,
                    MAX(PrecioUnit) AS PrecioPublico
                FROM {db.VIEW_VENTAS}
                WHERE Trn = 'FV' AND PrecioUnit > 0
                GROUP BY NombreTallaColor
            ),
            PreciosReferencia AS
            (
                SELECT
                    Referencia,
                    MAX(PrecioUnit) AS PrecioPublicoRef
                FROM {db.VIEW_VENTAS}
                WHERE Trn = 'FV' AND PrecioUnit > 0
                GROUP BY Referencia
            ),
            Existencia AS
            (
                SELECT
                    Sucursal,
                    Referencia,
                    NombreTallaColor,
                    Talla,
                    Color,
                    Linea,
                    DescSubLinea AS Sublinea,
                    CodEmbarqueAbreviado,
                    TVida,
                    SUM(ExistenciaFisica) AS ExistenciaFisica,
                    SUM(ExistenciaDisponible) AS ExistenciaDisponible
                FROM {db.VIEW_EXISTENCIA}
                WHERE {where}
                GROUP BY Sucursal, Referencia, NombreTallaColor, Talla, Color, Linea, DescSubLinea, CodEmbarqueAbreviado, TVida
            ),
            Entradas AS
            (
                SELECT
                    Sucursal,
                    NombreTallaColor,
                    SUM(UnidadesEntrada) AS UnidadesEntrada
                FROM {db.VIEW_ENTRADAS}
                GROUP BY Sucursal, NombreTallaColor
            ),
            Facturacion AS
            (
                SELECT
                    Sucursal,
                    NombreTallaColor,
                    SUM(Unidades) AS UnidadesFacturadas
                FROM {db.VIEW_VENTAS}
                WHERE Trn = 'FV'
                GROUP BY Sucursal, NombreTallaColor
            )
            SELECT
                e.Sucursal,
                e.Referencia,
                e.Linea,
                e.Sublinea,
                e.Talla,
                e.Color,
                e.CodEmbarqueAbreviado AS Embarque,
                e.TVida,
                e.ExistenciaFisica AS ExistFisica,
                e.ExistenciaDisponible AS ExistDisp,
                ISNULL(en.UnidadesEntrada, 0) AS Entradas,
                ISNULL(f.UnidadesFacturadas, 0) AS UnidFact,
                CASE
                    WHEN ISNULL(en.UnidadesEntrada, 0) = 0 THEN 0
                    ELSE CAST(ISNULL(f.UnidadesFacturadas, 0) AS decimal(18, 4)) / NULLIF(en.UnidadesEntrada, 0)
                END AS [%Rot],
                ISNULL(ptc.PrecioPublico, ISNULL(pr.PrecioPublicoRef, 0)) AS PrecioPublico
            FROM Existencia e
            LEFT JOIN Entradas en
                ON e.Sucursal = en.Sucursal
               AND e.NombreTallaColor = en.NombreTallaColor
            LEFT JOIN Facturacion f
                ON e.Sucursal = f.Sucursal
               AND e.NombreTallaColor = f.NombreTallaColor
            LEFT JOIN PreciosTallaColor ptc
                ON e.NombreTallaColor = ptc.NombreTallaColor
            LEFT JOIN PreciosReferencia pr
                ON e.Referencia = pr.Referencia
            ORDER BY e.TVida ASC, e.CodEmbarqueAbreviado ASC, e.ExistenciaDisponible DESC
            """,
        )
    except Exception as exc:
        st.error("No se pudo cargar existencia.")
        st.exception(exc)
        return

    data = _ensure_columns(
        data,
        {
            "Sucursal": "",
            "Referencia": "",
            "Linea": "",
            "Sublinea": "",
            "Talla": "",
            "Color": "",
            "Embarque": "",
            "TVida": 0,
            "ExistFisica": 0,
            "ExistDisp": 0,
            "Entradas": 0,
            "UnidFact": 0,
            "%Rot": 0,
            "PrecioPublico": 0,
        },
    )
    if "Linea" in data.columns:
        data["LineaOriginal"] = data["Linea"].astype(str).str.strip().str.upper()
        data["Linea"] = data["LineaOriginal"].map(lambda value: _group_line_value(value, line_group_map))
    if lineas:
        selected_lines = {str(value).strip().upper() for value in lineas}
        data = data[data["Linea"].astype(str).str.upper().isin(selected_lines)].reset_index(drop=True)

    if data.empty:
        st.info("No hay existencia con los filtros seleccionados.")
        return

    if is_lookup_mode:
        _render_detail_tab(
            data,
            metric,
            dimension,
            chart_type,
            custom_color,
            top_n,
            is_lookup_mode=True,
        )
    else:
        tab_sucursal, tab_detalle = st.tabs(["🏢 Existencia Sucursal", "📦 Detalle de Existencias"])

        with tab_sucursal:
            section_title("Existencia por Sucursal")
            branch_stock = (
                data.groupby("Sucursal", as_index=False)["ExistFisica"]
                .sum()
                .rename(columns={"ExistFisica": "Existencia"})
                .sort_values(by="Existencia", ascending=False)
                .reset_index(drop=True)
            )
            branch_table = filter_dataframe(
                branch_stock,
                "t_exi_04",
                ["Sucursal"],
            )
            render_branch_stock_executive_table(branch_table)
            code_footer(*get_code("existencias", "branch_stock_table"))

            section_title("Matriz de Existencia Física por Sucursal y Línea")
            render_branch_line_matrix_executive_table(data)
            code_footer(*get_code("existencias", "branch_line_matrix_table"))

            section_title("Matriz de Existencia Física: Línea Blusas por Sublínea y Sucursal")
            render_single_line_subline_matrix_executive_table(data, "BLUS", "Blusas")
            code_footer(*get_code("existencias", "branch_subline_blusa_table"))

            section_title("Matriz de Existencia Física: Línea Jeans por Sublínea y Sucursal")
            render_single_line_subline_matrix_executive_table(data, "JEAN", "Jeans")
            code_footer(*get_code("existencias", "branch_subline_jean_table"))

            section_title("Matriz de Existencia Física por Básico y Sucursal")
            render_basico_branch_matrix_executive_table(data)
            code_footer(*get_code("existencias", "branch_basico_matrix_table"))

            section_title("Matriz de Existencia Física por Básico, Color y Sucursal")
            render_basico_color_branch_matrix_executive_table(data)
            code_footer(*get_code("existencias", "branch_basico_color_matrix_table"))

            cols = st.columns(3)
            with cols[0]:
                metric_card("Existencia Física Total", number(branch_stock["Existencia"].sum()))
            with cols[1]:
                metric_card("Sucursales / Bodegas", number(branch_stock["Sucursal"].nunique()))
            with cols[2]:
                avg_units = branch_stock["Existencia"].mean() if not branch_stock.empty else 0
                metric_card("Promedio por Sucursal", number(int(round(avg_units))))

            section_title("Gráfico de Existencia Física por Sucursal")
            render_custom_chart(data, "Sucursal", "ExistFisica", chart_type, custom_color, top_n, height=430)
            code_footer(*get_code("existencias", "branch_stock_report"))

        with tab_detalle:
            _render_detail_tab(
                data,
                metric,
                dimension,
                chart_type,
                custom_color,
                top_n,
                is_lookup_mode=False,
            )

    branch_stock_export = (
        data.groupby("Sucursal", as_index=False)["ExistFisica"]
        .sum()
        .rename(columns={"ExistFisica": "Existencia"})
        .sort_values(by="Existencia", ascending=False)
        .reset_index(drop=True)
    )
    excluded_matrix_sucursales = {
        "BOD. MAYORISTA",
        "BOD. IMPERFECTOS",
        "UNIFORMES",
        "ON-LINE",
        "ARREGLOS",
        "CONTRA ENTREGA ONL",
    }
    filtered_matrix_data = data[~data["Sucursal"].astype(str).str.strip().str.upper().isin(excluded_matrix_sucursales)]
    matrix_export = filtered_matrix_data.pivot_table(
        index="Linea",
        columns="Sucursal",
        values="ExistFisica",
        aggfunc="sum",
        fill_value=0,
    )
    if not matrix_export.empty:
        matrix_export["Total Linea"] = matrix_export.sum(axis=1)
        matrix_export.loc["Total sucursal"] = matrix_export.sum(axis=0)
        matrix_export_sheet = matrix_export.reset_index()
    else:
        matrix_export_sheet = pd.DataFrame()

    # Blusas subline matrix export
    blusa_mask = filtered_matrix_data["Linea"].astype(str).str.strip().str.upper().str.contains("BLUS")
    filtered_blusa_data = filtered_matrix_data[blusa_mask]
    blusa_matrix_export = filtered_blusa_data.pivot_table(
        index="Sublinea",
        columns="Sucursal",
        values="ExistFisica",
        aggfunc="sum",
        fill_value=0,
    )
    if not blusa_matrix_export.empty:
        blusa_matrix_export["Total"] = blusa_matrix_export.sum(axis=1)
        blusa_matrix_export.loc["Total sucursal"] = blusa_matrix_export.sum(axis=0)
        blusa_matrix_sheet = blusa_matrix_export.reset_index()
    else:
        blusa_matrix_sheet = pd.DataFrame()

    # Jeans subline matrix export
    jean_mask = filtered_matrix_data["Linea"].astype(str).str.strip().str.upper().str.contains("JEAN")
    filtered_jean_data = filtered_matrix_data[jean_mask]
    jean_matrix_export = filtered_jean_data.pivot_table(
        index="Sublinea",
        columns="Sucursal",
        values="ExistFisica",
        aggfunc="sum",
        fill_value=0,
    )
    if not jean_matrix_export.empty:
        jean_matrix_export["Total"] = jean_matrix_export.sum(axis=1)
        jean_matrix_export.loc["Total sucursal"] = jean_matrix_export.sum(axis=0)
        jean_matrix_sheet = jean_matrix_export.reset_index()
    else:
        jean_matrix_sheet = pd.DataFrame()

    # Basico matrix export
    from services.local_store import get_basicos_dict, get_fulfillment_by_reference
    basicos_map = get_basicos_dict()
    ful_df_exp = get_fulfillment_by_reference()

    if basicos_map:
        all_basico_names_exp = sorted(set(basicos_map.values()))
        ful_by_b = {}
        if not ful_df_exp.empty:
            ful_df_exp["ReferenciaClean"] = ful_df_exp["Referencia"].astype(str).str.strip().str.upper()
            ful_df_exp["Basico"] = ful_df_exp["ReferenciaClean"].map(basicos_map)
            v_ful = ful_df_exp[ful_df_exp["Basico"].notna() & (ful_df_exp["Basico"] != "")]
            for b_name, grp in v_ful.groupby("Basico"):
                ful_by_b[b_name] = {"Pedido": int(grp["Pedido"].sum()), "Liberado": int(grp["Liberado"].sum())}

        df_bas_exp = pd.DataFrame()
        if not filtered_matrix_data.empty:
            df_bas_exp = filtered_matrix_data.copy()
            df_bas_exp["ReferenciaClean"] = df_bas_exp["Referencia"].astype(str).str.strip().str.upper()
            df_bas_exp["Basico"] = df_bas_exp["ReferenciaClean"].map(basicos_map)
            df_bas_exp = df_bas_exp[df_bas_exp["Basico"].notna() & (df_bas_exp["Basico"] != "")].copy()

        ing_by_b = df_bas_exp.groupby("Basico")["Entradas"].sum().to_dict() if not df_bas_exp.empty and "Entradas" in df_bas_exp.columns else {}

        if not df_bas_exp.empty:
            basico_matrix_export = df_bas_exp.pivot_table(
                index="Basico",
                columns="Sucursal",
                values="ExistFisica",
                aggfunc="sum",
                fill_value=0,
            )
        else:
            basico_matrix_export = pd.DataFrame()

        basico_matrix_export = basico_matrix_export.reindex(index=all_basico_names_exp, fill_value=0)

        if not basico_matrix_export.empty and len(basico_matrix_export.columns) > 0:
            col_totals_exp = basico_matrix_export.sum(axis=0).sort_values(ascending=False)
            branch_cols = [str(b) for b in col_totals_exp.index if str(b).strip()]
            basico_matrix_export = basico_matrix_export[branch_cols]
        else:
            branch_cols = []
            col_totals_exp = pd.Series(dtype=int)

        basico_matrix_export["Total Básico"] = basico_matrix_export.sum(axis=1) if not basico_matrix_export.empty else 0
        basico_matrix_export["_ped"] = [ful_by_b.get(b, {}).get("Pedido", 0) for b in basico_matrix_export.index]
        basico_matrix_export = basico_matrix_export.sort_values(by=["Total Básico", "_ped"], ascending=[False, False])
        basico_matrix_export = basico_matrix_export.drop(columns=["_ped"])

        bas_rows = []
        for b_name, row in basico_matrix_export.iterrows():
            f_i = ful_by_b.get(b_name, {"Pedido": 0, "Liberado": 0})
            p, l = f_i["Pedido"], f_i["Liberado"]
            i = int(ing_by_b.get(b_name, 0))
            tr = max(0, l - i)
            pl = max(0, p - l)
            pi = max(0, p - i)
            cl = (l / p * 100.0) if p > 0 else 0.0
            ci = (i / p * 100.0) if p > 0 else 0.0

            r_dict = {"Básico": b_name}
            for br in branch_cols:
                r_dict[br] = int(row[br])
            r_dict["Total Básico"] = int(row["Total Básico"])
            r_dict.update({
                "Pedido": p,
                "Liberado": l,
                "Tránsito": tr,
                "Ingresado": i,
                "PendLiberar": pl,
                "PendIngresar": pi,
                "%CumpLiberado": round(cl, 1),
                "%CumpIngresado": round(ci, 1),
            })
            bas_rows.append(r_dict)

        tot_p = sum(r["Pedido"] for r in bas_rows)
        tot_l = sum(r["Liberado"] for r in bas_rows)
        tot_i = sum(r["Ingresado"] for r in bas_rows)
        tot_tr = max(0, tot_l - tot_i)
        tot_pl = max(0, tot_p - tot_l)
        tot_pi = max(0, tot_p - tot_i)
        tot_cl = (tot_l / tot_p * 100.0) if tot_p > 0 else 0.0
        tot_ci = (tot_i / tot_p * 100.0) if tot_p > 0 else 0.0

        tot_dict = {"Básico": "Total sucursal"}
        for br in branch_cols:
            tot_dict[br] = int(col_totals_exp[br]) if br in col_totals_exp else 0
        tot_dict["Total Básico"] = sum(r["Total Básico"] for r in bas_rows)
        tot_dict.update({
            "Pedido": tot_p,
            "Liberado": tot_l,
            "Tránsito": tot_tr,
            "Ingresado": tot_i,
            "PendLiberar": tot_pl,
            "PendIngresar": tot_pi,
            "%CumpLiberado": round(tot_cl, 1),
            "%CumpIngresado": round(tot_ci, 1),
        })
        bas_rows.append(tot_dict)

        basico_matrix_sheet = pd.DataFrame(bas_rows)
    else:
        basico_matrix_sheet = pd.DataFrame()

    # Basico Color matrix export
    if basicos_map:
        all_basico_names_exp = sorted(set(basicos_map.values()))
        ful_by_bc = {}
        if not ful_df_exp.empty:
            ful_df_exp["ReferenciaClean"] = ful_df_exp["Referencia"].astype(str).str.strip().str.upper()
            ful_df_exp["Basico"] = ful_df_exp["ReferenciaClean"].map(basicos_map)
            ful_df_exp["ColorClean"] = ful_df_exp["Color"].astype(str).str.strip().str.upper()
            v_ful_bc = ful_df_exp[ful_df_exp["Basico"].notna() & (ful_df_exp["Basico"] != "")]
            for (b_name, c_name), grp in v_ful_bc.groupby(["Basico", "ColorClean"]):
                ful_by_bc[(b_name, c_name)] = {"Pedido": int(grp["Pedido"].sum()), "Liberado": int(grp["Liberado"].sum())}

        df_bas_col_exp = pd.DataFrame()
        if not filtered_matrix_data.empty and "Color" in filtered_matrix_data.columns:
            df_bas_col_exp = filtered_matrix_data.copy()
            df_bas_col_exp["ReferenciaClean"] = df_bas_col_exp["Referencia"].astype(str).str.strip().str.upper()
            df_bas_col_exp["Basico"] = df_bas_col_exp["ReferenciaClean"].map(basicos_map)
            df_bas_col_exp["ColorClean"] = df_bas_col_exp["Color"].astype(str).str.strip().str.upper()
            df_bas_col_exp = df_bas_col_exp[df_bas_col_exp["Basico"].notna() & (df_bas_col_exp["Basico"] != "")].copy()

        ing_by_bc = df_bas_col_exp.groupby(["Basico", "ColorClean"])["Entradas"].sum().to_dict() if not df_bas_col_exp.empty and "Entradas" in df_bas_col_exp.columns else {}

        inv_pairs = set(df_bas_col_exp[["Basico", "ColorClean"]].itertuples(index=False, name=None)) if not df_bas_col_exp.empty else set()
        ful_pairs = set(ful_by_bc.keys())
        ing_pairs = set(ing_by_bc.keys())
        all_pairs_exp = sorted(inv_pairs.union(ful_pairs).union(ing_pairs))

        basicos_in_pairs = set(b for b, c in all_pairs_exp)
        for b in all_basico_names_exp:
            if b not in basicos_in_pairs:
                all_pairs_exp.append((b, "SIN REGISTRO"))
        all_pairs_exp = sorted(all_pairs_exp, key=lambda x: (x[0], x[1]))

        if not df_bas_col_exp.empty:
            basico_color_matrix_export = df_bas_col_exp.pivot_table(
                index=["Basico", "ColorClean"],
                columns="Sucursal",
                values="ExistFisica",
                aggfunc="sum",
                fill_value=0,
            )
        else:
            basico_color_matrix_export = pd.DataFrame()

        basico_color_matrix_export = basico_color_matrix_export.reindex(index=pd.MultiIndex.from_tuples(all_pairs_exp, names=["Basico", "ColorClean"]), fill_value=0)

        if not basico_color_matrix_export.empty and len(basico_color_matrix_export.columns) > 0:
            col_totals_exp = basico_color_matrix_export.sum(axis=0).sort_values(ascending=False)
            branch_cols = [str(b) for b in col_totals_exp.index if str(b).strip()]
            basico_color_matrix_export = basico_color_matrix_export[branch_cols]
        else:
            branch_cols = []
            col_totals_exp = pd.Series(dtype=int)

        bc_rows = []
        basico_groups_exp = basico_color_matrix_export.groupby(level="Basico", sort=False)
        group_totals_exp = {bas_name: grp.sum().sum() for bas_name, grp in basico_groups_exp}
        sorted_basicos_exp = sorted(group_totals_exp.keys(), key=lambda k: (group_totals_exp[k], k), reverse=True)

        tot_gen_p = 0
        tot_gen_l = 0
        tot_gen_i = 0

        for basico_name in sorted_basicos_exp:
            grp = basico_color_matrix_export.loc[basico_name]
            if isinstance(grp, pd.Series):
                grp = grp.to_frame().T
            grp_totals = grp.sum(axis=1).sort_values(ascending=False)

            sub_p = 0
            sub_l = 0
            sub_i = 0

            for color_name in grp_totals.index:
                row = grp.loc[color_name]
                row_total = int(row.sum())

                f_i = ful_by_bc.get((basico_name, color_name), {"Pedido": 0, "Liberado": 0})
                p, l = f_i["Pedido"], f_i["Liberado"]
                i = int(ing_by_bc.get((basico_name, color_name), 0))

                tr = max(0, l - i)
                pl = max(0, p - l)
                pi = max(0, p - i)
                cl = (l / p * 100.0) if p > 0 else 0.0
                ci = (i / p * 100.0) if p > 0 else 0.0

                sub_p += p
                sub_l += l
                sub_i += i

                r_dict = {
                    "Básico": basico_name,
                    "Color": color_name,
                }
                for br in branch_cols:
                    r_dict[br] = int(row[br])
                r_dict["Total"] = row_total
                r_dict.update({
                    "Pedido": p,
                    "Liberado": l,
                    "Tránsito": tr,
                    "Ingresado": i,
                    "PendLiberar": pl,
                    "PendIngresar": pi,
                    "%CumpLiberado": round(cl, 1),
                    "%CumpIngresado": round(ci, 1),
                })
                bc_rows.append(r_dict)

            tot_gen_p += sub_p
            tot_gen_l += sub_l
            tot_gen_i += sub_i

            subtotal_series = grp.sum(axis=0)
            subtotal_grand = int(subtotal_series.sum())
            sub_tr = max(0, sub_l - sub_i)
            sub_pl = max(0, sub_p - sub_l)
            sub_pi = max(0, sub_p - sub_i)
            sub_cl = (sub_l / sub_p * 100.0) if sub_p > 0 else 0.0
            sub_ci = (sub_i / sub_p * 100.0) if sub_p > 0 else 0.0

            sub_dict = {
                "Básico": f"Subtotal {basico_name}",
                "Color": "",
            }
            for br in branch_cols:
                sub_dict[br] = int(subtotal_series[br])
            sub_dict["Total"] = subtotal_grand
            sub_dict.update({
                "Pedido": sub_p,
                "Liberado": sub_l,
                "Tránsito": sub_tr,
                "Ingresado": sub_i,
                "PendLiberar": sub_pl,
                "PendIngresar": sub_pi,
                "%CumpLiberado": round(sub_cl, 1),
                "%CumpIngresado": round(sub_ci, 1),
            })
            bc_rows.append(sub_dict)

        tot_gen_tr = max(0, tot_gen_l - tot_gen_i)
        tot_gen_pl = max(0, tot_gen_p - tot_gen_l)
        tot_gen_pi = max(0, tot_gen_p - tot_gen_i)
        tot_gen_cl = (tot_gen_l / tot_gen_p * 100.0) if tot_gen_p > 0 else 0.0
        tot_gen_ci = (tot_gen_i / tot_gen_p * 100.0) if tot_gen_p > 0 else 0.0

        tot_gen_dict = {
            "Básico": "Total general sucursal",
            "Color": "",
        }
        for br in branch_cols:
            tot_gen_dict[br] = int(col_totals_exp[br]) if br in col_totals_exp else 0
        tot_gen_dict["Total"] = sum(r["Total"] for r in bc_rows if str(r["Básico"]).startswith("Subtotal "))
        tot_gen_dict.update({
            "Pedido": tot_gen_p,
            "Liberado": tot_gen_l,
            "Tránsito": tot_gen_tr,
            "Ingresado": tot_gen_i,
            "PendLiberar": tot_gen_pl,
            "PendIngresar": tot_gen_pi,
            "%CumpLiberado": round(tot_gen_cl, 1),
            "%CumpIngresado": round(tot_gen_ci, 1),
        })
        bc_rows.append(tot_gen_dict)

        basico_color_matrix_sheet = pd.DataFrame(bc_rows)
    else:
        basico_color_matrix_sheet = pd.DataFrame()

    shipment_table = resumen_embarque(data)
    st.download_button(
        "Exportar existencias a Excel",
        dataframe_to_excel_bytes(
            {
                "Existencia Sucursal": branch_stock_export,
                "Matriz Linea x Sucursal": matrix_export_sheet,
                "Matriz Blusas x Sucursal": blusa_matrix_sheet,
                "Matriz Jeans x Sucursal": jean_matrix_sheet,
                "Matriz Básicos x Sucursal": basico_matrix_sheet,
                "Matriz Básicos Color x Sucursal": basico_color_matrix_sheet,
                "Detalle Existencias": data,
                "Resumen por Embarque": shipment_table,
            }
        ),
        file_name=export_filename("wally_existencias"),
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _render_detail_tab(
    data: pd.DataFrame,
    metric: str,
    dimension: str,
    chart_type: str,
    custom_color: str,
    top_n: int,
    is_lookup_mode: bool = False,
) -> None:
    col_input, col_pricing = st.columns([1.2, 2.8])

    with col_input:
        st.markdown('<div class="ref-input-box">', unsafe_allow_html=True)
        consulta_referencia = st.text_input(
            "Consultar existencia por referencia",
            placeholder="Ej. S143330",
            key="consulta_referencia_input",
        )
        st.markdown('</div>', unsafe_allow_html=True)

    with col_pricing:
        if consulta_referencia and consulta_referencia.strip():
            from services.formatting import money

            pricing_info = _get_reference_pricing_info(consulta_referencia.strip())

            p_col1, p_col2, p_col3 = st.columns(3)
            with p_col1:
                st.metric(
                    "🏷️ Precio Público",
                    money(pricing_info["precio_publico"]),
                    help="Precio de lista oficial sin descuento",
                )
            with p_col2:
                st.metric(
                    "🏷️ % Descuento",
                    f"{pricing_info['pct_descuento']:.1f}%",
                    help="Porcentaje de descuento parametrizado para la referencia",
                )
            with p_col3:
                st.metric(
                    "💰 Valor Neto a Pagar",
                    money(pricing_info["valor_neto"]),
                    help="Precio final aplicando el descuento parametrizado",
                )

    if is_lookup_mode and not (consulta_referencia and consulta_referencia.strip()):
        st.info("🔍 Por favor ingrese una referencia en el campo superior para realizar la consulta de existencias.")
        return

    table_data = data.copy()
    if consulta_referencia and consulta_referencia.strip():
        safe_ref = consulta_referencia.strip().upper()
        table_data = table_data[
            table_data["Referencia"].astype(str).str.upper().str.contains(safe_ref, na=False)
        ].reset_index(drop=True)

    section_title("Detalle de Existencias")
    table_data = filter_dataframe(
        table_data,
        "t_exi_01",
        ["Sucursal", "Referencia", "Linea", "Talla", "Color", "Embarque"],
    )
    detail_columns = [
        "Sucursal",
        "Referencia",
        "Linea",
        "Color",
        "Talla",
        "ExistFisica",
        "ExistDisp",
        "Embarque",
        "TVida",
        "Entradas",
        "UnidFact",
        "%Rot",
        "PrecioPublico",
    ]
    detail_data = table_data[detail_columns].rename(
        columns={
            "ExistFisica": "Existencia Fisica",
            "ExistDisp": "Existencia Disponible",
            "PrecioPublico": "Precio Publico",
        }
    )
    display_table(
        detail_data,
        height=470,
        highlight_zero_columns=["Existencia Disponible"],
        column_max_chars={
            "Sucursal": 30,
            "Referencia": 15,
            "Linea": 30,
            "Color": 15,
            "Talla": 12,
            "Existencia Fisica": 12,
            "Existencia Disponible": 12,
        },
    )
    code_footer(*get_code("existencias", "detail_table"))
    if consulta_referencia and table_data["Referencia"].nunique() == 1:
        section_title("Imagenes del producto")
        from pathlib import Path

        image_dir = Path(r"D:\SmartBITSystems\Archivos\1\FotosArticulos")
        reference = str(table_data["Referencia"].dropna().iloc[0])
        images = []
        if image_dir.exists():
            for pattern in (f"*{reference}*.jpg", f"*{reference}*.jpeg", f"*{reference}*.png"):
                images.extend(image_dir.glob(pattern))
        images = sorted(
            images,
            key=lambda path: (
                0 if reference.upper() in path.stem.upper() else 1,
                path.name.upper(),
            ),
        )
        if images:
            cols = st.columns(4)
            for idx, image_path in enumerate(images[:4]):
                with cols[idx]:
                    st.image(str(image_path), use_column_width=True)
        else:
            st.info("No hay imagenes para esta referencia en D:\\SmartBITSystems\\Archivos\\1\\FotosArticulos.")

    cols = st.columns(4)
    with cols[0]:
        metric_card("Existencia Disponible", number(data["ExistDisp"].sum()))
    with cols[1]:
        metric_card("Existencia Fisica", number(data["ExistFisica"].sum()))
    with cols[2]:
        metric_card("Referencias", number(data["Referencia"].nunique()))
    with cols[3]:
        metric_card("Embarques", number(data["Embarque"].nunique()))

    section_title(f"{metric} por {dimension}")
    render_custom_chart(data, dimension, metric, chart_type, custom_color, top_n, height=430)
    code_footer(*get_code("existencias", "main_chart"))

    cols = st.columns(2)
    with cols[0]:
        section_title("Existencia Fisica por Linea")
        render_custom_chart(data, "Linea", "ExistFisica", "Barras verticales", custom_color, top_n, height=390)
        code_footer(*get_code("existencias", "line_chart"))
    with cols[1]:
        section_title("Linea Jeans por Sublinea")
        jeans_data = data[data["Linea"].astype(str).str.upper().str.contains("JEAN", na=False)]
        render_custom_chart(jeans_data, "Sublinea", "ExistFisica", "Barras verticales", custom_color, top_n, height=390)
        code_footer(*get_code("existencias", "jeans_subline_chart"))
