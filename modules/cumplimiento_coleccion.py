from __future__ import annotations

from datetime import datetime
import hashlib
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from services import db
from services.charts import WALLY_COLORS, horizontal_bar_layout
from services.catalog import get_code
from services.exports import dataframe_to_excel_bytes, export_filename
from services.filters import date_sidebar, optional_multiselect
from services.formatting import money, number, percent
from services.local_store import connect
from services.ui import code_footer, display_table, filter_dataframe, metric_card, page_title, section_title


def _ensure_columns(data: pd.DataFrame, defaults: dict) -> pd.DataFrame:
    for column, default in defaults.items():
        if column not in data.columns:
            data[column] = default
    return data


OFFICIAL_STORES = {
    "CHIQUIMULA", "ESCUINTLA", "MAJADAS", "NARANJOS", "OAKLAND", 
    "PARQUE LAS AMERICAS", "PORTALES", "PRADERA CONCEPCION", "VIDERE"
}

BRANCH_ALIASES = {
    "OKLAND": "OAKLAND",
    "OAKLAND MALL": "OAKLAND",
    "PRADERA": "PRADERA CONCEPCION",
    "PRADERA CONCEPCIÓN": "PRADERA CONCEPCION",
    "CONCEPCION": "PRADERA CONCEPCION",
    "CONCEPCIÓN": "PRADERA CONCEPCION",
    "PARQUE": "PARQUE LAS AMERICAS",
    "AMERICAS": "PARQUE LAS AMERICAS",
    "PARQUE LAS AMÉRICAS": "PARQUE LAS AMERICAS",
    "PARQUE AMERICAS": "PARQUE LAS AMERICAS",
    "LAS AMERICAS": "PARQUE LAS AMERICAS",
    "LAS AMÉRICAS": "PARQUE LAS AMERICAS",
    "NARANJO": "NARANJOS",
    "NARANJO MALL": "NARANJOS",
    "NARANJOS MALL": "NARANJOS",
    "LOS PORTALES": "PORTALES",
    "PORTAL": "PORTALES",
    "VIDERE MALL": "VIDERE",
}


def validate_upload_excel(df_raw: pd.DataFrame, is_shipment: bool = True) -> dict:
    """
    Analiza un DataFrame cargado desde Excel ANTES de guardar en base de datos y genera una auditoría previa totalizada:
    - Normaliza nombres de columnas y homologa sucursales conocidas (ej. OKLAND -> OAKLAND).
    - Valida que la sucursal exista exactamente en la lista de tiendas oficiales creadas.
    - Revisa que cada fila tenga todos los campos obligatorios (Referencia, Sucursal, Cantidad/Total > 0).
    - Informa anomalías o textos no reconocidos en el archivo antes del guardado.
    """
    df_norm = _normalize_upload_columns(df_raw)
    total_filas = len(df_norm)
    anomalias = []
    lista_sucursales = set()
    total_unidades = 0
    valid_rows_count = 0

    col_ref = "ReferenciaSTF" if "ReferenciaSTF" in df_norm.columns else ("Referencia" if "Referencia" in df_norm.columns else None)
    col_suc = "Sucursal" if "Sucursal" in df_norm.columns else None
    col_cant = "CantidadPedida" if "CantidadPedida" in df_norm.columns else ("Total" if "Total" in df_norm.columns else ("Cantidad" if "Cantidad" in df_norm.columns else None))

    if not col_ref:
        anomalias.append("❌ Falta la columna obligatoria de Referencia ('Referencia' o 'ReferenciaSTF').")
    if not col_suc:
        anomalias.append("❌ Falta la columna obligatoria de Sucursal ('Sucursal' o 'Tienda').")
    if not col_cant:
        anomalias.append("❌ Falta la columna obligatoria de Cantidad ('Total' o 'Cantidad').")

    if col_ref and col_suc and col_cant:
        for idx, row in df_norm.iterrows():
            row_num = idx + 2  # Fila considerando el encabezado en fila 1
            has_error = False

            ref = str(row.get(col_ref, "")).strip().upper()
            suc = str(row.get(col_suc, "")).strip().upper()
            cant_raw = row.get(col_cant, None)

            # 1. Validación de Referencia
            if not ref or ref in {"NAN", "NONE", "NULL"}:
                anomalias.append(f"Fila #{row_num}: Referencia vacía o no especificada.")
                has_error = True

            # 2. Validación de Sucursal contra tiendas oficiales creadas
            if not suc or suc in {"NAN", "NONE", "NULL"}:
                anomalias.append(f"Fila #{row_num}: Sucursal vacía o no especificada.")
                has_error = True
            elif suc not in OFFICIAL_STORES:
                anomalias.append(f"Fila #{row_num}: Sucursal '{suc}' no corresponde a ninguna tienda oficial registrada.")
                has_error = True

            # 3. Validación de Cantidad / Total
            cant = 0
            try:
                if pd.notnull(cant_raw):
                    cant = int(float(cant_raw))
                if cant <= 0:
                    anomalias.append(f"Fila #{row_num}: Cantidad inválida ({cant_raw}) para referencia '{ref}' en '{suc}'.")
                    has_error = True
            except (ValueError, TypeError):
                anomalias.append(f"Fila #{row_num}: Cantidad no numérica ({cant_raw}) para referencia '{ref}'.")
                has_error = True

            if not has_error:
                valid_rows_count += 1
                total_unidades += cant
                lista_sucursales.add(suc)

    return {
        "df_normalized": df_norm,
        "total_filas_excel": total_filas,
        "total_filas_validas": valid_rows_count,
        "total_unidades": total_unidades,
        "total_sucursales": len(lista_sucursales),
        "lista_sucursales": sorted(list(lista_sucursales)),
        "anomalias_count": len(anomalias),
        "anomalias_list": anomalias,
        "es_valido": valid_rows_count > 0 and len(anomalias) == 0
    }


