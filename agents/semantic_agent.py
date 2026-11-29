from __future__ import annotations

from agents.intent_router import normalize_text
from services.local_store import approved_semantic_dictionary, approved_training_entries


INTENT_KEYWORDS = {
    "inventory_by_branch": ["inventario", "existencia", "stock"],
    "inventory_by_shipment": ["inventario", "existencia", "embarque"],
    "inventory_reference": ["inventario", "existencia", "referencia", "codigo"],
    "sales_summary": ["venta", "ventas", "facturacion", "venta neta"],
    "sales_by_branch": ["venta", "ventas", "sucursal", "tienda"],
    "sales_by_seller": ["venta", "ventas", "vendedor", "asesor", "asesora"],
    "sales_by_shipment": ["venta", "ventas", "embarque"],
    "sales_by_line": ["venta", "ventas", "linea", "producto", "tipo prenda"],
    "sales_year_comparison": ["venta", "comparativo", "historico", "anual"],
    "price_lookup": ["precio", "precios", "cuanto cuesta", "basicos", "referencia"],
    "budget_compliance": ["presupuesto", "meta", "metas", "cumplimiento"],
    "traffic_conversion": ["trafico", "camaras", "visitantes", "conversion", "ulucu"],
    "store_diagnostic_360": ["diagnostico 360", "score 360", "salud de tienda", "semaforo"],
    "crm_analysis": ["crm", "clientes en riesgo", "clientes inactivos", "cartera"],
    "rotation_analysis": ["rotacion", "velocidad de venta", "entradas"],
    "orders_compliance": ["pedidos", "cumplimiento de pedidos", "conciliacion"],
    "transfer_suggestions": ["traslado", "traslados", "fifo", "redistribuir"],
    "audit_alerts": ["auditoria", "cambio de vendedor", "post pago", "post cierre"],
    "staff_shifts": ["turnos", "colaboradores", "plantilla", "empleados"],
    "executive_briefing": ["briefing", "resumen ejecutivo", "corte ejecutivo"],
}


def enrich_question(text: str) -> str:
    normalized = normalize_text(text)
    additions: list[str] = []
    dictionary = approved_semantic_dictionary()
    for _, row in dictionary.iterrows():
        tokens = [row["term"], row.get("definition", ""), row.get("aliases", "")]
        raw_aliases = str(row.get("aliases", "") or "").split(",")
        candidates = [row["term"], *raw_aliases]
        if any(normalize_text(str(candidate)) in normalized for candidate in candidates if str(candidate).strip()):
            additions.extend(str(token) for token in tokens if str(token).strip())
    if not additions:
        return text
    return f"{text} {' '.join(additions)}"


def training_intent_override(text: str) -> str | None:
    normalized = normalize_text(text)
    entries = approved_training_entries()
    for _, row in entries.iterrows():
        question = normalize_text(str(row["question"]))
        if question and (question == normalized or question in normalized or normalized in question):
            return str(row["expected_intent"])
    return None


def infer_intent_from_semantics(text: str) -> str | None:
    normalized = normalize_text(enrich_question(text))
    scores: dict[str, int] = {}
    for intent, keywords in INTENT_KEYWORDS.items():
        score = sum(1 for keyword in keywords if normalize_text(keyword) in normalized)
        if score:
            scores[intent] = score
    if not scores:
        return None
    return max(scores, key=scores.get)
