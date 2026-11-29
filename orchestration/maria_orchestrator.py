from __future__ import annotations

from dataclasses import dataclass, field
import pandas as pd

from agents.analytical_agent import should_prefer_analytical
from agents.analytical_agent import try_answer as try_analytical_answer
from agents.analytical_agent import try_result as try_analytical_result
from agents.intent_router import detect_intent, normalize_text
from agents.kpi_agent import (
    best_customer,
    inventory_by_branch,
    inventory_by_shipment,
    inventory_reference,
    sales_by_branch,
    sales_by_line,
    sales_by_seller,
    sales_by_shipment,
    sales_summary,
    sales_year_comparison,
)
from agents.security import FORBIDDEN_RESPONSE
from agents.sql_agent import parse_query_context
from agents.strategy_agent import (
    StrategyContext,
    strategy_from_previous,
    strategy_from_result,
    wants_previous_context,
    wants_strategy,
)
from agents.temporal_agent import resolve_date_range
from agents.wally_tools import (
    consultar_auditoria_cambios,
    consultar_briefing_ejecutivo,
    consultar_colaboradores_turnos,
    consultar_crm_clientes,
    consultar_cumplimiento_pedidos,
    consultar_diagnostico_360,
    consultar_precios_y_basicos,
    consultar_presupuesto_cumplimiento,
    consultar_rotacion_inventario,
    consultar_trafico_y_conversion,
    consultar_traslados_sugeridos,
)
from memory.conversation_context import (
    answer_from_context,
    context_summary,
    contextualize_question,
    dates_from_context,
    save_result_context,
)
from memory.store import (
    answer_memory_question,
    apply_memory_to_question,
    log_conversation,
    memory_summary,
    try_capture_memory,
)
from services.maria_ai import enhance_answer, is_configured as ai_is_configured, run_agentic_turn


@dataclass
class AgentResponse:
    text: str
    intent: str = "unknown"
    title: str = ""
    dataframe: pd.DataFrame | None = None
    follow_up_suggestions: list[str] = field(default_factory=list)


def answer(question: str, channel: str = "app", user_id: str = "", user_name: str = "") -> str:
    return answer_with_artifacts(
        question=question,
        channel=channel,
        user_id=user_id,
        user_name=user_name,
    ).text


