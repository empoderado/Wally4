from __future__ import annotations

import os
import pandas as pd

import streamlit as st

from memory.store import memory_snapshot, recent_conversations, remember
from modules import presupuesto
from services import db
from services.branches import branch_config_frame, discover_official_branches, save_branch_config
from services.env import env_value
from services.local_store import DEFAULT_MARIA_PERSONALITY_PROMPT, connect, get_param, read_table, set_param
from services.maria_ai import configuration_status, test_ai_connection
from services.paths import APP_DIR, sqlite_path
from services.telegram import DEFAULT_API_URL, get_telegram_config, normalize_api_url, test_telegram_connection
from services.transfers import (
    branch_sort_key,
    build_priority_frame,
    load_branch_priorities,
    official_branches,
    save_branch_priorities,
)
from services.ui import display_table, page_title, section_title, code_footer, metric_card
from services.formatting import number
from services.catalog import get_code
from services.ulucu_client import ULUCUClient
from services.traffic_service import get_camera_mappings, sync_traffic_data



PROVIDERS = ["openai", "gemini", "deepseek", "openai_compatible"]
TRANSCRIPTION_PROVIDERS = ["openai", "local"]
PROVIDER_LABELS = {
    "openai": "OpenAI",
    "gemini": "Gemini",
    "deepseek": "DeepSeek",
    "openai_compatible": "Otro compatible",
}
DEFAULT_MODELS = {
    "openai": "gpt-5.4",
    "gemini": "gemini-1.5-flash",
    "deepseek": "deepseek-chat",
    "openai_compatible": "",
}
DEFAULT_URLS = {
    "openai": "",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "deepseek": "https://api.deepseek.com/v1",
    "openai_compatible": "",
}


def _provider_index(value: str) -> int:
    return PROVIDERS.index(value) if value in PROVIDERS else 0


def _masked_parameter_table():
    frame = read_table("app_parametros")
    if frame.empty or "clave" not in frame.columns or "valor" not in frame.columns:
        return frame
    sensitive = frame["clave"].str.lower().str.contains("token|api_key|password|secret", regex=True)
    frame.loc[sensitive, "valor"] = "********"
    return frame


