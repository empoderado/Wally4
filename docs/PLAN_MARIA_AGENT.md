# Plan Mar-IA Agent (Actualizado Octubre 2026)

## Fase 1 (Completada)
- Memoria local (corto, mediano y permanente) y aislamiento por usuario.
- SQL seguro 100% solo lectura (`SELECT` / `WITH` en SQL Server `WallyBD` y URI `mode=ro` + `PRAGMA query_only = ON` en SQLite local).
- Diccionario semántico ampliado con todos los módulos de Wally.
- Orquestador de intenciones determinista + Agente con Tool Calling (`gpt-5.6` + respaldo automático).
- Respuestas ejecutivas en español con tablas interactivas y descarga CSV.

## Fase 2 (Completada)
- Acceso 360° de Solo Lectura a todos los módulos de Wally:
  - Ventas y KPIs (`dbo.VwFacturaConImpuesto`)
  - Inventario y Existencias (`dbo.VwExistencia`)
  - Precios y Catálogo de Básicos (`dbo.VwRef_Precio` + `referencia_basicos`)
  - Presupuesto y Cumplimiento de Metas (`pto_sucursal`, `pto_vendedor`, `pto_linea_sucursal`, `meta_*`)
  - Tráfico de Cámaras ULUCU y Tasa de Conversión (`ulucu_traffic_records` / `DrelerBD`)
  - Diagnóstico Ejecutivo 360° de Tienda (Score de Salud 0-100 pts)
  - CRM y Clientes en Riesgo (`dbo.VwClienteResumenCRM`, `crm_asignaciones`)
  - Rotación Derivada y Entradas (`dbo.VwEntradasInventario`)
  - Cumplimiento de Pedidos y Liberaciones (`orders_pedido`, `orders_embarque`, `orders_incidencia`)
  - Sugerencias de Traslado FIFO (`services/transfers.py`)
  - Auditoría de Cambios de Vendedor y Cajas (`dbo.vw_AuditoriaCambioVendedor`)
  - Colaboradores y Turnos (`dbo.VwColaboradoresTurno`)
- Comprensión temporal natural avanzada (rangos ISO, últimos N días/semanas, quincenas, meses por nombre, fines de semana).

## Fase 3 (Completada)
- Integración multimodal en Telegram (texto, notas de voz con glosario Wally y visión multimodal con failover).
- Briefing Ejecutivo 360° consolidado bajo demanda.
- Acciones rápidas y chips de seguimiento contextual en la interfaz de Mar-IA.