def answer_with_artifacts(
    question: str,
    channel: str = "app",
    user_id: str = "",
    user_name: str = "",
) -> AgentResponse:
    clean_question = question.strip()
    memory_response = try_capture_memory(clean_question, user_id=user_id)
    if memory_response:
        log_conversation(
            channel=channel,
            user_id=user_id,
            user_name=user_name,
            question=clean_question,
            answer=memory_response,
            intent="memory_capture",
        )
        return AgentResponse(
            text=memory_response,
            intent="memory_capture",
            title="memoria",
            follow_up_suggestions=_suggest_follow_ups("memory_capture", None),
        )

    memory_question_response = answer_memory_question(clean_question, user_id=user_id)
    if memory_question_response:
        log_conversation(
            channel=channel,
            user_id=user_id,
            user_name=user_name,
            question=clean_question,
            answer=memory_question_response,
            intent="memory_read",
        )
        return AgentResponse(
            text=memory_question_response,
            intent="memory_read",
            title="memoria",
            follow_up_suggestions=_suggest_follow_ups("memory_read", None),
        )

    context_response = answer_from_context(clean_question, user_id=user_id)
    if context_response:
        log_conversation(
            channel=channel,
            user_id=user_id,
            user_name=user_name,
            question=clean_question,
            answer=context_response,
            intent="context_read",
        )
        return AgentResponse(
            text=context_response,
            intent="context_read",
            title="contexto",
            follow_up_suggestions=[
                "Analiza esa sucursal y dame un plan de acción",
                "Diagnóstico 360 de esa sucursal",
                "Cumplimiento de presupuesto de esa sucursal",
            ],
        )

    memory_question = apply_memory_to_question(clean_question, user_id=user_id)
    effective_question, conversation_context = contextualize_question(memory_question, user_id=user_id)
    intent = detect_intent(effective_question)
    query_context = parse_query_context(effective_question)
    result_df: pd.DataFrame | None = None
    result_title = ""

    try:
        if wants_strategy(effective_question) and wants_previous_context(effective_question):
            previous_strategy = strategy_from_previous(user_id=user_id)
            response = previous_strategy or _unknown_response()
            result_title = "estrategia previa"
        else:
            analytical_result = (
                try_analytical_result(effective_question)
                if should_prefer_analytical(effective_question, intent)
                else None
            )
            if analytical_result:
                result_df = analytical_result.dataframe
                result_title = analytical_result.plan.title
                response = _maybe_append_strategy(
                    effective_question,
                    analytical_result.answer,
                    analytical_result.dataframe,
                    analytical_result.plan.title,
                )
                analytical_dates = dates_from_context(clean_question, conversation_context)
                if analytical_result.plan.date_column and not analytical_dates:
                    analytical_dates = resolve_date_range(effective_question)
                save_result_context(
                    user_id=user_id,
                    domain="inventory" if "inventario" in normalize_text(analytical_result.plan.title) else "sales",
                    intent=intent,
                    title=analytical_result.plan.title,
                    answer_text=response,
                    dataframe=analytical_result.dataframe,
                    dates=analytical_dates,
                    branch=query_context.branch,
                    reference=query_context.reference,
                )
            elif intent == "forbidden":
                response = FORBIDDEN_RESPONSE
                result_title = "seguridad"
            elif intent == "sales_summary":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                result = sales_summary(dates.start, dates.end, dates.label, query_context.branch)
                result_df = result.dataframe
                result_title = "ventas"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "ventas")
                save_result_context(
                    user_id=user_id,
                    domain="sales",
                    intent=intent,
                    title="ventas",
                    answer_text=response,
                    dataframe=result.dataframe,
                    dates=dates,
                    branch=query_context.branch,
                )
            elif intent == "sales_by_branch":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                normalized = normalize_text(effective_question)
                product_filters, product_label = _seller_product_filters(normalized)
                order_by = "units" if any(
                    term in normalized
                    for term in ["cuanto", "cuantos", "cantidad", "unidad", "unidades"]
                ) else "sales"
                result = sales_by_branch(
                    dates.start,
                    dates.end,
                    dates.label,
                    query_context.limit,
                    product_filters=product_filters,
                    product_label=product_label,
                    order_by=order_by,
                )
                result_df = result.dataframe
                result_title = "ventas por sucursal"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "ventas por sucursal")
                save_result_context(
                    user_id=user_id,
                    domain="sales",
                    intent=intent,
                    title="ventas por sucursal",
                    answer_text=response,
                    dataframe=result.dataframe,
                    dates=dates,
                )
            elif intent == "sales_by_seller":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                normalized = normalize_text(effective_question)
                ascending = any(
                    term in normalized
                    for term in [
                        "peor",
                        "vendio menos",
                        "menor venta",
                        "menos venta",
                        "ultimas",
                        "ultima asesora",
                        "ultima vendedora",
                    ]
                )
                seller_product_filters, seller_product_label = _seller_product_filters(normalized)
                seller_order_by = "units" if any(
                    term in normalized
                    for term in ["unidad", "unidades", "piezas", "cantidad"]
                ) else "sales"
                result = sales_by_seller(
                    dates.start,
                    dates.end,
                    dates.label,
                    query_context.limit,
                    ascending=ascending,
                    branch=query_context.branch,
                    product_filters=seller_product_filters,
                    product_label=seller_product_label,
                    order_by=seller_order_by,
                )
                result_df = result.dataframe
                result_title = "ventas por vendedor"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "ventas por vendedor")
                _save_context(user_id, "sales", intent, "ventas por vendedor", response, result.dataframe, dates, query_context)
            elif intent == "sales_by_shipment":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                result = sales_by_shipment(dates.start, dates.end, dates.label, query_context.limit)
                result_df = result.dataframe
                result_title = "ventas por embarque"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "ventas por embarque")
                _save_context(user_id, "sales", intent, "ventas por embarque", response, result.dataframe, dates, query_context)
            elif intent == "sales_by_line":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                result = sales_by_line(dates.start, dates.end, dates.label, query_context.limit)
                result_df = result.dataframe
                result_title = "ventas por linea"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "ventas por linea")
                _save_context(user_id, "sales", intent, "ventas por linea", response, result.dataframe, dates, query_context)
            elif intent == "sales_year_comparison":
                result = sales_year_comparison()
                result_df = result.dataframe
                result_title = "comparativo anual"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "comparativo anual")
                _save_context(user_id, "sales", intent, "comparativo anual", response, result.dataframe, None, query_context)
            elif intent == "best_customer":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                normalized = normalize_text(effective_question)
                order_by = "facturas" if any(term in normalized for term in ["veces", "comprado", "compraron", "frecuencia", "frecuente"]) else "venta"
                result = best_customer(dates.start, dates.end, dates.label, query_context.limit, order_by)
                result_df = result.dataframe
                result_title = "clientes"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "clientes")
                _save_context(user_id, "sales", intent, "clientes", response, result.dataframe, dates, query_context)
            elif intent == "inventory_by_branch":
                result = inventory_by_branch()
                result_df = result.dataframe
                result_title = "inventario por sucursal"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "inventario por sucursal")
                save_result_context(
                    user_id=user_id,
                    domain="inventory",
                    intent=intent,
                    title="inventario por sucursal",
                    answer_text=response,
                    dataframe=result.dataframe,
                    branch=query_context.branch,
                )
            elif intent == "inventory_by_shipment":
                result = inventory_by_shipment(query_context.limit)
                result_df = result.dataframe
                result_title = "inventario por embarque"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "inventario por embarque")
                _save_context(user_id, "inventory", intent, "inventario por embarque", response, result.dataframe, None, query_context)
            elif intent == "inventory_reference":
                result = inventory_reference(query_context)
                result_df = result.dataframe
                result_title = "inventario por referencia"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "inventario por referencia")
                _save_context(user_id, "inventory", intent, "inventario por referencia", response, result.dataframe, None, query_context)
            elif intent == "price_lookup":
                result = consultar_precios_y_basicos(query_context, question=effective_question)
                result_df = result.dataframe
                result_title = "precios y basicos"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "precios y basicos")
                _save_context(user_id, "inventory", intent, "precios y basicos", response, result.dataframe, None, query_context)
            elif intent == "budget_compliance":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                normalized = normalize_text(effective_question)
                by_seller = any(t in normalized for t in ["vendedor", "vendedora", "asesor", "asesora", "asesoras"])
                by_line = any(t in normalized for t in ["linea", "lineas"])
                result = consultar_presupuesto_cumplimiento(
                    dates.start,
                    dates.end,
                    dates.label,
                    branch=query_context.branch,
                    by_seller=by_seller,
                    by_line=by_line,
                    limit=query_context.limit,
                )
                result_df = result.dataframe
                result_title = "cumplimiento de presupuesto"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "cumplimiento de presupuesto")
                _save_context(user_id, "sales", intent, "cumplimiento de presupuesto", response, result.dataframe, dates, query_context)
            elif intent == "traffic_conversion":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                result = consultar_trafico_y_conversion(dates.start, dates.end, dates.label, branch=query_context.branch)
                result_df = result.dataframe
                result_title = "trafico y conversion"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "trafico y conversion")
                _save_context(user_id, "sales", intent, "trafico y conversion", response, result.dataframe, dates, query_context)
            elif intent == "store_diagnostic_360":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                if dates.label == "hoy" and "hoy" not in normalize_text(effective_question):
                    dates = resolve_date_range("mes actual")
                result = consultar_diagnostico_360(dates.start, dates.end, dates.label, branch=query_context.branch)
                result_df = result.dataframe
                result_title = "diagnostico 360 de tienda"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "diagnostico 360 de tienda")
                _save_context(user_id, "sales", intent, "diagnostico 360 de tienda", response, result.dataframe, dates, query_context)
            elif intent == "crm_analysis":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                result = consultar_crm_clientes(dates.start, dates.end, dates.label, branch=query_context.branch, limit=query_context.limit)
                result_df = result.dataframe
                result_title = "cartera crm"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "cartera crm")
                _save_context(user_id, "sales", intent, "cartera crm", response, result.dataframe, dates, query_context)
            elif intent == "rotation_analysis":
                result = consultar_rotacion_inventario(branch=query_context.branch, reference=query_context.reference, limit=query_context.limit)
                result_df = result.dataframe
                result_title = "rotacion de inventario"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "rotacion de inventario")
                _save_context(user_id, "inventory", intent, "rotacion de inventario", response, result.dataframe, None, query_context)
            elif intent == "orders_compliance":
                result = consultar_cumplimiento_pedidos(branch=query_context.branch, limit=query_context.limit)
                result_df = result.dataframe
                result_title = "cumplimiento de pedidos"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "cumplimiento de pedidos")
                _save_context(user_id, "inventory", intent, "cumplimiento de pedidos", response, result.dataframe, None, query_context)
            elif intent == "transfer_suggestions":
                result = consultar_traslados_sugeridos(branch=query_context.branch, limit=query_context.limit)
                result_df = result.dataframe
                result_title = "sugerencias de traslado fifo"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "sugerencias de traslado fifo")
                _save_context(user_id, "inventory", intent, "sugerencias de traslado fifo", response, result.dataframe, None, query_context)
            elif intent == "audit_alerts":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                result = consultar_auditoria_cambios(dates.start, dates.end, dates.label, branch=query_context.branch, limit=query_context.limit)
                result_df = result.dataframe
                result_title = "auditoria de cambios"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "auditoria de cambios")
                _save_context(user_id, "sales", intent, "auditoria de cambios", response, result.dataframe, dates, query_context)
            elif intent == "staff_shifts":
                result = consultar_colaboradores_turnos(branch=query_context.branch, limit=query_context.limit)
                result_df = result.dataframe
                result_title = "colaboradores y turnos"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "colaboradores y turnos")
                _save_context(user_id, "sales", intent, "colaboradores y turnos", response, result.dataframe, None, query_context)
            elif intent == "executive_briefing":
                dates = dates_from_context(clean_question, conversation_context) or resolve_date_range(effective_question)
                result = consultar_briefing_ejecutivo(dates.start, dates.end, dates.label, branch=query_context.branch)
                result_df = result.dataframe
                result_title = "briefing ejecutivo 360"
                response = _maybe_append_strategy(effective_question, result.answer, result.dataframe, "briefing ejecutivo 360")
                _save_context(user_id, "sales", intent, "briefing ejecutivo 360", response, result.dataframe, dates, query_context)
            elif intent == "help":
                response = _help_response()
                result_title = "ayuda"
            else:
                analytical_fallback = try_analytical_result(effective_question)
                if analytical_fallback:
                    result_df = analytical_fallback.dataframe
                    result_title = analytical_fallback.plan.title
                    response = analytical_fallback.answer
                elif ai_is_configured():
                    agentic_text, agentic_df, agentic_title = run_agentic_turn(
                        question=clean_question,
                        conversation_summary=context_summary(user_id),
                        memory_summary=memory_summary(user_id=user_id),
                    )
                    if agentic_text:
                        response = agentic_text
                        result_df = agentic_df
                        result_title = agentic_title or "consulta agentica"
                        intent = "agentic_tool_call"
                    else:
                        response = _unknown_response()
                else:
                    response = _unknown_response()
    except PermissionError:
        response = FORBIDDEN_RESPONSE
    except Exception as exc:
        response = f"No pude responder con datos de Wally. Detalle tecnico controlado: {exc}"

    if ai_is_configured() and intent != "agentic_tool_call" and _should_enhance_with_ai(clean_question, intent, response):
        ai_response = enhance_answer(
            question=clean_question,
            base_answer=response,
            conversation_summary=context_summary(user_id),
            memory_summary=memory_summary(user_id=user_id),
        )
        if ai_response:
            response = ai_response

    log_conversation(
        channel=channel,
        user_id=user_id,
        user_name=user_name,
        question=clean_question,
        answer=response,
        intent=intent,
    )
    return AgentResponse(
        text=response,
        intent=intent,
        title=result_title or intent,
        dataframe=result_df,
        follow_up_suggestions=_suggest_follow_ups(intent, query_context.branch),
    )