def render() -> None:
    page_title("Configuracion", "Centro unico de parametros de Wally")

    config_sections = [
        "General",
        "Conexion SQL",
        "Mar-IA",
        "Telegram",
        "CRM",
        "Sucursales",
        "Presupuesto",
        "Traslados",
        "Rotación Derivada",
        "Ponderación Score 360°",
        "Datos locales",
        "Colaboradores",
        "Roles y Usuarios",
        "Cargue de Pedidos & Liberaciones",
        "Importar Básicos",
    ]
    active_section = st.radio(
        "Sección de Configuración",
        config_sections,
        horizontal=True,
        key="config_active_section",
        label_visibility="collapsed",
    )
    st.markdown("<hr style='margin: 6px 0 14px 0; border:none; border-top:1px solid #e2e8f0;'>", unsafe_allow_html=True)

    if active_section == "General":
        section_title("Identidad")
        st.write(f"Nombre de la app: **{env_value('APP_NAME', 'WallyAgent')}**")
        st.write("Agente IA: **Mar-IA**")
        st.write(f"Ruta de instalacion esperada: `{APP_DIR}`")
        st.write("Ruta oficial V4: `C:\\Apps\\Wally4`")

    elif active_section == "Conexion SQL":
        section_title("Conexion SQL Server")
        st.caption("La version inicial lee valores desde el archivo .env. En la version comercial se editara desde esta pantalla.")
        env_file = APP_DIR / ".env"
        st.write(f"Archivo .env: `{env_file}`")
        col_conn, col_cache = st.columns(2)
        with col_conn:
            if st.button("Probar conexion SQL", use_container_width=True):
                ok, message = db.test_connection()
                if ok:
                    st.success(message)
                else:
                    st.error(message)
        with col_cache:
            if st.button("Limpiar cache de consultas", use_container_width=True):
                db.clear_query_cache()
                st.success("Cache de consultas limpiada. Se forzara la recarga de datos reales.")
        st.write("Vistas oficiales:")
        st.code(
            "\n".join(
                [
                    db.VIEW_VENTAS,
                    db.VIEW_EXISTENCIA,
                    db.VIEW_ENTRADAS,
                    db.VIEW_CRM,
                    db.VIEW_AUDITORIA_CAMBIO_VENDEDOR,
                ]
            )
        )

        st.markdown("---")
        section_title("📷 Dreler Cámaras (API ULUCU)")
        st.caption("Configura las credenciales de la API de conteo físico de clientes en cámaras para tiendas de Guatemala.")

        cur_app_id = get_param("ULUCU_APP_ID", env_value("ULUCU_APP_ID", ""))
        cur_app_secret = get_param("ULUCU_APP_SECRET", env_value("ULUCU_APP_SECRET", ""))
        cur_base_url = get_param("ULUCU_BASE_URL", env_value("ULUCU_BASE_URL", "https://open-api.apac-ulucu.com"))

        with st.form("form_dreler_camaras_sql"):
            col_id, col_sec = st.columns(2)
            with col_id:
                app_id_input = st.text_input("App_id", value=cur_app_id, placeholder="Ej: 11025")
            with col_sec:
                app_secret_input = st.text_input("App_secret", value=cur_app_secret, type="password", placeholder="Secret Key de ULUCU")

            base_url_input = st.text_input("Base URL API", value=cur_base_url, placeholder="http://open-api.apac-ulucu.com")

            c_save, c_test = st.columns(2)
            with c_save:
                btn_save_cam = st.form_submit_button("💾 Guardar Credenciales Cámaras", use_container_width=True)
            with c_test:
                btn_test_cam = st.form_submit_button("🔍 Probar Conexión y Generar Diagnóstico", use_container_width=True)

        if btn_save_cam:
            set_param("ULUCU_APP_ID", app_id_input.strip(), "App ID de API Dreler Cámaras ULUCU")
            set_param("ULUCU_APP_SECRET", app_secret_input.strip(), "App Secret de API Dreler Cámaras ULUCU")
            set_param("ULUCU_BASE_URL", base_url_input.strip(), "Base URL de API Dreler Cámaras ULUCU")
            st.success("Credenciales de Dreler Cámaras guardadas exitosamente.")
            st.rerun()

        if btn_test_cam:
            st.markdown("#### 🩺 Diagnóstico Técnico de Conexión - Dreler Cámaras")
            with st.spinner("Ejecutando pruebas de autenticación y conexión con el servicio de cámaras..."):
                client = ULUCUClient(
                    app_id=app_id_input.strip(),
                    app_secret=app_secret_input.strip(),
                    base_url=base_url_input.strip(),
                )

                diag_items = []

                # 1. Verificación de Credenciales
                if client.is_configured:
                    diag_items.append({"Prueba": "1. Credenciales Ingresadas", "Estado": "✅ Correcto", "Detalle": f"App_id: {client.app_id} | App_secret: ********"})
                else:
                    diag_items.append({"Prueba": "1. Credenciales Ingresadas", "Estado": "❌ Incompleto", "Detalle": "Debe ingresar App_id y App_secret"})

                # 2. Verificación de Protocolo HTTPS
                if client.base_url.startswith("https://"):
                    diag_items.append({"Prueba": "2. Protocolo de Red", "Estado": "✅ Correcto", "Detalle": f"Usando protocolo HTTPS seguro ({client.base_url})"})
                else:
                    diag_items.append({"Prueba": "2. Protocolo de Red", "Estado": "⚠️ Revisar", "Detalle": f"URL configurada sin HTTPS ({client.base_url})"})

                # 3. Generación de Firma Auth MD5+Base64
                try:
                    from services.ulucu_client import CUSTOMER_LIST_PATH, generate_ulucu_auth_header
                    auth_sample = generate_ulucu_auth_header(client.app_id, client.app_secret, CUSTOMER_LIST_PATH, "av=1")
                    diag_items.append({"Prueba": "3. Fórmula de Autenticación", "Estado": "✅ Válida", "Detalle": f"Header Auth ({CUSTOMER_LIST_PATH}): {auth_sample[:28]}..."})
                except Exception as ex_sig:
                    diag_items.append({"Prueba": "3. Fórmula de Autenticación", "Estado": "❌ Error", "Detalle": str(ex_sig)})

                # 4. Petición real HTTPS al endpoint oficial /h/KeOaP/face/customer_list
                try:
                    from datetime import date as _date
                    today_s = _date.today().strftime("%Y-%m-%d")
                    resp_api = client.get_customer_list_page(
                        start_arrive_time=f"{today_s} 00:00:00",
                        end_arrive_time=f"{today_s} 23:59:59",
                        page=1,
                        limit=1,
                    )
                    data_obj = resp_api.get("data", {}) if isinstance(resp_api, dict) else {}
                    total_hoy = int(data_obj.get("count", 0) or 0) if isinstance(data_obj, dict) else 0
                    diag_items.append({
                        "Prueba": "4. Conexión a Servidor API (ULUCU)",
                        "Estado": "✅ Conectado y Autenticado (code=0)",
                        "Detalle": f"Endpoint oficial /h/KeOaP/face/customer_list verificado. Detecciones hoy: {total_hoy}."
                    })
                except Exception as ex_net:
                    diag_items.append({
                        "Prueba": "4. Conexión a Servidor API (ULUCU)",
                        "Estado": "❌ Error de Conexión / Autenticación",
                        "Detalle": f"Fallo al consultar ULUCU: {ex_net}"
                    })

                # 5. Mapeo de Cámaras Físicas
                df_map = get_camera_mappings()
                num_cams = len(df_map) if not df_map.empty else 0
                diag_items.append({
                    "Prueba": "5. Mapeo de Cámaras Físicas",
                    "Estado": "✅ Mapeo Configurado" if num_cams > 0 else "ℹ️ Sin Mapeo Registrado",
                    "Detalle": f"{num_cams} cámara(s) física(s) asociada(s) en la base de datos."
                })

                # 6. Conexión a Base de Datos SQL Server DrelerBD
                try:
                    from services.db import get_dreler_db_connection
                    c_sql = get_dreler_db_connection()
                    c_sql.close()
                    diag_items.append({
                        "Prueba": "6. Conexión SQL Server DrelerBD",
                        "Estado": "✅ Conectado",
                        "Detalle": "Base de datos DrelerBD en servidor NAZGUL\\SB23 operativa para almacenamiento permanente."
                    })
                except Exception as ex_db:
                    diag_items.append({
                        "Prueba": "6. Conexión SQL Server DrelerBD",
                        "Estado": "ℹ️ Respaldo Local SQLite",
                        "Detalle": f"Sin conexión a DrelerBD ({ex_db}). Operando con SQLite de contingencia."
                    })

                df_diag = pd.DataFrame(diag_items)
                display_table(df_diag, show_total=False)
                has_errors = any("❌" in str(item.get("Estado", "")) for item in diag_items)
                has_warnings = any("⚠️" in str(item.get("Estado", "")) for item in diag_items)
                if has_errors:
                    st.error("Diagnóstico completado con errores. Revise los puntos marcados con ❌ en la tabla (no se sobrescribieron las credenciales guardadas).")
                elif has_warnings:
                    st.warning("Diagnóstico completado con advertencias. Revise los puntos marcados con ⚠️ en la tabla.")
                else:
                    st.success("Diagnóstico de Dreler Cámaras completado exitosamente. Las credenciales y la base de datos están listas y validadas.")



    elif active_section == "Mar-IA":
        section_title("Proveedor IA de Mar-IA")
        st.caption("Configura el modelo principal y un modelo de respaldo. Las claves se guardan en SQLite local de Wally.")
        ai_status = configuration_status()
        if ai_status["configured"]:
            st.success(f"IA configurada: {ai_status['provider']} / {ai_status['model']}")
        else:
            st.warning("La API key de Mar-IA no esta guardada en esta instancia. Las respuestas usaran el motor local.")

        current_provider = get_param("maria_ai_provider", os.getenv("MARIA_AI_PROVIDER", "openai"))
        current_backup_provider = get_param("maria_backup_provider", "openai")

        with st.form("maria_provider_form"):
            provider = st.selectbox(
                "Proveedor principal",
                PROVIDERS,
                index=_provider_index(current_provider),
                format_func=lambda value: PROVIDER_LABELS.get(value, value),
            )
            model = st.text_input(
                "Modelo principal",
                value=get_param("maria_model", DEFAULT_MODELS.get(provider, "")) or DEFAULT_MODELS.get(provider, ""),
            )
            base_url = st.text_input(
                "URL base principal",
                value=get_param("maria_base_url", DEFAULT_URLS.get(provider, "")) or DEFAULT_URLS.get(provider, ""),
            )
            has_main_key = bool(get_param("maria_api_key", "") or os.getenv("MARIA_API_KEY") or os.getenv("OPENAI_API_KEY"))
            if has_main_key:
                st.caption("API Key principal: configurada. Escribe una nueva solo si deseas reemplazarla.")
            api_key = st.text_input("API Key principal", value="", type="password")

            st.markdown("#### Respaldo")
            backup_provider = st.selectbox(
                "Proveedor de respaldo",
                PROVIDERS,
                index=_provider_index(current_backup_provider),
                format_func=lambda value: PROVIDER_LABELS.get(value, value),
            )
            backup_model = st.text_input(
                "Modelo de respaldo opcional",
                value=get_param("maria_backup_model", DEFAULT_MODELS.get(backup_provider, "")) or DEFAULT_MODELS.get(backup_provider, ""),
            )
            backup_base_url = st.text_input(
                "URL base de respaldo",
                value=get_param("maria_backup_base_url", DEFAULT_URLS.get(backup_provider, "")) or DEFAULT_URLS.get(backup_provider, ""),
            )
            has_backup_key = bool(get_param("maria_backup_api_key", "") or os.getenv("OPENAI_API_KEY"))
            if has_backup_key:
                st.caption("API Key de respaldo: configurada. Escribe una nueva solo si deseas reemplazarla.")
            backup_api_key = st.text_input("API Key de respaldo", value="", type="password")

            st.markdown("#### Transcripcion de audio")
            transcription_provider = st.selectbox(
                "Proveedor principal de transcripcion",
                TRANSCRIPTION_PROVIDERS,
                index=TRANSCRIPTION_PROVIDERS.index(
                    get_param("maria_transcription_provider", os.getenv("MARIA_TRANSCRIPTION_PROVIDER", "openai"))
                    if get_param("maria_transcription_provider", os.getenv("MARIA_TRANSCRIPTION_PROVIDER", "openai")) in TRANSCRIPTION_PROVIDERS
                    else "openai"
                ),
                format_func=lambda value: "OpenAI / compatible" if value == "openai" else "Local faster-whisper",
            )
            transcription_model = st.text_input(
                "Modelo de transcripcion principal",
                value=get_param("maria_transcription_model", os.getenv("MARIA_TRANSCRIPTION_MODEL", "gpt-4o-transcribe")) or "gpt-4o-transcribe",
                help="Recomendado para mayor precision: gpt-4o-transcribe.",
            )
            local_transcription_enabled = st.checkbox(
                "Usar faster-whisper local como respaldo",
                value=(get_param("maria_local_transcription_enabled", os.getenv("MARIA_LOCAL_TRANSCRIPTION_ENABLED", "yes")).lower() in {"yes", "si", "true", "1"}),
            )
            local_transcription_model = st.selectbox(
                "Modelo local faster-whisper",
                ["tiny", "base", "small", "medium", "large-v3"],
                index=["tiny", "base", "small", "medium", "large-v3"].index(
                    get_param("maria_local_transcription_model", os.getenv("MARIA_LOCAL_TRANSCRIPTION_MODEL", "small"))
                    if get_param("maria_local_transcription_model", os.getenv("MARIA_LOCAL_TRANSCRIPTION_MODEL", "small")) in ["tiny", "base", "small", "medium", "large-v3"]
                    else "small"
                ),
                help="Recomendado para este servidor: small. Probar medium si se necesita mas precision.",
            )

            st.markdown("#### Personalidad y reglas")
            personality_prompt = st.text_area(
                "Prompt de personalidad de Mar-IA",
                value=get_param("maria_personality_prompt", DEFAULT_MARIA_PERSONALITY_PROMPT),
                height=260,
                help="Este texto define tono, limites y reglas de Mar-IA. No escribas claves secretas aqui.",
            )

            col_save_ai, col_test_ai = st.columns(2)
            with col_save_ai:
                saved = st.form_submit_button("💾 Guardar configuracion Mar-IA", use_container_width=True)
            with col_test_ai:
                tested_ai = st.form_submit_button("🔍 Probar conexion IA", use_container_width=True)

        if tested_ai:
            with st.spinner("Probando conexion con el proveedor de IA..."):
                ok_ai, msg_ai = test_ai_connection(
                    model=model.strip() or DEFAULT_MODELS.get(provider, ""),
                    base_url=base_url.strip() or DEFAULT_URLS.get(provider, ""),
                    api_key=api_key.strip(),
                )
            if ok_ai:
                st.success(msg_ai)
            else:
                st.error(msg_ai)

        if saved:
            set_param("maria_ai_provider", provider, "Proveedor principal de IA para Mar-IA")
            set_param("maria_model", model.strip() or DEFAULT_MODELS.get(provider, ""), "Modelo principal de IA para Mar-IA")
            set_param("maria_base_url", base_url.strip(), "URL base opcional del proveedor principal de Mar-IA")
            if api_key.strip():
                set_param("maria_api_key", api_key.strip(), "API key principal de Mar-IA")
            set_param("maria_backup_provider", backup_provider, "Proveedor secundario de IA para Mar-IA")
            set_param("maria_backup_model", backup_model.strip() or DEFAULT_MODELS.get(backup_provider, ""), "Modelo secundario de IA para Mar-IA")
            set_param("maria_backup_base_url", backup_base_url.strip(), "URL base opcional del proveedor secundario de Mar-IA")
            if backup_api_key.strip():
                set_param("maria_backup_api_key", backup_api_key.strip(), "API key secundaria de Mar-IA")
            set_param("maria_transcription_provider", transcription_provider, "Proveedor principal de transcripcion de audio")
            set_param("maria_transcription_model", transcription_model.strip() or "gpt-4o-transcribe", "Modelo principal de transcripcion de audio")
            set_param(
                "maria_local_transcription_enabled",
                "yes" if local_transcription_enabled else "no",
                "Activar respaldo local con faster-whisper",
            )
            set_param("maria_local_transcription_model", local_transcription_model, "Modelo local de faster-whisper")
            set_param(
                "maria_personality_prompt",
                personality_prompt.strip() or DEFAULT_MARIA_PERSONALITY_PROMPT,
                "Prompt editable de personalidad y reglas de Mar-IA",
            )
            st.success("Configuracion de Mar-IA guardada. Reinicia los servicios para que Telegram tome los cambios.")

        _render_maria_memory_admin()

    elif active_section == "Telegram":
        section_title("Conexion de Mar-IA con Telegram")
        st.caption(
            "Administra el token, la URL y los permisos del canal. "
            "El proceso de Telegram recarga los cambios automaticamente."
        )
        telegram_config = get_telegram_config()

        status_1, status_2, status_3 = st.columns(3)
        status_1.metric("Canal", "Activo" if telegram_config.enabled else "Inactivo")
        status_2.metric("Token", "Configurado" if telegram_config.token else "Pendiente")
        status_3.metric(
            "Acceso",
            "Todos" if telegram_config.allow_all_chats else f"{len(telegram_config.allowed_chat_ids)} chat(s)",
        )

        with st.expander("Parametros requeridos", expanded=True):
            st.markdown(
                """
                1. **Token del bot:** proporcionado por BotFather.
                2. **URL base:** normalmente `https://api.telegram.org`.
                3. **Modo de acceso:** restringido o permitido para todos.
                4. **IDs autorizados:** IDs de usuarios o grupos separados por coma.
                """
            )

        if st.session_state.get("telegram_flash_msg"):
            st.success(st.session_state.pop("telegram_flash_msg"))

        with st.form("telegram_connection_form"):
            telegram_enabled = st.checkbox("Activar canal Telegram", value=telegram_config.enabled)
            st.text_input(
                "Token actual",
                value="Configurado" if telegram_config.token else "No configurado",
                disabled=True,
            )
            telegram_token = st.text_input(
                "Nuevo token del bot",
                value="",
                type="password",
                help="Dejalo vacio para conservar el token actual.",
            )
            telegram_api_url = st.text_input(
                "URL base de Telegram",
                value=telegram_config.api_url or DEFAULT_API_URL,
                help=(
                    "Normalmente https://api.telegram.org. Si pega una URL completa "
                    "/botTOKEN/getMe, Wally conservara solamente la URL base."
                ),
            )
            access_mode = st.radio(
                "Acceso permitido",
                ["Solo chats autorizados", "Todos los chats"],
                index=1 if telegram_config.allow_all_chats else 0,
                help="Se recomienda restringir el acceso a la informacion empresarial.",
            )
            telegram_allowed_ids = st.text_area(
                "IDs de chat autorizados",
                value=", ".join(sorted(telegram_config.allowed_chat_ids)),
                placeholder="123456789, -1001234567890",
            )
            remove_token = st.checkbox("Eliminar el token guardado")
            col_tg_save, col_tg_test = st.columns(2)
            with col_tg_save:
                save_telegram = st.form_submit_button("💾 Guardar conexion", use_container_width=True)
            with col_tg_test:
                test_telegram = st.form_submit_button("🔍 Probar conexion", use_container_width=True)

        effective_token = telegram_token.strip() or telegram_config.token
        normalized_url = normalize_api_url(telegram_api_url)
        parsed_ids = {
            item.strip()
            for item in telegram_allowed_ids.replace("\n", ",").split(",")
            if item.strip()
        }
        invalid_ids = sorted(item for item in parsed_ids if not item.lstrip("-").isdigit())
        allow_all = access_mode == "Todos los chats"

        if test_telegram:
            if remove_token or not effective_token:
                st.error("Ingrese un token para probar la conexion.")
            elif not normalized_url.lower().startswith(("https://", "http://")):
                st.error("La URL base debe comenzar con https:// o http://.")
            else:
                with st.spinner("Probando conexion con Telegram..."):
                    ok, message = test_telegram_connection(effective_token, normalized_url)
                if ok:
                    st.success(message)
                else:
                    st.error(f"No fue posible conectar: {message}")

        if save_telegram:
            errors = []
            if telegram_enabled and remove_token:
                errors.append("No puede activar Telegram y eliminar el token al mismo tiempo.")
            if telegram_enabled and not effective_token:
                errors.append("Debe ingresar el token para activar Telegram.")
            if not normalized_url.lower().startswith(("https://", "http://")):
                errors.append("La URL base debe comenzar con https:// o http://.")
            if invalid_ids:
                errors.append("IDs de chat invalidos: " + ", ".join(invalid_ids))
            if telegram_enabled and not allow_all and not parsed_ids:
                errors.append("Agregue un ID autorizado o seleccione acceso para todos.")

            if errors:
                for error in errors:
                    st.error(error)
            else:
                set_param("telegram_enabled", "yes" if telegram_enabled else "no", "Activar canal Telegram de Mar-IA")
                set_param("telegram_api_url", normalized_url, "URL base editable de Telegram")
                set_param("telegram_allow_all_chats", "yes" if allow_all else "no", "Permitir cualquier chat")
                set_param(
                    "telegram_allowed_chat_ids",
                    ",".join(sorted(parsed_ids)),
                    "IDs autorizados para consultar Mar-IA",
                )
                if remove_token:
                    set_param("telegram_bot_token", "", "Token del bot de Telegram")
                elif telegram_token.strip():
                    set_param("telegram_bot_token", telegram_token.strip(), "Token del bot de Telegram")
                st.session_state["telegram_flash_msg"] = "Conexion de Telegram guardada."
                st.rerun()

    elif active_section == "CRM":
        section_title("Parametros CRM")
        quota = int(get_param("crm_cuota_diaria_vendedor", "60") or 60)
        new_quota = st.number_input("Cuota diaria igual para todos los vendedores", min_value=1, max_value=500, value=quota)
        if st.button("Guardar cuota CRM"):
            set_param("crm_cuota_diaria_vendedor", str(int(new_quota)), "Cuota diaria igual para todos los vendedores")
            st.success("Cuota CRM guardada.")
        st.write("Reglas activas:")
        st.markdown(
            """
            - El sistema sugiere clientes y el administrador aprueba.
            - Prioridad: mas dias sin compra, mayor venta historica, mayor cantidad de facturas, celular primero.
            - Cliente asignado a una sola sucursal: sucursal preferida.
            - Vendedor responsable: vendedor de la ultima factura.
            """
        )

    elif active_section == "Sucursales":
        section_title("Sucursales e Infraestructura (m²)")
        st.caption(
            "Administra la superficie en metros cuadrados (m²) de cada tienda (utilizada para el cálculo de Ventas por m²) "
            "y el estado de activación de sucursales en la plataforma Wally."
        )
        try:
            branch_frame = branch_config_frame(discover_official_branches())
        except Exception as exc:
            st.error("No se pudo cargar el catálogo de sucursales.")
            st.exception(exc)
            branch_frame = branch_config_frame([])

        from modules.diagnostico_tienda import _get_store_m2

        if not branch_frame.empty and "Sucursal" in branch_frame.columns:
            branch_frame["Metros Cuadrados (m²)"] = branch_frame["Sucursal"].map(lambda b: _get_store_m2(b))

        cols_order = [c for c in ["Sucursal", "Metros Cuadrados (m²)", "Activa"] if c in branch_frame.columns]
        branch_frame = branch_frame[cols_order]

        col_table, col_form = st.columns([1.3, 1.0], gap="medium")

        with col_table:
            st.markdown("##### 📋 Catálogo General de Sucursales")
            edited_branches = st.data_editor(
                branch_frame,
                use_container_width=True,
                hide_index=True,
                num_rows="fixed",
                column_config={
                    "Sucursal": st.column_config.TextColumn("Tienda / Sucursal", disabled=True),
                    "Metros Cuadrados (m²)": st.column_config.NumberColumn(
                        "Metros Cuadrados (m²)",
                        min_value=0.0,
                        max_value=5000.0,
                        step=1.0,
                        format="%.1f m²",
                        help="Superficie física de la tienda en metros cuadrados (0 para sucursales sin espacio físico).",
                    ),
                    "Activa": st.column_config.CheckboxColumn(
                        "Estado Activo",
                        help="Activa: Incluida en reportes. Inactiva: Excluida.",
                        default=True,
                    ),
                },
                key="app_sucursal_config_editor",
            )
            active_count = int(edited_branches["Activa"].fillna(False).astype(bool).sum()) if not edited_branches.empty else 0
            st.caption(f"📍 Sucursales Activas: **{active_count}** de **{len(edited_branches)}** registradas.")
            
            if st.button("💾 Guardar Cambios en Tabla Completa", type="primary", key="btn_save_all_branches", use_container_width=True):
                save_branch_config(edited_branches)
                for _, row in edited_branches.iterrows():
                    b_name = str(row.get("Sucursal", "")).strip()
                    val_raw = row.get("Metros Cuadrados (m²)", 0.0)
                    m2_val = float(val_raw) if val_raw is not None and not pd.isna(val_raw) else 0.0
                    if b_name:
                        set_param(f"m2_{b_name.lower().replace(' ', '_')}", f"{m2_val:.1f}", f"Metros cuadrados de {b_name}")
                db.clear_query_cache()
                st.success("✅ Configuración e infraestructura de sucursales guardadas exitosamente.")
                st.rerun()

        with col_form:
            st.markdown("##### ✏️ Modificar Información de Tienda")
            st.caption("Selecciona una tienda específica para actualizar su información y guardar los cambios.")
            if not branch_frame.empty:
                branch_list = branch_frame["Sucursal"].tolist()
                selected_edit_branch = st.selectbox("Seleccionar Tienda a Modificar", options=branch_list, key="cfg_branch_select")
                curr_m2 = _get_store_m2(selected_edit_branch)
                curr_active = bool(branch_frame.loc[branch_frame["Sucursal"] == selected_edit_branch, "Activa"].values[0]) if not branch_frame.loc[branch_frame["Sucursal"] == selected_edit_branch].empty else True

                with st.form("form_edit_single_branch"):
                    st.text_input("Tienda Seleccionada", value=selected_edit_branch, disabled=True)
                    new_m2_val = st.number_input("Metros Cuadrados (m²)", min_value=0.0, max_value=5000.0, value=float(curr_m2), step=1.0, format="%.1f")
                    new_active_val = st.checkbox("Incluir tienda activa en Wally", value=curr_active)
                    submit_single = st.form_submit_button("💾 Guardar Tienda Seleccionada", use_container_width=True)

                    if submit_single:
                        set_param(f"m2_{selected_edit_branch.lower().replace(' ', '_')}", f"{new_m2_val:.1f}", f"Metros cuadrados de {selected_edit_branch}")
                        branch_frame.loc[branch_frame["Sucursal"] == selected_edit_branch, "Activa"] = new_active_val
                        save_branch_config(branch_frame)
                        db.clear_query_cache()
                        st.success(f"✅ Información de {selected_edit_branch} guardada exitosamente ({new_m2_val:.1f} m²).")
                        st.rerun()

    elif active_section == "Presupuesto":
        presupuesto.render_import_admin()

    elif active_section == "Traslados":
        _render_traslados_priority_manager()

    elif active_section == "Rotación Derivada":
        section_title("Configuración de Rotación Derivada")
        st.caption("Ajusta los umbrales globales por defecto para clasificar las referencias de inventario.")

        try:
            current_vel = float(get_param("rot_threshold_vel", "1.0"))
        except ValueError:
            current_vel = 1.0

        try:
            current_inv = int(get_param("rot_threshold_inv", "30"))
        except ValueError:
            current_inv = 30

        with st.form("rot_thresholds_form"):
            vel_threshold_admin = st.slider(
                "Umbral de Velocidad por Defecto (% de entradas / día)",
                0.0, 10.0, current_vel, 0.1,
                key="rot_threshold_vel_admin"
            )
            inv_threshold_admin = st.slider(
                "Umbral de Inventario por Defecto (% de entradas)",
                0, 100, current_inv, 5,
                key="rot_threshold_inv_admin"
            )

            submitted_rot = st.form_submit_button("Guardar Umbrales de Rotación")
            if submitted_rot:
                set_param("rot_threshold_vel", f"{vel_threshold_admin:.2f}", "Umbral de velocidad de venta por defecto (% entradas/dia)")
                set_param("rot_threshold_inv", str(inv_threshold_admin), "Umbral de inventario remanente por defecto (% entradas)")
                st.success("Umbrales de rotación guardados exitosamente.")

    elif active_section == "Ponderación Score 360°":
        _render_score_360_config()

    elif active_section == "Datos locales":
        section_title("SQLite local")
        st.write(f"Base local: `{sqlite_path()}`")
        local_tables = [
            "app_parametros",
            "referencia_basicos",
            "crm_asignaciones",
            "crm_gestiones",
            "meta_sucursal",
            "meta_vendedor",
            "meta_linea",
            "pto_sucursal",
            "pto_vendedor",
            "pto_linea_sucursal",
            "presupuesto_importacion_log",
            "presupuesto_importacion_error",
            "traslado_prioridad_sucursal",
            "app_sucursal_config",
        ]
        selected_local_table = st.selectbox("Seleccione tabla local a inspeccionar", local_tables, key="config_local_table_sel")
        table = _masked_parameter_table() if selected_local_table == "app_parametros" else read_table(selected_local_table)
        st.caption(f"Total de registros en `{selected_local_table}`: **{len(table):,}** (mostrando hasta 500 filas).")
        st.dataframe(table.head(500), use_container_width=True, hide_index=True, height=340)

    elif active_section == "Colaboradores":
        _render_colaboradores_turnos()

    elif active_section == "Roles y Usuarios":
        _render_roles_console()

    elif active_section == "Cargue de Pedidos & Liberaciones":
        _render_tab_cargue_pedidos()

    elif active_section == "Importar Básicos":
        _render_tab_importar_basicos()


