from __future__ import annotations

from html import escape

import pandas as pd
import streamlit as st
from datetime import datetime

from services import db

try:
    pd.set_option("styler.render.max_elements", 5000000)
except Exception:
    pass


@st.cache_data(ttl=60, show_spinner=False)
def _data_freshness_badge() -> tuple[str, str]:
    sales_part = "WallyBD: N/D"
    cam_part = ""
    badge_class = "wally-badge-live"
    try:
        df_s = db.read_sql(f"SELECT MAX(Fecha) AS MaxFecha FROM {db.VIEW_VENTAS}", apply_branch_filter=False)
        if not df_s.empty and pd.notna(df_s.iloc[0]["MaxFecha"]):
            max_dt = pd.to_datetime(df_s.iloc[0]["MaxFecha"])
            sales_part = f"WallyBD: {max_dt.strftime('%d/%m %H:%M')}"
            age_hours = (datetime.now() - max_dt.to_pydatetime().replace(tzinfo=None)).total_seconds() / 3600.0
            if age_hours > 24:
                badge_class = "wally-badge-warn"
    except Exception:
        badge_class = "wally-badge-warn"

    try:
        from services.local_store import connect

        conn = connect()
        row = conn.execute("SELECT MAX(sincronizado_en) FROM ulucu_traffic_records").fetchone()
        conn.close()
        if row and row[0]:
            cam_dt = pd.to_datetime(row[0])
            cam_part = f" · Cámaras: {cam_dt.strftime('%d/%m %H:%M')}"
    except Exception:
        pass

    return f"⚡ {sales_part}{cam_part}", badge_class


def page_title(title: str, subtitle: str = "") -> None:
    safe_title = escape(title)
    safe_subtitle = escape(subtitle)
    badge_text, badge_cls = _data_freshness_badge()
    left, right = st.columns([0.82, 0.18], vertical_alignment="center")
    with left:
        html = (
            f'<div class="wally-page-heading">'
            f'<div class="wally-eyebrow"><span>Wally4 Engine</span>'
            f'<span class="{badge_cls}">{escape(badge_text)}</span></div>'
            f'<h1>{safe_title}</h1>'
            f'<div class="wally-subtitle">{safe_subtitle}</div>'
            f'</div>'
        )
        st.markdown(html, unsafe_allow_html=True)
    with right:
        if st.button("🔄 Actualizar", key=f"refresh_{title}", use_container_width=True):
            db.clear_query_cache()
            _data_freshness_badge.clear()
            st.rerun()


def metric_card(
    label: str,
    value: str,
    delta: str = "",
    positive: bool | None = None,
    icon: str = "",
    card_variant: str = "",
) -> None:
    cls = "wally-muted"
    accent = "neutral"
    icon_str = escape(icon) if icon else ""
    if positive is True:
        cls = "wally-good"
        accent = "good"
        if delta and not safe_delta_has_arrow(delta):
            delta = f"▲ {delta}"
    elif positive is False:
        cls = "wally-bad"
        accent = "bad"
        if delta and not safe_delta_has_arrow(delta):
            delta = f"▼ {delta}"

    variant_cls = f" wally-card-{escape(card_variant)}" if card_variant else ""
    safe_label = escape(str(label))
    safe_value = escape(str(value))
    safe_delta = escape(str(delta)) if delta else ""

    icon_html = f'<span class="wally-card-icon">{icon_str}</span>' if icon_str else ""
    delta_html = f'<div class="wally-delta {cls}"><span>{safe_delta}</span></div>' if safe_delta else '<div class="wally-delta wally-muted"></div>'

    html = f"""<div class="wally-card wally-card-{accent}{variant_cls}"><div class="wally-card-header"><span class="wally-label">{safe_label}</span>{icon_html}</div><div class="wally-value">{safe_value}</div>{delta_html}</div>"""
    st.markdown(html, unsafe_allow_html=True)


def safe_delta_has_arrow(delta: str) -> bool:
    return "▲" in delta or "▼" in delta or "↑" in delta or "↓" in delta


def ai_insight_box(title: str, text: str) -> None:
    safe_t = escape(title)
    safe_b = escape(text)
    html = f"""<div class="wally-ai-insight"><div class="wally-ai-insight-header"><span class="wally-ai-sparkle">✨</span><strong>{safe_t}</strong></div><div class="wally-ai-insight-body">{safe_b}</div></div>"""
    st.markdown(html, unsafe_allow_html=True)


def page_footer(view_name: str) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    source = db.data_source_label()
    html = f"""<div class="wally-page-footer"><strong>Vista utilizada:</strong> {escape(view_name)} | <strong>Origen de datos:</strong> {escape(source)} | <strong>Ultima actualizacion del dashboard:</strong> {stamp}.<br>Los valores incluyen impuestos y todos los reportes responden al rango de fechas y filtros seleccionados.</div>"""
    st.markdown(html, unsafe_allow_html=True)