def _help_response() -> str:
    return (
        "Soy **Mar-IA (Edición Agéntica 2026)**. Tengo acceso **100% de solo lectura** a todos los módulos de Wally:\n\n"
        "1. **Ventas y KPIs:** *Ventas hoy*, *ventas por sucursal de los últimos 7 días*, *ventas por asesora del mes*, *comparativo anual*.\n"
        "2. **Presupuesto y Metas:** *Cumplimiento de presupuesto del mes*, *presupuesto por asesora en Oakland*, *cumplimiento por línea*.\n"
        "3. **Tráfico de Cámaras y Conversión:** *Tráfico y conversión de hoy*, *visitantes y tasa de conversión del mes en Pradera*.\n"
        "4. **Diagnóstico 360° de Tienda:** *Diagnóstico 360 de tiendas*, *salud comercial de Oakland*.\n"
        "5. **CRM y Retención:** *Resumen CRM*, *clientes en riesgo en Majadas*, *mejor cliente del mes*.\n"
        "6. **Inventario, Precios y Básicos:** *Inventario por sucursal*, *precio de la referencia S506345*, *catálogo de referencias básicas*.\n"
        "7. **Rotación, Pedidos y Traslados FIFO:** *Rotación por embarque*, *cumplimiento de pedidos*, *sugerencias de traslado FIFO*.\n"
        "8. **Auditoría y Personal:** *Auditoría de cambios de vendedor del mes*, *colaboradores y turnos activos*.\n"
        "9. **Briefing Ejecutivo:** *Dame el briefing ejecutivo de hoy* o *analiza y dame un plan de acción*."
    )