def _normalize_upload_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Mapea flexiblemente los nombres de las columnas cargadas y homologa sucursales a la estructura oficial."""
    if df.empty:
        return df

    # Auto-detección de fila de encabezados si la primera fila era un título o estaba vacía
    work_df = df
    needed_keywords = {"referencia", "ref", "estilo", "articulo", "sucursal", "tienda", "total", "cantidad"}
    col_matches = sum(1 for c in work_df.columns if any(k in str(c).strip().lower() for k in needed_keywords))
    if col_matches < 2 and len(work_df) > 1:
        for r_idx in range(min(5, len(work_df))):
            row_vals = [str(v).strip().lower() for v in work_df.iloc[r_idx] if pd.notnull(v)]
            matches = sum(1 for v in row_vals if any(k in v for k in needed_keywords))
            if matches >= 2:
                new_cols = [str(val).strip() if pd.notnull(val) else f"Col_{i}" for i, val in enumerate(work_df.iloc[r_idx])]
                work_df = work_df.iloc[r_idx + 1:].copy().reset_index(drop=True)
                work_df.columns = new_cols
                break

    col_map = {}
    for c in work_df.columns:
        c_clean = (
            str(c).strip().lower()
            .replace("_", "").replace(" ", "").replace("-", "")
            .replace("á", "a").replace("é", "e").replace("í", "i").replace("ó", "o").replace("ú", "u")
        )
        if c_clean in {"idagrupadorcoleccion", "idagrupador", "agrupador", "idagrupadorcol"}:
            col_map[c] = "IdAgrupadorColeccion"
        elif c_clean in {"coleccion", "coleccionen", "nomcoleccion"}:
            col_map[c] = "Coleccion"
        elif c_clean in {"idsucursal", "sucursalid", "idsuc"}:
            col_map[c] = "idSucursal"
        elif c_clean in {"sucursal", "nombresucursal", "tienda", "puntodeventa", "pos"}:
            col_map[c] = "Sucursal"
        elif c_clean in {"referencia", "referenciastf", "ref", "estilo", "articulo", "referenciacorta"}:
            col_map[c] = "ReferenciaSTF"
        elif c_clean in {"total", "cantidad", "cantidadpedida", "unidades", "totalunidades", "cant", "uds"}:
            col_map[c] = "CantidadPedida"
        elif c_clean in {"color", "colorstf"}:
            col_map[c] = "ColorSTF"
        elif c_clean in {"talla", "tallastf"}:
            col_map[c] = "TallaSTF"
        elif c_clean in {"valorunitario", "precio", "valor", "costo"}:
            col_map[c] = "ValorUnitario"
    
    renamed_df = work_df.rename(columns=col_map)
    if "Sucursal" in renamed_df.columns:
        renamed_df["Sucursal"] = renamed_df["Sucursal"].astype(str).str.strip().str.upper()
        renamed_df["Sucursal"] = renamed_df["Sucursal"].replace(BRANCH_ALIASES)
    return renamed_df


def _generate_official_template_bytes() -> bytes:
    """Genera la plantilla Excel oficial basada exactamente en la estructura adjunta por el usuario."""
    sample_df = pd.DataFrame([
        {"IdAgrupadorColeccion": 86, "Coleccion": "COL 26-03", "idSucursal": 2, "Sucursal": "OAKLAND", "Referencia": "S0134A", "Total": 10},
        {"IdAgrupadorColeccion": 86, "Coleccion": "COL 26-03", "idSucursal": 2, "Sucursal": "OAKLAND", "Referencia": "S0135A", "Total": 10},
        {"IdAgrupadorColeccion": 86, "Coleccion": "COL 26-03", "idSucursal": 2, "Sucursal": "OAKLAND", "Referencia": "S0174B", "Total": 12},
        {"IdAgrupadorColeccion": 86, "Coleccion": "COL 26-03", "idSucursal": 2, "Sucursal": "OAKLAND", "Referencia": "S0175B", "Total": 12},
        {"IdAgrupadorColeccion": 86, "Coleccion": "COL 26-03", "idSucursal": 3, "Sucursal": "PRADERA", "Referencia": "S0134A", "Total": 8},
        {"IdAgrupadorColeccion": 86, "Coleccion": "COL 26-03", "idSucursal": 3, "Sucursal": "PRADERA", "Referencia": "S0135A", "Total": 8},
    ])
    return dataframe_to_excel_bytes({"Plantilla Pedido Coleccion": sample_df})


def render_tcul01_styled_html(df: pd.DataFrame) -> str:
    """
    Rediseña la tabla oficial T-CUL-01:
    1. Títulos de las columnas aumentados (+50% tamaño de fuente = 21px).
    2. Ancho de las columnas justificado de manera dinámica al texto de cada celda (white-space: nowrap).
    3. Relleno de color en encabezados (#1e3a8a azul rey oscuro) y en la fila de Totales (#dbeafe azul claro).
    4. Tamaño de la fuente del Total aumentado un 50% (21px, font-weight: 900).
    """
    html_lines = [
        """
        <style>
        .tcul01-container {
            width: fit-content;
            max-width: 100%;
            overflow-x: auto;
            margin: 15px 0 20px 0;
            border-radius: 10px;
            box-shadow: 0 4px 12px rgba(0, 0, 0, 0.08);
            border: 1px solid #cbd5e1;
        }
        .tcul01-table {
            width: auto;
            border-collapse: collapse;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            table-layout: auto;
        }
        .tcul01-table th {
            background-color: #1e3a8a !important; /* Relleno de color en los títulos */
            color: #ffffff !important;
            font-size: 21px !important; /* +50% tamaño de fuente (14px -> 21px) */
            font-weight: 800 !important;
            padding: 12px 16px !important; /* Ajustado dinámicamente al texto */
            text-align: left;
            white-space: nowrap !important; /* Justificado dinámico al texto de cada celda */
            border: 1px solid #1e40af;
            letter-spacing: 0.3px;
        }
        .tcul01-table th.num-col {
            text-align: right;
        }
        .tcul01-table td {
            padding: 10px 16px !important;
            font-size: 16px !important;
            color: #0f172a;
            background-color: #ffffff;
            white-space: nowrap !important; /* Justificado dinámico al contenido */
            border-bottom: 1px solid #e2e8f0;
            border-right: 1px solid #f1f5f9;
        }
        .tcul01-table td.num-col {
            text-align: right;
            font-weight: 600;
        }
        .tcul01-table tr:nth-child(even) td {
            background-color: #f8fafc;
        }
        .tcul01-table tr.total-row td {
            background-color: #dbeafe !important; /* Relleno de color en los Totales */
            color: #1e3a8a !important;
            font-size: 21px !important; /* +50% tamaño de fuente en el Total */
            font-weight: 900 !important;
            border-top: 3px solid #1e3a8a !important;
            border-bottom: 3px solid #1e3a8a !important;
            white-space: nowrap !important;
        }
        .tcul01-table tr.total-row td.num-col {
            text-align: right;
        }
        </style>
        <div class="tcul01-container">
        <table class="tcul01-table">
            <thead>
                <tr>
        """
    ]

    headers = list(df.columns)
    for h in headers:
        align_cls = " class='num-col'" if h not in {"Sucursal", "Coleccion", "Linea"} else ""
        html_lines.append(f"<th{align_cls}>{h}</th>")
    html_lines.append("</tr></thead><tbody>")

    for _, row in df.iterrows():
        first_col_val = str(row.get("Sucursal", row.get("Coleccion", row.get("Linea", "")))).strip().upper()
        is_total = first_col_val in {"TOTALES", "TOTAL"}
        tr_cls = " class='total-row'" if is_total else ""
        html_lines.append(f"<tr{tr_cls}>")

        for h in headers:
            val = row.get(h, "")
            align_cls = " class='num-col'" if h not in {"Sucursal", "Coleccion", "Linea"} else ""

            if isinstance(val, (int, float)):
                if "%" in h or "cump" in h.lower() or "porc" in h.lower():
                    val_str = f"{val:.1f}%"
                else:
                    val_str = f"{int(val):,}".replace(",", ".")
            else:
                val_str = str(val)

            html_lines.append(f"<td{align_cls}>{val_str}</td>")
        html_lines.append("</tr>")

    html_lines.append("</tbody></table></div>")
    return "".join(html_lines)


def _calculate_fulfillment_metrics(df: pd.DataFrame) -> pd.DataFrame:
    """Aplica las fórmulas oficiales de cumplimiento."""
    if df.empty:
        return df

    df["UnidadesPedido"] = df["UnidadesPedido"].fillna(0).astype(int)
    df["UnidadesEmbarcadas"] = df["UnidadesEmbarcadas"].fillna(0).astype(int)
    df["UnidadesIngresadas"] = df["UnidadesIngresadas"].fillna(0).astype(int)

    # % Pedido Embarcado (Liberado) (Cap a 100%)
    df["PorcEmbarcado"] = df.apply(
        lambda r: (min(r["UnidadesEmbarcadas"], r["UnidadesPedido"]) / r["UnidadesPedido"] * 100)
        if r["UnidadesPedido"] > 0 else 0.0,
        axis=1
    )

    # % Pedido Ingresado (Cap a 100%)
    df["PorcIngresado"] = df.apply(
        lambda r: (min(r["UnidadesIngresadas"], r["UnidadesPedido"]) / r["UnidadesPedido"] * 100)
        if r["UnidadesPedido"] > 0 else 0.0,
        axis=1
    )

    # Pendientes y Transito
    df["PendienteLiberar"] = df.apply(lambda r: max(r["UnidadesPedido"] - r["UnidadesEmbarcadas"], 0), axis=1)
    df["EnTransitoPendiente"] = df.apply(lambda r: max(r.get("UnidadesEmbarcadasManual", r["UnidadesEmbarcadas"]) - r["UnidadesIngresadas"], 0), axis=1)

    # Diferencias separadas
    df["Sobreembarque"] = df.apply(lambda r: max(r["UnidadesEmbarcadas"] - r["UnidadesPedido"], 0), axis=1)
    df["Sobreentrada"] = df.apply(lambda r: max(r["UnidadesIngresadas"] - r["UnidadesEmbarcadas"], 0), axis=1)

    # Estatus del Pedido/Colección
    def resolve_status(r):
        if r["UnidadesIngresadas"] >= r["UnidadesPedido"] and r["UnidadesPedido"] > 0:
            return "🟢 TOTALMENTE RECIBIDO"
        elif r["UnidadesIngresadas"] > 0:
            return "🟡 RECIBIDO PARCIAL"
        elif r["UnidadesEmbarcadas"] >= r["UnidadesPedido"] and r["UnidadesPedido"] > 0:
            return "🔵 TOTALMENTE LIBERADO"
        elif r["UnidadesEmbarcadas"] > 0:
            return "🚢 EN TRÁNSITO"
        else:
            return "⚪ CONFIRMADO / PENDIENTE LIBERAR"

    df["EstadoFulfillment"] = df.apply(resolve_status, axis=1)
    return df


def _get_mock_orders_data() -> pd.DataFrame:
    """Genera datos de ejemplo realistas basados en la estructura requerida."""
    records = [
        {
            "Anio": 2026,
            "IdAgrupadorColeccion": 86,
            "Coleccion": "COL 26-03",
            "NumeroPedido": "PED-COL-86",
            "Proveedor": "STF GROUP S.A.",
            "idSucursal": 2,
            "Sucursal": "OAKLAND",
            "ReferenciaSTF": "S0134A",
            "ColorSTF": "UNICO",
            "TallaSTF": "UNICA",
            "UnidadesPedido": 10,
            "UnidadesEmbarcadas": 10,
            "UnidadesIngresadas": 10,
            "ValorUnitario": 125.00,
        },
        {
            "Anio": 2026,
            "IdAgrupadorColeccion": 86,
            "Coleccion": "COL 26-03",
            "NumeroPedido": "PED-COL-86",
            "Proveedor": "STF GROUP S.A.",
            "idSucursal": 2,
            "Sucursal": "OAKLAND",
            "ReferenciaSTF": "S0135A",
            "ColorSTF": "UNICO",
            "TallaSTF": "UNICA",
            "UnidadesPedido": 10,
            "UnidadesEmbarcadas": 10,
            "UnidadesIngresadas": 8,
            "ValorUnitario": 125.00,
        },
        {
            "Anio": 2026,
            "IdAgrupadorColeccion": 86,
            "Coleccion": "COL 26-03",
            "NumeroPedido": "PED-COL-86",
            "Proveedor": "STF GROUP S.A.",
            "idSucursal": 2,
            "Sucursal": "OAKLAND",
            "ReferenciaSTF": "S0174B",
            "ColorSTF": "UNICO",
            "TallaSTF": "UNICA",
            "UnidadesPedido": 12,
            "UnidadesEmbarcadas": 12,
            "UnidadesIngresadas": 12,
            "ValorUnitario": 140.00,
        },
        {
            "Anio": 2026,
            "IdAgrupadorColeccion": 86,
            "Coleccion": "COL 26-03",
            "NumeroPedido": "PED-COL-86",
            "Proveedor": "STF GROUP S.A.",
            "idSucursal": 2,
            "Sucursal": "OAKLAND",
            "ReferenciaSTF": "S0175B",
            "ColorSTF": "UNICO",
            "TallaSTF": "UNICA",
            "UnidadesPedido": 12,
            "UnidadesEmbarcadas": 12,
            "UnidadesIngresadas": 10,
            "ValorUnitario": 140.00,
        },
        {
            "Anio": 2026,
            "IdAgrupadorColeccion": 86,
            "Coleccion": "COL 26-03",
            "NumeroPedido": "PED-COL-86",
            "Proveedor": "STF GROUP S.A.",
            "idSucursal": 3,
            "Sucursal": "PRADERA",
            "ReferenciaSTF": "S0134A",
            "ColorSTF": "UNICO",
            "TallaSTF": "UNICA",
            "UnidadesPedido": 15,
            "UnidadesEmbarcadas": 15,
            "UnidadesIngresadas": 12,
            "ValorUnitario": 125.00,
        },
        {
            "Anio": 2026,
            "IdAgrupadorColeccion": 86,
            "Coleccion": "COL 26-03",
            "NumeroPedido": "PED-COL-86",
            "Proveedor": "STF GROUP S.A.",
            "idSucursal": 4,
            "Sucursal": "CHIQUIMULA",
            "ReferenciaSTF": "S0174B",
            "ColorSTF": "UNICO",
            "TallaSTF": "UNICA",
            "UnidadesPedido": 20,
            "UnidadesEmbarcadas": 18,
            "UnidadesIngresadas": 16,
            "ValorUnitario": 140.00,
        },
        {
            "Anio": 2026,
            "IdAgrupadorColeccion": 87,
            "Coleccion": "COL 26-04",
            "NumeroPedido": "PED-COL-87",
            "Proveedor": "STF GROUP S.A.",
            "idSucursal": 5,
            "Sucursal": "MAJADAS",
            "ReferenciaSTF": "DFS740180A",
            "ColorSTF": "AZUL NAVY",
            "TallaSTF": "M",
            "UnidadesPedido": 25,
            "UnidadesEmbarcadas": 20,
            "UnidadesIngresadas": 15,
            "ValorUnitario": 150.00,
        },
        {
            "Anio": 2025,
            "IdAgrupadorColeccion": 75,
            "Coleccion": "COL 25-02",
            "NumeroPedido": "PED-COL-75",
            "Proveedor": "STF GROUP S.A.",
            "idSucursal": 2,
            "Sucursal": "OAKLAND",
            "ReferenciaSTF": "S163469",
            "ColorSTF": "BLANCO",
            "TallaSTF": "L",
            "UnidadesPedido": 30,
            "UnidadesEmbarcadas": 30,
            "UnidadesIngresadas": 30,
            "ValorUnitario": 98.00,
        },
    ]
    df = pd.DataFrame(records)
    return _calculate_fulfillment_metrics(df)


def _load_data_from_db(anio: int | None = None, coleccion: str | None = None) -> pd.DataFrame:
    """Carga datos desde las tablas Orders en SQLite/WallyBD (pedidos iniciales + liberaciones) y cruza dinámicamente con dbo.VwEntradasInventario."""
    try:
        conn = connect()

        # 1. Cargar Pedidos Iniciales
        df_ped = pd.read_sql_query("""
        SELECT 
            COALESCE(CAST(STRFTIME('%Y', p.fecha_pedido) AS INTEGER), 2026) AS Anio,
            c.id_agrupador AS IdAgrupadorColeccion,
            c.codigo AS Coleccion,
            p.numero_pedido AS NumeroPedido,
            p.proveedor AS Proveedor,
            pd.id_sucursal AS idSucursal,
            pd.sucursal AS Sucursal,
            pd.referencia_stf AS ReferenciaSTF,
            pd.color_stf AS ColorSTF,
            pd.talla_stf AS TallaSTF,
            pd.cantidad_pedida AS UnidadesPedido,
            0 AS UnidadesEmbarcadasManual,
            0 AS UnidadesIngresadasLocal,
            pd.valor_unitario AS ValorUnitario
        FROM orders_pedido p
        JOIN orders_coleccion c ON p.id_coleccion = c.id
        JOIN orders_pedido_detalle pd ON p.id = pd.id_pedido
        """, conn)

        # 2. Cargar Embarques/Liberaciones (incluso si la sucursal no tiene pedido inicial previo)
        df_emb = pd.read_sql_query("""
        SELECT 
            COALESCE(CAST(STRFTIME('%Y', p.fecha_pedido) AS INTEGER), 2026) AS Anio,
            c.id_agrupador AS IdAgrupadorColeccion,
            c.codigo AS Coleccion,
            p.numero_pedido AS NumeroPedido,
            p.proveedor AS Proveedor,
            0 AS idSucursal,
            ed.sucursal AS Sucursal,
            ed.referencia_stf AS ReferenciaSTF,
            ed.color_stf AS ColorSTF,
            ed.talla_stf AS TallaSTF,
            0 AS UnidadesPedido,
            ed.cantidad_embarcada AS UnidadesEmbarcadasManual,
            0 AS UnidadesIngresadasLocal,
            ed.valor_unitario AS ValorUnitario
        FROM orders_embarque e
        JOIN orders_pedido p ON e.id_pedido = p.id
        JOIN orders_coleccion c ON p.id_coleccion = c.id
        JOIN orders_embarque_detalle ed ON e.id = ed.id_embarque
        """, conn)

        conn.close()

        df_combined = pd.concat([df_ped, df_emb], ignore_index=True)
        if df_combined.empty:
            return _get_mock_orders_data()

        df = df_combined.groupby(
            ["Anio", "IdAgrupadorColeccion", "Coleccion", "NumeroPedido", "Proveedor", "idSucursal", "Sucursal", "ReferenciaSTF", "ColorSTF", "TallaSTF"],
            as_index=False
        ).agg(
            UnidadesPedido=("UnidadesPedido", "sum"),
            UnidadesEmbarcadasManual=("UnidadesEmbarcadasManual", "sum"),
            UnidadesIngresadasLocal=("UnidadesIngresadasLocal", "sum"),
            ValorUnitario=("ValorUnitario", "mean")
        )

        # Intentar cruce con VwEntradasInventario real de SQL Server
        try:
            ddp_query = """
            SELECT 
                UPPER(TRIM(Referencia)) AS ReferenciaClean,
                idSucursal AS idSucursalDDP,
                UPPER(TRIM(Sucursal)) AS SucursalClean,
                SUM(UnidadesEntrada) AS UnidadesIngresadasDDP
            FROM dbo.VwEntradasInventario
            GROUP BY UPPER(TRIM(Referencia)), idSucursal, UPPER(TRIM(Sucursal))
            """
            ddp_df = db.read_sql(ddp_query)
            if not ddp_df.empty and not df.empty:
                df["RefClean"] = df["ReferenciaSTF"].astype(str).str.strip().str.upper()
                df["SucClean"] = df["Sucursal"].astype(str).str.strip().str.upper()

                # Intentar primer cruce por Referencia + idSucursal
                m1 = pd.merge(
                    df,
                    ddp_df,
                    left_on=["RefClean", "idSucursal"],
                    right_on=["ReferenciaClean", "idSucursalDDP"],
                    how="left"
                )

                # Si no hizo match por idSucursal, intentar por Referencia + SucursalClean
                m2 = pd.merge(
                    df,
                    ddp_df,
                    left_on=["RefClean", "SucClean"],
                    right_on=["ReferenciaClean", "SucursalClean"],
                    how="left"
                )

                m1["UnidadesIngresadasDDP"] = m1["UnidadesIngresadasDDP"].fillna(m2["UnidadesIngresadasDDP"]).fillna(0)
                df["UnidadesIngresadas"] = m1["UnidadesIngresadasDDP"].astype(int) + df["UnidadesIngresadasLocal"].astype(int)
            else:
                df["UnidadesIngresadas"] = df["UnidadesIngresadasLocal"]
        except Exception:
            df["UnidadesIngresadas"] = df["UnidadesIngresadasLocal"]

        if not df.empty:
            if "Anio" not in df.columns or df["Anio"].isna().all():
                df["Anio"] = 2026

            # Mapeo dinámico de Linea desde SQL Server VwEntradasInventario
            try:
                linea_query = """
                SELECT DISTINCT 
                    UPPER(TRIM(Referencia)) AS RefKey,
                    UPPER(TRIM(Linea)) AS LineaCat
                FROM dbo.VwEntradasInventario
                WHERE Linea IS NOT NULL AND TRIM(Linea) != ''
                """
                linea_df = db.read_sql(linea_query)
                if not linea_df.empty:
                    df["RefKey"] = df["ReferenciaSTF"].astype(str).str.strip().str.upper()
                    df = df.merge(linea_df, on="RefKey", how="left")
                    df["Linea"] = df["LineaCat"].fillna("SIN LINEA")
                else:
                    df["Linea"] = "SIN LINEA"
            except Exception:
                df["Linea"] = "SIN LINEA"

            # Las unidades liberadas totales reflejan lo cargado en liberaciones o lo que ya ingresó por DDP (si fue mayor)
            df["UnidadesEmbarcadas"] = df.apply(lambda r: max(r["UnidadesEmbarcadasManual"], r["UnidadesIngresadas"]), axis=1)

            df = _calculate_fulfillment_metrics(df)
            if anio:
                df = df[df["Anio"] == anio]
            if coleccion and coleccion != "Todas":
                df = df[df["Coleccion"] == coleccion]
            return df
    except Exception:
        pass

    df = _get_mock_orders_data()
    if anio:
        df = df[df["Anio"] == anio]
    if coleccion and coleccion != "Todas":
        df = df[df["Coleccion"] == coleccion]
    return df


def _extract_order_header_defaults(norm_df: pd.DataFrame) -> tuple[str, int]:
    """Extrae de forma segura Coleccion e IdAgrupadorColeccion sin fallar si norm_df esta vacio o no numerico."""
    extracted_col = "COL 26-03"
    extracted_agrupador = 86
    if norm_df is None or norm_df.empty:
        return extracted_col, extracted_agrupador
    if "Coleccion" in norm_df.columns:
        non_null_col = norm_df["Coleccion"].dropna()
        non_null_col = non_null_col[non_null_col.astype(str).str.strip().ne("")]
        if not non_null_col.empty:
            extracted_col = str(non_null_col.iloc[0]).strip()
    if "IdAgrupadorColeccion" in norm_df.columns:
        non_null_agr = norm_df["IdAgrupadorColeccion"].dropna()
        for val in non_null_agr:
            try:
                extracted_agrupador = int(float(str(val).strip()))
                break
            except (ValueError, TypeError):
                continue
    return extracted_col, extracted_agrupador


def render_pre_upload_validation_summary(
    val_data: dict,
    confirm_key: str,
    cancel_key: str,
    uploader_gen_key: str | None = None,
) -> bool:
    """
    Renderiza una vista previa interactiva con totales y anomalías detectadas ANTES del guardado definitivo.
    Devuelve True si el usuario hace clic en Confirmar.
    """
    if not val_data or not isinstance(val_data, dict):
        return False

    st.markdown("<br>", unsafe_allow_html=True)
    st.markdown("### 📋 Vista Previa de Validación Pre-Cargue")
    st.info("💡 Inspeccione los totales y la lista de comprobación antes de autorizar el guardado definitivo en la base de datos.")

    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        st.metric("Filas Leídas", val_data.get("total_filas_excel", 0))
    with c2:
        st.metric("Filas Válidas", val_data.get("total_filas_validas", 0))
    with c3:
        st.metric("Total Unidades", f"{val_data.get('total_unidades', 0):,}")
    with c4:
        st.metric("Sucursales", val_data.get("total_sucursales", 0))
    with c5:
        anom_count = val_data.get("anomalias_count", 0)
        st.metric("Anomalías / Errores", anom_count, delta_color="inverse" if anom_count > 0 else "normal")

    anomalias = val_data.get("anomalias_list", [])
    if anomalias:
        st.error(f"⚠️ Se detectaron **{len(anomalias)} anomalías / errores** en la validación del archivo:")
        with st.expander("❌ Ver Detalle de Anomalías y Errores Encontrados", expanded=True):
            for err in anomalias[:30]:
                st.caption(f"• {err}")
            if len(anomalias) > 30:
                st.caption(f"... y {len(anomalias) - 30} errores más.")

    with st.expander("📌 Ver Tiendas / Sucursales Oficiales Impactadas", expanded=not bool(anomalias)):
        st.markdown(f"**Tiendas reconocidas:** {', '.join(val_data.get('lista_sucursales', [])) or 'Ninguna'}")

    has_valid_rows = int(val_data.get("total_filas_validas", 0) or 0) > 0
    btn_col1, btn_col2 = st.columns([2, 1])
    with btn_col1:
        if not has_valid_rows:
            st.error("❌ No hay filas válidas para guardar. Corrija la estructura del Excel.")
            confirm_click = st.button("💾 Confirmar y Guardar Cargue Definitivo", type="secondary", key=confirm_key, use_container_width=True, disabled=True)
        elif val_data.get("anomalias_count", 0) > 0:
            st.warning("⚠️ **Atención:** El archivo contiene anomalías o tiendas no reconocidas. Corrija su Excel antes de guardar.")
            confirm_click = st.button("⚠️ Confirmar y Guardar con Advertencias", type="secondary", key=confirm_key, use_container_width=True)
        else:
            st.success("✅ **Validación limpia 100%:** Todas las sucursales y campos obligatorios coinciden exactamente.")
            confirm_click = st.button("💾 Confirmar y Guardar Cargue Definitivo", type="primary", key=confirm_key, use_container_width=True)
    with btn_col2:
        cancel_click = st.button("❌ Cancelar Cargue", type="secondary", key=cancel_key, use_container_width=True)

    if cancel_click:
        st.session_state.pop("pre_upload_val_pedido", None)
        st.session_state.pop("pre_upload_val_embarque", None)
        if uploader_gen_key:
            st.session_state[uploader_gen_key] = int(st.session_state.get(uploader_gen_key, 0)) + 1
        st.rerun()

    return confirm_click


def render_upload_diagnostic_summary(diag_data: dict) -> None:
    """Renderiza un panel interactivo de diagnóstico con métricas y auditoría post-cargue."""
    if not diag_data or not isinstance(diag_data, dict):
        return

    success = diag_data.get("success", False)
    status_icon = diag_data.get("status_icon", "🟢" if success else "🔴")
    titulo = diag_data.get("titulo", "Resumen de Cargue")
    ped_emb = diag_data.get("numero_referencia", "-")
    fecha_cargue = diag_data.get("fecha_cargue", "-")

    st.markdown("<br>", unsafe_allow_html=True)
    st.markdown("### 📊 Resumen de Diagnóstico de Cargue")

    if success:
        if diag_data.get("incidencias_count", 0) > 0:
            st.warning(f"#### {status_icon} {titulo} (Completado con Advertencias)")
        else:
            st.success(f"#### {status_icon} {titulo}")
    else:
        st.error("#### 🔴 Error en el Cargue de Archivo")
        if diag_data.get("mensaje_error"):
            st.error(f"**Detalle del error:** {diag_data['mensaje_error']}")

    m_col1, m_col2, m_col3, m_col4, m_col5 = st.columns(5)
    with m_col1:
        st.metric("Filas Leídas", diag_data.get("total_filas_excel", 0))
    with m_col2:
        st.metric("Filas Guardadas", diag_data.get("total_filas_guardadas", 0))
    with m_col3:
        st.metric("Total Unidades", f"{diag_data.get('total_unidades', 0):,}")
    with m_col4:
        st.metric("Sucursales", diag_data.get("total_sucursales", 0))
    with m_col5:
        st.metric("Incidencias", diag_data.get("incidencias_count", 0))

    with st.expander("🔍 Ver Auditoría Detallada del Procesamiento", expanded=True):
        st.markdown(f"""
        - **Código Identificador:** `{ped_emb}`
        - **Colección:** `{diag_data.get('coleccion', 'MÚLTIPLE / N/A')}`
        - **Fecha y Hora de Cargue:** `{fecha_cargue}`
        - **Tiendas / Sucursales Impactadas:** {', '.join(diag_data.get('lista_sucursales', [])) or 'Ninguna'}
        """)

        incidencias = diag_data.get("incidencias_list", [])
        if incidencias:
            st.markdown("##### ⚠️ Registro de Advertencias / Filas Omitidas:")
            for inc in incidencias:
                st.caption(f"• {inc}")
        else:
            st.info("✅ Procesamiento 100% limpio. Todas las referencias y sucursales coinciden.")


def _save_initial_order(coleccion_code: str, num_pedido: str, proveedor: str, df_detalles: pd.DataFrame, id_agrupador: int = 86) -> dict:
    """Guarda un nuevo Pedido Inicial en la base SQLite local y genera un resumen de diagnóstico auditado."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    diag_res = {
        "success": False,
        "tipo": "PEDIDO_INICIAL",
        "status_code": "ERROR",
        "status_icon": "🔴",
        "titulo": "Cargue de Pedido Inicial Exitoso",
        "numero_referencia": num_pedido,
        "coleccion": coleccion_code,
        "total_filas_excel": len(df_detalles) if df_detalles is not None else 0,
        "total_filas_guardadas": 0,
        "total_unidades": 0,
        "total_sucursales": 0,
        "lista_sucursales": [],
        "incidencias_count": 0,
        "incidencias_list": [],
        "fecha_cargue": now_str,
        "mensaje_error": None
    }
    try:
        conn = connect()
        cursor = conn.cursor()
        
        df_norm = _normalize_upload_columns(df_detalles)
        if df_norm.empty:
            diag_res["mensaje_error"] = "El archivo Excel no contiene filas de pedido válidas."
            conn.close()
            return diag_res

        if "IdAgrupadorColeccion" in df_norm.columns and pd.notnull(df_norm["IdAgrupadorColeccion"].iloc[0]):
            try:
                id_agrupador = int(df_norm["IdAgrupadorColeccion"].iloc[0])
            except ValueError:
                pass
                
        if "Coleccion" in df_norm.columns and str(df_norm["Coleccion"].iloc[0]).strip():
            coleccion_code = str(df_norm["Coleccion"].iloc[0]).strip()
        
        diag_res["coleccion"] = coleccion_code

        # 1. Colección
        cursor.execute(
            "INSERT OR IGNORE INTO orders_coleccion (id_agrupador, codigo, descripcion, fecha_creacion) VALUES (?, ?, ?, ?)",
            (id_agrupador, coleccion_code, f"Colección {coleccion_code}", now_str)
        )
        cursor.execute("SELECT id FROM orders_coleccion WHERE codigo = ?", (coleccion_code,))
        col_row = cursor.fetchone()
        col_id = col_row[0] if col_row else 1
        
        # 2. Pedido
        hash_str = hashlib.md5(f"{num_pedido}_{len(df_norm)}".encode()).hexdigest()
        cursor.execute("""
            INSERT INTO orders_pedido (id_coleccion, numero_pedido, fecha_pedido, proveedor, estado, hash_archivo, fecha_creacion)
            VALUES (?, ?, date('now'), ?, 'CONFIRMADO', ?, ?)
        """, (col_id, num_pedido, proveedor, hash_str, now_str))
        ped_id = cursor.lastrowid

        total_unid = 0
        sucursales_set = set()
        incidencias = []
        saved_rows = 0
        
        # 3. Pedido Detalle
        for idx, row in df_norm.iterrows():
            ref = str(row.get("ReferenciaSTF", row.get("Referencia", ""))).strip()
            color = str(row.get("ColorSTF", "UNICO"))
            talla = str(row.get("TallaSTF", "UNICA"))
            id_suc = int(row.get("idSucursal", 0)) if pd.notnull(row.get("idSucursal")) else 0
            suc = str(row.get("Sucursal", "GENERAL")).strip()
            cant = int(row.get("CantidadPedida", row.get("Total", 0)))
            val = float(row.get("ValorUnitario", 0.0))

            if not ref:
                incidencias.append(f"Fila {idx+2}: Referencia en blanco omitida.")
                continue
            
            cursor.execute("""
                INSERT INTO orders_pedido_detalle (id_pedido, referencia_stf, color_stf, talla_stf, id_sucursal, sucursal, cantidad_pedida, valor_unitario)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (ped_id, ref, color, talla, id_suc, suc, cant, val))
            
            # Crear SKU Wally
            sku_id = f"WAL-{ref}-{color}-{talla}"
            cursor.execute("""
                INSERT OR IGNORE INTO orders_sku (id_sku_wally, referencia_stf, color_stf, talla_stf, estado_homologacion)
                VALUES (?, ?, ?, ?, 'PENDIENTE')
            """, (sku_id, ref, color, talla))

            saved_rows += 1
            total_unid += cant
            if suc:
                sucursales_set.add(suc)
            
        conn.commit()
        conn.close()

        diag_res["success"] = saved_rows > 0
        diag_res["status_code"] = "ADVERTENCIA" if incidencias else "ÉXITO"
        diag_res["status_icon"] = "🟡" if incidencias else "🟢"
        diag_res["total_filas_guardadas"] = saved_rows
        diag_res["total_unidades"] = total_unid
        diag_res["total_sucursales"] = len(sucursales_set)
        diag_res["lista_sucursales"] = sorted(list(sucursales_set))
        diag_res["incidencias_count"] = len(incidencias)
        diag_res["incidencias_list"] = incidencias
        return diag_res

    except Exception as exc:
        diag_res["mensaje_error"] = str(exc)
        return diag_res


def _save_shipment_order(emb_code_or_ped: str, df_or_emb: pd.DataFrame | str, df_detalles: pd.DataFrame | None = None) -> dict:
    """Guarda un nuevo Embarque/Liberación en la base SQLite y genera un resumen de diagnóstico auditado."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    diag_res = {
        "success": False,
        "tipo": "EMBARQUE_LIBERADO",
        "status_code": "ERROR",
        "status_icon": "🔴",
        "titulo": "Cargue de Liberación / Embarque Exitoso",
        "numero_referencia": emb_code_or_ped,
        "coleccion": "MÚLTIPLE",
        "total_filas_excel": 0,
        "total_filas_guardadas": 0,
        "total_unidades": 0,
        "total_sucursales": 0,
        "lista_sucursales": [],
        "incidencias_count": 0,
        "incidencias_list": [],
        "fecha_cargue": now_str,
        "mensaje_error": None
    }
    try:
        if isinstance(df_or_emb, pd.DataFrame):
            emb_code = emb_code_or_ped
            df_input = df_or_emb
        elif df_detalles is not None:
            emb_code = str(df_or_emb)
            df_input = df_detalles
        else:
            diag_res["mensaje_error"] = "Parámetros de embarque no válidos."
            return diag_res

        diag_res["numero_referencia"] = emb_code
        diag_res["total_filas_excel"] = len(df_input) if df_input is not None else 0

        conn = connect()
        cursor = conn.cursor()

        df_norm = _normalize_upload_columns(df_input)
        if df_norm.empty:
            diag_res["mensaje_error"] = "El archivo de embarque no contiene registros válidos."
            conn.close()
            return diag_res

        # Cargar detalles de pedidos para emparejar por (Referencia, Sucursal/idSucursal)
        cursor.execute("""
            SELECT 
                pd.id_pedido,
                p.numero_pedido,
                c.codigo AS coleccion,
                UPPER(TRIM(pd.referencia_stf)) AS ref_clean,
                pd.id_sucursal,
                UPPER(TRIM(pd.sucursal)) AS suc_clean
            FROM orders_pedido_detalle pd
            JOIN orders_pedido p ON pd.id_pedido = p.id
            JOIN orders_coleccion c ON p.id_coleccion = c.id
        """)
        order_details_db = cursor.fetchall()

        map_ref_idsuc: dict[tuple[str, int], int] = {}
        map_ref_sucname: dict[tuple[str, str], int] = {}
        map_col_ref_suc: dict[tuple[str, str, str], int] = {}
        map_ref_to_pid: dict[str, int] = {}
        map_col_to_pid: dict[str, int] = {}

        for p_id, p_num, col_code, ref_clean, id_suc, suc_clean in order_details_db:
            if ref_clean and id_suc is not None:
                map_ref_idsuc[(ref_clean, int(id_suc))] = p_id
            if ref_clean and suc_clean:
                map_ref_sucname[(ref_clean, suc_clean)] = p_id
            if col_code and ref_clean and suc_clean:
                map_col_ref_suc[(str(col_code).strip().lower(), ref_clean, suc_clean)] = p_id
            if ref_clean and ref_clean not in map_ref_to_pid:
                map_ref_to_pid[ref_clean] = p_id
            if col_code and str(col_code).strip().lower() not in map_col_to_pid:
                map_col_to_pid[str(col_code).strip().lower()] = p_id

        emb_cache: dict[int, int] = {}
        inserted_count = 0
        total_unid = 0
        sucursales_set = set()
        incidencias = []

        for idx, r in df_norm.iterrows():
            ref = str(r.get("ReferenciaSTF", r.get("Referencia", ""))).strip()
            ref_upper = ref.upper()
            color = str(r.get("ColorSTF", "UNICO")).strip()
            talla = str(r.get("TallaSTF", "UNICA")).strip()
            suc = str(r.get("Sucursal", "GENERAL")).strip()
            suc_upper = suc.upper()
            id_suc_val = int(r.get("idSucursal")) if pd.notnull(r.get("idSucursal")) and str(r.get("idSucursal")).isdigit() else None
            
            cant_raw = r.get("CantidadPedida", r.get("Cantidad", r.get("Total", 0)))
            try:
                cant_emb = int(float(cant_raw)) if pd.notnull(cant_raw) and str(cant_raw).strip() != "" else 0
            except (ValueError, TypeError):
                cant_emb = 0

            val_raw = r.get("ValorUnitario", 0.0)
            try:
                val = float(val_raw) if pd.notnull(val_raw) and str(val_raw).strip() != "" else 0.0
            except (ValueError, TypeError):
                val = 0.0

            col_val = str(r.get("Coleccion", "")).strip().lower()

            if not ref:
                incidencias.append(f"Fila {idx+2}: Referencia en blanco omitida.")
                continue

            p_id = None
            if col_val and (col_val, ref_upper, suc_upper) in map_col_ref_suc:
                p_id = map_col_ref_suc[(col_val, ref_upper, suc_upper)]
            elif id_suc_val is not None and (ref_upper, id_suc_val) in map_ref_idsuc:
                p_id = map_ref_idsuc[(ref_upper, id_suc_val)]
            elif (ref_upper, suc_upper) in map_ref_sucname:
                p_id = map_ref_sucname[(ref_upper, suc_upper)]
            elif ref_upper in map_ref_to_pid:
                p_id = map_ref_to_pid[ref_upper]
            elif col_val and col_val in map_col_to_pid:
                p_id = map_col_to_pid[col_val]
            elif order_details_db:
                p_id = order_details_db[0][0]

            if not p_id:
                inc_msg = f"Fila {idx+2}: Referencia '{ref}' en '{suc}' sin pedido previo."
                incidencias.append(inc_msg)
                cursor.execute("""
                    INSERT INTO orders_incidencia (tipo_incidencia, severidad, descripcion, estado, fecha_creacion)
                    VALUES ('REFERENCIA_SIN_PEDIDO', '🟡 Advertencia', ?, 'ABIERTA', ?)
                """, (f"Embarque {emb_code}: Referencia '{ref}' en Sucursal '{suc}' sin pedido previo.", now_str))
                continue

            if p_id not in emb_cache:
                hash_str = hashlib.md5(f"{emb_code}_{p_id}_{len(df_norm)}".encode()).hexdigest()
                cursor.execute("""
                    INSERT OR IGNORE INTO orders_embarque (id_pedido, codigo_embarque, fecha_liberacion, estado, hash_archivo, fecha_creacion)
                    VALUES (?, ?, ?, 'EN_TRANSITO', ?, ?)
                """, (p_id, emb_code, now_str[:10], hash_str, now_str))
                
                cursor.execute("SELECT id FROM orders_embarque WHERE id_pedido = ? AND codigo_embarque = ?", (p_id, emb_code))
                emb_row = cursor.fetchone()
                emb_id = emb_row[0] if emb_row else 1
                cursor.execute("DELETE FROM orders_embarque_detalle WHERE id_embarque = ?", (emb_id,))
                emb_cache[p_id] = emb_id

            emb_id = emb_cache[p_id]

            cursor.execute("""
                INSERT INTO orders_embarque_detalle (id_embarque, referencia_stf, color_stf, talla_stf, sucursal, cantidad_embarcada, valor_unitario)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (emb_id, ref, color, talla, suc, cant_emb, val))
            
            inserted_count += 1
            total_unid += cant_emb
            if suc:
                sucursales_set.add(suc)

        conn.commit()
        conn.close()

        diag_res["success"] = inserted_count > 0
        diag_res["status_code"] = "ADVERTENCIA" if incidencias else "ÉXITO"
        diag_res["status_icon"] = "🟡" if incidencias else "🟢"
        diag_res["total_filas_guardadas"] = inserted_count
        diag_res["total_unidades"] = total_unid
        diag_res["total_sucursales"] = len(sucursales_set)
        diag_res["lista_sucursales"] = sorted(list(sucursales_set))
        diag_res["incidencias_count"] = len(incidencias)
        diag_res["incidencias_list"] = incidencias
        return diag_res

    except Exception as exc:
        diag_res["mensaje_error"] = str(exc)
        return diag_res


def render() -> None:
    page_title("Cumplimiento de Pedidos", "Seguimiento de Pedido Inicial, Embarques y Entradas DDP")
    code_footer(*get_code("cumplimiento_coleccion", "report"))

    # Pestañas Principales del Módulo
    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "📊 Cumplimiento por Colección",
        "📥 Carga de Pedidos & Embarques",
        "⚡ Conciliación DDP & Homologación",
        "🔍 Drill-Down SKU & Sucursal",
        "⚠️ Incidencias & Trazabilidad"
    ])

    # ---------------------------------------------------------
    # TAB 1: TABLA CONSOLIDADA POR SUCURSAL CON FILTROS AÑO Y COLECCIÓN (REDISEÑO T-CUL-01)
    # ---------------------------------------------------------
    with tab1:
        all_data = _load_data_from_db()
        if "Anio" not in all_data.columns:
            all_data["Anio"] = 2026

        available_years = sorted(all_data["Anio"].dropna().astype(int).unique().tolist(), reverse=True)
        if not available_years:
            available_years = [2026]

        st.markdown("### 🔎 Filtros de Consulta")
        col_f1, col_f2 = st.columns(2)
        with col_f1:
            sel_year = st.selectbox("📅 Seleccione el Año", available_years, index=0, key="sel_year_cumplimiento_tab1")

        year_filtered = all_data[all_data["Anio"] == sel_year]
        available_collections = sorted(year_filtered["Coleccion"].dropna().unique().tolist())
        if not available_collections:
            available_collections = sorted(all_data["Coleccion"].dropna().unique().tolist())

        with col_f2:
            sel_collection = st.selectbox(
                "📦 Seleccione la Colección",
                available_collections,
                index=0 if available_collections else None,
                key="sel_col_cumplimiento_tab1"
            )

        st.markdown("---")

        # -------------------------------------------------------------
        # REPORTE 1: CONSOLIDADO GENERAL POR COLECCIÓN (Año Seleccionado)
        # -------------------------------------------------------------
        year_data = all_data[all_data["Anio"] == sel_year]
        if not year_data.empty:
            summary_col = year_data.groupby("Coleccion", as_index=False).agg(
                Pedido=("UnidadesPedido", "sum"),
                Liberado=("UnidadesEmbarcadas", "sum"),
                Ingresado=("UnidadesIngresadas", "sum"),
                Transito=("EnTransitoPendiente", "sum")
            )
            summary_col["PendLiberar"] = summary_col.apply(lambda r: max(0, r["Pedido"] - r["Liberado"]), axis=1)
            summary_col["PendIngresar"] = summary_col.apply(lambda r: max(0, r["Pedido"] - r["Ingresado"]), axis=1)

            # Incluir colecciones activas incluso si Pedido == 0
            summary_col = summary_col[
                (summary_col["Pedido"] > 0) | 
                (summary_col["Liberado"] > 0) | 
                (summary_col["Ingresado"] > 0) | 
                (summary_col["Transito"] > 0) |
                (summary_col["PendLiberar"] > 0) |
                (summary_col["PendIngresar"] > 0)
            ].copy()

            if not summary_col.empty:
                summary_col["%CumpLiberado"] = summary_col.apply(
                    lambda r: (min(r["Liberado"], r["Pedido"]) / r["Pedido"] * 100) if r["Pedido"] > 0 else (100.0 if r["Liberado"] > 0 else 0.0),
                    axis=1
                )
                summary_col["%CumpIngresado"] = summary_col.apply(
                    lambda r: (min(r["Ingresado"], r["Pedido"]) / r["Pedido"] * 100) if r["Pedido"] > 0 else (100.0 if r["Ingresado"] > 0 else 0.0),
                    axis=1
                )

                tot_p = summary_col["Pedido"].sum()
                tot_l = summary_col["Liberado"].sum()
                tot_t = summary_col["Transito"].sum()
                tot_i = summary_col["Ingresado"].sum()
                tot_pl = summary_col["PendLiberar"].sum()
                tot_pi = summary_col["PendIngresar"].sum()
                tot_pct_l = (min(tot_l, tot_p) / tot_p * 100) if tot_p > 0 else 0.0
                tot_pct_i = (min(tot_i, tot_p) / tot_p * 100) if tot_p > 0 else 0.0

                table_col_disp = summary_col.copy()
                table_col_disp["%CumpLiberado"] = table_col_disp["%CumpLiberado"].apply(lambda v: f"{v:.1f}%")
                table_col_disp["%CumpIngresado"] = table_col_disp["%CumpIngresado"].apply(lambda v: f"{v:.1f}%")

                tot_col_row = pd.DataFrame([{
                    "Coleccion": "TOTALES",
                    "Pedido": tot_p,
                    "Liberado": tot_l,
                    "Transito": tot_t,
                    "Ingresado": tot_i,
                    "PendLiberar": tot_pl,
                    "PendIngresar": tot_pi,
                    "%CumpLiberado": f"{tot_pct_l:.1f}%",
                    "%CumpIngresado": f"{tot_pct_i:.1f}%"
                }])

                table_col_with_totals = pd.concat([table_col_disp, tot_col_row], ignore_index=True)
                table_col_with_totals = table_col_with_totals[[
                    "Coleccion", "Pedido", "Liberado", "Transito", "Ingresado", "PendLiberar", "PendIngresar", "%CumpLiberado", "%CumpIngresado"
                ]]

                st.markdown(f"#### 📦 Consolidado General por Colección — Año: **{sel_year}**")
                st.markdown(render_tcul01_styled_html(table_col_with_totals), unsafe_allow_html=True)
                st.markdown("---")

        data_filtered = all_data[
            (all_data["Anio"] == sel_year) & 
            (all_data["Coleccion"] == sel_collection)
        ]

        if data_filtered.empty:
            st.info(f"No hay registros de pedido para el año {sel_year} y la colección '{sel_collection}'.")
        else:
            # Agrupar por Sucursal (Liberado es equivalente a UnidadesEmbarcadas)
            summary_branch = data_filtered.groupby("Sucursal", as_index=False).agg(
                Pedido=("UnidadesPedido", "sum"),
                Liberado=("UnidadesEmbarcadas", "sum"),
                Ingresado=("UnidadesIngresadas", "sum"),
                Transito=("EnTransitoPendiente", "sum")
            )
            summary_branch["PendLiberar"] = summary_branch.apply(lambda r: max(0, r["Pedido"] - r["Liberado"]), axis=1)

            # PendIngresar = max(0, Pedido - Ingresado) (unidades pedidas pendientes de ingresar físicamente a la tienda DDP)
            summary_branch["PendIngresar"] = summary_branch.apply(lambda r: max(0, r["Pedido"] - r["Ingresado"]), axis=1)

            # Filtrar sucursales activas
            summary_branch = summary_branch[
                (summary_branch["Pedido"] > 0) | 
                (summary_branch["Liberado"] > 0) | 
                (summary_branch["Ingresado"] > 0) | 
                (summary_branch["Transito"] > 0) |
                (summary_branch["PendLiberar"] > 0) |
                (summary_branch["PendIngresar"] > 0)
            ].copy()

            if summary_branch.empty:
                st.warning(f"No hay sucursales activas con pedido o liberaciones para la colección '{sel_collection}'.")
            else:
                # Calcular porcentajes de cumplimiento exactos (100% si no tenía pedido pero registra liberaciones)
                summary_branch["%CumpLiberado"] = summary_branch.apply(
                    lambda r: (min(r["Liberado"], r["Pedido"]) / r["Pedido"] * 100) if r["Pedido"] > 0 else (100.0 if r["Liberado"] > 0 else 0.0),
                    axis=1
                )
                summary_branch["%CumpIngresado"] = summary_branch.apply(
                    lambda r: (min(r["Ingresado"], r["Pedido"]) / r["Pedido"] * 100) if r["Pedido"] > 0 else (100.0 if r["Ingresado"] > 0 else 0.0),
                    axis=1
                )

                # Calcular Fila de Totales
                tot_pedido = summary_branch["Pedido"].sum()
                tot_liberado = summary_branch["Liberado"].sum()
                tot_transito = summary_branch["Transito"].sum()
                tot_ingresado = summary_branch["Ingresado"].sum()
                tot_pend_liberar = summary_branch["PendLiberar"].sum()
                tot_pend_ingresar = summary_branch["PendIngresar"].sum()
                tot_pct_lib = (min(tot_liberado, tot_pedido) / tot_pedido * 100) if tot_pedido > 0 else 0.0
                tot_pct_ing = (min(tot_ingresado, tot_pedido) / tot_pedido * 100) if tot_pedido > 0 else 0.0

                table_display = summary_branch.copy()
                table_display["%CumpLiberado"] = table_display["%CumpLiberado"].apply(lambda v: f"{v:.1f}%")
                table_display["%CumpIngresado"] = table_display["%CumpIngresado"].apply(lambda v: f"{v:.1f}%")

                totals_row = pd.DataFrame([{
                    "Sucursal": "TOTALES",
                    "Pedido": tot_pedido,
                    "Liberado": tot_liberado,
                    "Transito": tot_transito,
                    "Ingresado": tot_ingresado,
                    "PendLiberar": tot_pend_liberar,
                    "PendIngresar": tot_pend_ingresar,
                    "%CumpLiberado": f"{tot_pct_lib:.1f}%",
                    "%CumpIngresado": f"{tot_pct_ing:.1f}%"
                }])

                table_with_totals = pd.concat([table_display, totals_row], ignore_index=True)
                table_with_totals = table_with_totals[[
                    "Sucursal", "Pedido", "Liberado", "Transito", "Ingresado", "PendLiberar", "PendIngresar", "%CumpLiberado", "%CumpIngresado"
                ]]

                st.markdown(f"#### 📊 Consolidado por Sucursal — Colección: **{sel_collection}** ({sel_year})")
                
                # Renderizado Rediseñado Oficial T-CUL-01
                st.markdown(render_tcul01_styled_html(table_with_totals), unsafe_allow_html=True)
                code_footer(*get_code("cumplimiento_coleccion", "summary_table"))

                st.download_button(
                    "Exportar Consolidado por Sucursal a Excel",
                    dataframe_to_excel_bytes({"Consolidado Sucursal": table_with_totals}),
                    file_name=export_filename(f"cumplimiento_sucursal_{sel_collection}_{sel_year}"),
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )

                # -------------------------------------------------------------
                # REPORTE 3: CONSOLIDADO POR LÍNEA DE PRODUCTO (Colección Seleccionada)
                # -------------------------------------------------------------
                st.markdown("---")
                if "Linea" in data_filtered.columns:
                    summary_linea = data_filtered.groupby("Linea", as_index=False).agg(
                        Pedido=("UnidadesPedido", "sum"),
                        Liberado=("UnidadesEmbarcadas", "sum"),
                        Ingresado=("UnidadesIngresadas", "sum"),
                        Transito=("EnTransitoPendiente", "sum")
                    )
                    summary_linea["PendLiberar"] = summary_linea.apply(lambda r: max(0, r["Pedido"] - r["Liberado"]), axis=1)
                    summary_linea["PendIngresar"] = summary_linea.apply(lambda r: max(0, r["Pedido"] - r["Ingresado"]), axis=1)

                    summary_linea = summary_linea[
                        (summary_linea["Pedido"] > 0) | 
                        (summary_linea["Liberado"] > 0) | 
                        (summary_linea["Ingresado"] > 0) | 
                        (summary_linea["Transito"] > 0) |
                        (summary_linea["PendLiberar"] > 0) |
                        (summary_linea["PendIngresar"] > 0)
                    ].copy()

                    # Ordenar las líneas de mayor a menor unidades pedidas
                    summary_linea = summary_linea.sort_values(by="Pedido", ascending=False).reset_index(drop=True)

                    if not summary_linea.empty:
                        summary_linea["%CumpLiberado"] = summary_linea.apply(
                            lambda r: (min(r["Liberado"], r["Pedido"]) / r["Pedido"] * 100) if r["Pedido"] > 0 else (100.0 if r["Liberado"] > 0 else 0.0),
                            axis=1
                        )
                        summary_linea["%CumpIngresado"] = summary_linea.apply(
                            lambda r: (min(r["Ingresado"], r["Pedido"]) / r["Pedido"] * 100) if r["Pedido"] > 0 else (100.0 if r["Ingresado"] > 0 else 0.0),
                            axis=1
                        )

                        tot_lin_p = summary_linea["Pedido"].sum()
                        tot_lin_l = summary_linea["Liberado"].sum()
                        tot_lin_t = summary_linea["Transito"].sum()
                        tot_lin_i = summary_linea["Ingresado"].sum()
                        tot_lin_pl = summary_linea["PendLiberar"].sum()
                        tot_lin_pi = summary_linea["PendIngresar"].sum()
                        tot_lin_pct_l = (min(tot_lin_l, tot_lin_p) / tot_lin_p * 100) if tot_lin_p > 0 else 0.0
                        tot_lin_pct_i = (min(tot_lin_i, tot_lin_p) / tot_lin_p * 100) if tot_lin_p > 0 else 0.0

                        table_linea_disp = summary_linea.copy()
                        table_linea_disp["%CumpLiberado"] = table_linea_disp["%CumpLiberado"].apply(lambda v: f"{v:.1f}%")
                        table_linea_disp["%CumpIngresado"] = table_linea_disp["%CumpIngresado"].apply(lambda v: f"{v:.1f}%")

                        totals_linea_row = pd.DataFrame([{
                            "Linea": "TOTALES",
                            "Pedido": tot_lin_p,
                            "Liberado": tot_lin_l,
                            "Transito": tot_lin_t,
                            "Ingresado": tot_lin_i,
                            "PendLiberar": tot_lin_pl,
                            "PendIngresar": tot_lin_pi,
                            "%CumpLiberado": f"{tot_lin_pct_l:.1f}%",
                            "%CumpIngresado": f"{tot_lin_pct_i:.1f}%"
                        }])

                        table_linea_with_totals = pd.concat([table_linea_disp, totals_linea_row], ignore_index=True)
                        table_linea_with_totals = table_linea_with_totals[[
                            "Linea", "Pedido", "Liberado", "Transito", "Ingresado", "PendLiberar", "PendIngresar", "%CumpLiberado", "%CumpIngresado"
                        ]]

                        st.markdown(f"#### 👗 Consolidado por Línea de Producto — Colección: **{sel_collection}** ({sel_year})")
                        st.markdown(render_tcul01_styled_html(table_linea_with_totals), unsafe_allow_html=True)
                        code_footer(*get_code("cumplimiento_coleccion", "summary_linea_table"))
                        
                        st.download_button(
                            "Exportar Consolidado por Línea a Excel",
                            dataframe_to_excel_bytes({"Consolidado Por Linea": table_linea_with_totals}),
                            file_name=export_filename(f"cumplimiento_linea_{sel_collection}_{sel_year}"),
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                        )

    # ---------------------------------------------------------
    # TAB 2: CARGA E IMPORTACIÓN EXCEL CON ESTRUCTURA SOLICITADA
    # ---------------------------------------------------------
    with tab2:
        section_title("Carga de Archivos de Pedido e Liberaciones")
        
        st.markdown(
            """
            <div style="background: #f0fdf4; border: 1px solid #bbf7d0; border-left: 5px solid #16a34a; border-radius: 10px; padding: 15px; margin-bottom: 20px;">
                <h4 style="margin: 0 0 8px 0; color: #15803d; font-size: 15px; font-weight: 800;">📋 Estructura Oficial de Campos para Cargue de Pedido de Colección</h4>
                <p style="margin: 0 0 10px 0; color: #166534; font-size: 13px;">El archivo Excel debe contener exactamente la siguiente cabecera de columnas:</p>
                <div style="overflow-x: auto;">
                    <table style="width: 100%; border-collapse: collapse; background: white; font-size: 12px; border: 1px solid #cbd5e1;">
                        <thead>
                            <tr style="background: #bae6fd; color: #0369a1; text-align: left; font-weight: bold;">
                                <th style="padding: 6px 10px; border: 1px solid #cbd5e1;">IdAgrupadorColeccion</th>
                                <th style="padding: 6px 10px; border: 1px solid #cbd5e1;">Coleccion</th>
                                <th style="padding: 6px 10px; border: 1px solid #cbd5e1;">idSucursal</th>
                                <th style="padding: 6px 10px; border: 1px solid #cbd5e1;">Sucursal</th>
                                <th style="padding: 6px 10px; border: 1px solid #cbd5e1;">Referencia</th>
                                <th style="padding: 6px 10px; border: 1px solid #cbd5e1;">Total</th>
                            </tr>
                        </thead>
                        <tbody>
                            <tr>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1; font-weight: bold;">86</td>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1; font-weight: bold;">COL 26-03</td>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1;">2</td>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1; font-weight: bold;">OAKLAND</td>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1;">S0134A</td>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1; text-align: right;">10</td>
                            </tr>
                            <tr>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1; font-weight: bold;">86</td>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1; font-weight: bold;">COL 26-03</td>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1;">2</td>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1; font-weight: bold;">OAKLAND</td>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1;">S0135A</td>
                                <td style="padding: 5px 10px; border: 1px solid #cbd5e1; text-align: right;">10</td>
                            </tr>
                        </tbody>
                    </table>
                </div>
            </div>
            """,
            unsafe_allow_html=True
        )

        st.download_button(
            "📥 Descargar Plantilla Excel Oficial (Estructura Solicitada)",
            _generate_official_template_bytes(),
            file_name=export_filename("plantilla_cargue_pedido_coleccion"),
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        st.markdown("<br>", unsafe_allow_html=True)

        col_a, col_b = st.columns(2)
        
        with col_a:
            st.markdown("#### 1. Cargar Pedido de Colección (Excel)")
            ped_gen_key = "up_pedido_tab2_gen"
            ped_gen = int(st.session_state.get(ped_gen_key, 0))
            uploaded_pedido = st.file_uploader("Seleccionar Excel de Pedido de Colección (.xlsx / .xls)", type=["xlsx", "xls"], key=f"up_pedido_{ped_gen}")
            
            if uploaded_pedido is not None:
                try:
                    xl_ped = pd.ExcelFile(uploaded_pedido)
                    sheet_ped = xl_ped.sheet_names[0]
                    if len(xl_ped.sheet_names) > 1:
                        sheet_ped = st.selectbox("Hoja de Excel (Pedido)", xl_ped.sheet_names, index=0, key=f"sel_sheet_ped_tab2_{ped_gen}")
                    raw_df = xl_ped.parse(sheet_ped)
                    val_ped = validate_upload_excel(raw_df, is_shipment=False)
                    norm_df = val_ped["df_normalized"]

                    extracted_col, extracted_agrupador = _extract_order_header_defaults(norm_df)
                    
                    c_code = st.text_input("Colección Detectada", value=extracted_col, key=f"c_code_input_file_{ped_gen}")
                    agrupador_id = st.number_input("IdAgrupadorColeccion", value=extracted_agrupador, step=1, key=f"agrupador_id_input_{ped_gen}")
                    p_num = st.text_input("Número de Pedido", value=f"PED-{c_code.replace(' ', '')}-{agrupador_id}", key=f"p_num_input_file_{ped_gen}")
                    prov = st.selectbox("Proveedor", ["STF GROUP S.A.", "OTRO PROVEEDOR"], key=f"prov_select_{ped_gen}")
                    
                    if not norm_df.empty:
                        st.markdown("**Vista previa de los datos detectados:**")
                        st.dataframe(norm_df.head(10), use_container_width=True)

                    if render_pre_upload_validation_summary(val_ped, confirm_key="btn_confirm_ped_tab2", cancel_key="btn_cancel_ped_tab2", uploader_gen_key=ped_gen_key):
                        diag_res = _save_initial_order(c_code, p_num, prov, norm_df, id_agrupador=agrupador_id)
                        st.session_state["last_upload_diagnostic"] = diag_res
                        if diag_res.get("success"):
                            st.session_state[ped_gen_key] = ped_gen + 1
                            st.success(f"¡Pedido Inicial {p_num} guardado exitosamente!")
                            st.rerun()

                except Exception as exc:
                    st.error(f"Error al procesar la plantilla Excel: {exc}")
            else:
                st.info("💡 Suba un archivo Excel que contenga las columnas: `IdAgrupadorColeccion`, `Coleccion`, `idSucursal`, `Sucursal`, `Referencia`, `Total`.")

        with col_b:
            st.markdown("#### 2. Cargar Liberación / Embarque (Excel Multi-Colección & Tienda)")
            st.info("💡 Un archivo de embarque puede contener mercancía de múltiples colecciones y tiendas. Campos requeridos: `Referencia`, `Sucursal`, `Total` (o `Cantidad`).")

            emb_gen_key = "up_embarque_tab2_gen"
            emb_gen = int(st.session_state.get(emb_gen_key, 0))
            emb_code = st.text_input("Código de Embarque / Liberación", value=f"EMB-{datetime.now().strftime('%Y%m%d-%H%M')}", key=f"emb_code_input_tab2_{emb_gen}")
            uploaded_embarque = st.file_uploader("Seleccionar Excel de Embarque / Liberación (.xlsx / .xls)", type=["xlsx", "xls"], key=f"up_embarque_tab2_{emb_gen}")
            
            if uploaded_embarque is not None:
                try:
                    xl_emb = pd.ExcelFile(uploaded_embarque)
                    sheet_emb = xl_emb.sheet_names[0]
                    if len(xl_emb.sheet_names) > 1:
                        sheet_emb = st.selectbox("Hoja de Excel (Embarque)", xl_emb.sheet_names, index=0, key=f"sel_sheet_emb_tab2_{emb_gen}")
                    df_emb_raw = xl_emb.parse(sheet_emb)
                    val_emb = validate_upload_excel(df_emb_raw, is_shipment=True)

                    if not val_emb["df_normalized"].empty:
                        st.markdown("**Vista previa de los datos detectados:**")
                        st.dataframe(val_emb["df_normalized"].head(10), use_container_width=True)

                    if render_pre_upload_validation_summary(val_emb, confirm_key="btn_confirm_emb_tab2", cancel_key="btn_cancel_emb_tab2", uploader_gen_key=emb_gen_key):
                        diag_res = _save_shipment_order(emb_code, val_emb["df_normalized"])
                        st.session_state["last_upload_diagnostic"] = diag_res
                        if diag_res.get("success"):
                            st.session_state[emb_gen_key] = emb_gen + 1
                            st.success(f"¡Embarque/Liberación '{emb_code}' procesado exitosamente!")
                            st.rerun()

                except Exception as exc:
                    st.error(f"Error al procesar el archivo de embarque: {exc}")
            else:
                st.info("💡 Las unidades liberadas se emparejan automáticamente por Referencia y Tienda contra todos los pedidos activos del sistema.")

        # Renderizar Resumen de Diagnóstico Post-Cargue si existe
        if "last_upload_diagnostic" in st.session_state and st.session_state["last_upload_diagnostic"]:
            render_upload_diagnostic_summary(st.session_state["last_upload_diagnostic"])

    # ---------------------------------------------------------
    # TAB 3: CONCILIACIÓN DDP & HOMOLOGACIÓN (DATOS REALES)
    # ---------------------------------------------------------
    with tab3:
        section_title("Motor de Conciliación DDP & Homologación de SKU")
        st.markdown("El motor de conciliación compara automáticamente las unidades de pedidos y liberaciones contra las entradas reales DDP registradas en `WallyBD` (`dbo.VwEntradasInventario`).")

        ddp_base = all_data.copy() if "all_data" in locals() and not all_data.empty else pd.DataFrame()
        if not ddp_base.empty:
            ped_col = "UnidadesPedido" if "UnidadesPedido" in ddp_base.columns else ("CantidadPedida" if "CantidadPedida" in ddp_base.columns else None)
            emb_col = "UnidadesEmbarcadas" if "UnidadesEmbarcadas" in ddp_base.columns else None
            ing_col = "UnidadesIngresadas" if "UnidadesIngresadas" in ddp_base.columns else None
            if ped_col and emb_col and ing_col:
                sku_conc = (
                    ddp_base.groupby(["Coleccion", "Sucursal", "ReferenciaSTF"], as_index=False)
                    .agg(
                        UnidadesPedidas=(ped_col, "sum"),
                        UnidadesEmbarcadas=(emb_col, "sum"),
                        UnidadesIngresadasDDP=(ing_col, "sum"),
                    )
                )
            else:
                sku_conc = pd.DataFrame()
        else:
            sku_conc = pd.DataFrame()

        if not sku_conc.empty:
            total_skus = len(sku_conc)
            conciliados = int((sku_conc["UnidadesIngresadasDDP"] > 0).sum())
            pendientes = total_skus - conciliados
            total_ddp_units = int(sku_conc["UnidadesIngresadasDDP"].sum())
            pct_conc = (conciliados / total_skus * 100.0) if total_skus else 0.0
            pct_pend = (pendientes / total_skus * 100.0) if total_skus else 0.0
            sku_conc["Estado"] = sku_conc.apply(
                lambda r: "🟢 CONCILIADO DDP"
                if r["UnidadesIngresadasDDP"] >= r["UnidadesPedidas"] and r["UnidadesPedidas"] > 0
                else ("🟡 PARCIAL DDP" if r["UnidadesIngresadasDDP"] > 0 else "⚪ SIN ENTRADA DDP"),
                axis=1,
            )
        else:
            conciliados = pendientes = total_ddp_units = 0
            pct_conc = pct_pend = 0.0

        conc_cols = st.columns(3)
        with conc_cols[0]:
            metric_card("SKUs con Entrada DDP", f"{number(conciliados)} ({pct_conc:.1f}%)")
        with conc_cols[1]:
            metric_card("SKUs Pendientes DDP", f"{number(pendientes)} ({pct_pend:.1f}%)")
        with conc_cols[2]:
            metric_card("Unidades Ingresadas DDP", f"{number(total_ddp_units)} Unid.")

        if "last_ddp_reconcile_msg" in st.session_state:
            st.success(st.session_state.pop("last_ddp_reconcile_msg"))

        st.markdown("<br>", unsafe_allow_html=True)
        if st.button("⚡ Ejecutar Conciliación Automática DDP", type="primary", key="btn_exec_ddp_reconcile"):
            db.clear_query_cache()
            st.session_state["last_ddp_reconcile_msg"] = (
                f"Conciliación DDP actualizada contra WallyBD: {number(conciliados)} referencias con entrada "
                f"({number(total_ddp_units)} unidades DDP conciliadas)."
            )
            st.rerun()

        section_title("Detalle de Conciliación por Referencia y Sucursal (Wally ↔ WallyBD DDP)")
        if not sku_conc.empty:
            display_table(
                sku_conc.sort_values(by=["UnidadesIngresadasDDP", "UnidadesPedidas"], ascending=[False, False]),
                height=340,
            )
        else:
            st.info("No hay pedidos cargados para el filtro seleccionado.")

    # ---------------------------------------------------------
    # TAB 4: DRILL-DOWN SKU & SUCURSAL
    # ---------------------------------------------------------
    with tab4:
        section_title("Drill-Down: Colección → Pedido → Sucursal → Referencia → Talla")
        
        all_data_for_dd = all_data if 'all_data' in locals() and not all_data.empty else _get_mock_orders_data()
        filtered_data = filter_dataframe(all_data_for_dd, "filter_cumplimiento_sku", ["Coleccion", "Sucursal", "NumeroPedido"])
        
        cols_to_show = ["Coleccion", "NumeroPedido", "idSucursal", "Sucursal", "ReferenciaSTF", "UnidadesPedido", "UnidadesEmbarcadas", "UnidadesIngresadas", "PendienteLiberar", "EnTransitoPendiente", "EstadoFulfillment"]
        existing_cols = [c for c in cols_to_show if c in filtered_data.columns]
        
        detail_table = filtered_data[existing_cols].rename(columns={
            "NumeroPedido": "Pedido #",
            "idSucursal": "idSucursal",
            "ReferenciaSTF": "Referencia",
            "UnidadesPedido": "Pedido (Total)",
            "UnidadesEmbarcadas": "Liberado",
            "UnidadesIngresadas": "Ingresado DDP",
            "PendienteLiberar": "Pend. Liberar",
            "EnTransitoPendiente": "En Tránsito",
            "EstadoFulfillment": "Estatus"
        })
        
        display_table(detail_table, height=450)

    # ---------------------------------------------------------
    # TAB 5: INCIDENCIAS & TRAZABILIDAD AUDITADA
    # ---------------------------------------------------------
    with tab5:
        section_title("Log de Incidencias & Auditoría de Archivos")
        
        df_incidencias = pd.DataFrame([
            {"ID": 101, "Pedido": "PED-COL-86", "Embarque": "E01-26", "Tipo Incidencia": "FALTANTE_RECIBIDO", "Severidad": "🔴 Crítica", "Descripción": "Entrada DDP presenta 2 unidades menos que la liberación para S0175B.", "Estado": "ABIERTA", "Fecha": "2026-08-10"},
            {"ID": 102, "Pedido": "PED-COL-87", "Embarque": "E02-26", "Tipo Incidencia": "SOBREEMBARQUE", "Severidad": "🟡 Advertencia", "Descripción": "Liberación incluye 5 unidades sobre el pedido inicial.", "Estado": "EN REVISIÓN", "Fecha": "2026-08-11"},
            {"ID": 103, "Pedido": "PED-COL-88", "Embarque": "E03-26", "Tipo Incidencia": "EMBARQUE_SIN_DDP", "Severidad": "🟡 Advertencia", "Descripción": "Embarque en tránsito con más de 15 días sin recepción DDP.", "Estado": "ABIERTA", "Fecha": "2026-08-12"},
        ])
        
        display_table(df_incidencias, height=320)