def section_title(title: str) -> None:
    st.markdown(f'<div class="wally-section-title">{escape(title)}</div>', unsafe_allow_html=True)


def warning_box(text: str) -> None:
    st.markdown(f'<div class="wally-alert">{escape(text)}</div>', unsafe_allow_html=True)


def chart_panel(title: str) -> None:
    section_title(title)


def code_footer(code: str, description: str) -> None:
    html = f"""<div class="wally-code-footer"><span>Codigo: {escape(code)}</span><small>{escape(description)}</small></div>"""
    st.markdown(html, unsafe_allow_html=True)



def _is_totalizable_column(column: str, series: pd.Series) -> bool:
    lower = column.lower()
    if lower in {"ranking", "rank"}:
        return False
    if any(token in lower for token in ("codbarras", "código", "codigo", "barras")):
        return False
    if "%" in column or "porc" in lower or lower == "upt" or "factprom" in lower or "promedio" in lower or "precio" in lower:
        return False
    return pd.api.types.is_numeric_dtype(series)


def add_total_row(df: pd.DataFrame, label: str = "Total") -> pd.DataFrame:
    if df.empty:
        return df
    data = df.copy()
    total = {}
    first_text_column = None
    for col in data.columns:
        if _is_totalizable_column(col, data[col]):
            total[col] = data[col].sum()
        else:
            total[col] = ""
            if first_text_column is None:
                first_text_column = col
    if first_text_column:
        total[first_text_column] = label
    else:
        total[data.columns[0]] = label

    # Recalcular indicadores de tasa de conversión y promedios ponderados en la fila Total
    if "Tráfico (Personas)" in total and "Facturas (Transacciones)" in total:
        try:
            traf = float(total.get("Tráfico (Personas)", 0) or 0)
            fact = float(total.get("Facturas (Transacciones)", 0) or 0)
            vent = float(total.get("Venta Total (Q)", 0) or 0)

            mujeres = float(total.get("Mujeres", 0) or 0)

            if "Tasa Conversión (%)" in data.columns:
                total["Tasa Conversión (%)"] = (fact / mujeres * 100.0) if mujeres > 0 else 0.0
            if "Venta por Visitante (Q)" in data.columns:
                total["Venta por Visitante (Q)"] = (vent / traf) if traf > 0 else 0.0
            if "Ticket Promedio (Q)" in data.columns:
                total["Ticket Promedio (Q)"] = (vent / fact) if fact > 0 else 0.0
        except Exception:
            pass

    return pd.concat([data, pd.DataFrame([total])], ignore_index=True)


def _highlight_total(row):
    is_total = any(str(value).strip().lower() == "total" for value in row)
    if is_total:
        return ["background-color: #fff7ed; color: #7c2d12; font-weight: 800;" for _ in row]
    return ["" for _ in row]


def _highlight_zero_stock(value):
    if pd.isna(value) or value == "":
        return ""
    try:
        if float(str(value).replace("Q", "").replace(".", "").replace(",", ".").strip()) == 0:
            return "background-color: #ffe4e6; color: #9f1239; font-weight: 700;"
    except Exception:
        return ""
    return ""


def _format_value(value, column: str, fmt_str: str | None = None) -> str:
    if pd.isna(value) or value == "":
        return ""
    if fmt_str:
        try:
            val_num = float(value)
            return fmt_str.format(val_num)
        except Exception:
            return str(value)

    lower = column.lower()

    if any(token in lower for token in ("codbarras", "código", "codigo", "barras")):
        s_val = str(value).strip()
        if s_val.endswith(".0"):
            s_val = s_val[:-2]
        return s_val

    try:
        number_value = float(value)
    except Exception:
        return str(value)

    if lower in {"ranking", "rank"}:
        return f"{number_value:,.0f}".replace(",", ".")
    if lower == "upt":
        return f"{number_value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if lower in {"factprom", "vrpromediounidad"}:
        return f"Q {number_value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if "%" in column or "porc" in lower:
        return f"{number_value * 100:,.2f}%".replace(",", "X").replace(".", ",").replace("X", ".")
    if any(token in lower for token in ("venta", "costo", "margen", "descuento", "meta", "ticket", "factprom", "vrpromedio", "vr unidad", "precio")):
        return f"Q {number_value:,.0f}".replace(",", ".")
    if number_value.is_integer():
        return f"{number_value:,.0f}".replace(",", ".")
    return f"{number_value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _format_table_values(df: pd.DataFrame, format_dict: dict[str, str] | None = None) -> pd.DataFrame:
    formatted = df.copy()
    fdict = format_dict or {}
    for col in formatted.columns:
        fmt_str = fdict.get(col)
        formatted[col] = formatted[col].map(lambda value, column=col, fmt=fmt_str: _format_value(value, column, fmt))
    return formatted


