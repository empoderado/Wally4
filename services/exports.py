from __future__ import annotations

import io
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st

from services.paths import APP_DIR


LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)


def _configure_logger() -> None:
    if LOGGER.handlers:
        return
    try:
        log_dir = APP_DIR / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            log_dir / "exports.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
    except Exception:
        handler = logging.NullHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    LOGGER.addHandler(handler)


def _safe_sheet_name(sheet_name: Any, fallback_index: int) -> str:
    text = str(sheet_name or f"Datos {fallback_index}").strip() or f"Datos {fallback_index}"
    for char in (":", "\\", "/", "?", "*", "[", "]"):
        text = text.replace(char, "-")
    return text[:31] or f"Datos {fallback_index}"


def _normalize_dataframe(sheet_name: str, value: Any) -> pd.DataFrame:
    if isinstance(value, pd.DataFrame):
        df = value.copy()
    elif isinstance(value, pd.Series):
        LOGGER.warning("Excel export sheet '%s' received a Series; converting to DataFrame.", sheet_name)
        df = value.to_frame()
    elif value is None:
        LOGGER.warning("Excel export sheet '%s' received None; exporting an empty sheet.", sheet_name)
        df = pd.DataFrame()
    elif isinstance(value, (str, bytes, int, float, bool)):
        LOGGER.warning("Excel export sheet '%s' received scalar %r; wrapping in a DataFrame.", sheet_name, value)
        df = pd.DataFrame({"Valor": [value]})
    else:
        try:
            df = pd.DataFrame(value)
            LOGGER.warning("Excel export sheet '%s' received %s; converted to DataFrame.", sheet_name, type(value).__name__)
        except Exception:
            LOGGER.exception("Excel export sheet '%s' has invalid structure; exporting an error sheet.", sheet_name)
            df = pd.DataFrame({"Error": [f"Estructura invalida para exportar: {type(value).__name__}"]})

    if not isinstance(df.columns, pd.Index):
        LOGGER.warning("Excel export sheet '%s' has invalid columns object %r; resetting columns.", sheet_name, df.columns)
        df.columns = pd.RangeIndex(start=0, stop=len(df.columns), step=1)

    if df.columns.has_duplicates:
        LOGGER.warning("Excel export sheet '%s' has duplicate columns; making names unique.", sheet_name)
        df.columns = _unique_columns(df.columns)

    return df


def _unique_columns(columns: pd.Index) -> list[str]:
    seen: dict[str, int] = {}
    unique: list[str] = []
    for column in columns:
        base = str(column) if str(column).strip() else "Columna"
        count = seen.get(base, 0)
        seen[base] = count + 1
        unique.append(base if count == 0 else f"{base}_{count + 1}")
    return unique


def _safe_column_values(df: pd.DataFrame, column: Any, sheet_name: str) -> list[Any]:
    if column not in df.columns:
        LOGGER.warning("Excel export sheet '%s' missing column %r while sizing; using header only.", sheet_name, column)
        return []
    try:
        values = df.loc[:, column]
    except Exception:
        LOGGER.exception("Excel export sheet '%s' could not read column %r while sizing.", sheet_name, column)
        return []
    if isinstance(values, pd.DataFrame):
        LOGGER.warning("Excel export sheet '%s' column %r resolved to DataFrame; flattening values.", sheet_name, column)
        flattened = ["" if pd.isna(item) else str(item) for item in values.head(200).to_numpy().ravel().tolist()]
        return flattened
    if not isinstance(values, pd.Series):
        LOGGER.warning("Excel export sheet '%s' column %r resolved to scalar %r; wrapping value.", sheet_name, column, values)
        return [values]
    try:
        return ["" if pd.isna(item) else item for item in values.head(200).tolist()]
    except Exception:
        LOGGER.exception("Excel export sheet '%s' could not iterate values for column %r.", sheet_name, column)
        return []


def _column_width(df: pd.DataFrame, column: Any, sheet_name: str) -> int:
    lengths = [len(str(column))]
    for item in _safe_column_values(df, column, sheet_name):
        try:
            lengths.append(len(str(item)))
        except Exception:
            LOGGER.exception("Excel export sheet '%s' failed converting value in column %r.", sheet_name, column)
    return max(10, min(34, max(lengths or [10]) + 2))


