from __future__ import annotations

import unicodedata


def detect_intent(text: str) -> str:
    from agents.semantic_agent import enrich_question, infer_intent_from_semantics, training_intent_override

    override = training_intent_override(text)
    if override:
        return override

    raw_normalized = normalize_text(text)
    if has_any(
        raw_normalized,
        [
            "borrar",
            "eliminar",
            "actualizar base",
            "modificar base",
            "modificar datos",
            "insertar",
            "alterar",
            "drop ",
            "delete ",
            "update ",
            "insert ",
            "truncate ",
        ],
    ):
        return "forbidden"

    # Detectar nuevos dominios de Wally (Solo Lectura) antes de enriquecer con alias genericos
    if has_any(raw_normalized, ["briefing", "resumen ejecutivo", "corte ejecutivo", "panorama general", "resumen 360"]):
        return "executive_briefing"

    if has_any(raw_normalized, ["diagnostico 360", "score 360", "salud de tienda", "salud comercial", "semaforo de tienda", "diagnostico de tienda", "diagnostico ejecutivo"]):
        return "store_diagnostic_360"

    if has_any(raw_normalized, ["trafico", "camara", "camaras", "ulucu", "visitantes", "afluencia", "tasa de conversion", "conversion de tienda", "peatones"]):
        return "traffic_conversion"

    if has_any(raw_normalized, ["presupuesto", "presupuestado", "cumplimiento de meta", "cumplimiento de presupuesto", "contra meta", "meta de venta", "metas de venta", "meta del mes", "meta comercial"]):
        return "budget_compliance"

    if has_any(raw_normalized, ["auditoria", "cambio de vendedor", "cambios de vendedor", "post pago", "posterior al pago", "post cierre", "posterior al cierre", "riesgo de fraude", "nota de credito", "notas de credito"]):
        return "audit_alerts"

    if has_any(raw_normalized, ["traslado", "traslados", "fifo", "redistribuir", "redistribucion"]):
        return "transfer_suggestions"

    if has_any(raw_normalized, ["rotacion", "velocidad de venta", "entradas de inventario", "unidades entradas"]):
        return "rotation_analysis"

    if has_any(raw_normalized, ["cumplimiento de pedido", "cumplimiento de pedidos", "conciliacion de embarque", "incidencias de pedido", "pedidos confirmados", "estado de pedidos"]):
        return "orders_compliance"

    if has_any(raw_normalized, ["turno", "turnos", "colaboradores", "plantilla de personal", "empleados activos", "horario de tienda"]):
        return "staff_shifts"

    if has_any(raw_normalized, ["precio", "precios", "cuanto cuesta", "cuanto vale", "lista de precios", "referencias basicas", "catalogo de basicos", "prendas basicas"]):
        return "price_lookup"

    if has_any(raw_normalized, ["crm", "clientes en riesgo", "clientes inactivos", "clientes sin compra", "fuga de clientes", "cartera de clientes", "llamadas crm", "gestiones crm"]):
        return "crm_analysis"

    text = enrich_question(text)
    normalized = normalize_text(text)

    if has_any(normalized, ["inventario", "existencia", "stock"]):
        if has_any(normalized, ["embarque", "embarques"]):
            return "inventory_by_shipment"
        if has_any(normalized, ["referencia", "ref ", "codigo"]):
            return "inventory_reference"
        return "inventory_by_branch"

    if has_any(normalized, ["cliente", "clientes"]):
        if has_any(normalized, ["mejor", "top", "ranking", "mayor", "principales"]):
            return "best_customer"
        return "best_customer"

    seller_terms = ["vendedor", "vendedora", "vendedores", "vendedoras", "asesor", "asesora", "asesores", "asesoras"]
    product_terms = [
        "merchan",
        "merchant",
        "merchand",
        "merchandising",
        "jean",
        "jeans",
        "bolso",
        "bolsos",
    ]
    quantity_sales_terms = ["cuanto", "cuantos", "cantidad", "unidad", "unidades", "vendido", "vendidos", "vendida", "vendidas"]
    if (
        has_any(normalized, product_terms)
        and (
            has_any(normalized, quantity_sales_terms)
            or has_any(normalized, ["venta", "ventas", "facturacion"])
        )
        and not has_any(normalized, seller_terms)
    ):
        return "sales_by_branch"

    seller_performance_terms = [
        "mejor",
        "peor",
        "ranking",
        "rendimiento",
        "desempeno",
        "vendio mas",
        "vendio menos",
        "mayor venta",
        "menor venta",
        "top",
        "ultima",
        "ultimas",
    ]
    if has_any(normalized, seller_terms) and has_any(normalized, seller_performance_terms):
        return "sales_by_seller"

    if has_any(normalized, ["venta", "ventas", "facturacion"]):
        if has_any(normalized, ["comparativo", "comparar", "historico", "ultimos 4", "anos", "anual"]):
            return "sales_year_comparison"
        if has_any(normalized, seller_terms):
            return "sales_by_seller"
        if has_any(normalized, ["embarque", "embarques"]):
            return "sales_by_shipment"
        if has_any(normalized, ["linea", "tipo prenda", "producto"]):
            return "sales_by_line"
        if has_any(normalized, ["sucursal", "tienda", "por sucursal"]):
            return "sales_by_branch"
        return "sales_summary"

    if has_any(normalized, ["ayuda", "que puedes hacer", "opciones", "capacidades", "comandos"]):
        return "help"

    return infer_intent_from_semantics(text) or "unknown"


def has_any(text: str, terms: list[str]) -> bool:
    return any(term in text for term in terms)


def normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    without_accents = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
    return without_accents.lower().strip()