DEFAULT_COLUMN_MAX_CHARS = {
    "Sucursal": 25,
    "Referencia": 20,
    "Linea": 25,
    "Color": 18,
    "Talla": 14,
    "Existencia Fisica": 16,
    "Existencia Disponibilidad": 16,
    "Existencia Sistema": 18,
    "ExistenciaTeorica": 18,
    "Conteo Físico": 16,
    "ConteoFisico": 16,
    "Diferencia": 14,
    "Estado": 16,
    "EstadoItem": 16,
    "Código de Barra Escaneado": 24,
    "CodBarras": 22,
}


def display_table(
    df: pd.DataFrame,
    height: int = 430,
    show_total: bool = True,
    highlight_zero_columns: list[str] | None = None,
    use_container_width: bool = True,
    column_max_chars: dict[str, int] | None = None,
    format_dict: dict[str, str] | None = None,
) -> None:
    data = add_total_row(df) if show_total else df
    formatted = _format_table_values(data, format_dict=format_dict)

    num_elements = data.shape[0] * data.shape[1]
    if num_elements > 200000:
        try:
            pd.set_option("styler.render.max_elements", max(5000000, num_elements + 500000))
        except Exception:
            pass

    styler = (
        formatted.style
        .apply(_highlight_total, axis=1)
        .set_table_styles([
            {
                "selector": "th",
                "props": [
                    ("font-size", "1.00rem"),
                    ("font-weight", "800"),
                    ("color", "#0f172a"),
                    ("background-color", "#f1f5f9"),
                    ("white-space", "normal"),
                    ("word-break", "break-word"),
                ],
            },
            {
                "selector": "td",
                "props": [
                    ("background-color", "#ffffff"),
                    ("color", "#0f172a"),
                    ("white-space", "normal"),
                    ("word-break", "break-word"),
                ],
            },
        ])
    )
    for col in highlight_zero_columns or []:
        if col in formatted.columns:
            styler = styler.map(_highlight_zero_stock, subset=[col])
    
    numeric_columns = [col for col in data.columns if pd.api.types.is_numeric_dtype(data[col])]
    if numeric_columns:
        styler = styler.set_properties(subset=numeric_columns, **{"text-align": "right"})

    chars_mapping = {**DEFAULT_COLUMN_MAX_CHARS, **(column_max_chars or {})}
    col_configs = {}
    for col in formatted.columns:
        col_str = str(col)
        if col in chars_mapping:
            max_chars = chars_mapping[col]
            col_configs[col] = st.column_config.TextColumn(
                col_str,
                help=col_str,
                width=int(max_chars * 11),
            )
        else:
            max_len = max(len(col_str), int(formatted[col].astype(str).str.len().max()) if not formatted.empty else 0)
            if max_len <= 12:
                col_configs[col] = st.column_config.TextColumn(col_str, help=col_str, width="small")
            elif max_len <= 18:
                col_configs[col] = st.column_config.TextColumn(col_str, help=col_str, width="medium")
            else:
                col_configs[col] = st.column_config.TextColumn(col_str, help=col_str, width="large")

    try:
        st.dataframe(
            styler,
            use_container_width=use_container_width,
            column_config=col_configs,
            hide_index=True,
            height=height,
        )
    except Exception:
        st.dataframe(
            formatted,
            use_container_width=use_container_width,
            column_config=col_configs,
            hide_index=True,
            height=height,
        )


def display_compact_table(df: pd.DataFrame, show_total: bool = True) -> None:
    data = add_total_row(df) if show_total else df
    formatted = _format_table_values(data)
    num_elements = data.shape[0] * data.shape[1]
    if num_elements > 200000:
        try:
            pd.set_option("styler.render.max_elements", max(5000000, num_elements + 500000))
        except Exception:
            pass
    try:
        styler = (
            formatted.style
            .apply(_highlight_total, axis=1)
            .set_table_styles(
                [
                    {"selector": "table", "props": [("width", "auto"), ("border-collapse", "collapse")]},
                    {"selector": "th", "props": [("text-align", "left"), ("padding", "7px 10px"), ("white-space", "nowrap")]},
                    {"selector": "td", "props": [("padding", "7px 10px"), ("white-space", "nowrap")]},
                ]
            )
        )
        st.markdown(styler.to_html(index=False), unsafe_allow_html=True)
    except Exception:
        st.dataframe(formatted, hide_index=True)


def filter_dataframe(df: pd.DataFrame, key_prefix: str, columns: list[str] | None = None) -> pd.DataFrame:
    if df.empty:
        return df
    selected_columns = columns or list(df.columns)
    with st.expander("Filtros de tabla", expanded=False):
        filtered = df.copy()
        cols = st.columns(3)
        for idx, col in enumerate(selected_columns):
            if col not in filtered.columns:
                continue
            with cols[idx % 3]:
                value = st.text_input(f"Filtrar {col}", key=f"{key_prefix}_{col}")
            if value:
                filtered = filtered[filtered[col].astype(str).str.contains(value, case=False, na=False)]
    return filtered