def _render_traslados_priority_manager() -> None:
    section_title("Jerarquía y prioridad de tiendas para traslados")
    st.caption(
        "El orden vertical define automáticamente la prioridad: la 1.ª tienda recibe primero (Prioridad 1), "
        "la 2.ª es Prioridad 2 y así sucesivamente. Las tiendas excluidas quedan en Prioridad 0 (no reciben ni envían)."
    )

    try:
        saved_df = load_branch_priorities(official_branches())
    except Exception as exc:
        st.error("No se pudieron cargar tiendas desde la vista de existencias.")
        st.exception(exc)
        saved_df = read_table("traslado_prioridad_sucursal").rename(
            columns={"sucursal": "Sucursal", "prioridad": "Prioridad"}
        )

    if saved_df.empty:
        st.info("No se encontraron sucursales disponibles para configurar.")
        return

    saved_active = saved_df[saved_df["Prioridad"].astype(int) > 0]["Sucursal"].tolist()
    saved_excluded = saved_df[saved_df["Prioridad"].astype(int) <= 0]["Sucursal"].tolist()
    all_known = set(saved_active) | set(saved_excluded)

    if "traslados_active_order" not in st.session_state or "traslados_excluded_order" not in st.session_state:
        st.session_state["traslados_active_order"] = list(saved_active)
        st.session_state["traslados_excluded_order"] = list(saved_excluded)
    else:
        # Sincronizar cualquier sucursal nueva o eliminada desde WallyBD sin perder el orden editado
        cur_active = [b for b in st.session_state["traslados_active_order"] if b in all_known]
        cur_excluded = [b for b in st.session_state["traslados_excluded_order"] if b in all_known and b not in cur_active]
        missing = [b for b in saved_active + saved_excluded if b not in cur_active and b not in cur_excluded]
        for b in missing:
            if b in saved_active:
                cur_active.append(b)
            else:
                cur_excluded.append(b)
        st.session_state["traslados_active_order"] = cur_active
        st.session_state["traslados_excluded_order"] = cur_excluded

    def _move_branch(index: int, delta: int) -> None:
        items = list(st.session_state["traslados_active_order"])
        new_idx = index + delta
        if 0 <= index < len(items) and 0 <= new_idx < len(items):
            items[index], items[new_idx] = items[new_idx], items[index]
            st.session_state["traslados_active_order"] = items

    def _move_branch_top(index: int) -> None:
        items = list(st.session_state["traslados_active_order"])
        if 0 < index < len(items):
            item = items.pop(index)
            items.insert(0, item)
            st.session_state["traslados_active_order"] = items

    def _exclude_branch(branch_name: str) -> None:
        active_list = [b for b in st.session_state["traslados_active_order"] if b != branch_name]
        excluded_list = list(st.session_state["traslados_excluded_order"])
        if branch_name not in excluded_list:
            excluded_list.append(branch_name)
        excluded_list.sort(key=branch_sort_key)
        st.session_state["traslados_active_order"] = active_list
        st.session_state["traslados_excluded_order"] = excluded_list

    def _include_branch(branch_name: str) -> None:
        excluded_list = [b for b in st.session_state["traslados_excluded_order"] if b != branch_name]
        active_list = list(st.session_state["traslados_active_order"])
        if branch_name not in active_list:
            active_list.append(branch_name)
        st.session_state["traslados_active_order"] = active_list
        st.session_state["traslados_excluded_order"] = excluded_list

    def _reset_order() -> None:
        st.session_state["traslados_active_order"] = list(saved_active)
        st.session_state["traslados_excluded_order"] = list(saved_excluded)

    active_order = st.session_state["traslados_active_order"]
    excluded_order = st.session_state["traslados_excluded_order"]
    has_unsaved = (active_order != saved_active) or (set(excluded_order) != set(saved_excluded))

    if st.session_state.get("traslados_flash_msg"):
        st.success(st.session_state.pop("traslados_flash_msg"))

    m1, m2, m3 = st.columns([1, 1, 2])
    with m1:
        metric_card("Tiendas Activas", number(len(active_order)), "Reciben y envían", positive=True)
    with m2:
        metric_card("Excluidas (Prio 0)", number(len(excluded_order)), "Sin participación")
    with m3:
        if has_unsaved:
            st.warning("⚠️ **Tienes cambios de jerarquía sin guardar.** Haz clic en **Guardar jerarquía de traslados** para aplicarlos.")
        else:
            st.info("✅ **Jerarquía sincronizada.** Usa los botones **⬆️ / ⬇️ / ⏫** para reordenar las tiendas.")

    st.markdown("#### 🏆 Jerarquía de Tiendas Activas (1.ª = Prioridad 1)")
    if not active_order:
        st.warning("No hay tiendas activas. Activa al menos una tienda desde la lista de excluidas abajo.")
    else:
        hdr = st.columns([0.11, 0.43, 0.10, 0.10, 0.11, 0.15])
        hdr[0].markdown("**Prioridad**")
        hdr[1].markdown("**Sucursal**")
        hdr[2].markdown("**Subir**")
        hdr[3].markdown("**Bajar**")
        hdr[4].markdown("**Inicio**")
        hdr[5].markdown("**Acción**")

        total_active = len(active_order)
        for idx, branch in enumerate(active_order):
            prio = idx + 1
            badge_bg = "#6c1c36" if prio <= 3 else "#334155"
            c_rank, c_name, c_up, c_down, c_top, c_excl = st.columns(
                [0.11, 0.43, 0.10, 0.10, 0.11, 0.15],
                vertical_alignment="center",
            )
            with c_rank:
                st.markdown(
                    f"<span style='display:inline-block;min-width:36px;text-align:center;"
                    f"background:{badge_bg};color:#ffffff;font-weight:800;font-size:13px;"
                    f"padding:4px 10px;border-radius:999px;font-variant-numeric:tabular-nums;'>#{prio}</span>",
                    unsafe_allow_html=True,
                )
            with c_name:
                st.markdown(f"<div style='font-weight:700;font-size:14px;color:#0f172a;'>{branch}</div>", unsafe_allow_html=True)
            with c_up:
                st.button(
                    "⬆️",
                    key=f"tr_up_{branch}",
                    disabled=(idx == 0),
                    use_container_width=True,
                    help="Subir 1 posición",
                    on_click=_move_branch,
                    args=(idx, -1),
                )
            with c_down:
                st.button(
                    "⬇️",
                    key=f"tr_down_{branch}",
                    disabled=(idx == total_active - 1),
                    use_container_width=True,
                    help="Bajar 1 posición",
                    on_click=_move_branch,
                    args=(idx, 1),
                )
            with c_top:
                st.button(
                    "⏫",
                    key=f"tr_top_{branch}",
                    disabled=(idx == 0),
                    use_container_width=True,
                    help="Mover al 1.er lugar (Prioridad 1)",
                    on_click=_move_branch_top,
                    args=(idx,),
                )
            with c_excl:
                st.button(
                    "🚫 Excluir",
                    key=f"tr_excl_{branch}",
                    type="secondary",
                    use_container_width=True,
                    help="Pasar a Prioridad 0 (excluida)",
                    on_click=_exclude_branch,
                    args=(branch,),
                )

    st.markdown("<br>", unsafe_allow_html=True)
    btn_save_col, btn_reset_col = st.columns([2, 1])
    with btn_save_col:
        if st.button("💾 Guardar jerarquía de traslados", type="primary", use_container_width=True, key="btn_save_traslados_hierarchy"):
            frame_to_save = build_priority_frame(active_order, excluded_order)
            save_branch_priorities(frame_to_save)
            st.session_state["traslados_flash_msg"] = (
                f"✅ Jerarquía guardada correctamente ({len(active_order)} tiendas activas ordenadas del #1 al #{len(active_order)} "
                f"y {len(excluded_order)} excluidas en Prioridad 0)."
            )
            st.rerun()
    with btn_reset_col:
        st.button(
            "↩️ Restablecer orden guardado",
            type="secondary",
            use_container_width=True,
            disabled=not has_unsaved,
            key="btn_reset_traslados_hierarchy",
            on_click=_reset_order,
        )

    st.markdown("---")
    with st.expander(f"🚫 Tiendas y Bodegas Excluidas — Prioridad 0 ({len(excluded_order)})", expanded=True):
        st.caption("Estas ubicaciones no reciben ni envían mercadería. Haz clic en **➕ Activar** para agregarlas al final de la jerarquía.")
        if not excluded_order:
            st.info("No hay sucursales excluidas.")
        else:
            ex_cols = st.columns(2)
            for idx, branch in enumerate(excluded_order):
                with ex_cols[idx % 2]:
                    rc1, rc2 = st.columns([0.65, 0.35], vertical_alignment="center")
                    with rc1:
                        st.markdown(f"<div style='font-weight:600;color:#475569;padding:4px 0;'>• {branch} <small>(Prio 0)</small></div>", unsafe_allow_html=True)
                    with rc2:
                        st.button(
                            "➕ Activar",
                            key=f"tr_incl_{branch}",
                            type="secondary",
                            use_container_width=True,
                            on_click=_include_branch,
                            args=(branch,),
                        )


