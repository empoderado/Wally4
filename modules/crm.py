from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import streamlit as st

from services import db
from services.branches import filter_frame
from services.catalog import get_code
from services.exports import dataframe_to_excel_bytes, export_filename
from services.local_store import connect, get_param, read_table
from services.ui import code_footer, display_table, metric_card, page_title, section_title, warning_box


CRM_ESTADOS = [
    "Pendiente",
    "Llamado",
    "No contesto",
    "Interesado",
    "Visitar tienda",
    "Enviar informacion",
    "Compro",
    "No interesado",
    "Reprogramado",
]


def _candidate_query(segmentos: list[str], limit: int, branch: str = "") -> pd.DataFrame:
    where = "DiasSinCompra >= 1"
    if segmentos:
        where += f" AND SegmentoSinCompra IN ({db.sql_literal_list(segmentos)})"
    if branch and branch != "Todas":
        # Evitar inyección de SQL básica en el filtro de sucursal
        safe_branch = branch.replace("'", "''")
        where += f" AND SucursalPreferida = '{safe_branch}'"
    return db.read_sql(
        f"""
        SELECT TOP {int(limit)}
            NumeroCliente,
            NitDpi,
            Cliente,
            Telefono,
            Celular,
            Email,
            FechaUltimaCompra,
            DiasSinCompra,
            SegmentoSinCompra,
            SucursalPreferida,
            VendedorUltimaFactura,
            FacturasTotales,
            UnidadesTotales,
            VentaNetaTotal,
            UnidadesFullPrecio,
            UnidadesPromocion,
            PorcentajeFullPrecio,
            PorcentajePromocion
        FROM {db.VIEW_CRM}
        WHERE {where}
        ORDER BY
            DiasSinCompra DESC,
            VentaNetaTotal DESC,
            FacturasTotales DESC,
            CASE WHEN Celular IS NULL OR LTRIM(RTRIM(Celular)) = '' THEN 1 ELSE 0 END,
            Cliente ASC
        """
    )


def _create_suggestions(candidates: pd.DataFrame, quota: int) -> int:
    if candidates.empty:
        return 0
    today = date.today().isoformat()
    inserted = 0
    conn = connect()
    try:
        for _, row in candidates.head(quota * max(1, candidates["VendedorUltimaFactura"].nunique())).iterrows():
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO crm_asignaciones
                (fecha_asignacion, nit_dpi, cliente, sucursal_preferida, vendedor_responsable, estado, aprobado, creado_en)
                VALUES (?, ?, ?, ?, ?, 'Pendiente', 0, ?)
                """,
                (
                    today,
                    str(row["NitDpi"]),
                    str(row["Cliente"]),
                    str(row.get("SucursalPreferida", "")),
                    str(row.get("VendedorUltimaFactura", "")),
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
            inserted += cursor.rowcount
        conn.commit()
        return inserted
    finally:
        conn.close()


def _approve_today() -> int:
    conn = connect()
    try:
        cursor = conn.execute(
            "UPDATE crm_asignaciones SET aprobado = 1 WHERE fecha_asignacion = ? AND aprobado = 0",
            (date.today().isoformat(),),
        )
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


def _register_management(nit_dpi: str, resultado: str, observacion: str, proxima_llamada, vendedor: str) -> None:
    conn = connect()
    try:
        assignment = conn.execute(
            """
            SELECT id FROM crm_asignaciones
            WHERE fecha_asignacion = ? AND nit_dpi = ?
            ORDER BY id DESC LIMIT 1
            """,
            (date.today().isoformat(), nit_dpi),
        ).fetchone()
        assignment_id = assignment["id"] if assignment else None
        conn.execute(
            """
            INSERT INTO crm_gestiones
            (asignacion_id, nit_dpi, resultado, observacion, proxima_llamada, vendedor_responsable, usuario, creado_en)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                assignment_id,
                nit_dpi,
                resultado,
                observacion,
                proxima_llamada.isoformat() if proxima_llamada else None,
                vendedor,
                "local",
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        if assignment_id:
            conn.execute("UPDATE crm_asignaciones SET estado = ? WHERE id = ?", (resultado, assignment_id))
        conn.commit()
    finally:
        conn.close()


@st.cache_data(ttl=600, show_spinner=False)
def _get_crm_kpis(start_date: date, end_date: date, branch: str = "") -> dict:
    return db.get_crm_kpis(start_date, end_date, branch)


