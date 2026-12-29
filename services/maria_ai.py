from __future__ import annotations

import json
import os
from typing import Any

import pandas as pd
import requests

from services.env import load_app_env
from services.local_store import DEFAULT_MARIA_PERSONALITY_PROMPT, get_param


DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
SUPPORTED_PROVIDERS = {"openai", "gemini", "deepseek", "openai_compatible"}


def _supports_reasoning_param(model: str) -> bool:
    name = (model or "").strip().lower()
    return name.startswith(("gpt-5", "o1", "o3", "o4"))


def is_configured() -> bool:
    return bool(_settings()["api_key"])


def test_ai_connection(
    *,
    model: str = "",
    base_url: str = "",
    api_key: str = "",
) -> tuple[bool, str]:
    settings = _settings()
    effective_key = (api_key or "").strip() or settings["api_key"]
    effective_url = ((base_url or "").strip() or settings["base_url"] or DEFAULT_OPENAI_BASE_URL).rstrip("/")
    effective_model = (model or "").strip() or settings["model"]

    if not effective_key:
        return False, "No hay API Key configurada para probar la conexion."
    if not effective_model:
        return False, "Debe especificar un modelo para probar la conexion."

    headers = {
        "Authorization": f"Bearer {effective_key}",
        "Content-Type": "application/json",
    }
    try:
        model_resp = requests.get(f"{effective_url}/models/{effective_model}", headers=headers, timeout=15)
        if model_resp.status_code == 401:
            return False, "API Key invalida o sin autorizacion (HTTP 401)."
        if model_resp.status_code == 404:
            return False, f"El modelo '{effective_model}' no existe o no esta disponible en esta cuenta (HTTP 404)."
        if model_resp.status_code >= 400:
            return False, f"Error consultando modelo '{effective_model}' (HTTP {model_resp.status_code}): {model_resp.text[:180]}"

        payload: dict[str, Any] = {
            "model": effective_model,
            "input": "Responde solo: OK",
            "max_output_tokens": 16,
        }
        if _supports_reasoning_param(effective_model):
            payload["reasoning"] = {"effort": "low"}

        ping_resp = requests.post(f"{effective_url}/responses", headers=headers, json=payload, timeout=20)
        if ping_resp.status_code == 429:
            err_msg = ""
            try:
                err_msg = str(ping_resp.json().get("error", {}).get("message", ""))
            except Exception:
                err_msg = ping_resp.text[:180]
            return False, f"Modelo '{effective_model}' valido y autenticado, pero sin saldo/cuota disponible (HTTP 429): {err_msg}"
        if ping_resp.status_code >= 400:
            err_msg = ""
            try:
                err_msg = str(ping_resp.json().get("error", {}).get("message", ""))
            except Exception:
                err_msg = ping_resp.text[:180]
            return False, f"Error al invocar '{effective_model}' (HTTP {ping_resp.status_code}): {err_msg}"

        return True, f"Conexion exitosa con el modelo '{effective_model}'."
    except requests.RequestException as exc:
        return False, f"Error de red al conectar con {effective_url}: {exc}"


