from __future__ import annotations

from html import escape

import pandas as pd
import streamlit as st

from memory.conversation_context import clear_result_context, load_result_context
from orchestration.maria_orchestrator import answer, answer_with_artifacts
from services.maria_ai import configuration_status
from services.ui import page_title


USER_ID = "local"
WELCOME_MESSAGE = (
    "Hola, soy **Mar-IA (Edición Agéntica 2026)**. Tengo acceso **100% de solo lectura** a toda la información de Wally: "
    "**Ventas, Presupuesto/Metas, Tráfico de Cámaras ULUCU, Diagnóstico 360°, CRM, Inventario, Precios/Básicos, "
    "Rotación, Traslados FIFO, Auditoría y Turnos**."
)

QUICK_PROMPTS = [
    ("📊 Briefing Ejecutivo", "Dame el briefing ejecutivo de hoy"),
    ("🎯 Presupuesto Mes", "Cumplimiento de presupuesto por sucursal del mes"),
    ("🚶‍♀️ Tráfico y Conversión", "Tráfico y conversión del mes"),
    ("🩺 Diagnóstico 360°", "Diagnóstico 360 de tiendas"),
    ("💎 CRM en Riesgo", "Resumen de cartera CRM y clientes en riesgo"),
    ("🔄 Rotación Embarques", "Rotación de inventario por embarque"),
    ("🚚 Traslados FIFO", "Sugerencias de traslado FIFO"),
    ("🛡️ Auditoría Cajas", "Auditoría de cambios de vendedor del mes"),
]


def _active_user_id() -> str:
    return str(st.session_state.get("username") or USER_ID).strip() or USER_ID


def render() -> None:
    _inject_chat_styles()
    page_title("Mar-IA", "Agente IA Ejecutivo · Acceso 360° de Solo Lectura a Wally")
    _ensure_session()

    _render_status_header()
    _render_quick_actions()
    _render_messages()
    _render_follow_up_chips()

    with st.container():
        question = st.chat_input("Pregunta sobre ventas, presupuesto, tráfico, 360°, CRM, rotación, precios, traslados o auditoría...")
    if question:
        _run_question(question)
        st.rerun()


def _ensure_session() -> None:
    if "maria_messages" not in st.session_state:
        st.session_state.maria_messages = [{"role": "assistant", "content": WELCOME_MESSAGE}]
    if "maria_follow_ups" not in st.session_state:
        st.session_state.maria_follow_ups = []