@st.cache_data(ttl=300, max_entries=32, show_spinner=False)
def dataframe_to_excel_bytes(sheets: dict[str, Any] | Any) -> bytes:
    _configure_logger()
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        if not isinstance(sheets, dict):
            LOGGER.warning("Excel export received non-dict sheets object %s; wrapping it.", type(sheets).__name__)
            sheets = {"Datos": sheets}
        if not sheets:
            LOGGER.warning("Excel export received no sheets; exporting an empty sheet.")
            sheets = {"Datos": pd.DataFrame()}
        used_names: set[str] = set()
        for index, (sheet_name, sheet_value) in enumerate(sheets.items(), start=1):
            safe_name = _safe_sheet_name(sheet_name, index)
            while safe_name in used_names:
                suffix = f"_{index}"
                safe_name = f"{safe_name[:31 - len(suffix)]}{suffix}"
            used_names.add(safe_name)
            df = _normalize_dataframe(safe_name, sheet_value)
            df.to_excel(writer, index=False, sheet_name=safe_name)
            workbook = writer.book
            worksheet = writer.sheets[safe_name]
            header_fmt = workbook.add_format({"bold": True, "bg_color": "#17365D", "font_color": "#FFFFFF"})
            for col_num, column in enumerate(df.columns.tolist()):
                worksheet.write(0, col_num, str(column), header_fmt)
                width = _column_width(df, column, safe_name)
                worksheet.set_column(col_num, col_num, width)
            worksheet.freeze_panes(1, 0)
            if len(df.columns) > 0:
                worksheet.autofilter(0, 0, max(len(df), 1), len(df.columns) - 1)
    return output.getvalue()


def export_filename(prefix: str, extension: str = "xlsx") -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_{stamp}.{extension}"


def export_toma_fisica_excel(id_sesion: str, modo: str = "ACUMULADO") -> bytes:
    """Exporta el reporte completo de Toma Física a un archivo Excel estructurado."""
    from services import toma_fisica

    header = toma_fisica.get_session_header(id_sesion) or {}
    df_comp, metricas = toma_fisica.calculate_inventory_comparison(id_sesion, modo=modo)
    df_scans = toma_fisica.get_session_scans(id_sesion)

    df_totales_estado = toma_fisica.get_totals_by_state(df_comp)

    df_encabezado = pd.DataFrame([
        {"Campo": "ID Sesión", "Valor": id_sesion},
        {"Campo": "Sucursal", "Valor": header.get("sucursal", "")},
        {"Campo": "Tipo / Alcance", "Valor": header.get("tipo_inventario", "COMPLETA")},
        {"Campo": "Auditor Principal", "Valor": header.get("auditor_principal", "")},
        {"Campo": "Testigo Auditoría", "Valor": header.get("testigo", "")},
        {"Campo": "Fecha Auditoría", "Valor": header.get("fecha_auditoria", "")},
        {"Campo": "Hora Inicio", "Valor": header.get("hora_inicio", "")},
        {"Campo": "Hora Cierre", "Valor": header.get("hora_cierre", "En proceso")},
        {"Campo": "Estado Sesión", "Valor": header.get("estado", "")},
        {"Campo": "Modo de Reporte", "Valor": modo},
        {"Campo": "Dispositivos Participantes", "Valor": metricas.get("total_dispositivos", 1)},
        {"Campo": "Total Físico Escaneado", "Valor": metricas.get("total_fisico", 0)},
        {"Campo": "Total Teórico Sistema", "Valor": metricas.get("total_teorico", 0)},
        {"Campo": "Total Unidades Sobrantes", "Valor": metricas.get("total_sobrantes", 0)},
        {"Campo": "Total Unidades Faltantes", "Valor": metricas.get("total_faltantes", 0)},
        {"Campo": "Exactitud (%)", "Valor": f"{metricas.get('exactitud_pct', 0.0):.2f}%"},
    ])

    df_comp_copy = df_comp.copy()
    if "ExistenciaSistema" in df_comp_copy.columns and "ExistenciaTeorica" in df_comp_copy.columns:
        df_comp_copy.drop(columns=["ExistenciaTeorica"], inplace=True)

    rename_dict = {
        "Referencia": "Referencia",
        "Color": "Color",
        "Talla": "Talla",
        "CodBarras": "Código de Barra Escaneado",
        "ExistenciaSistema": "Existencia Sistema",
        "ExistenciaTeorica": "Existencia Sistema",
        "ConteoFisico": "Conteo Físico",
        "Diferencia": "Diferencia",
        "EstadoItem": "Estado",
    }
    df_comp_excel = df_comp_copy.rename(columns=rename_dict)
    if "Código de Barra Escaneado" in df_comp_excel.columns:
        df_comp_excel["Código de Barra Escaneado"] = df_comp_excel["Código de Barra Escaneado"].astype(str).str.replace(r"\.0$", "", regex=True)

    # Añadir fila de TOTALES al final de la hoja comparativa
    if not df_comp_excel.empty:
        tot_row = {col: "" for col in df_comp_excel.columns}
        tot_row["Referencia"] = "TOTALES"
        if "Existencia Sistema" in df_comp_excel.columns:
            tot_row["Existencia Sistema"] = df_comp_excel["Existencia Sistema"].sum()
        if "Conteo Físico" in df_comp_excel.columns:
            tot_row["Conteo Físico"] = df_comp_excel["Conteo Físico"].sum()
        if "Diferencia" in df_comp_excel.columns:
            tot_row["Diferencia"] = df_comp_excel["Diferencia"].sum()
        df_comp_excel = pd.concat([df_comp_excel, pd.DataFrame([tot_row])], ignore_index=True)

    return dataframe_to_excel_bytes({
        "Resumen": df_encabezado,
        "Totales por Estado": df_totales_estado,
        "Comparativo Inventario": df_comp_excel,
        "Bitacora Escaneos": df_scans,
    })