def _render_score_360_config() -> None:
    section_title("Parametrización y Ponderación del Score de Salud 360°")
    st.caption("Modifique los umbrales, bonificaciones y penalizaciones para el cálculo del Score de Salud de Tiendas (0-100 pts).")

    cur_base = float(get_param("health_score_base", "70") or 70)
    cur_sales_growth_high_pct = float(get_param("health_sales_growth_high_pct", "10.0") or 10.0)
    cur_sales_growth_high_pts = float(get_param("health_sales_growth_high_pts", "15.0") or 15.0)
    cur_sales_growth_med_pts = float(get_param("health_sales_growth_med_pts", "8.0") or 8.0)
    cur_sales_drop_pts = float(get_param("health_sales_drop_pts", "10.0") or 10.0)

    cur_upt_high_val = float(get_param("health_upt_high_val", "2.2") or 2.2)
    cur_upt_high_pts = float(get_param("health_upt_high_pts", "10.0") or 10.0)
    cur_upt_med_val = float(get_param("health_upt_med_val", "1.8") or 1.8)
    cur_upt_med_pts = float(get_param("health_upt_med_pts", "5.0") or 5.0)
    cur_upt_low_pts = float(get_param("health_upt_low_pts", "8.0") or 8.0)

    cur_inv_old_good_pct = float(get_param("health_inv_old_good_pct", "20.0") or 20.0)
    cur_inv_old_good_pts = float(get_param("health_inv_old_good_pts", "5.0") or 5.0)
    cur_inv_old_bad_pct = float(get_param("health_inv_old_bad_pct", "35.0") or 35.0)
    cur_inv_old_bad_pts = float(get_param("health_inv_old_bad_pts", "12.0") or 12.0)

    cur_crm_risk_pct = float(get_param("health_crm_risk_pct", "30.0") or 30.0)
    cur_crm_risk_pts = float(get_param("health_crm_risk_pts", "5.0") or 5.0)

    cur_badge_optima_min = float(get_param("health_badge_optima_min", "80.0") or 80.0)
    cur_badge_atencion_min = float(get_param("health_badge_atencion_min", "60.0") or 60.0)

    cur_badge_optima_text = get_param("health_badge_optima_text", "🟢 TIENDA ÓPTIMA") or "🟢 TIENDA ÓPTIMA"
    cur_badge_optima_color = get_param("health_badge_optima_color", "#27ae60") or "#27ae60"
    cur_badge_atencion_text = get_param("health_badge_atencion_text", "🟡 TIENDA EN ATENCIÓN") or "🟡 TIENDA EN ATENCIÓN"
    cur_badge_atencion_color = get_param("health_badge_atencion_color", "#d35400") or "#d35400"
    cur_badge_critica_text = get_param("health_badge_critica_text", "🔴 TIENDA CRÍTICA") or "🔴 TIENDA CRÍTICA"
    cur_badge_critica_color = get_param("health_badge_critica_color", "#c0392b") or "#c0392b"

    st.markdown("##### 🎨 Temas Rápidos de Visualización")
    col_t1, col_t2, col_t3, col_t4 = st.columns(4)
    with col_t1:
        if st.button("🟢 Semáforo Tradicional", use_container_width=True):
            set_param("health_badge_optima_color", "#27ae60", "Color HEX para Tienda Óptima")
            set_param("health_badge_atencion_color", "#d35400", "Color HEX para Tienda en Atención")
            set_param("health_badge_critica_color", "#c0392b", "Color HEX para Tienda Crítica")
            st.success("Tema Tradicional aplicado.")
            st.rerun()
    with col_t2:
        if st.button("🔷 Corporativo Azul", use_container_width=True):
            set_param("health_badge_optima_color", "#2980b9", "Color HEX para Tienda Óptima")
            set_param("health_badge_atencion_color", "#f39c12", "Color HEX para Tienda en Atención")
            set_param("health_badge_critica_color", "#7f8c8d", "Color HEX para Tienda Crítica")
            st.success("Tema Corporativo Azul aplicado.")
            st.rerun()
    with col_t3:
        if st.button("⚡ Neón Ejecutivo", use_container_width=True):
            set_param("health_badge_optima_color", "#00e676", "Color HEX para Tienda Óptima")
            set_param("health_badge_atencion_color", "#ffea00", "Color HEX para Tienda en Atención")
            set_param("health_badge_critica_color", "#ff1744", "Color HEX para Tienda Crítica")
            st.success("Tema Neón Ejecutivo aplicado.")
            st.rerun()
    with col_t4:
        if st.button("👑 Elegante Púrpura", use_container_width=True):
            set_param("health_badge_optima_color", "#8e44ad", "Color HEX para Tienda Óptima")
            set_param("health_badge_atencion_color", "#e67e22", "Color HEX para Tienda en Atención")
            set_param("health_badge_critica_color", "#95a5a6", "Color HEX para Tienda Crítica")
            st.success("Tema Elegante Púrpura aplicado.")
            st.rerun()

    with st.form("form_health_score_config"):
        st.markdown("##### 1. Puntaje Base e Insignias del Semáforo")
        col_b1, col_b2, col_b3 = st.columns(3)
        with col_b1:
            val_base = st.number_input("Puntaje Base Inicial (0-100 pts)", min_value=0.0, max_value=100.0, value=cur_base, step=1.0)
        with col_b2:
            val_badge_optima = st.number_input("Mínimo Puntos Tienda Óptima (🟢)", min_value=0.0, max_value=100.0, value=cur_badge_optima_min, step=1.0)
        with col_b3:
            val_badge_atencion = st.number_input("Mínimo Puntos Tienda en Atención (🟡)", min_value=0.0, max_value=100.0, value=cur_badge_atencion_min, step=1.0)

        st.markdown("##### 2. Personalización Visual de Insignias y Colores (Visualización del Cliente)")
        col_clr1, col_clr2, col_clr3 = st.columns(3)
        with col_clr1:
            val_optima_text = st.text_input("Texto Insignia Nivel 1 (Óptima)", value=cur_badge_optima_text)
            val_optima_color = st.color_picker("Color Insignia Nivel 1 (Óptima)", value=cur_badge_optima_color)
        with col_clr2:
            val_atencion_text = st.text_input("Texto Insignia Nivel 2 (Atención)", value=cur_badge_atencion_text)
            val_atencion_color = st.color_picker("Color Insignia Nivel 2 (Atención)", value=cur_badge_atencion_color)
        with col_clr3:
            val_critica_text = st.text_input("Texto Insignia Nivel 3 (Crítica)", value=cur_badge_critica_text)
            val_critica_color = st.color_picker("Color Insignia Nivel 3 (Crítica)", value=cur_badge_critica_color)

        st.markdown("##### 3. Pilar de Ventas (Crecimiento vs Año Anterior)")
        col_v1, col_v2, col_v3, col_v4 = st.columns(4)
        with col_v1:
            val_sales_growth_high_pct = st.number_input("Umbral Crecimiento Alto (%)", value=cur_sales_growth_high_pct, step=1.0)
        with col_v2:
            val_sales_growth_high_pts = st.number_input("Puntos Crecimiento Alto (+pts)", value=cur_sales_growth_high_pts, step=1.0)
        with col_v3:
            val_sales_growth_med_pts = st.number_input("Puntos Crecimiento Moderado (+pts)", value=cur_sales_growth_med_pts, step=1.0)
        with col_v4:
            val_sales_drop_pts = st.number_input("Penalización Caída Ventas (-pts)", value=cur_sales_drop_pts, step=1.0)

        st.markdown("##### 4. Pilar Comercial (UPT - Unidades por Ticket)")
        col_u1, col_u2, col_u3, col_u4, col_u5 = st.columns(5)
        with col_u1:
            val_upt_high_val = st.number_input("Umbral UPT Alto (unid/fac)", value=cur_upt_high_val, step=0.1)
        with col_u2:
            val_upt_high_pts = st.number_input("Puntos UPT Alto (+pts)", value=cur_upt_high_pts, step=1.0)
        with col_u3:
            val_upt_med_val = st.number_input("Umbral UPT Aceptable", value=cur_upt_med_val, step=0.1)
        with col_u4:
            val_upt_med_pts = st.number_input("Puntos UPT Aceptable (+pts)", value=cur_upt_med_pts, step=1.0)
        with col_u5:
            val_upt_low_pts = st.number_input("Penalización UPT Bajo (-pts)", value=cur_upt_low_pts, step=1.0)

        st.markdown("##### 5. Pilar de Inventarios (Mercadería > 90 Días)")
        col_i1, col_i2, col_i3, col_i4 = st.columns(4)
        with col_i1:
            val_inv_old_good_pct = st.number_input("Máx % Stock Antiguo Bueno (%)", value=cur_inv_old_good_pct, step=1.0)
        with col_i2:
            val_inv_old_good_pts = st.number_input("Puntos Buena Rotación (+pts)", value=cur_inv_old_good_pts, step=1.0)
        with col_i3:
            val_inv_old_bad_pct = st.number_input("Mín % Stock Antiguo Crítico (%)", value=cur_inv_old_bad_pct, step=1.0)
        with col_i4:
            val_inv_old_bad_pts = st.number_input("Penalización Sobrestock (-pts)", value=cur_inv_old_bad_pts, step=1.0)

        st.markdown("##### 6. Pilar de Fidelización CRM (Clientes en Riesgo)")
        col_c1, col_c2 = st.columns(2)
        with col_c1:
            val_crm_risk_pct = st.number_input("Umbral Clientes en Riesgo (%)", value=cur_crm_risk_pct, step=1.0)
        with col_c2:
            val_crm_risk_pts = st.number_input("Penalización Riesgo CRM (-pts)", value=cur_crm_risk_pts, step=1.0)

        btn_save = st.form_submit_button("💾 Guardar Configuración de Ponderación y Colores", use_container_width=True)
        if btn_save:
            try:
                set_param("health_score_base", str(val_base), "Puntaje base inicial del Score de Salud 360")
                set_param("health_sales_growth_high_pct", str(val_sales_growth_high_pct), "Umbral Crecimiento Alto de Ventas (%)")
                set_param("health_sales_growth_high_pts", str(val_sales_growth_high_pts), "Puntos por Crecimiento Alto (+pts)")
                set_param("health_sales_growth_med_pts", str(val_sales_growth_med_pts), "Puntos por Crecimiento Moderado (+pts)")
                set_param("health_sales_drop_pts", str(val_sales_drop_pts), "Penalización por Caída en Ventas (-pts)")

                set_param("health_upt_high_val", str(val_upt_high_val), "Umbral UPT Alto (unidades/ticket)")
                set_param("health_upt_high_pts", str(val_upt_high_pts), "Puntos por UPT Alto (+pts)")
                set_param("health_upt_med_val", str(val_upt_med_val), "Umbral UPT Aceptable (unidades/ticket)")
                set_param("health_upt_med_pts", str(val_upt_med_pts), "Puntos por UPT Aceptable (+pts)")
                set_param("health_upt_low_pts", str(val_upt_low_pts), "Penalización por UPT Bajo (-pts)")

                set_param("health_inv_old_good_pct", str(val_inv_old_good_pct), "Máximo % Stock Antiguo >90d aceptable (%)")
                set_param("health_inv_old_good_pts", str(val_inv_old_good_pts), "Puntos por Buena Rotación de Inventario (+pts)")
                set_param("health_inv_old_bad_pct", str(val_inv_old_bad_pct), "Mínimo % Stock Antiguo >90d crítico (%)")
                set_param("health_inv_old_bad_pts", str(val_inv_old_bad_pts), "Penalización por Sobrestock Antiguo (-pts)")

                set_param("health_crm_risk_pct", str(val_crm_risk_pct), "Umbral Clientes CRM en Riesgo (%)")
                set_param("health_crm_risk_pts", str(val_crm_risk_pts), "Penalización por Clientes en Riesgo (-pts)")

                set_param("health_badge_optima_min", str(val_badge_optima), "Mínimo de Puntos para Tienda Óptima")
                set_param("health_badge_atencion_min", str(val_badge_atencion), "Mínimo de Puntos para Tienda en Atención")

                set_param("health_badge_optima_text", str(val_optima_text), "Texto de insignia para Tienda Óptima")
                set_param("health_badge_optima_color", str(val_optima_color), "Color HEX de insignia para Tienda Óptima")
                set_param("health_badge_atencion_text", str(val_atencion_text), "Texto de insignia para Tienda en Atención")
                set_param("health_badge_atencion_color", str(val_atencion_color), "Color HEX de insignia para Tienda en Atención")
                set_param("health_badge_critica_text", str(val_critica_text), "Texto de insignia para Tienda Crítica")
                set_param("health_badge_critica_color", str(val_critica_color), "Color HEX de insignia para Tienda Crítica")

                db.clear_query_cache()
                st.success("Configuración de ponderación, textos y colores guardada exitosamente.")
                st.rerun()
            except Exception as exc:
                st.error(f"Error al guardar la configuración: {exc}")