def _unknown_response() -> str:
    return (
        "Todavia no tengo una ruta segura para responder esa pregunta.\n\n"
        "Prueba con ventas hoy, cumplimiento de presupuesto, trafico y conversion, diagnostico 360, CRM clientes en riesgo, "
        "rotacion por embarque, traslados FIFO, auditoria de cambios de vendedor, precio de una referencia o inventario."
    )


def _maybe_append_strategy(question: str, response: str, dataframe, title: str) -> str:
    if not wants_strategy(question):
        return response
    strategy = strategy_from_result(question, StrategyContext(title=title, dataframe=dataframe, answer_text=response))
    return f"{response}\n\n{strategy}"


def _save_context(user_id, domain, intent, title, response, dataframe, dates, query_context) -> None:
    save_result_context(
        user_id=user_id,
        domain=domain,
        intent=intent,
        title=title,
        answer_text=response,
        dataframe=dataframe,
        dates=dates,
        branch=query_context.branch,
        reference=query_context.reference,
    )


def _seller_product_filters(normalized: str) -> tuple[list[tuple[str, str]], str | None]:
    filters: list[tuple[str, str]] = []
    labels: list[str] = []

    explicit_merchan = any(
        term in normalized
        for term in [
            "linea merchan",
            "linea merchant",
            "linea merchand",
            "agrupacion merchan",
            "agrupacion merchant",
            "agrupacion merchand",
            "tipo merchan",
            "tipo merchant",
            "tipo merchand",
            "merchan",
            "merchant",
            "merchand",
            "merchandising",
        ]
    )
    if explicit_merchan:
        return [
            ("Linea", "MERCHAN"),
            ("DescripTipoPrenda", "MERCHAN"),
            ("Descripcion3Tabla4", "MERCHAN"),
        ], "Merchan"

    if any(term in normalized for term in ["jean", "jeans"]):
        filters.append(("Linea", "JEAN"))
        labels.append("Jean")

    if any(term in normalized for term in ["bolso", "bolsos"]):
        filters.extend(
            [
                ("Linea", "BOLSO%"),
                ("DescripTipoPrenda", "BOLSOS"),
                ("Descripcion3Tabla4", "BOLSOS"),
            ]
        )
        labels.append("Bolsos")

    unique_filters = list(dict.fromkeys(filters))
    unique_labels = list(dict.fromkeys(labels))
    return unique_filters, " / ".join(unique_labels) if unique_labels else None