def export_toma_fisica_pdf(id_sesion: str, modo: str = "ACUMULADO") -> bytes:
    """Genera un archivo PDF con el informe completo de la Toma Física de Inventario."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from services import toma_fisica

    header = toma_fisica.get_session_header(id_sesion) or {}
    df_comp, metricas = toma_fisica.calculate_inventory_comparison(id_sesion, modo=modo)
    df_tot_estado = toma_fisica.get_totals_by_state(df_comp)

    output = io.BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=landscape(letter),
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
    )
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        'DocTitleTF',
        parent=styles['Heading1'],
        fontSize=15,
        textColor=colors.HexColor('#17365D'),
        spaceAfter=6,
    )
    subtitle_style = ParagraphStyle(
        'DocSubTitleTF',
        parent=styles['Heading2'],
        fontSize=11,
        textColor=colors.HexColor('#475569'),
        spaceAfter=10,
    )
    header_key_style = ParagraphStyle('HKey', fontName='Helvetica-Bold', fontSize=8, textColor=colors.HexColor('#1E293B'))
    header_val_style = ParagraphStyle('HVal', fontName='Helvetica', fontSize=8, textColor=colors.HexColor('#334155'))
    cell_style = ParagraphStyle('CellTF', fontName='Helvetica', fontSize=7, leading=9, wordWrap='CJK')
    cell_bold = ParagraphStyle('CellTFB', fontName='Helvetica-Bold', fontSize=7, leading=9, wordWrap='CJK')
    h_cell_style = ParagraphStyle('HCellTF', fontName='Helvetica-Bold', fontSize=7, leading=9, textColor=colors.white, wordWrap='CJK')

    elements = []
    elements.append(Paragraph("<b>WALLY4 - REPORTE GENERAL DE TOMA FÍSICA DE INVENTARIO</b>", title_style))
    elements.append(Paragraph(f"ID Auditoría: <b>{id_sesion}</b> | Sucursal: <b>{header.get('sucursal', '')}</b> | Tipo: <b>{header.get('tipo_inventario', 'COMPLETA')}</b> | Modo: <b>{modo}</b>", subtitle_style))

    meta_table_data = [
        [
            Paragraph("Auditor Principal:", header_key_style), Paragraph(str(header.get("auditor_principal", "")), header_val_style),
            Paragraph("Testigo Auditoría:", header_key_style), Paragraph(str(header.get("testigo", "")), header_val_style),
        ],
        [
            Paragraph("Fecha Auditoría:", header_key_style), Paragraph(str(header.get("fecha_auditoria", "")), header_val_style),
            Paragraph("Hora Inicio / Cierre:", header_key_style), Paragraph(f"{header.get('hora_inicio', '')} - {header.get('hora_cierre', 'En proceso')}", header_val_style),
        ],
        [
            Paragraph("Estado:", header_key_style), Paragraph(str(header.get("estado", "")), header_val_style),
            Paragraph("Alcance / Tipo:", header_key_style), Paragraph(str(header.get("tipo_inventario", "COMPLETA")), header_val_style),
        ],
    ]
    t_meta = Table(meta_table_data, colWidths=[3.5 * cm, 8.5 * cm, 3.5 * cm, 8.5 * cm])
    t_meta.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor('#E2E8F0')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('PADDING', (0, 0), (-1, -1), 4),
    ]))
    elements.append(t_meta)
    elements.append(Spacer(1, 10))

    elements.append(Paragraph(f"<b>Detalle Comparativo de Inventario ({modo})</b>", subtitle_style))

    table_rows = [[
        Paragraph("Referencia", h_cell_style),
        Paragraph("Color", h_cell_style),
        Paragraph("Talla", h_cell_style),
        Paragraph("Cód. Barras Escaneado", h_cell_style),
        Paragraph("Existencia Sistema", h_cell_style),
        Paragraph("Conteo Físico", h_cell_style),
        Paragraph("Diferencia", h_cell_style),
        Paragraph("Estado", h_cell_style),
    ]]
    for _, r in df_comp.iterrows():
        exist_sys = r.get("ExistenciaSistema", r.get("ExistenciaTeorica", 0))
        cb_raw = str(r.get("CodBarras", "")).strip()
        if cb_raw.endswith(".0"):
            cb_raw = cb_raw[:-2]
        table_rows.append([
            Paragraph(str(r.get("Referencia", "")), cell_style),
            Paragraph(str(r.get("Color", "")), cell_style),
            Paragraph(str(r.get("Talla", "")), cell_style),
            Paragraph(cb_raw, cell_style),
            Paragraph(str(exist_sys), cell_style),
            Paragraph(str(r.get("ConteoFisico", 0)), cell_style),
            Paragraph(str(r.get("Diferencia", 0)), cell_bold),
            Paragraph(str(r.get("EstadoItem", "")), cell_bold),
        ])

    # Fila de TOTALES de columnas al final de la tabla comparativa
    tot_sys = int(df_comp["ExistenciaSistema"].sum()) if "ExistenciaSistema" in df_comp.columns else int(df_comp["ExistenciaTeorica"].sum()) if "ExistenciaTeorica" in df_comp.columns else 0
    tot_fis = int(df_comp["ConteoFisico"].sum()) if "ConteoFisico" in df_comp.columns else 0
    tot_dif = int(df_comp["Diferencia"].sum()) if "Diferencia" in df_comp.columns else 0

    table_rows.append([
        Paragraph("<b>TOTALES</b>", cell_bold),
        Paragraph("", cell_bold),
        Paragraph("", cell_bold),
        Paragraph("", cell_bold),
        Paragraph(f"<b>{tot_sys:,}</b>", cell_bold),
        Paragraph(f"<b>{tot_fis:,}</b>", cell_bold),
        Paragraph(f"<b>{tot_dif:,}</b>", cell_bold),
        Paragraph("", cell_bold),
    ])

    t_detail = Table(table_rows, colWidths=[4.2 * cm, 3.0 * cm, 1.8 * cm, 4.5 * cm, 2.8 * cm, 2.5 * cm, 2.5 * cm, 3.2 * cm], repeatRows=1)
    t_detail.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0F172A')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#E2E8F0')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
        ('PADDING', (0, 0), (-1, -1), 3),
    ]))
    elements.append(t_detail)
    elements.append(Spacer(1, 15))

    # RESULTADOS GLOBALES DE INVENTARIO FÍSICO (Tras el detalle T-AUD-03)
    elements.append(Paragraph("<b>Resultados Globales de Inventario Físico</b>", subtitle_style))
    kpi_data = [
        ["Métrica Global de Inventario", "Valor"],
        ["Total Unidades Físicas Escaneadas", f"{metricas.get('total_fisico', 0):,}"],
        ["Total Unidades Teóricas (Sistema)", f"{metricas.get('total_teorico', 0):,}"],
        ["Total Unidades Sobrantes", f"{metricas.get('total_sobrantes', 0):,}"],
        ["Total Unidades Faltantes", f"{metricas.get('total_faltantes', 0):,}"],
        ["Porcentaje Exactitud (%)", f"{metricas.get('exactitud_pct', 0.0):.2f}%"],
    ]
    t_kpi = Table(kpi_data, colWidths=[14 * cm, 10 * cm])
    t_kpi.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#17365D')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('PADDING', (0, 0), (-1, -1), 4),
    ]))
    elements.append(t_kpi)
    elements.append(Spacer(1, 15))

    # TABLA DE TOTALES POR ESTADO AL FINAL DEL REPORTE
    elements.append(Paragraph("<b>Tabla de Totales por Estado de Inventario</b>", subtitle_style))
    rows_estado = [["Estado", "Cantidad de Ítems", "Existencia Sistema", "Conteo Físico", "Diferencia"]]
    for _, r in df_tot_estado.iterrows():
        is_total = (r["Estado"] == "TOTAL GLOBAL")
        style_u = cell_bold if is_total else cell_style
        rows_estado.append([
            Paragraph(f"<b>{r['Estado']}</b>" if is_total else str(r['Estado']), style_u),
            Paragraph(f"{r['CantidadItems']:,}", style_u),
            Paragraph(f"{r['ExistenciaSistema']:,}", style_u),
            Paragraph(f"{r['ConteoFisico']:,}", style_u),
            Paragraph(f"{r['Diferencia']:,}", style_u),
        ])

    t_estado = Table(rows_estado, colWidths=[6 * cm, 4.5 * cm, 4.5 * cm, 4.5 * cm, 4.5 * cm])
    t_estado.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E293B')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#E2E8F0')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('PADDING', (0, 0), (-1, -1), 4),
    ]))
    elements.append(t_estado)
    elements.append(Spacer(1, 15))

    sig_data = [
        ["_______________________________________", "_______________________________________"],
        [f"Auditor: {header.get('auditor_principal', '')}", f"Testigo: {header.get('testigo', '')}"],
    ]
    t_sig = Table(sig_data, colWidths=[12 * cm, 12 * cm])
    t_sig.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 1), (-1, 1), 'Helvetica-Bold'),
        ('PADDING', (0, 0), (-1, -1), 6),
    ]))
    elements.append(KeepTogether(t_sig))

    doc.build(elements)
    return output.getvalue()


def export_documentos_ajuste_excel(id_sesion: str) -> bytes:
    """Exporta el reporte de Documentos de Ajuste (Faltantes y Sobrantes) a Excel."""
    from services import toma_fisica

    doc_sobrantes, doc_faltantes = toma_fisica.generate_adjustment_documents(id_sesion)
    header = toma_fisica.get_session_header(id_sesion) or {}

    resumen_df = pd.DataFrame([
        {"Métrica": "ID Sesión Auditoría", "Detalle": id_sesion},
        {"Métrica": "Sucursal", "Detalle": header.get("sucursal", "")},
        {"Métrica": "Auditor Principal", "Detalle": header.get("auditor_principal", "")},
        {"Métrica": "Testigo", "Detalle": header.get("testigo", "")},
        {"Métrica": "Fecha", "Detalle": header.get("fecha_auditoria", "")},
        {"Métrica": "Total Ítems Entrada Ajuste (Sobrantes)", "Detalle": len(doc_sobrantes)},
        {"Métrica": "Total Unidades Entrada Ajuste (Sobrantes)", "Detalle": int(doc_sobrantes["CantidadAjuste"].sum()) if not doc_sobrantes.empty else 0},
        {"Métrica": "Total Ítems Salida Ajuste (Faltantes)", "Detalle": len(doc_faltantes)},
        {"Métrica": "Total Unidades Salida Ajuste (Faltantes)", "Detalle": int(doc_faltantes["CantidadAjuste"].sum()) if not doc_faltantes.empty else 0},
    ])

    return dataframe_to_excel_bytes({
        "Resumen Ajustes": resumen_df,
        "Entrada Ajuste Sobrantes": doc_sobrantes,
        "Salida Ajuste Faltantes": doc_faltantes,
    })


def export_documentos_ajuste_pdf(id_sesion: str) -> bytes:
    """Genera el PDF con el detalle de Documentos de Ajuste (Afectación por Faltante o Sobrante)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from services import toma_fisica

    header = toma_fisica.get_session_header(id_sesion) or {}
    doc_sobrantes, doc_faltantes = toma_fisica.generate_adjustment_documents(id_sesion)

    output = io.BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=landscape(letter),
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
    )
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        'DocTitleDA',
        parent=styles['Heading1'],
        fontSize=15,
        textColor=colors.HexColor('#17365D'),
        spaceAfter=6,
    )
    subtitle_style = ParagraphStyle(
        'DocSubTitleDA',
        parent=styles['Heading2'],
        fontSize=11,
        textColor=colors.HexColor('#475569'),
        spaceAfter=10,
    )
    cell_style = ParagraphStyle('CellDA', fontName='Helvetica', fontSize=7, leading=9, wordWrap='CJK')
    h_cell_style = ParagraphStyle('HCellDA', fontName='Helvetica-Bold', fontSize=7, leading=9, textColor=colors.white, wordWrap='CJK')

    elements = []
    elements.append(Paragraph("<b>WALLY4 - DOCUMENTOS DE AFECTACIÓN DE INVENTARIO (AJUSTES)</b>", title_style))
    elements.append(Paragraph(f"Auditoría: <b>{id_sesion}</b> | Sucursal: <b>{header.get('sucursal', '')}</b> | Auditor: <b>{header.get('auditor_principal', '')}</b>", subtitle_style))
    elements.append(Spacer(1, 8))

    elements.append(Paragraph("<b>Documento 1: Entrada por Ajuste de Inventario (Prendas Sobrantes)</b>", subtitle_style))
    if not doc_sobrantes.empty:
        rows_sob = [[
            Paragraph("Documento", h_cell_style),
            Paragraph("Tipo Movimiento", h_cell_style),
            Paragraph("Referencia", h_cell_style),
            Paragraph("Talla", h_cell_style),
            Paragraph("Color", h_cell_style),
            Paragraph("Cód. Barras", h_cell_style),
            Paragraph("Cant. Ajuste", h_cell_style),
            Paragraph("Observación", h_cell_style),
        ]]
        for _, r in doc_sobrantes.iterrows():
            rows_sob.append([
                Paragraph(str(r["Documento"]), cell_style),
                Paragraph(str(r["TipoMovimiento"]), cell_style),
                Paragraph(str(r["Referencia"]), cell_style),
                Paragraph(str(r["Talla"]), cell_style),
                Paragraph(str(r["Color"]), cell_style),
                Paragraph(str(r["CodBarras"]), cell_style),
                Paragraph(str(r["CantidadAjuste"]), cell_style),
                Paragraph(str(r["Observacion"]), cell_style),
            ])
        t_sob = Table(rows_sob, colWidths=[3 * cm, 4.5 * cm, 3 * cm, 1.8 * cm, 2.5 * cm, 3.5 * cm, 2.2 * cm, 3.5 * cm], repeatRows=1)
        t_sob.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0F766E')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
            ('PADDING', (0, 0), (-1, -1), 3),
        ]))
        elements.append(t_sob)
    else:
        elements.append(Paragraph("<i>No se registraron prendas sobrantes para generar documento de entrada por ajuste.</i>", cell_style))

    elements.append(Spacer(1, 15))

    elements.append(Paragraph("<b>Documento 2: Salida por Ajuste de Inventario (Prendas Faltantes)</b>", subtitle_style))
    if not doc_faltantes.empty:
        rows_fal = [[
            Paragraph("Documento", h_cell_style),
            Paragraph("Tipo Movimiento", h_cell_style),
            Paragraph("Referencia", h_cell_style),
            Paragraph("Talla", h_cell_style),
            Paragraph("Color", h_cell_style),
            Paragraph("Cód. Barras", h_cell_style),
            Paragraph("Cant. Ajuste", h_cell_style),
            Paragraph("Observación", h_cell_style),
        ]]
        for _, r in doc_faltantes.iterrows():
            rows_fal.append([
                Paragraph(str(r["Documento"]), cell_style),
                Paragraph(str(r["TipoMovimiento"]), cell_style),
                Paragraph(str(r["Referencia"]), cell_style),
                Paragraph(str(r["Talla"]), cell_style),
                Paragraph(str(r["Color"]), cell_style),
                Paragraph(str(r["CodBarras"]), cell_style),
                Paragraph(str(r["CantidadAjuste"]), cell_style),
                Paragraph(str(r["Observacion"]), cell_style),
            ])
        t_fal = Table(rows_fal, colWidths=[3 * cm, 4.5 * cm, 3 * cm, 1.8 * cm, 2.5 * cm, 3.5 * cm, 2.2 * cm, 3.5 * cm], repeatRows=1)
        t_fal.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#991B1B')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
            ('PADDING', (0, 0), (-1, -1), 3),
        ]))
        elements.append(t_fal)
    else:
        elements.append(Paragraph("<i>No se registraron prendas faltantes para generar documento de salida por ajuste.</i>", cell_style))

    elements.append(Spacer(1, 20))
    sig_data = [
        ["_______________________________________", "_______________________________________"],
        [f"Auditor: {header.get('auditor_principal', '')}", f"Testigo: {header.get('testigo', '')}"],
    ]
    t_sig = Table(sig_data, colWidths=[12 * cm, 12 * cm])
    t_sig.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 1), (-1, 1), 'Helvetica-Bold'),
        ('PADDING', (0, 0), (-1, -1), 6),
    ]))
    elements.append(KeepTogether(t_sig))

    doc.build(elements)
    return output.getvalue()