def _render_status_header() -> None:
    ai_status = configuration_status()
    uid = _active_user_id()
    context = load_result_context(uid)
    backup_info = f" (Respaldo: {ai_status['backup_model']})" if ai_status.get("backup_model") else ""
    status_label = (
        f"{ai_status['provider'].upper()} · {ai_status['model']}{backup_info} · Tool Calling Activo"
        if ai_status["configured"]
        else "Motor Analítico Determinista Local"
    )
    context_parts = []
    if context:
        if context.focus_entity:
            context_parts.append(f"{context.focus_label or 'Enfoque'}: {context.focus_entity}")
        elif context.branch:
            context_parts.append(f"Sucursal: {context.branch}")
        if context.date_start and context.date_end:
            period = context.date_label or f"{context.date_start} a {context.date_end}"
            context_parts.append(f"Periodo: {period}")
        context_parts.append(f"Consulta: {context.title}")
    context_label = " · ".join(context_parts) if context_parts else "Sin contexto activo"

    left, right = st.columns([0.78, 0.22], vertical_alignment="center")
    with left:
        st.markdown(
            f"""
            <div class="maria-status-card">
                <div><span class="maria-status-dot"></span><strong>IA activa:</strong> {escape(status_label)}</div>
                <div class="maria-context-line"><strong>Contexto:</strong> {escape(context_label)}</div>
                <div class="maria-source-line">🔒 Modo 100% Solo Lectura · WallyBD (9 vistas oficiales) + SQLite Read-Only (Presupuesto, Tráfico, CRM, Pedidos, Básicos)</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with right:
        if st.button("Nueva conversacion", key="maria_new_conversation", use_container_width=True):
            st.session_state.maria_messages = [{"role": "assistant", "content": WELCOME_MESSAGE}]
            st.session_state.maria_follow_ups = []
            clear_result_context(uid)
            st.rerun()


def _render_quick_actions() -> None:
    st.markdown('<div class="maria-chat-label">Consultas Rápidas 360° (Solo Lectura)</div>', unsafe_allow_html=True)
    cols = st.columns(4)
    for idx, (label, prompt_text) in enumerate(QUICK_PROMPTS):
        with cols[idx % 4]:
            if st.button(label, key=f"maria_quick_{idx}", use_container_width=True):
                _run_question(prompt_text)
                st.rerun()


def _render_messages() -> None:
    st.markdown('<div class="maria-chat-label">Conversación</div>', unsafe_allow_html=True)
    with st.container(border=True):
        for idx, message in enumerate(st.session_state.maria_messages):
            avatar = "👤" if message["role"] == "user" else "✨"
            with st.chat_message(message["role"], avatar=avatar):
                st.markdown(message["content"])
                records = message.get("records")
                if records:
                    df_msg = pd.DataFrame(records)
                    if not df_msg.empty:
                        title_msg = message.get("title") or "datos"
                        with st.expander(f"📋 Ver tabla de datos ({len(df_msg)} filas — {title_msg})", expanded=False):
                            st.dataframe(df_msg, use_container_width=True, hide_index=True)
                            csv_bytes = df_msg.to_csv(index=False).encode("utf-8-sig")
                            st.download_button(
                                "⬇️ Descargar CSV",
                                data=csv_bytes,
                                file_name=f"maria_{idx}_{title_msg.replace(' ', '_')}.csv",
                                mime="text/csv",
                                key=f"maria_dl_{idx}",
                            )


def _render_follow_up_chips() -> None:
    suggestions = st.session_state.get("maria_follow_ups") or []
    if not suggestions:
        return
    st.markdown('<div class="maria-chat-label">Seguimiento sugerido</div>', unsafe_allow_html=True)
    cols = st.columns(len(suggestions[:3]))
    for idx, suggestion in enumerate(suggestions[:3]):
        with cols[idx]:
            if st.button(f"💡 {suggestion}", key=f"maria_followup_{idx}", use_container_width=True):
                _run_question(suggestion)
                st.rerun()


def _run_question(question: str) -> None:
    clean_question = question.strip()
    if not clean_question:
        return
    uid = _active_user_id()
    st.session_state.maria_messages.append({"role": "user", "content": clean_question})
    with st.chat_message("user", avatar="👤"):
        st.markdown(clean_question)
    with st.chat_message("assistant", avatar="✨"):
        with st.spinner("Mar-IA consulta y analiza la información autorizada de Wally..."):
            agent_res = answer_with_artifacts(
                clean_question,
                channel="app",
                user_id=uid,
                user_name=uid,
            )
        st.markdown(agent_res.text)
    msg_payload: dict = {
        "role": "assistant",
        "content": agent_res.text,
        "title": agent_res.title,
    }
    if agent_res.dataframe is not None and not agent_res.dataframe.empty:
        msg_payload["records"] = (
            agent_res.dataframe.head(100)
            .where(pd.notna(agent_res.dataframe.head(100)), None)
            .to_dict(orient="records")
        )
    st.session_state.maria_messages.append(msg_payload)
    st.session_state.maria_follow_ups = agent_res.follow_up_suggestions


def _inject_chat_styles() -> None:
    st.markdown(
        """
        <style>
        .maria-status-card {
            border: 1px solid #e5e7eb;
            border-left: 4px solid #ef4444;
            border-radius: 12px;
            padding: 12px 16px;
            background: linear-gradient(135deg, #ffffff 0%, #fff7ed 100%);
            margin-bottom: 6px;
        }
        .maria-status-dot {
            display: inline-block;
            width: 9px;
            height: 9px;
            margin-right: 7px;
            border-radius: 50%;
            background: #22c55e;
            box-shadow: 0 0 0 3px rgba(34,197,94,.14);
        }
        .maria-context-line { margin-top: 5px; color: #374151; }
        .maria-source-line { margin-top: 3px; color: #6b7280; font-size: .82rem; }
        .maria-chat-label {
            margin: 12px 0 6px;
            color: #374151;
            font-size: .80rem;
            font-weight: 800;
            letter-spacing: .02em;
            text-transform: uppercase;
        }
        div[data-testid="stChatMessage"] {
            border-radius: 12px;
            padding: 4px 8px;
        }
        div[data-testid="stChatInput"] {
            border-top: 1px solid #e5e7eb;
            padding-top: 8px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
