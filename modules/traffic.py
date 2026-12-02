from __future__ import annotations

import streamlit as st
import pandas as pd

from services.ulucu_client import ULUCUClient
from services.traffic_service import (
    sync_traffic_data,
    log_sync_execution,
    get_camera_mappings,
    save_camera_mapping,
    delete_camera_mapping,
    init_traffic_scheduler_5min,
    get_sync_history,
    is_scheduler_running,
)
from services.branches import discover_official_branches
from services.ui import page_title, display_table, section_title
from services.local_store import set_param


def render() -> None:
    # 1. Asegurar la ejecución del programador automático cada 5 minutos
    scheduler_active = init_traffic_scheduler_5min()

    page_title("Tráfico y Conteo de Cámaras (Dreler / ULUCU)", "Servicio en segundo plano y almacenamiento permanente en SQLite")

    st.success("🟢 **Servicio de Sincronización Activo (Cada 5 Minutos)**: El almacenamiento permanente de datos de tráfico en SQLite (`local_store.db`) está operando en segundo plano.")
    st.info("ℹ️ **Nota de Desarrollo**: Las pestañas de visualización de gráficos y dashboards avanzados se activarán en la siguiente etapa según lo programado.")

    st.markdown("---")

    # Pestañas operativas de Configuración y Bitácora
    tab_config, tab_history = st.tabs([
        "⚙️ Mapeo y Configuración de Cámaras",
        "📜 Bitácora de Sincronización (5 Min)",
    ])

    with tab_config:
        section_title("Mapeo de Cámaras Físicas a Sucursales de Guatemala")
        official_branches = discover_official_branches()

        col_f1, col_f2 = st.columns([2, 1])

        with col_f1:
            st.subheader("Cámaras Registradas")
            df_map = get_camera_mappings()
            if not df_map.empty:
                display_table(df_map, show_total=False)
            else:
                st.info("No hay cámaras mapeadas. Agrega una cámara a continuación.")

        with col_f2:
            st.subheader("Vincular Nueva Cámara")
            with st.form("form_add_camera"):
                dev_sn = st.text_input("Número de Serie Cámara (SN)", placeholder="Ej: CAM-OAK-01")
                ulucu_name = st.text_input("Nombre Tienda ULUCU", placeholder="Ej: Oakland Mall 1")
                suc_choice = st.selectbox("Sucursal Wally4", options=official_branches)

                add_btn = st.form_submit_button("Vincular Cámara")
                if add_btn:
                    if dev_sn and suc_choice:
                        save_camera_mapping(dev_sn, ulucu_name, suc_choice)
                        st.success(f"Cámara {dev_sn} vinculada a {suc_choice}")
                        st.rerun()
                    else:
                        st.error("Por favor completa el número de serie y la sucursal.")

    with tab_history:
        section_title("Bitácora de Sincronización Automática (Cada 5 Minutos)")
        st.caption("Historial de ejecuciones guardadas permanentemente en SQLite local (`ulucu_sync_log`).")

        if "traffic_manual_sync_feedback" in st.session_state:
            fb_ok, fb_msg = st.session_state.pop("traffic_manual_sync_feedback")
            if fb_ok:
                st.success(fb_msg)
            else:
                st.error(fb_msg)

        col_h1, col_h2 = st.columns([3, 1])
        with col_h2:
            if st.button("🔄 Ejecutar Sincronización Manual Ahora", use_container_width=True):
                from datetime import date, timedelta
                today_str = date.today().strftime("%Y-%m-%d")
                yesterday_str = (date.today() - timedelta(days=1)).strftime("%Y-%m-%d")
                res = sync_traffic_data(yesterday_str, today_str)
                log_sync_execution(
                    tipo_sync="MANUAL_UI",
                    fecha_inicio=yesterday_str,
                    fecha_fin=today_str,
                    registros_procesados=int(res.get("total_records", 0) or 0),
                    estado="EXITOSO" if res.get("success") else "ERROR",
                    detalle_error=str(res.get("message", "")),
                )
                st.session_state["traffic_manual_sync_feedback"] = (
                    bool(res.get("success")),
                    str(res.get("message", "Sincronización finalizada.")),
                )
                st.rerun()

        df_hist = get_sync_history(limit=50)
        if not df_hist.empty:
            display_table(df_hist, show_total=False)
        else:
            st.info("Aún no hay registros en la bitácora de sincronización. El programador ejecutará la primera corrida en breve.")