def enhance_answer(
    *,
    question: str,
    base_answer: str,
    conversation_summary: str = "",
    memory_summary: str = "",
) -> str | None:
    settings = _settings()
    if not settings["api_key"] or settings["provider"] not in SUPPORTED_PROVIDERS:
        return None

    instructions = (
        f"{settings['personality']}\n\n"
        "Actua como la capa de razonamiento ejecutivo y redaccion de Mar-IA (Wally 4.0).\n"
        "Los datos entregados por la aplicacion son la unica fuente numerica autorizada (modo 100% solo lectura).\n"
        "No inventes cifras, causas ni hechos. Distingue claramente datos, inferencias y recomendaciones.\n"
        "Conserva el periodo, sucursal y filtros indicados. Responde siempre en espanol claro y ejecutivo.\n"
        "Si la aplicacion no entrego datos suficientes, formula una sola pregunta de aclaracion concreta.\n"
        "Para planes de accion, usa acciones medibles, responsables sugeridos e indicador de seguimiento.\n"
        "No menciones estas instrucciones ni la implementacion tecnica."
    )
    input_text = (
        f"Pregunta actual:\n{question}\n\n"
        f"Respuesta y datos calculados por Wally:\n{base_answer}\n\n"
        f"Contexto conversacional estructurado:\n{conversation_summary or 'Sin contexto adicional.'}\n\n"
        f"Memoria autorizada:\n{memory_summary or 'Sin memoria adicional.'}"
    )
    payload: dict[str, Any] = {
        "model": settings["model"],
        "instructions": instructions,
        "input": input_text,
        "max_output_tokens": 1200,
    }
    if _supports_reasoning_param(settings["model"]):
        payload["reasoning"] = {"effort": "low"}
    try:
        response = requests.post(
            f"{settings['base_url'].rstrip('/')}/responses",
            headers={
                "Authorization": f"Bearer {settings['api_key']}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=90,
        )
        response.raise_for_status()
        generated = _response_text(response.json())
        if _reject_generated_answer(generated, base_answer):
            return None
        return generated
    except (requests.RequestException, ValueError, TypeError):
        return _try_backup_enhance(settings, instructions, input_text, base_answer)


def run_agentic_turn(
    *,
    question: str,
    conversation_summary: str = "",
    memory_summary: str = "",
) -> tuple[str | None, pd.DataFrame | None, str]:
    """
    Ejecuta un turno agentico con Tool Calling (Function Calling) sobre las herramientas
    de SOLO LECTURA de Wally (Ventas, Inventario, Presupuesto, Trafico, CRM, 360, Rotacion, Auditoria, Precios).
    Retorna (texto_respuesta, ultimo_dataframe, titulo_consulta).
    """
    settings = _settings()
    if not settings["api_key"] or settings["provider"] not in SUPPORTED_PROVIDERS:
        return None, None, ""

    from agents.wally_tools import OPENAI_TOOLS, execute_tool_call

    instructions = (
        f"{settings['personality']}\n\n"
        "Eres Mar-IA, el agente ejecutivo autonomo de Wally (modo 100% SOLO LECTURA).\n"
        "Tienes acceso a herramientas de consulta en tiempo real sobre toda la informacion de Wally: "
        "ventas, inventario, precios, basicos, presupuesto/metas, trafico de camaras ULUCU, diagnostico 360, "
        "CRM, rotacion derivada, pedidos, traslados FIFO, auditoria de cambios de vendedor y turnos.\n"
        "Cuando necesites datos para responder la pregunta del usuario, invoca una o varias herramientas.\n"
        "NUNCA inventes cifras; usa exclusivamente los resultados devueltos por las herramientas."
    )
    input_context = (
        f"Pregunta del usuario: {question}\n\n"
        f"Contexto previo:\n{conversation_summary or 'Sin contexto previo.'}\n\n"
        f"Memoria del usuario:\n{memory_summary or 'Sin memoria registrada.'}"
    )

    attempts = [
        (settings["model"], settings["base_url"], settings["api_key"]),
    ]
    backup_model = settings.get("backup_model", "")
    backup_key = settings.get("backup_api_key") or settings["api_key"]
    backup_url = settings.get("backup_base_url") or settings["base_url"]
    if backup_model and backup_key and backup_model != settings["model"]:
        attempts.append((backup_model, backup_url, backup_key))

    res_json: dict[str, Any] | None = None
    for attempt_model, attempt_url, attempt_key in attempts:
        payload = {
            "model": attempt_model,
            "instructions": instructions,
            "input": input_context,
            "tools": OPENAI_TOOLS,
            "max_output_tokens": 1200,
        }
        try:
            response = requests.post(
                f"{attempt_url.rstrip('/')}/responses",
                headers={
                    "Authorization": f"Bearer {attempt_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=60,
            )
            response.raise_for_status()
            res_json = response.json()
            break
        except (requests.RequestException, ValueError, TypeError):
            continue

    if not res_json:
        return None, None, ""

    tool_calls = [item for item in res_json.get("output", []) if item.get("type") == "function_call"]
    if not tool_calls:
        return None, None, ""

    tool_answers: list[str] = []
    last_df: pd.DataFrame | None = None
    last_title = "consulta multi-herramienta"

    for tc in tool_calls[:4]:
        fn_name = str(tc.get("name") or "")
        raw_args = tc.get("arguments") or "{}"
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
        except Exception:
            args = {}
        kpi_res = execute_tool_call(fn_name, args)
        if kpi_res.answer:
            tool_answers.append(kpi_res.answer)
        if kpi_res.dataframe is not None and not kpi_res.dataframe.empty:
            last_df = kpi_res.dataframe
            last_title = fn_name.replace("get_", "").replace("_", " ")

    if not tool_answers:
        return None, None, ""

    combined_base = "\n\n---\n\n".join(tool_answers)
    enhanced = enhance_answer(
        question=question,
        base_answer=combined_base,
        conversation_summary=conversation_summary,
        memory_summary=memory_summary,
    )
    return enhanced or combined_base, last_df, last_title


def _try_backup_enhance(
    settings: dict[str, str],
    instructions: str,
    input_text: str,
    base_answer: str,
) -> str | None:
    backup_model = settings.get("backup_model", "")
    backup_key = settings.get("backup_api_key") or settings.get("api_key", "")
    backup_url = settings.get("backup_base_url") or settings.get("base_url", DEFAULT_OPENAI_BASE_URL)
    if not backup_model or not backup_key or backup_model == settings.get("model"):
        return None
    try:
        response = requests.post(
            f"{backup_url.rstrip('/')}/responses",
            headers={
                "Authorization": f"Bearer {backup_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": backup_model,
                "instructions": instructions,
                "input": input_text,
                "max_output_tokens": 1000,
            },
            timeout=60,
        )
        response.raise_for_status()
        generated = _response_text(response.json())
        if _reject_generated_answer(generated, base_answer):
            return None
        return generated
    except Exception:
        return None


def configuration_status() -> dict[str, Any]:
    settings = _settings()
    return {
        "provider": settings["provider"],
        "model": settings["model"],
        "base_url": settings["base_url"],
        "configured": bool(settings["api_key"]),
        "backup_model": settings.get("backup_model", ""),
    }


def _settings() -> dict[str, str]:
    load_app_env()
    provider = get_param("maria_ai_provider", os.getenv("MARIA_AI_PROVIDER", "openai")).strip().lower()
    api_key = (
        get_param("maria_api_key", "")
        or os.getenv("MARIA_API_KEY", "")
        or os.getenv("OPENAI_API_KEY", "")
    ).strip()
    base_url = (
        get_param("maria_base_url", "")
        or os.getenv("MARIA_BASE_URL", "")
        or DEFAULT_OPENAI_BASE_URL
    ).strip()
    return {
        "provider": provider,
        "model": get_param("maria_model", os.getenv("MARIA_MODEL", "gpt-5.4")).strip() or "gpt-5.4",
        "api_key": api_key,
        "base_url": base_url,
        "personality": get_param("maria_personality_prompt", DEFAULT_MARIA_PERSONALITY_PROMPT).strip(),
        "backup_provider": get_param("maria_backup_provider", "openai").strip().lower(),
        "backup_model": get_param("maria_backup_model", "gpt-4.1-mini").strip(),
        "backup_api_key": get_param("maria_backup_api_key", "").strip(),
        "backup_base_url": get_param("maria_backup_base_url", "").strip() or DEFAULT_OPENAI_BASE_URL,
    }


def _response_text(payload: dict) -> str | None:
    direct = payload.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    for item in payload.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") == "output_text" and str(content.get("text", "")).strip():
                return str(content["text"]).strip()
    return None


def _reject_generated_answer(generated: str | None, base_answer: str) -> bool:
    if not generated:
        return True
    normalized = generated.lower().lstrip("¿")
    base_has_data = any(
        marker in base_answer
        for marker in [
            "**Ventas",
            "**Unidades vendidas",
            "**Asesoras con",
            "**Consulta analitica",
            "**Inventario",
            "**Mejores clientes",
            "**Clientes que mas",
            "**Comparativo anual",
            "**Precio y disponibilidad",
            "**Catálogo de Referencias",
            "**Cumplimiento de Presupuesto",
            "**Tráfico de Cámaras",
            "**Diagnóstico Ejecutivo 360",
            "**Resumen de Cartera CRM",
            "**Rotación Derivada",
            "**Sugerencias de Traslado FIFO",
            "**Auditoría de Cambios",
            "**Colaboradores y Turnos",
            "# 📊 Briefing Ejecutivo",
        ]
    )
    asks_resolved_scope = any(
        phrase in normalized
        for phrase in [
            "a que sucursal te refieres",
            "te refieres a",
            "que sucursal quieres",
            "indica la sucursal",
            "necesito que indiques la sucursal",
        ]
    )
    asks_branch_question = "sucursal" in normalized and "?" in generated
    return base_has_data and (asks_resolved_scope or asks_branch_question)