def _render_maria_memory_admin() -> None:
    section_title("Memoria e historial de Mar-IA")
    history_tab, memory_tab = st.tabs(["Historial", "Memoria"])

    with history_tab:
        history = recent_conversations(limit=50, user_id="local")
        if history.empty:
            st.caption("Aun no hay conversaciones registradas.")
        else:
            st.dataframe(history, use_container_width=True, hide_index=True)

    with memory_tab:
        snapshot = memory_snapshot(user_id="local")
        short_tab, medium_tab, permanent_tab, add_tab = st.tabs(
            ["Corto plazo", "Mediano plazo", "Permanente", "Agregar"]
        )
        with short_tab:
            if snapshot.short_term.empty:
                st.caption("Sin memoria de corto plazo.")
            else:
                st.dataframe(snapshot.short_term, use_container_width=True, hide_index=True)
        with medium_tab:
            if snapshot.medium_term.empty:
                st.caption("Sin memoria de mediano plazo.")
            else:
                st.dataframe(snapshot.medium_term, use_container_width=True, hide_index=True)
        with permanent_tab:
            if snapshot.permanent.empty:
                st.caption("Sin memoria permanente.")
            else:
                st.dataframe(snapshot.permanent, use_container_width=True, hide_index=True)
        with add_tab:
            with st.form("config_maria_memory_form", clear_on_submit=True):
                memory_type = st.selectbox(
                    "Tipo de memoria",
                    ["medium", "permanent"],
                    format_func=lambda value: "Mediano plazo" if value == "medium" else "Permanente",
                    key="config_maria_memory_type",
                )
                key_text = st.text_input(
                    "Clave",
                    placeholder="preferred_branch",
                    key="config_maria_memory_key",
                )
                value_text = st.text_area(
                    "Valor",
                    placeholder="OAKLAND",
                    key="config_maria_memory_value",
                )
                days = st.number_input(
                    "Dias de vigencia",
                    min_value=1,
                    max_value=3650,
                    value=90,
                    disabled=memory_type == "permanent",
                    key="config_maria_memory_days",
                )
                submitted = st.form_submit_button("Guardar memoria")
                if submitted:
                    if not key_text.strip() or not value_text.strip():
                        st.warning("Debe indicar clave y valor.")
                    else:
                        remember(
                            memory_type=memory_type,
                            key_text=key_text,
                            value_text=value_text,
                            user_id="local",
                            days=int(days),
                        )
                        st.success("Memoria guardada.")