def render() -> None:
    page_title("CRM", "Clientes sin compra, sugerencias de llamada, aprobacion y gestion")
    code_footer(*get_code("crm", "report"))
    quota = int(get_param("crm_cuota_diaria_vendedor", "60") or 60)
    today = date.today()

    try:
        if st.session_state.get("authenticated") and st.session_state.get("user_role") == "Encargado Tienda":
            assigned_branch = st.session_state.get("user_branch")
            branches = [assigned_branch] if assigned_branch else []
        else:
            branches = ["Todas"] + db.distinct_values(db.VIEW_VENTAS, "Sucursal")
    except Exception:
        branches = ["Todas", "MAJADAS"]

    filter_cols = st.columns([1, 1, 1.2, 0.8], vertical_alignment="bottom")
    with filter_cols[0]:
        crm_start_date = st.date_input("Fecha inicio análisis", value=today.replace(day=1), key="crm_filter_start")
    with filter_cols[1]:
        crm_end_date = st.date_input("Fecha fin análisis", value=today, key="crm_filter_end")
    with filter_cols[2]:
        crm_branch_filter = st.selectbox("Filtrar por Sucursal", options=branches, index=0, key="crm_filter_branch")
    with filter_cols[3]:
        if st.button("🔄 Actualizar", key="crm_btn_refresh", use_container_width=True):
            db.clear_query_cache()
            st.rerun()

    # Cálculo y Despliegue de KPIs de CRM con Clientes Nuevos
    kpis = _get_crm_kpis(crm_start_date, crm_end_date, crm_branch_filter)
    tot = kpis["total"]

    kpi_cols = st.columns(5)
    with kpi_cols[0]:
        metric_card(
            "Clientes Nuevos",
            f"{kpis['nuevos']:,}",
            delta=f"Rango: {crm_start_date.strftime('%d/%m')} - {crm_end_date.strftime('%d/%m')}",
            positive=True,
            icon="✨",
        )
    with kpi_cols[1]:
        metric_card("Base Total CRM", f"{tot:,}", delta="Clientes registrados", icon="👥")
    with kpi_cols[2]:
        pct_act = (kpis["activos"] / tot * 100) if tot > 0 else 0
        metric_card("Clientes Activos (<=60d)", f"{kpis['activos']:,}", delta=f"{pct_act:.1f}% de la base", positive=True, icon="🟢")
    with kpi_cols[3]:
        pct_r = (kpis["riesgo"] / tot * 100) if tot > 0 else 0
        metric_card("En Riesgo (61-120d)", f"{kpis['riesgo']:,}", delta=f"{pct_r:.1f}% de la base", positive=False, icon="🟡")
    with kpi_cols[4]:
        pct_i = (kpis["inactivos"] / tot * 100) if tot > 0 else 0
        metric_card("Inactivos (>120d)", f"{kpis['inactivos']:,}", delta=f"{pct_i:.1f}% de la base", positive=False, icon="🔴")

    st.sidebar.markdown("### CRM")
    st.sidebar.caption(f"Cuota diaria configurada: {quota} llamadas por vendedor")
    segmentos = st.sidebar.multiselect(
        "Segmento sin compra",
        ["1 a 60 dias", "61 a 120 dias", "121 dias en adelante"],
        default=["1 a 60 dias", "61 a 120 dias", "121 dias en adelante"],
    )

    selected_branch = st.sidebar.selectbox(
        "Sucursal para exportar",
        [b for b in branches if b != "Todas"],
        index=0 if [b for b in branches if b != "Todas"] else 0
    )

    try:
        from scripts.generate_majadas_crm_excel import get_branch_crm_dataframe
        branch_df_filtered = get_branch_crm_dataframe(selected_branch, segmentos=segmentos, sort_asc=True)
        if not branch_df_filtered.empty:
            st.sidebar.download_button(
                f"Exportar Excel {selected_branch}",
                dataframe_to_excel_bytes({f"CRM {selected_branch}": branch_df_filtered}),
                file_name=export_filename(f"wally_crm_{selected_branch.lower().replace(' ', '_')}_filtrado"),
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="btn_exportar_sucursal_filtrado_sidebar"
            )
        else:
            st.sidebar.button(f"Exportar Excel {selected_branch} (Sin datos)", disabled=True, key="btn_exportar_sucursal_sin_datos_sidebar")
    except Exception as exc:
        st.sidebar.button(f"Exportar Excel {selected_branch} (Error)", disabled=True, key="btn_exportar_sucursal_error_sidebar")
        st.sidebar.caption(f"No se pudieron cargar los datos de {selected_branch}.")

    try:
        candidates = _candidate_query(segmentos, max(100, quota * 20), branch=crm_branch_filter)
    except Exception as exc:
        st.error("No se pudo consultar VwClienteResumenCRM.")
        st.exception(exc)
        return

    cols = st.columns(4)
    with cols[0]:
        if st.button("Generar sugerencias de hoy", type="primary"):
            inserted = _create_suggestions(candidates, quota)
            st.success(f"Sugerencias creadas: {inserted}")
    with cols[1]:
        if st.button("Aprobar sugerencias de hoy"):
            approved = _approve_today()
            st.success(f"Asignaciones aprobadas: {approved}")
    with cols[2]:
        st.download_button(
            "Exportar candidatos",
            dataframe_to_excel_bytes({"CRM_Candidatos": candidates}),
            file_name=export_filename("wally_crm_candidatos"),
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    with cols[3]:
        try:
            from scripts.generate_majadas_crm_excel import get_branch_crm_dataframe
            branch_df = get_branch_crm_dataframe(selected_branch)
            if not branch_df.empty:
                st.download_button(
                    f"Exportar {selected_branch}",
                    dataframe_to_excel_bytes({f"CRM {selected_branch}": branch_df}),
                    file_name=export_filename(f"wally_crm_{selected_branch.lower().replace(' ', '_')}"),
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            else:
                st.button(f"Exportar {selected_branch} (Sin datos)", disabled=True)
        except Exception as exc:
            st.button(f"Exportar {selected_branch} (Error)", disabled=True)
            st.caption(f"No se pudieron cargar los datos de {selected_branch}.")

    section_title("Clientes sugeridos por Wally")
    if candidates.empty:
        warning_box("No hay clientes candidatos para los segmentos seleccionados.")
    else:
        display_table(candidates, height=430)
    code_footer(*get_code("crm", "candidates_table"))

    section_title("Asignaciones locales")
    assignments = filter_frame(read_table("crm_asignaciones"), ["sucursal_preferida"])
    if st.session_state.get("authenticated") and st.session_state.get("user_role") == "Encargado Tienda":
        assigned_branch = st.session_state.get("user_branch")
        if assigned_branch:
            assignments = assignments[assignments["sucursal_preferida"].astype(str).str.upper() == assigned_branch.upper()].reset_index(drop=True)
    elif crm_branch_filter and crm_branch_filter != "Todas":
        assignments = assignments[assignments["sucursal_preferida"].astype(str).str.upper() == crm_branch_filter.upper()].reset_index(drop=True)
    display_table(assignments.sort_values("id", ascending=False).head(300), height=330, show_total=False)
    code_footer(*get_code("crm", "assignments_table"))

    section_title("Registrar gestion")
    if not assignments.empty:
        approved = assignments[assignments["aprobado"] == 1].copy()
        if approved.empty:
            st.info("Primero apruebe las sugerencias del dia para registrar gestion.")
        else:
            selected = st.selectbox(
                "Cliente",
                approved.sort_values("cliente")["nit_dpi"].tolist(),
                format_func=lambda nit: f"{nit} - {approved.loc[approved['nit_dpi'] == nit, 'cliente'].iloc[0]}",
            )
            row = approved.loc[approved["nit_dpi"] == selected].iloc[0]
            resultado = st.selectbox("Resultado", CRM_ESTADOS, index=0)
            proxima = st.date_input("Fecha proxima llamada", value=None)
            observacion = st.text_area("Observacion opcional")
            if st.button("Guardar gestion"):
                _register_management(selected, resultado, observacion, proxima, str(row["vendedor_responsable"]))
                st.success("Gestion registrada.")
    code_footer(*get_code("crm", "management_form"))

    section_title("Historial de gestiones")
    display_table(read_table("crm_gestiones").sort_values("id", ascending=False).head(300), height=330, show_total=False)
    code_footer(*get_code("crm", "history_table"))

    # Guía Operativa de Botones del CRM
    st.markdown("---")
    section_title("Guía Operativa: Significado y Función de los Botones del CRM")
    with st.expander("📖 Haz clic para expandir o contraer la guía de uso de los botones del CRM", expanded=True):
        st.markdown(
            """
            #### 1. ⚙️ **Generar sugerencias de hoy**
            * **¿Qué hace?** Analiza la base de datos de la tienda y selecciona automáticamente a los mejores clientes en riesgo o inactivos (priorizando aquellos con mayor volumen de compra histórico y celular registrado). Aplica la cuota diaria por vendedor configurada (ej. 60 llamadas/vendedor) y crea una lista de trabajo en borrador en el sistema.
            * **¿Para qué sirve?** Genera la agenda diaria de clientes que el equipo comercial debe contactar durante el día.

            ---

            #### 2. ✅ **Aprobar sugerencias de hoy**
            * **¿Qué hace?** Autoriza formalmente la lista de llamadas generada en el paso anterior (`aprobado = 1`).
            * **¿Para qué sirve?** Es la firma/aprobación de la gerencia o del encargado de tienda. Una vez aprobadas las sugerencias, los vendedores ya pueden ver a los clientes asignados en el formulario de **Registrar gestión** para marcar los resultados de cada llamada (*Llamado, Interesado, Visitar tienda, Compró, No contestó*).

            ---

            #### 3. 📥 **Exportar candidatos**
            * **¿Qué hace?** Genera y descarga un archivo Excel (`wally_crm_candidatos.xlsx`) con la lista general de todos los clientes elegibles del filtro.
            * **¿Qué información contiene?** Nombre del cliente, Nit/DPI, teléfono, celular, email, días sin compra, vendedor asignado, monto de venta histórica acumulada y % de compra a Full Precio vs. Promoción.
            * **¿Para qué sirve?** Para realizar análisis gerenciales externos, enviar bases a agencias de marketing o crear campañas masivas de WhatsApp/SMS.

            ---

            #### 4. 📊 **Exportar [Nombre de Sucursal]** (ej. *Exportar BASSHERT*)
            * **¿Qué hace?** Genera y descarga un reporte Excel diseñado y filtrado **exclusivamente para la tienda seleccionada** en el filtro superior.
            * **¿Para qué sirve?** Es un reporte ejecutivo listo para descargar y enviar por correo o WhatsApp al encargado o jefe de la tienda específica, conteniendo únicamente los clientes a recuperar de esa sucursal.
            """
        )