def _should_enhance_with_ai(question: str, intent: str, response: str) -> bool:
    if intent == "forbidden" or response == FORBIDDEN_RESPONSE or response.startswith("No pude responder con datos"):
        return False
    normalized = normalize_text(question)
    return (
        intent == "unknown"
        or wants_strategy(question)
        or any(
            term in normalized
            for term in [
                "por que",
                "explica",
                "interpreta",
                "compara",
                "comparala",
                "que significa",
                "que recomiendas",
            ]
        )
    )


def _suggest_follow_ups(intent: str, branch: str | None) -> list[str]:
    target = f" en {branch}" if branch else ""
    mapping = {
        "sales_summary": [
            f"Cumplimiento de presupuesto del mes{target}",
            f"Tráfico y conversión de hoy{target}",
            "Ventas por sucursal del mes",
        ],
        "sales_by_branch": [
            "¿Cuál quedó peor?",
            "Cumplimiento de presupuesto por sucursal del mes",
            "Diagnóstico 360 de tiendas",
        ],
        "sales_by_seller": [
            f"Cumplimiento de presupuesto por asesora del mes{target}",
            f"Colaboradores y turnos activos{target}",
            "Analiza estos resultados y dame un plan de acción",
        ],
        "budget_compliance": [
            f"Diagnóstico 360{target}",
            f"Tráfico y conversión del mes{target}",
            "Analiza el cumplimiento y dame un plan de acción",
        ],
        "traffic_conversion": [
            f"Ventas por asesora del mes{target}",
            f"Diagnóstico 360{target}",
            "¿Qué recomiendas para subir la conversión?",
        ],
        "store_diagnostic_360": [
            f"CRM clientes en riesgo{target}",
            f"Sugerencias de traslado FIFO{target}",
            "Dame un plan de acción sobre este diagnóstico",
        ],
        "crm_analysis": [
            f"Mejores clientes del mes{target}",
            f"Ventas del mes{target}",
            "Dame una estrategia para recuperar clientes en riesgo",
        ],
        "inventory_by_branch": [
            "Sugerencias de traslado FIFO",
            "Rotación por embarque",
            "Catálogo de referencias básicas",
        ],
    }
    return mapping.get(
        intent,
        [
            "Briefing ejecutivo de hoy",
            "Cumplimiento de presupuesto del mes",
            "Diagnóstico 360 de tiendas",
        ],
    )