def _render_colaboradores_turnos() -> None:
    import pandas as pd
    section_title("Turnos de Colaboradores")
    st.caption("Administra los turnos de trabajo (Diurno, Mixto, Completo o Nocturno) de los colaboradores del ERP.")

    try:
        df = db.read_sql("SELECT * FROM dbo.VwColaboradoresTurno ORDER BY ABS(CODIGO) ASC")
    except Exception as exc:
        st.error(f"Error al cargar vista de colaboradores: {exc}")
        return

    if df.empty:
        st.warning("No se encontraron colaboradores.")
        return

    # Filter by active status
    col_filter, col_download = st.columns([0.5, 0.5])
    with col_filter:
        estado_filter = st.selectbox(
            "Filtrar por estado del colaborador",
            options=["Todos", "Solo activos", "Solo inactivos"],
            index=1,  # Default to Solo activos
            key="colab_estado_filter"
        )

    with col_download:
        # Filter active sellers (Cargo == 'Vendedor' and Activo == True)
        df_vendedores = df[(df["Activo"] == True) & (df["Cargo"].str.strip().str.upper() == "VENDEDOR")].copy()
        df_excel = df_vendedores[["CODIGO", "Nombre", "Cargo", "Sucursal", "Turno"]].copy()
        df_excel.columns = ["Codigo", "Colaborador", "Cargo", "Sucursal", "Turno"]
        
        import io
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df_excel.to_excel(writer, index=False, sheet_name='Vendedores')
        excel_data = output.getvalue()
        
        st.markdown("<div style='height: 24px;'></div>", unsafe_allow_html=True)
        st.download_button(
            label="📥 Descargar Excel Vendedores Activos",
            data=excel_data,
            file_name="Vendedores_Activos.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
            key="download_vendedores_excel"
        )

    if estado_filter == "Solo activos":
        df_filtered = df[df["Activo"] == True]
    elif estado_filter == "Solo inactivos":
        df_filtered = df[df["Activo"] == False]
    else:
        df_filtered = df

    st.write("### Listado de Colaboradores y Turnos")
    if df_filtered.empty:
        st.info("No hay colaboradores que coincidan con el filtro seleccionado.")
    else:
        df_display = df_filtered.copy()
        if "Fecha Creacion" in df_display.columns:
            df_display["Fecha Creacion"] = pd.to_datetime(df_display["Fecha Creacion"].astype("datetime64[ns]"), errors="coerce").dt.strftime("%Y-%m-%d %H:%M")
        if "Fecha de alta" in df_display.columns:
            df_display["Fecha de alta"] = pd.to_datetime(df_display["Fecha de alta"].astype("datetime64[ns]"), errors="coerce").dt.strftime("%Y-%m-%d %H:%M").fillna("Sin ventas")
        if "Activo" in df_display.columns:
            df_display["Activo"] = df_display["Activo"].map(lambda x: "Activo" if x else "Inactivo")

        # Format values to match display_table aesthetics
        from services.ui import _format_value
        formatted = df_display.copy()
        for col in formatted.columns:
            formatted[col] = formatted[col].map(lambda val, c=col: _format_value(val, c))
        
        numeric_columns = [col for col in df_filtered.columns if pd.api.types.is_numeric_dtype(df_filtered[col])]
        styler = formatted.style
        if numeric_columns:
            styler = styler.set_properties(subset=numeric_columns, **{"text-align": "right"})
            
        event = st.dataframe(
            styler,
            use_container_width=True,
            hide_index=True,
            height=350,
            on_select="rerun",
            selection_mode="single-row",
            key="colab_table"
        )
        
        # Handle selection
        selected_row_idx = None
        if event and hasattr(event, "selection") and "rows" in event.selection and event.selection["rows"]:
            selected_row_idx = event.selection["rows"][0]
            
        if selected_row_idx is not None and selected_row_idx < len(df_filtered):
            selected_codigo = int(df_filtered.iloc[selected_row_idx]["CODIGO"])
            st.session_state["selected_colab_code_state"] = selected_codigo

    st.markdown("---")
    st.write("### Asignar o Cambiar Turno y Estado")

    colab_options = []
    for _, row in df_filtered.iterrows():
        cod = int(row["CODIGO"])
        name = str(row["Nombre"])
        cargo = str(row["Cargo"])
        status_label = "Activo" if row["Activo"] else "Inactivo"
        colab_options.append((cod, f"{name} (Código: {cod} - Puesto: {cargo} - {status_label})"))

    if not colab_options:
        st.warning("No hay colaboradores disponibles para asignar turnos o cambiar estado.")
        return

    colab_ids = [opt[0] for opt in colab_options]

    col_search, col_select = st.columns([0.35, 0.65])
    with col_search:
        search_code = st.text_input(
            "🔍 Buscar por código de asesor",
            placeholder="Ej: 94, 95...",
            key="colab_search_code_input"
        )
        if search_code.strip():
            clean_search = search_code.strip()
            matched_search = df[df["CODIGO"].astype(str).str.strip() == clean_search]
            if not matched_search.empty:
                found_code = int(matched_search.iloc[0]["CODIGO"])
                st.session_state["selected_colab_code_state"] = found_code
                st.caption(f"✓ Encontrado: {matched_search.iloc[0]['Nombre']}")
            else:
                st.caption("⚠️ No se encontró colaborador con ese código.")

    # Calculate default select index based on selection state
    default_colab_id = st.session_state.get("selected_colab_code_state")
    if default_colab_id in colab_ids:
        default_select_idx = colab_ids.index(default_colab_id)
    else:
        default_select_idx = 0

    with col_select:
        colab_selected = st.selectbox(
            "Seleccione el colaborador",
            options=colab_ids,
            index=default_select_idx,
            format_func=lambda x: next(opt[1] for opt in colab_options if opt[0] == x),
            key="selected_colab_turno_box"
        )
        st.session_state["selected_colab_code_state"] = colab_selected

    current_turno = "Diurno"
    current_activo = True
    matched = df[df["CODIGO"] == colab_selected]
    if not matched.empty:
        current_turno = str(matched.iloc[0]["Turno"])
        current_activo = bool(matched.iloc[0]["Activo"])

    turno_options = ["Diurno", "Mixto", "Completo", "Nocturno"]
    default_idx = turno_options.index(current_turno) if current_turno in turno_options else 0

    col_t, col_e = st.columns(2)
    with col_t:
        new_turno = st.selectbox(
            "Turno de trabajo",
            options=turno_options,
            index=default_idx,
            key="new_colab_turno"
        )
    with col_e:
        estado_options = ["Activo", "Inactivo"]
        default_est_idx = 0 if current_activo else 1
        new_estado = st.selectbox(
            "Estado del colaborador",
            options=estado_options,
            index=default_est_idx,
            key="new_colab_estado"
        )

    if st.button("Guardar Cambios de Colaborador", use_container_width=True):
        try:
            is_active = (new_estado == "Activo")
            db.save_colaborador_turno(colab_selected, new_turno)
            db.save_colaborador_estado(colab_selected, is_active)
            st.success(f"Turno '{new_turno}' y Estado '{new_estado}' guardados exitosamente.")
            st.rerun()
        except Exception as exc:
            st.error(f"Error al guardar cambios: {exc}")

    # Code footer
    st.markdown("---")
    code_footer(*get_code("colaboradores", "detail_table"))


def _render_roles_console() -> None:
    import pandas as pd
    section_title("Gestión de Usuarios y Roles (RDP)")
    st.caption("Administre las cuentas de Windows Server que tienen acceso a Wally4, sus roles asignados y el filtrado por sucursal.")

    # 1. Obtener la lista de usuarios de Windows Server y la tabla de roles asignados
    try:
        local_users = db.list_local_windows_users_details()
        df_assigned = db.list_usuarios_roles()
    except Exception as exc:
        st.error(f"Error al obtener usuarios del servidor y base de datos: {exc}")
        return

    # Mapear asignaciones limpiando tipos nulos de Pandas (pd.NA / NaN) a None/str de Python
    assigned_map = {}
    if not df_assigned.empty:
        for _, row in df_assigned.iterrows():
            uname = str(row["WindowsUsername"]).lower().strip()
            rol = str(row["Rol"]).strip() if not pd.isna(row["Rol"]) else ""
            suc = str(row["SucursalAsignada"]).strip() if not pd.isna(row["SucursalAsignada"]) else None
            editor = str(row["ActualizadoPor"]).strip() if not pd.isna(row["ActualizadoPor"]) else None
            
            fecha = row["FechaActualizacion"]
            if pd.isna(fecha):
                fecha = None
                
            assigned_map[uname] = {
                "Rol": rol,
                "SucursalAsignada": suc,
                "ActualizadoPor": editor,
                "FechaActualizacion": fecha,
            }

    # 2. Consolidar la información para el reporte
    report_rows = []
    local_names_lower = set()
    for u in local_users:
        uname = u["WindowsUsername"]
        local_names_lower.add(uname)
        fullname = u["FullName"]
        description = u["Description"]
        
        if uname in assigned_map:
            mapping = assigned_map[uname]
            report_rows.append({
                "Usuario Windows": uname,
                "Nombre Completo": fullname,
                "Descripción": description,
                "Estado": "🟢 Asignado",
                "Rol en Wally4": mapping["Rol"],
                "Sucursal": mapping["SucursalAsignada"] or "-",
                "Modificado Por": mapping["ActualizadoPor"] or "-",
                "Fecha Actualización": mapping["FechaActualizacion"]
            })
        else:
            report_rows.append({
                "Usuario Windows": uname,
                "Nombre Completo": fullname,
                "Descripción": description,
                "Estado": "🟡 Pendiente",
                "Rol en Wally4": "Ninguno - Pendiente",
                "Sucursal": "-",
                "Modificado Por": "-",
                "Fecha Actualización": None
            })
            
    # Por si hay algún usuario asignado en DB que ya no existe localmente en Windows
    for uname, mapping in assigned_map.items():
        if uname not in local_names_lower:
            report_rows.append({
                "Usuario Windows": uname,
                "Nombre Completo": "(No encontrado en servidor)",
                "Descripción": "Cuenta obsoleta o removida de Windows",
                "Estado": "⚠️ Inconsistente",
                "Rol en Wally4": mapping["Rol"],
                "Sucursal": mapping["SucursalAsignada"] or "-",
                "Modificado Por": mapping["ActualizadoPor"] or "-",
                "Fecha Actualización": mapping["FechaActualizacion"]
            })

    # Crear DataFrame del reporte y ordenarlo
    df_report = pd.DataFrame(report_rows)
    if not df_report.empty:
        df_report = df_report.sort_values(by=["Estado", "Usuario Windows"], ascending=[True, True])
        st.dataframe(df_report, use_container_width=True, hide_index=True)
    else:
        st.info("No se encontraron cuentas de Windows Server.")

    st.markdown("---")
    st.markdown("##### ➕ Registrar o Modificar Usuario")

    # Obtener lista de sucursales activas para el desplegable
    from services.branches import active_branches, discover_official_branches
    active_b = active_branches() or discover_official_branches()
    
    # 3. Construir opciones del selector desplegable de usuarios
    user_options = []
    user_mapping = {}
    for r in report_rows:
        uname = r["Usuario Windows"]
        fullname = r["Nombre Completo"]
        desc = r["Descripción"]
        status = r["Estado"]
        
        disp_name = f"{uname}"
        if fullname:
            disp_name += f" - {fullname}"
        if desc and desc != fullname:
            disp_name += f" ({desc})"
        disp_name += f" [{status}]"
        
        user_options.append(disp_name)
        user_mapping[disp_name] = uname

    # Formulario para registro/edición
    with st.form("form_register_user_role", clear_on_submit=True):
        col_user, col_rol, col_branch = st.columns(3)
        with col_user:
            if user_options:
                selected_display = st.selectbox(
                    "Usuario Windows (RDP)",
                    options=user_options,
                    index=0
                )
                new_user = user_mapping[selected_display]
            else:
                new_user = st.text_input("Usuario Windows (RDP)", placeholder="Ej: supervisor01").strip().lower()
        with col_rol:
            rol_options = ["Encargado Tienda", "Propietario", "SuperAdministrador"]
            new_rol = st.selectbox("Rol de Sistema", options=rol_options)
        with col_branch:
            branch_options = ["Ninguna"] + active_b
            new_branch = st.selectbox("Sucursal (Solo Encargados)", options=branch_options)
            
        submit_save = st.form_submit_button("Guardar / Actualizar Usuario", use_container_width=True)
        
        if submit_save:
            if not new_user:
                st.error("Debe ingresar o seleccionar un nombre de usuario de Windows.")
            elif new_rol == "Encargado Tienda" and new_branch == "Ninguna":
                st.error("Los encargados de tienda deben tener una sucursal asignada.")
            else:
                try:
                    editor = st.session_state.get("username", "system")
                    suc_val = None if new_branch == "Ninguna" or new_rol != "Encargado Tienda" else new_branch
                    db.save_usuario_rol(new_user, new_rol, suc_val, editor)
                    st.success(f"Usuario '{new_user}' configurado correctamente como '{new_rol}'.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Error al guardar usuario: {exc}")

    st.markdown("<br>", unsafe_allow_html=True)
    st.markdown("##### ❌ Eliminar Acceso de Usuario")
    col_del_user, col_del_btn = st.columns([2, 1])
    with col_del_user:
        assigned_list = sorted(list(assigned_map.keys()))
        user_to_delete = st.selectbox("Seleccione el usuario a eliminar", options=["Seleccione..."] + assigned_list)
    with col_del_btn:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        btn_delete = st.button("Eliminar Acceso", use_container_width=True, type="secondary")
        
        if btn_delete:
            if user_to_delete == "Seleccione...":
                st.error("Debe seleccionar un usuario para eliminar.")
            elif user_to_delete == st.session_state.get("username", "").lower():
                st.error("No puede eliminarse a sí mismo de la tabla de accesos.")
            else:
                try:
                    db.delete_usuario_rol(user_to_delete)
                    st.success(f"Acceso eliminado para el usuario '{user_to_delete}'.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Error al eliminar acceso: {exc}")


