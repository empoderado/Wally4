from __future__ import annotations

from datetime import date, timedelta

import streamlit as st

from services import db


QUICK_PERIOD_OPTIONS = ["Hoy", "Ayer", "Últimos 7 días", "Últimos 30 días", "Mes actual", "Personalizado"]


def date_sidebar() -> tuple[date, date]:
    try:
        min_date, max_date = db.min_max_date()
        default_day = db.default_sales_date()
    except Exception:
        max_date = date.today()
        min_date = max_date - timedelta(days=30)
        default_day = max_date

    default_day = min(max(default_day, min_date), max_date)
    st.sidebar.markdown("### Filtros")

    pending_quick = st.session_state.pop("_wally_pending_quick_period", None)
    if pending_quick in QUICK_PERIOD_OPTIONS:
        st.session_state["wally_quick_period"] = pending_quick

    current_quick = st.session_state.get("wally_quick_period", "Hoy")
    if current_quick not in QUICK_PERIOD_OPTIONS:
        current_quick = "Hoy"

    quick = st.sidebar.selectbox(
        "Periodo rápido",
        QUICK_PERIOD_OPTIONS,
        index=QUICK_PERIOD_OPTIONS.index(current_quick),
        key="wally_quick_period",
    )

    if quick == "Hoy":
        default_start = default_day
        default_end = default_day
    elif quick == "Ayer":
        default_start = max(min_date, default_day - timedelta(days=1))
        default_end = default_start
    elif quick == "Últimos 7 días":
        default_start = max(min_date, default_day - timedelta(days=6))
        default_end = default_day
    elif quick == "Últimos 30 días":
        default_start = max(min_date, default_day - timedelta(days=29))
        default_end = default_day
    elif quick == "Mes actual":
        default_start = max(min_date, default_day.replace(day=1))
        default_end = default_day
    else:
        default_start = default_day
        default_end = default_day

    start = st.sidebar.date_input("Fecha Inicio", value=default_start, min_value=min_date, max_value=max_date)
    end = st.sidebar.date_input("Fecha Fin", value=default_end, min_value=min_date, max_value=max_date)
    if start > end:
        st.sidebar.error("La fecha inicio no puede ser mayor que la fecha fin.")
        return end, start
    return start, end


def optional_multiselect(label: str, options: list[str], format_func=None, key: str | None = None) -> list[str]:
    if not options:
        return []
    kwargs = {"options": options, "default": []}
    if format_func is not None:
        kwargs["format_func"] = format_func
    if key is not None:
        kwargs["key"] = key
    return st.sidebar.multiselect(label, **kwargs)