def _render_tab_cargue_pedidos() -> None:
    section_title("Gestión de Cargues de Pedidos Iniciales y Liberaciones")
    st.caption("Administra los cargues de pedidos iniciales por colección y liberaciones/embarques. Permite realizar nuevos cargues, auditar las fechas de cargue y eliminar registros existentes.")

    tab_p_inicial, tab_liberacion = st.tabs(["📋 Cargue de Pedido Inicial", "🚢 Cargue de Embarque / Liberación"])

    # -------------------------------------------------------------
    # SUB-TAB 1: PEDIDO INICIAL (Adicionar, Consultar con fecha de cargue, Eliminar)
    # -------------------------------------------------------------
    with tab_p_inicial:
        st.markdown("#### 1. Adicionar Nuevo Pedido Inicial (Excel)")
        st.info("💡 Campos requeridos en el archivo Excel: `IdAgrupadorColeccion`, `Coleccion`, `idSucursal`, `Sucursal`, `Referencia`, `Total` (o `Cantidad`).")

        ped_gen_key = "config_up_pedido_gen"
        ped_gen = int(st.session_state.get(ped_gen_key, 0))
        up_col1, up_col2 = st.columns(2)
        with up_col1:
            uploaded_pedido = st.file_uploader(
                "Seleccionar archivo Excel de Pedido Inicial (.xlsx / .xls)",
                type=["xlsx", "xls"],
                key=f"config_up_pedido_file_{ped_gen}"
            )

        with up_col2:
            from modules.cumplimiento_coleccion import _generate_official_template_bytes
            st.download_button(
                "📥 Descargar Plantilla Excel Oficial",
                _generate_official_template_bytes(),
                file_name="plantilla_cargue_pedido_inicial.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True
            )

        if uploaded_pedido is not None:
            try:
                from modules.cumplimiento_coleccion import (
                    validate_upload_excel,
                    render_pre_upload_validation_summary,
                    _save_initial_order,
                    _extract_order_header_defaults,
                )
                xl_ped = pd.ExcelFile(uploaded_pedido)
                sheet_ped = xl_ped.sheet_names[0]
                if len(xl_ped.sheet_names) > 1:
                    sheet_ped = st.selectbox("Seleccione la hoja de Excel a procesar:", xl_ped.sheet_names, index=0, key=f"sel_sheet_ped_config_{ped_gen}")
                raw_df = xl_ped.parse(sheet_ped)
                val_ped = validate_upload_excel(raw_df, is_shipment=False)
                norm_df = val_ped["df_normalized"]

                extracted_col, extracted_agrupador = _extract_order_header_defaults(norm_df)

                f_col1, f_col2, f_col3 = st.columns(3)
                with f_col1:
                    c_code = st.text_input("Código Colección", value=extracted_col, key=f"config_c_code_input_{ped_gen}")
                with f_col2:
                    agrupador_id = st.number_input("IdAgrupadorColeccion", value=extracted_agrupador, step=1, key=f"config_agrupador_input_{ped_gen}")
                with f_col3:
                    p_num = st.text_input("Número de Pedido", value=f"PED-{c_code.replace(' ', '')}-{agrupador_id}", key=f"config_p_num_input_{ped_gen}")

                if not norm_df.empty:
                    st.markdown("**Vista previa de los datos detectados:**")
                    st.dataframe(norm_df.head(10), use_container_width=True)

                if render_pre_upload_validation_summary(val_ped, confirm_key="btn_save_config_ped", cancel_key="btn_cancel_config_ped", uploader_gen_key=ped_gen_key):
                    diag_res = _save_initial_order(c_code, p_num, "STF GROUP S.A.", norm_df, id_agrupador=agrupador_id)
                    st.session_state["config_last_upload_diagnostic"] = diag_res
                    if diag_res.get("success"):
                        st.session_state[ped_gen_key] = ped_gen + 1
                        st.success(f"¡Pedido Inicial '{p_num}' guardado exitosamente!")
                        st.rerun()

            except Exception as exc:
                st.error(f"Error al procesar el archivo Excel: {exc}")

        # Renderizar resumen de diagnóstico si fue recién procesado
        if "config_last_upload_diagnostic" in st.session_state and st.session_state["config_last_upload_diagnostic"]:
            from modules.cumplimiento_coleccion import render_upload_diagnostic_summary
            render_upload_diagnostic_summary(st.session_state["config_last_upload_diagnostic"])

        st.markdown("---")
        st.markdown("#### 📋 Pedidos Iniciales Cargados en el Sistema")

        try:
            conn = connect()
            df_pedidos_cargados = pd.read_sql("""
                SELECT 
                    p.id AS ID,
                    c.id_agrupador AS IdAgrupadorColeccion,
                    c.codigo AS Coleccion,
                    p.numero_pedido AS NumeroPedido,
                    p.proveedor AS Proveedor,
                    COUNT(DISTINCT pd.sucursal) AS TotalSucursales,
                    SUM(pd.cantidad_pedida) AS TotalUnidades,
                    p.fecha_creacion AS FechaCarguePedidoInicial
                FROM orders_pedido p
                JOIN orders_coleccion c ON p.id_coleccion = c.id
                JOIN orders_pedido_detalle pd ON p.id = pd.id_pedido
                GROUP BY p.id, c.id_agrupador, c.codigo, p.numero_pedido, p.proveedor, p.fecha_creacion
                ORDER BY p.id DESC
            """, conn)
            conn.close()

            if not df_pedidos_cargados.empty:
                display_df_ped = df_pedidos_cargados.rename(columns={
                    "NumeroPedido": "Número Pedido",
                    "TotalSucursales": "Sucursales",
                    "TotalUnidades": "Total Unidades",
                    "FechaCarguePedidoInicial": "Fecha Cargue Pedido Inicial"
                })
                st.dataframe(display_df_ped, use_container_width=True, hide_index=True)

                st.markdown("##### ❌ Eliminar Cargue de Pedido Inicial")
                col_del_p1, col_del_p2 = st.columns([3, 1])
                with col_del_p1:
                    opts_p = {f"ID #{r['ID']} - Pedido {r['Número Pedido']} ({r['Coleccion']}) - {r['Total Unidades']} unid.": r["ID"] for _, r in display_df_ped.iterrows()}
                    sel_p_del = st.selectbox("Seleccione el Pedido Inicial a eliminar", ["Seleccione..."] + list(opts_p.keys()), key="sel_p_del_config")

                with col_del_p2:
                    st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                    btn_del_ped = st.button("🗑️ Eliminar Pedido", use_container_width=True, type="secondary", key="btn_del_ped_config")

                    if btn_del_ped:
                        if sel_p_del == "Seleccione...":
                            st.error("Debe seleccionar un pedido inicial para eliminar.")
                        else:
                            pid_to_delete = opts_p[sel_p_del]
                            try:
                                conn = connect()
                                cursor = conn.cursor()
                                cursor.execute("DELETE FROM orders_pedido_detalle WHERE id_pedido = ?", (pid_to_delete,))
                                cursor.execute("DELETE FROM orders_embarque_detalle WHERE id_embarque IN (SELECT id FROM orders_embarque WHERE id_pedido = ?)", (pid_to_delete,))
                                cursor.execute("DELETE FROM orders_embarque WHERE id_pedido = ?", (pid_to_delete,))
                                cursor.execute("DELETE FROM orders_pedido WHERE id = ?", (pid_to_delete,))
                                conn.commit()
                                conn.close()
                                st.success("¡Pedido Inicial y sus embarques asociados eliminados exitosamente!")
                                st.rerun()
                            except Exception as exc:
                                st.error(f"Error al eliminar el pedido: {exc}")
            else:
                st.info("No hay pedidos iniciales cargados en el sistema.")
        except Exception as exc:
            st.error(f"Error al consultar los pedidos iniciales cargados: {exc}")

    # -------------------------------------------------------------
    # SUB-TAB 2: EMBARQUE / LIBERACIÓN (Adicionar, Consultar con fecha de cargue, Eliminar)
    # -------------------------------------------------------------
    with tab_liberacion:
        st.markdown("#### 1. Adicionar Nuevo Embarque / Liberación (Excel Multi-Colección & Tienda)")
        col_info1, col_info2 = st.columns([3, 1])
        with col_info1:
            st.info("💡 Un archivo de embarque puede contener mercancía de múltiples colecciones y tiendas. Campos requeridos: `Referencia`, `Sucursal`, `Total` (o `Cantidad`).")
        with col_info2:
            from modules.cumplimiento_coleccion import _generate_official_template_bytes
            st.download_button(
                "📥 Descargar Plantilla",
                _generate_official_template_bytes(),
                file_name="Plantilla_Embarque_Liberacion.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
                key="btn_download_template_emb"
            )

        from datetime import datetime
        emb_gen_key = "config_up_embarque_gen"
        emb_gen = int(st.session_state.get(emb_gen_key, 0))
        default_emb_code = f"LIB-{datetime.now().strftime('%Y%m%d-%H%M')}"
        emb_code_input = st.text_input("Código de Embarque / Liberación", value=default_emb_code, key=f"config_emb_code_input_{emb_gen}")

        uploaded_embarque = st.file_uploader(
            "Seleccionar archivo Excel de Embarque / Liberación (.xlsx / .xls)",
            type=["xlsx", "xls"],
            key=f"config_up_embarque_file_{emb_gen}"
        )

        if uploaded_embarque is not None:
            try:
                from modules.cumplimiento_coleccion import validate_upload_excel, render_pre_upload_validation_summary, _save_shipment_order
                xl = pd.ExcelFile(uploaded_embarque)
                sheet_to_use = xl.sheet_names[0]
                if len(xl.sheet_names) > 1:
                    sheet_to_use = st.selectbox("Seleccione la hoja de Excel a procesar:", xl.sheet_names, index=0, key=f"sel_sheet_emb_config_{emb_gen}")
                raw_emb_df = xl.parse(sheet_to_use)
                val_emb = validate_upload_excel(raw_emb_df, is_shipment=True)

                if not val_emb["df_normalized"].empty:
                    st.markdown("**Vista previa de los datos detectados:**")
                    st.dataframe(val_emb["df_normalized"].head(10), use_container_width=True)

                if render_pre_upload_validation_summary(val_emb, confirm_key="btn_save_config_emb", cancel_key="btn_cancel_config_emb", uploader_gen_key=emb_gen_key):
                    diag_res = _save_shipment_order(emb_code_input, val_emb["df_normalized"])
                    st.session_state["config_last_upload_diagnostic"] = diag_res
                    if diag_res.get("success"):
                        st.session_state[emb_gen_key] = emb_gen + 1
                        st.success(f"¡Liberación/Embarque '{emb_code_input}' guardado exitosamente!")
                        st.rerun()

            except Exception as exc:
                st.error(f"Error al procesar el archivo de embarque: {exc}")

        # Renderizar resumen de diagnóstico si fue recién procesado
        if "config_last_upload_diagnostic" in st.session_state and st.session_state["config_last_upload_diagnostic"]:
            from modules.cumplimiento_coleccion import render_upload_diagnostic_summary
            render_upload_diagnostic_summary(st.session_state["config_last_upload_diagnostic"])

        st.markdown("---")
        st.markdown("#### 🚢 Embarques / Liberaciones Cargadas en el Sistema")

        try:
            conn = connect()
            df_emb_cargados = pd.read_sql("""
                SELECT 
                    e.id AS ID,
                    e.codigo_embarque AS CodigoEmbarque,
                    p.numero_pedido AS NumeroPedido,
                    c.codigo AS Coleccion,
                    COUNT(DISTINCT ed.sucursal) AS TotalSucursales,
                    SUM(ed.cantidad_embarcada) AS TotalLiberado,
                    e.fecha_creacion AS FechaCargueEmbarqueLiberado
                FROM orders_embarque e
                JOIN orders_pedido p ON e.id_pedido = p.id
                JOIN orders_coleccion c ON p.id_coleccion = c.id
                JOIN orders_embarque_detalle ed ON e.id = ed.id_embarque
                GROUP BY e.id, e.codigo_embarque, p.numero_pedido, c.codigo, e.fecha_creacion
                ORDER BY e.id DESC
            """, conn)
            conn.close()

            if not df_emb_cargados.empty:
                display_df_emb = df_emb_cargados.rename(columns={
                    "CodigoEmbarque": "Código Embarque",
                    "NumeroPedido": "Pedido Asociado",
                    "TotalSucursales": "Sucursales",
                    "TotalLiberado": "Total Liberado",
                    "FechaCargueEmbarqueLiberado": "Fecha Cargue Embarque Liberado"
                })
                st.dataframe(display_df_emb, use_container_width=True, hide_index=True)

                st.markdown("##### ❌ Eliminar Cargue de Liberación")
                col_del_e1, col_del_e2 = st.columns([3, 1])
                with col_del_e1:
                    opts_e = {f"ID #{r['ID']} - Embarque {r['Código Embarque']} (Pedido {r['Pedido Asociado']}) - {r['Total Liberado']} unid.": r["ID"] for _, r in display_df_emb.iterrows()}
                    sel_e_del = st.selectbox("Seleccione la Liberación a eliminar", ["Seleccione..."] + list(opts_e.keys()), key="sel_e_del_config")

                with col_del_e2:
                    st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                    btn_del_emb = st.button("🗑️ Eliminar Liberación", use_container_width=True, type="secondary", key="btn_del_emb_config")

                    if btn_del_emb:
                        if sel_e_del == "Seleccione...":
                            st.error("Debe seleccionar un embarque/liberación para eliminar.")
                        else:
                            eid_to_delete = opts_e[sel_e_del]
                            try:
                                conn = connect()
                                cursor = conn.cursor()
                                cursor.execute("DELETE FROM orders_embarque_detalle WHERE id_embarque = ?", (eid_to_delete,))
                                cursor.execute("DELETE FROM orders_embarque WHERE id = ?", (eid_to_delete,))
                                conn.commit()
                                conn.close()
                                st.success("¡Embarque/Liberación eliminado exitosamente!")
                                st.rerun()
                            except Exception as exc:
                                st.error(f"Error al eliminar la liberación: {exc}")
            else:
                st.info("No hay liberaciones/embarques cargados en el sistema.")
        except Exception as exc:
            st.error(f"Error al consultar los embarques cargados: {exc}")


def _verificar_cargue_basicos(df_raw: pd.DataFrame) -> dict:
    if df_raw.empty:
        return {
            "is_valid": False,
            "total_rows": 0,
            "valid_rows": 0,
            "duplicate_count": 0,
            "invalid_count": 0,
            "df_clean": pd.DataFrame(),
            "errors": ["El archivo Excel seleccionado está completamente vacío."],
            "warnings": [],
        }

    ref_col = None
    name_col = None

    for col in df_raw.columns:
        c_clean = (
            str(col)
            .strip()
            .lower()
            .replace("á", "a")
            .replace("é", "e")
            .replace("í", "i")
            .replace("ó", "o")
            .replace("ú", "u")
        )
        if c_clean in {"referencia", "ref", "cod_referencia", "codigo_referencia", "codreferencia"}:
            ref_col = col
        elif "nombre" in c_clean or "basico" in c_clean or "básico" in c_clean or "descripcion" in c_clean:
            name_col = col

    if not ref_col or not name_col:
        return {
            "is_valid": False,
            "total_rows": len(df_raw),
            "valid_rows": 0,
            "duplicate_count": 0,
            "invalid_count": len(df_raw),
            "df_clean": pd.DataFrame(),
            "errors": ["No se pudieron detectar las columnas requeridas ('Referencia' y 'Nombre Basico'). Verifique los encabezados en la primera fila de su archivo Excel."],
            "warnings": [],
        }

    errors = []
    warnings = []
    valid_records = []
    seen_refs = set()
    duplicate_count = 0
    invalid_count = 0

    for idx, row in df_raw.iterrows():
        row_num = idx + 2
        ref_raw = str(row[ref_col]).strip().upper() if not pd.isna(row[ref_col]) else ""
        name_raw = str(row[name_col]).strip() if not pd.isna(row[name_col]) else ""

        if not ref_raw or ref_raw in {"NAN", "NONE", "NULL"}:
            errors.append(f"Fila #{row_num}: Referencia vacía u omitida.")
            invalid_count += 1
            continue

        if not name_raw or name_raw in {"NAN", "NONE", "NULL"}:
            errors.append(f"Fila #{row_num}: Nombre Básico vacío para la referencia '{ref_raw}'.")
            invalid_count += 1
            continue

        if ref_raw in seen_refs:
            warnings.append(f"Fila #{row_num}: Referencia '{ref_raw}' duplicada en el archivo. Se conservará la primera aparición.")
            duplicate_count += 1
            continue

        seen_refs.add(ref_raw)
        valid_records.append({"Referencia": ref_raw, "Nombre Basico": name_raw})

    df_clean = pd.DataFrame(valid_records)
    is_valid = len(df_clean) > 0 and len(errors) == 0

    return {
        "is_valid": is_valid,
        "total_rows": len(df_raw),
        "valid_rows": len(df_clean),
        "duplicate_count": duplicate_count,
        "invalid_count": invalid_count,
        "df_clean": df_clean,
        "errors": errors,
        "warnings": warnings,
    }


def _render_tab_importar_basicos() -> None:
    from services.exports import dataframe_to_excel_bytes, export_filename
    from services.local_store import (
        clear_all_referencia_basicos,
        delete_referencia_basico,
        get_referencia_basicos,
        save_referencia_basicos,
    )

    section_title("Importar y Administrar Referencias Básicas")
    st.caption(
        "Cargue masivamente el catálogo de referencias básicas desde un archivo Excel (.xlsx / .xls). "
        "Las referencias verificadas y autorizadas quedarán almacenadas de forma permanente para consultas desde todos los módulos."
    )

    st.info(
        "💡 **Estructura del archivo Excel requerida**: El archivo debe contener exactamente **2 columnas** principales: "
        "`Referencia` (ej: *S143330*) y `Nombre Basico` (o `Nombre Básico`, ej: *Bardot*, *Lupita*, *Taylor*)."
    )

    bas_gen_key = "config_up_basicos_gen"
    bas_gen = int(st.session_state.get(bas_gen_key, 0))
    if "basicos_last_msg" in st.session_state:
        st.success(st.session_state.pop("basicos_last_msg"))

    uploaded_file = st.file_uploader(
        "Seleccionar archivo Excel de Referencias Básicas (.xlsx / .xls)",
        type=["xlsx", "xls"],
        key=f"config_up_basicos_file_{bas_gen}",
    )

    with st.expander("➕ Adición Individual de Referencia Básica (Agregar una sola referencia)", expanded=False):
        st.caption("Si solo requiere registrar o actualizar una sola referencia sin subir un archivo Excel masivo, utilice este formulario.")
        col_single_ref, col_single_name, col_single_btn = st.columns([1.5, 2.5, 1])
        with col_single_ref:
            input_single_ref = st.text_input("Código de Referencia", placeholder="Ej: S143330", key="input_single_basico_ref")
        with col_single_name:
            input_single_name = st.text_input("Nombre Básico", placeholder="Ej: Bardot, Lupita, Taylor...", key="input_single_basico_name")
        with col_single_btn:
            st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
            btn_add_single = st.button("💾 Guardar Referencia", type="primary", use_container_width=True, key="btn_save_single_basico")

        if btn_add_single:
            clean_ref = input_single_ref.strip().upper()
            clean_name = input_single_name.strip()
            if not clean_ref:
                st.error("Debe ingresar un código de referencia.")
            elif not clean_name:
                st.error("Debe ingresar el nombre básico de la referencia.")
            else:
                df_single = pd.DataFrame([{"Referencia": clean_ref, "Nombre Basico": clean_name}])
                current_user = st.session_state.get("username", "administrator")
                res = save_referencia_basicos(df_single, usuario=current_user)
                if res["saved"] > 0:
                    st.success(f"¡Referencia básica '{clean_ref}' ('{clean_name}') guardada exitosamente!")
                    st.rerun()
                else:
                    st.error("No se pudo guardar la referencia. Verifique los datos.")

    if uploaded_file is not None:
        try:
            xl_bas = pd.ExcelFile(uploaded_file)
            sheet_bas = xl_bas.sheet_names[0]
            if len(xl_bas.sheet_names) > 1:
                sheet_bas = st.selectbox("Seleccione la hoja de Excel a procesar:", xl_bas.sheet_names, index=0, key=f"sel_sheet_basicos_{bas_gen}")
            df_raw = xl_bas.parse(sheet_bas)
            val = _verificar_cargue_basicos(df_raw)

            st.markdown("---")
            section_title("1. Resultado del Proceso de Verificación")

            c_m1, c_m2, c_m3, c_m4 = st.columns(4)
            with c_m1:
                metric_card("Filas Totales", number(val["total_rows"]))
            with c_m2:
                metric_card("Referencias Válidas", number(val["valid_rows"]), positive=True)
            with c_m3:
                metric_card("Duplicados Omitidos", number(val["duplicate_count"]))
            with c_m4:
                metric_card("Filas con Error", number(val["invalid_count"]), positive=False if val["invalid_count"] > 0 else None)

            if val["errors"]:
                st.error("❌ **Se detectaron errores en el archivo que deben revisarse:**")
                with st.expander("Ver lista de errores por fila", expanded=True):
                    for err in val["errors"][:20]:
                        st.write(f"- {err}")

            if val["warnings"]:
                with st.expander("Ver advertencias de duplicados omitidos", expanded=False):
                    for warn in val["warnings"][:20]:
                        st.write(f"- {warn}")

            if not val["df_clean"].empty:
                st.markdown("**Vista previa de referencias verificadas listas para importación:**")
                display_table(val["df_clean"].head(15), height=250, show_total=False)

                st.markdown("---")
                section_title("2. Autorización de Cargue Masivo")

                if val["is_valid"]:
                    st.success("✅ **Verificación Existosa**: Todas las referencias verificadas cumplen con la estructura requerida. El usuario autorizador puede proceder.")
                else:
                    st.warning("⚠️ **Atención**: Hay errores en algunas filas del archivo. Puede autorizar la importación de las referencias válidas o subir un archivo corregido.")

                c_auth1, c_auth2 = st.columns([2, 1])
                with c_auth1:
                    btn_auth = st.button(
                        f"✅ Autorizar e Importar {val['valid_rows']} Referencias Básicas",
                        type="primary",
                        use_container_width=True,
                        key="btn_auth_basicos",
                    )
                with c_auth2:
                    btn_cancel = st.button(
                        "❌ Cancelar Cargue",
                        type="secondary",
                        use_container_width=True,
                        key="btn_cancel_basicos",
                    )

                if btn_auth:
                    current_user = st.session_state.get("username", "administrator")
                    res = save_referencia_basicos(val["df_clean"], usuario=current_user)
                    st.session_state["basicos_last_msg"] = f"¡Cargue masivo autorizado e importado con éxito! Se registraron/actualizaron {res['saved']} referencias básicas."
                    st.session_state[bas_gen_key] = bas_gen + 1
                    st.rerun()

                if btn_cancel:
                    st.session_state[bas_gen_key] = bas_gen + 1
                    st.rerun()

        except Exception as exc:
            st.error(f"Error al procesar el archivo Excel: {exc}")

    st.markdown("---")
    section_title("📦 Catálogo Permanente de Referencias Básicas Almacenadas")

    try:
        df_stored = get_referencia_basicos()
        if not df_stored.empty:
            c1, c2 = st.columns(2)
            with c1:
                metric_card("Total Básicos Registrados", number(len(df_stored)))
            with c2:
                last_date = str(df_stored["Fecha Cargue"].iloc[0]) if "Fecha Cargue" in df_stored.columns else "-"
                metric_card("Última Actualización", last_date)

            display_table(df_stored, height=380, show_total=False)

            col_exp, col_del_sel, col_clear = st.columns([2, 1.5, 1])
            with col_exp:
                st.download_button(
                    "📥 Exportar Catálogo de Básicos a Excel",
                    dataframe_to_excel_bytes({"Referencias Basicas": df_stored}),
                    file_name=export_filename("wally_referencias_basicas"),
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True,
                )

            with col_del_sel:
                ref_list = ["Seleccione..."] + list(df_stored["Referencia"].dropna().unique())
                ref_to_del = st.selectbox("Eliminar referencia individual", ref_list, key="sel_ref_del_basico")
                if st.button("🗑️ Eliminar Seleccionada", use_container_width=True, type="secondary", key="btn_del_single_basico"):
                    if ref_to_del != "Seleccione...":
                        delete_referencia_basico(ref_to_del)
                        st.success(f"¡Referencia '{ref_to_del}' eliminada!")
                        st.rerun()

            with col_clear:
                confirm_clear_basicos = st.checkbox("Confirmar vaciado total", value=False, key="chk_confirm_clear_basicos")
                if st.button(
                    "🗑️ Vaciar Todo el Catálogo",
                    use_container_width=True,
                    type="secondary",
                    key="btn_clear_basicos_all",
                    disabled=not confirm_clear_basicos,
                ):
                    clear_all_referencia_basicos()
                    st.session_state["basicos_last_msg"] = "¡Catálogo de referencias básicas eliminado con éxito!"
                    st.rerun()
        else:
            st.info("No hay referencias básicas almacenadas aún en el sistema. Suba y autorice su primer archivo Excel en el panel superior.")

    except Exception as exc:
        st.error(f"Error al consultar las referencias básicas almacenadas: {exc}")

