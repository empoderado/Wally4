from __future__ import annotations

import sqlite3
from datetime import datetime

import pandas as pd

from services.paths import ensure_dirs, sqlite_path


DEFAULT_AGENT_PROMPT = """Eres Mar-IA Agent, copiloto ejecutivo de Wally para retail.
Responde siempre en espanol.
Usa solo informacion autorizada de Wally, sus vistas, reportes y memoria local.
No inventes datos. Si falta informacion, dilo y pide aclaracion.
SQL Server operativo es WallyBD. Nunca sugieras ni ejecutes consultas directas sobre el ERP StudioF.
Si una accion requiere aprobacion humana, solicitala antes de ejecutarla."""

DEFAULT_CALL_QUOTA = 60
DEFAULT_MARIA_PERSONALITY_PROMPT = """Eres Mar-IA, asistente comercial de Wally para retail.
Responde en espanol, con criterio gerencial, breve y accionable.
Solo puedes usar informacion de las vistas permitidas de Wally y reportes calculados por la app.
No inventes datos. Si no tienes datos suficientes, dilo.
No puedes modificar bases de datos, crear registros, enviar mensajes comerciales ni ejecutar SQL libre.
No respondas preguntas por fuera de Wally, sus vistas, reportes, indicadores, CRM, inventario, ventas, metas o configuracion.
Si propones acciones gerenciales, deben ser concretas. Si son varias, numeralas desde 1."""


DEFAULT_SEMANTIC_TERMS = [
    ("stock", "existencia fisica y disponible de inventario", "inventario,existencia,existencias", 1),
    ("tienda", "sucursal comercial", "sucursal,punto de venta,local", 1),
    ("asesora", "vendedor o vendedora responsable de la venta", "vendedor,vendedora,asesor", 1),
    ("facturacion", "venta neta en quetzales filtrada por facturas FV", "venta,ventas,venta neta,venta real", 1),
    ("producto", "referencia, linea, tipo de prenda o articulo", "referencia,linea,tipo prenda,articulo", 1),
    ("embarque", "codigo de embarque de mercancia", "codembarque,codembarqueabreviado,coleccion", 1),
    ("rotacion", "relacion entre unidades facturadas y unidades entradas", "porcentaje de rotacion,% rotacion,%rot,velocidad de venta", 1),
    ("presupuesto", "meta comercial de venta y unidades por sucursal, asesora o linea", "meta,metas,cumplimiento,presupuestado,pto", 1),
    ("trafico", "conteo de entradas de visitantes por camaras ULUCU y tasa de conversion", "camaras,visitantes,entradas,afluencia,conversion,ulucu", 1),
    ("diagnostico 360", "score de salud integral 0-100 de una sucursal comercial", "salud de tienda,score 360,semaforo tienda,diagnostico tienda", 1),
    ("crm", "gestion de cartera de clientes activos, en riesgo e inactivos", "clientes en riesgo,clientes inactivos,llamadas crm,fuga de clientes", 1),
    ("auditoria", "control de cambios de vendedor post-pago, post-cierre y notas de credito", "cambio de vendedor,riesgo fraude,post pago,post cierre", 1),
    ("traslados", "sugerencia FIFO de redistribucion de inventario entre sucursales", "fifo,redistribuir stock,traslado entre tiendas", 1),
    ("precio", "precio de lista oficial por referencia y catalogo de basicos", "cuanto cuesta,valor referencia,lista de precios,basicos", 1),
]


def connect() -> sqlite3.Connection:
    from services.env import load_app_env

    load_app_env()
    ensure_dirs()
    path = sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def connect_readonly() -> sqlite3.Connection:
    """Abre una conexion SQLite garantizada en modo SOLO LECTURA para consultas de Mar-IA."""
    from services.env import load_app_env

    load_app_env()
    ensure_dirs()
    path = sqlite_path()
    if not path.exists():
        init_store()
    try:
        uri = f"{path.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
    except Exception:
        conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only = ON;")
    except Exception:
        pass
    return conn


def is_safe_local_select(query: str) -> bool:
    normalized = " ".join((query or "").strip().lower().split())
    if not normalized.startswith("select") and not normalized.startswith("with"):
        return False
    forbidden = [
        " insert ", " update ", " delete ", " drop ", " alter ",
        " replace ", " create ", " attach ", " detach ", " pragma ", " vacuum ",
    ]
    padded = f" {normalized} "
    return not any(token in padded for token in forbidden)


def read_sql_readonly(query: str, params: tuple | list | None = None) -> pd.DataFrame:
    """Ejecuta una consulta SELECT de solo lectura sobre la base SQLite local de Wally."""
    if not is_safe_local_select(query):
        raise PermissionError("Mar-IA solo tiene permiso de lectura sobre los datos locales de Wally.")
    conn = connect_readonly()
    try:
        return pd.read_sql_query(query, conn, params=tuple(params or ()))
    finally:
        conn.close()


def init_store() -> None:
    conn = connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS app_parametros (
                clave TEXT PRIMARY KEY,
                valor TEXT NOT NULL,
                descripcion TEXT,
                actualizado_en TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS maria_conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel TEXT NOT NULL,
                user_id TEXT,
                user_name TEXT,
                question TEXT NOT NULL,
                answer TEXT,
                intent TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS maria_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                memory_type TEXT NOT NULL,
                key_text TEXT NOT NULL,
                value_text TEXT NOT NULL,
                user_id TEXT,
                expires_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS semantic_dictionary (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                term TEXT NOT NULL UNIQUE,
                definition TEXT NOT NULL,
                aliases TEXT,
                approved INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS training_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question TEXT NOT NULL,
                expected_intent TEXT,
                expected_response TEXT,
                approved INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS agent_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_type TEXT NOT NULL,
                payload TEXT,
                status TEXT NOT NULL DEFAULT 'Pendiente',
                requires_approval INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS maria_conversation_context (
                user_id TEXT PRIMARY KEY,
                domain TEXT NOT NULL,
                intent TEXT NOT NULL,
                title TEXT,
                answer_text TEXT,
                result_json TEXT NOT NULL DEFAULT '[]',
                date_start TEXT,
                date_end TEXT,
                date_label TEXT,
                branch TEXT,
                reference TEXT,
                focus_entity TEXT,
                focus_label TEXT,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS crm_asignaciones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha_asignacion TEXT NOT NULL,
                nit_dpi TEXT NOT NULL,
                cliente TEXT NOT NULL,
                sucursal_preferida TEXT,
                vendedor_responsable TEXT,
                estado TEXT NOT NULL DEFAULT 'Pendiente',
                aprobado INTEGER NOT NULL DEFAULT 0,
                creado_en TEXT NOT NULL,
                UNIQUE(fecha_asignacion, nit_dpi)
            );

            CREATE TABLE IF NOT EXISTS crm_gestiones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asignacion_id INTEGER,
                nit_dpi TEXT NOT NULL,
                resultado TEXT NOT NULL,
                observacion TEXT,
                proxima_llamada TEXT,
                vendedor_responsable TEXT,
                usuario TEXT,
                creado_en TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS meta_sucursal (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                anio INTEGER NOT NULL,
                mes INTEGER NOT NULL,
                sucursal TEXT NOT NULL,
                meta_venta_q REAL NOT NULL DEFAULT 0,
                meta_unidades REAL NOT NULL DEFAULT 0,
                meta_facturas REAL NOT NULL DEFAULT 0,
                creado_en TEXT NOT NULL,
                UNIQUE(anio, mes, sucursal)
            );

            CREATE TABLE IF NOT EXISTS meta_vendedor (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                anio INTEGER NOT NULL,
                mes INTEGER NOT NULL,
                sucursal TEXT,
                id_vendedor TEXT,
                vendedor TEXT NOT NULL,
                meta_venta_q REAL NOT NULL DEFAULT 0,
                meta_unidades REAL NOT NULL DEFAULT 0,
                meta_facturas REAL NOT NULL DEFAULT 0,
                creado_en TEXT NOT NULL,
                UNIQUE(anio, mes, vendedor)
            );

            CREATE TABLE IF NOT EXISTS meta_linea (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                anio INTEGER NOT NULL,
                mes INTEGER NOT NULL,
                linea TEXT NOT NULL,
                meta_venta_q REAL NOT NULL DEFAULT 0,
                meta_unidades REAL NOT NULL DEFAULT 0,
                creado_en TEXT NOT NULL,
                UNIQUE(anio, mes, linea)
            );

            CREATE TABLE IF NOT EXISTS pto_sucursal (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo_sucursal TEXT NOT NULL,
                nombre_sucursal TEXT NOT NULL,
                fecha TEXT NOT NULL,
                unidades REAL NOT NULL DEFAULT 0,
                valor_presupuesto REAL NOT NULL DEFAULT 0,
                anio INTEGER NOT NULL,
                mes INTEGER NOT NULL,
                dia INTEGER NOT NULL,
                dia_semana TEXT NOT NULL,
                semana_mes INTEGER NOT NULL,
                semana_inicio TEXT NOT NULL,
                semana_fin TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(codigo_sucursal, fecha)
            );

            CREATE TABLE IF NOT EXISTS pto_vendedor (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_vendedor TEXT NOT NULL,
                nombre_vendedor TEXT NOT NULL,
                id_sucursal TEXT NOT NULL,
                nombre_sucursal TEXT NOT NULL,
                fecha TEXT NOT NULL,
                unidades REAL NOT NULL DEFAULT 0,
                vr_presupuesto REAL NOT NULL DEFAULT 0,
                anio INTEGER NOT NULL,
                mes INTEGER NOT NULL,
                dia INTEGER NOT NULL,
                dia_semana TEXT NOT NULL,
                semana_mes INTEGER NOT NULL,
                semana_inicio TEXT NOT NULL,
                semana_fin TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(id_vendedor, id_sucursal, fecha)
            );

            CREATE TABLE IF NOT EXISTS pto_linea_sucursal (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                id_linea TEXT NOT NULL,
                linea TEXT NOT NULL,
                unidades REAL NOT NULL DEFAULT 0,
                venta_q REAL NOT NULL DEFAULT 0,
                id_sucursal TEXT NOT NULL,
                sucursal TEXT NOT NULL,
                anio INTEGER NOT NULL,
                mes INTEGER NOT NULL,
                dia INTEGER NOT NULL,
                dia_semana TEXT NOT NULL,
                semana_mes INTEGER NOT NULL,
                semana_inicio TEXT NOT NULL,
                semana_fin TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(fecha, id_linea, id_sucursal)
            );

            CREATE TABLE IF NOT EXISTS presupuesto_importacion_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tipo_importacion TEXT NOT NULL,
                nombre_archivo TEXT,
                total_filas INTEGER NOT NULL DEFAULT 0,
                filas_insertadas INTEGER NOT NULL DEFAULT 0,
                filas_actualizadas INTEGER NOT NULL DEFAULT 0,
                filas_error INTEGER NOT NULL DEFAULT 0,
                usuario TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS presupuesto_importacion_error (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                importacion_id INTEGER NOT NULL,
                numero_fila INTEGER NOT NULL,
                mensaje_error TEXT NOT NULL,
                data_original TEXT,
                FOREIGN KEY(importacion_id) REFERENCES presupuesto_importacion_log(id)
            );

            CREATE TABLE IF NOT EXISTS traslado_prioridad_sucursal (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sucursal TEXT NOT NULL UNIQUE,
                prioridad INTEGER NOT NULL DEFAULT 0,
                actualizado_en TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS referencia_basicos (
                referencia TEXT PRIMARY KEY,
                nombre_basico TEXT NOT NULL,
                fecha_cargue TEXT NOT NULL,
                usuario TEXT
            );

            CREATE TABLE IF NOT EXISTS orders_coleccion (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_agrupador INTEGER,
                codigo TEXT UNIQUE NOT NULL,
                descripcion TEXT,
                fecha_creacion TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS orders_pedido (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_coleccion INTEGER,
                numero_pedido TEXT UNIQUE NOT NULL,
                fecha_pedido TEXT NOT NULL,
                proveedor TEXT NOT NULL DEFAULT 'STF GROUP S.A.',
                moneda TEXT NOT NULL DEFAULT 'USD',
                estado TEXT NOT NULL DEFAULT 'CONFIRMADO',
                version_activa INTEGER NOT NULL DEFAULT 1,
                hash_archivo TEXT,
                fecha_creacion TEXT NOT NULL,
                FOREIGN KEY(id_coleccion) REFERENCES orders_coleccion(id)
            );

            CREATE TABLE IF NOT EXISTS orders_pedido_detalle (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_pedido INTEGER NOT NULL,
                referencia_stf TEXT NOT NULL,
                color_stf TEXT,
                talla_stf TEXT,
                id_sucursal INTEGER,
                sucursal TEXT NOT NULL,
                cantidad_pedida INTEGER NOT NULL DEFAULT 0,
                valor_unitario REAL NOT NULL DEFAULT 0,
                linea TEXT,
                sublinea TEXT,
                FOREIGN KEY(id_pedido) REFERENCES orders_pedido(id)
            );

            CREATE TABLE IF NOT EXISTS orders_sku (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_sku_wally TEXT UNIQUE NOT NULL,
                referencia_stf TEXT NOT NULL,
                color_stf TEXT,
                talla_stf TEXT,
                codigo_proveedor TEXT,
                id_articulo_smartbit TEXT,
                estado_homologacion TEXT NOT NULL DEFAULT 'PENDIENTE'
            );

            CREATE TABLE IF NOT EXISTS orders_embarque (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_pedido INTEGER NOT NULL,
                codigo_embarque TEXT NOT NULL,
                fecha_liberacion TEXT NOT NULL,
                estado TEXT NOT NULL DEFAULT 'EN_TRANSITO',
                version_activa INTEGER NOT NULL DEFAULT 1,
                hash_archivo TEXT,
                fecha_creacion TEXT NOT NULL,
                FOREIGN KEY(id_pedido) REFERENCES orders_pedido(id),
                UNIQUE(id_pedido, codigo_embarque)
            );

            CREATE TABLE IF NOT EXISTS orders_embarque_detalle (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_embarque INTEGER NOT NULL,
                referencia_stf TEXT NOT NULL,
                color_stf TEXT,
                talla_stf TEXT,
                sucursal TEXT NOT NULL,
                cantidad_embarcada INTEGER NOT NULL DEFAULT 0,
                valor_unitario REAL NOT NULL DEFAULT 0,
                FOREIGN KEY(id_embarque) REFERENCES orders_embarque(id)
            );

            CREATE TABLE IF NOT EXISTS orders_conciliacion (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_embarque_detalle INTEGER NOT NULL,
                id_movimiento_inv INTEGER,
                cantidad_ingresada INTEGER NOT NULL DEFAULT 0,
                fecha_entrada TEXT NOT NULL,
                estado TEXT NOT NULL DEFAULT 'CONCILIADO',
                FOREIGN KEY(id_embarque_detalle) REFERENCES orders_embarque_detalle(id)
            );

            CREATE TABLE IF NOT EXISTS orders_incidencia (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_pedido INTEGER,
                id_embarque INTEGER,
                tipo_incidencia TEXT NOT NULL,
                severidad TEXT NOT NULL DEFAULT 'Advertencia',
                descripcion TEXT NOT NULL,
                estado TEXT NOT NULL DEFAULT 'ABIERTA',
                fecha_creacion TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS catalog_homologacion_sku (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                referencia_stf TEXT NOT NULL,
                color_stf TEXT,
                talla_stf TEXT,
                id_articulo_smartbit TEXT NOT NULL,
                estado TEXT NOT NULL DEFAULT 'HOMOLOGADO_AUTOMATICO',
                usuario_homologacion TEXT,
                fecha_homologacion TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS app_sucursal_config (
                sucursal TEXT PRIMARY KEY,
                activa INTEGER NOT NULL DEFAULT 1,
                actualizado_en TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS app_usuario_rol (
                WindowsUsername TEXT PRIMARY KEY,
                Rol TEXT NOT NULL,
                SucursalAsignada TEXT,
                ActualizadoPor TEXT,
                FechaActualizacion TEXT NOT NULL
            );
            
            INSERT OR IGNORE INTO app_usuario_rol (WindowsUsername, Rol, SucursalAsignada, ActualizadoPor, FechaActualizacion)
            VALUES 
                ('administrator', 'SuperAdministrador', NULL, 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('encargado', 'Encargado Tienda', 'OAKLAND', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('propietario', 'Propietario', NULL, 'SYSTEM_BOOTSTRAP', datetime('now'));

            CREATE TABLE IF NOT EXISTS app_permiso_rol (
                Rol TEXT NOT NULL,
                Pagina TEXT NOT NULL,
                ActualizadoPor TEXT,
                FechaActualizacion TEXT NOT NULL,
                PRIMARY KEY (Rol, Pagina)
            );

            CREATE TABLE IF NOT EXISTS ulucu_camera_mapping (
                device_sn TEXT PRIMARY KEY,
                ulucu_store_name TEXT,
                sucursal TEXT NOT NULL,
                estado_dispositivo TEXT DEFAULT 'ONLINE',
                creado_en TEXT NOT NULL,
                actualizado_en TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS ulucu_traffic_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_sn TEXT,
                sucursal TEXT NOT NULL,
                fecha TEXT NOT NULL,
                hora INTEGER NOT NULL DEFAULT 0,
                entradas INTEGER NOT NULL DEFAULT 0,
                salidas INTEGER NOT NULL DEFAULT 0,
                conteo_neto INTEGER NOT NULL DEFAULT 0,
                hombres INTEGER NOT NULL DEFAULT 0,
                mujeres INTEGER NOT NULL DEFAULT 0,
                desconocido INTEGER NOT NULL DEFAULT 0,
                peatones_pasillo INTEGER NOT NULL DEFAULT 0,
                sincronizado_en TEXT NOT NULL,
                UNIQUE(sucursal, fecha, hora, device_sn)
            );

            CREATE TABLE IF NOT EXISTS ulucu_customer_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id TEXT NOT NULL,
                device_sn TEXT,
                sucursal TEXT NOT NULL,
                arrive_time TEXT NOT NULL,
                genero TEXT,
                rango_edad TEXT,
                tipo_miembro TEXT,
                sincronizado_en TEXT NOT NULL,
                UNIQUE(customer_id, arrive_time, device_sn)
            );

            CREATE TABLE IF NOT EXISTS ulucu_sync_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tipo_sync TEXT NOT NULL DEFAULT 'AUTOPILOT_5MIN',
                fecha_inicio TEXT NOT NULL,
                fecha_fin TEXT NOT NULL,
                registros_procesados INTEGER NOT NULL DEFAULT 0,
                estado TEXT NOT NULL DEFAULT 'EXITOSO',
                detalle_error TEXT,
                ejecutado_en TEXT NOT NULL
            );


            -- Encargado Tienda
            INSERT OR IGNORE INTO app_permiso_rol (Rol, Pagina, ActualizadoPor, FechaActualizacion) VALUES
                ('Encargado Tienda', 'Resumen Ventas', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Encargado Tienda', 'Asesores', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Encargado Tienda', 'Gerencia Asesores', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Encargado Tienda', 'Diagnostico 360° Tienda', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Encargado Tienda', 'Tráfico Cámaras', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Encargado Tienda', 'Existencias', 'SYSTEM_BOOTSTRAP', datetime('now'));

            -- Propietario
            INSERT OR IGNORE INTO app_permiso_rol (Rol, Pagina, ActualizadoPor, FechaActualizacion) VALUES
                ('Propietario', 'Resumen Ventas', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Asesores', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Gerencia Asesores', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Gerencia Financiera', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Gerencia Producto', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Diagnostico 360° Tienda', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Tráfico Cámaras', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Rotacion Derivada', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Existencias', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Embarques y Coleccion', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Cumplimiento de Pedidos', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'CRM', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Traslados', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Auditoria', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Presupuesto', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Reportes', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('Propietario', 'Mar-IA Agent', 'SYSTEM_BOOTSTRAP', datetime('now'));

            -- SuperAdministrador
            INSERT OR IGNORE INTO app_permiso_rol (Rol, Pagina, ActualizadoPor, FechaActualizacion) VALUES
                ('SuperAdministrador', 'Resumen Ventas', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Asesores', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Gerencia Asesores', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Gerencia Financiera', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Gerencia Producto', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Diagnostico 360° Tienda', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Tráfico Cámaras', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Rotacion Derivada', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Existencias', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Embarques y Coleccion', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Cumplimiento de Pedidos', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'CRM', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Traslados', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Auditoria', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Presupuesto', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Reportes', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Mar-IA Agent', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Entrenamiento', 'SYSTEM_BOOTSTRAP', datetime('now')),
                ('SuperAdministrador', 'Configuracion', 'SYSTEM_BOOTSTRAP', datetime('now'));


            CREATE INDEX IF NOT EXISTS idx_pto_sucursal_fecha ON pto_sucursal(fecha);
            CREATE INDEX IF NOT EXISTS idx_pto_sucursal_codigo_fecha ON pto_sucursal(codigo_sucursal, fecha);
            CREATE INDEX IF NOT EXISTS idx_pto_sucursal_anio_mes ON pto_sucursal(anio, mes);
            CREATE INDEX IF NOT EXISTS idx_pto_vendedor_fecha ON pto_vendedor(fecha);
            CREATE INDEX IF NOT EXISTS idx_pto_vendedor_id_fecha ON pto_vendedor(id_vendedor, fecha);
            CREATE INDEX IF NOT EXISTS idx_pto_vendedor_sucursal_fecha ON pto_vendedor(id_sucursal, fecha);
            CREATE INDEX IF NOT EXISTS idx_pto_vendedor_anio_mes ON pto_vendedor(anio, mes);
            CREATE INDEX IF NOT EXISTS idx_pto_linea_sucursal_fecha ON pto_linea_sucursal(fecha);
            CREATE INDEX IF NOT EXISTS idx_pto_linea_sucursal_linea_fecha ON pto_linea_sucursal(linea, fecha);
            CREATE INDEX IF NOT EXISTS idx_pto_linea_sucursal_sucursal_fecha ON pto_linea_sucursal(sucursal, fecha);
            """
        )
        try:
            cols = [c[1] for c in conn.execute("PRAGMA table_info(ulucu_traffic_records)").fetchall()]
            if "hombres" not in cols:
                conn.execute("ALTER TABLE ulucu_traffic_records ADD COLUMN hombres INTEGER NOT NULL DEFAULT 0")
            if "mujeres" not in cols:
                conn.execute("ALTER TABLE ulucu_traffic_records ADD COLUMN mujeres INTEGER NOT NULL DEFAULT 0")
            if "desconocido" not in cols:
                conn.execute("ALTER TABLE ulucu_traffic_records ADD COLUMN desconocido INTEGER NOT NULL DEFAULT 0")
            conn.commit()
        except Exception:
            pass

        set_default_param("maria_agent_prompt", DEFAULT_AGENT_PROMPT, "Prompt base editable de Mar-IA Agent", conn)
        set_default_param("crm_cuota_diaria_vendedor", str(DEFAULT_CALL_QUOTA), "Cuota diaria igual para todos los vendedores", conn)
        set_default_param("maria_ai_provider", "openai", "Proveedor principal de IA para Mar-IA", conn)
        set_default_param("maria_model", "gpt-5.4", "Modelo principal de IA para Mar-IA", conn)
        set_default_param("maria_base_url", "", "URL base opcional del proveedor principal de Mar-IA", conn)
        set_default_param("maria_api_key", "", "API key principal de Mar-IA", conn)
        set_default_param("maria_backup_provider", "openai", "Proveedor secundario de IA para Mar-IA", conn)
        set_default_param("maria_backup_model", "gpt-4.1-mini", "Modelo secundario de IA para Mar-IA", conn)
        set_default_param("maria_backup_base_url", "", "URL base opcional del proveedor secundario de Mar-IA", conn)
        set_default_param("maria_backup_api_key", "", "API key secundaria de Mar-IA", conn)
        set_default_param("maria_transcription_provider", "openai", "Proveedor principal de transcripcion de audio", conn)
        set_default_param("maria_transcription_model", "whisper-1", "Modelo principal de transcripcion de audio", conn)
        set_default_param("maria_local_transcription_enabled", "yes", "Activar respaldo local con faster-whisper", conn)
        set_default_param("maria_local_transcription_model", "small", "Modelo local de faster-whisper", conn)
        set_default_param("maria_personality_prompt", DEFAULT_MARIA_PERSONALITY_PROMPT, "Prompt editable de personalidad y reglas de Mar-IA", conn)
        set_default_param("rot_threshold_vel", "1.0", "Umbral de velocidad de venta por defecto (% entradas/dia)", conn)
        set_default_param("rot_threshold_inv", "30", "Umbral de inventario remanente por defecto (% entradas)", conn)
        set_default_param("health_score_base", "70", "Puntaje base inicial del Score de Salud 360 (0-100 pts)", conn)
        set_default_param("health_sales_growth_high_pct", "10.0", "Umbral Crecimiento Alto de Ventas (%)", conn)
        set_default_param("health_sales_growth_high_pts", "15.0", "Puntos por Crecimiento Alto (+pts)", conn)
        set_default_param("health_sales_growth_med_pts", "8.0", "Puntos por Crecimiento Moderado (+pts)", conn)
        set_default_param("health_sales_drop_pts", "10.0", "Penalización por Caída en Ventas (-pts)", conn)
        set_default_param("health_upt_high_val", "2.2", "Umbral UPT Alto (unidades/ticket)", conn)
        set_default_param("health_upt_high_pts", "10.0", "Puntos por UPT Alto (+pts)", conn)
        set_default_param("health_upt_med_val", "1.8", "Umbral UPT Aceptable (unidades/ticket)", conn)
        set_default_param("health_upt_med_pts", "5.0", "Puntos por UPT Aceptable (+pts)", conn)
        set_default_param("health_upt_low_pts", "8.0", "Penalización por UPT Bajo (-pts)", conn)
        set_default_param("health_inv_old_good_pct", "20.0", "Máximo % Stock Antiguo >90d aceptable (%)", conn)
        set_default_param("health_inv_old_good_pts", "5.0", "Puntos por Buena Rotación de Inventario (+pts)", conn)
        set_default_param("health_inv_old_bad_pct", "35.0", "Mínimo % Stock Antiguo >90d crítico (%)", conn)
        set_default_param("health_inv_old_bad_pts", "12.0", "Penalización por Sobrestock Antiguo (-pts)", conn)
        set_default_param("health_crm_risk_pct", "30.0", "Umbral Clientes CRM en Riesgo (%)", conn)
        set_default_param("health_crm_risk_pts", "5.0", "Penalización por Clientes en Riesgo (-pts)", conn)
        set_default_param("health_badge_optima_min", "80.0", "Mínimo de Puntos para Tienda Óptima", conn)
        set_default_param("health_badge_atencion_min", "60.0", "Mínimo de Puntos para Tienda en Atención", conn)
        set_default_param("health_badge_optima_text", "🟢 TIENDA ÓPTIMA", "Texto de insignia para Tienda Óptima", conn)
        set_default_param("health_badge_optima_color", "#27ae60", "Color HEX de insignia para Tienda Óptima", conn)
        set_default_param("health_badge_atencion_text", "🟡 TIENDA EN ATENCIÓN", "Texto de insignia para Tienda en Atención", conn)
        set_default_param("health_badge_atencion_color", "#d35400", "Color HEX de insignia para Tienda en Atención", conn)
        set_default_param("health_badge_critica_text", "🔴 TIENDA CRÍTICA", "Texto de insignia para Tienda Crítica", conn)
        set_default_param("health_badge_critica_color", "#c0392b", "Color HEX de insignia para Tienda Crítica", conn)
        seed_semantic_dictionary(conn)
        conn.commit()
    finally:
        conn.close()


def init_local_store() -> None:
    init_store()


def set_default_param(clave: str, valor: str, descripcion: str, conn: sqlite3.Connection | None = None) -> None:
    own_conn = conn is None
    conn = conn or connect()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO app_parametros (clave, valor, descripcion, actualizado_en) VALUES (?, ?, ?, ?)",
            (clave, valor, descripcion, datetime.now().isoformat(timespec="seconds")),
        )
        if own_conn:
            conn.commit()
    finally:
        if own_conn:
            conn.close()


def seed_semantic_dictionary(conn: sqlite3.Connection | None = None) -> None:
    own_conn = conn is None
    conn = conn or connect()
    now = datetime.now().isoformat(timespec="seconds")
    try:
        conn.executemany(
            """
            INSERT OR IGNORE INTO semantic_dictionary
                (term, definition, aliases, approved, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            [(term, definition, aliases, approved, now) for term, definition, aliases, approved in DEFAULT_SEMANTIC_TERMS],
        )
        if own_conn:
            conn.commit()
    finally:
        if own_conn:
            conn.close()


def get_param(clave: str, default: str = "") -> str:
    conn = connect()
    try:
        row = conn.execute("SELECT valor FROM app_parametros WHERE clave = ?", (clave,)).fetchone()
        return row["valor"] if row else default
    finally:
        conn.close()


def set_param(clave: str, valor: str, descripcion: str = "") -> None:
    conn = connect()
    try:
        conn.execute(
            """
            INSERT INTO app_parametros (clave, valor, descripcion, actualizado_en)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(clave) DO UPDATE SET
                valor = excluded.valor,
                descripcion = excluded.descripcion,
                actualizado_en = excluded.actualizado_en
            """,
            (clave, valor, descripcion, datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
    finally:
        conn.close()


def upsert_semantic_term(term: str, definition: str, aliases: str = "", approved: bool = True) -> None:
    conn = connect()
    try:
        conn.execute(
            """
            INSERT INTO semantic_dictionary (term, definition, aliases, approved, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(term) DO UPDATE SET
                definition = excluded.definition,
                aliases = excluded.aliases,
                approved = excluded.approved
            """,
            (
                term.strip(),
                definition.strip(),
                aliases.strip(),
                1 if approved else 0,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def add_training_entry(question: str, expected_intent: str, expected_response: str = "", approved: bool = True) -> None:
    conn = connect()
    try:
        conn.execute(
            """
            INSERT INTO training_entries
                (question, expected_intent, expected_response, approved, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                question.strip(),
                expected_intent.strip(),
                expected_response.strip(),
                1 if approved else 0,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def approved_semantic_dictionary() -> pd.DataFrame:
    conn = connect()
    try:
        return pd.read_sql_query(
            """
            SELECT term, definition, aliases
            FROM semantic_dictionary
            WHERE approved = 1
            ORDER BY term
            """,
            conn,
        )
    finally:
        conn.close()


def approved_training_entries() -> pd.DataFrame:
    conn = connect()
    try:
        return pd.read_sql_query(
            """
            SELECT question, expected_intent, expected_response
            FROM training_entries
            WHERE approved = 1
            ORDER BY id DESC
            """,
            conn,
        )
    finally:
        conn.close()


def read_table(table_name: str) -> pd.DataFrame:
    conn = connect()
    try:
        return pd.read_sql_query(f"SELECT * FROM {table_name}", conn)
    finally:
        conn.close()


def save_referencia_basicos(df: pd.DataFrame, usuario: str = "") -> dict:
    if df.empty or "Referencia" not in df.columns or "Nombre Basico" not in df.columns:
        return {"total": 0, "saved": 0, "errors": ["El DataFrame no contiene las columnas requeridas ('Referencia' y 'Nombre Basico')."]}

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = connect()
    saved_count = 0
    errors = []

    try:
        cursor = conn.cursor()
        for idx, row in df.iterrows():
            ref = str(row["Referencia"]).strip().upper()
            nombre = str(row["Nombre Basico"]).strip()

            if not ref or ref == "NAN" or ref == "NONE":
                errors.append(f"Fila {idx + 2}: Referencia vacía u omitida.")
                continue
            if not nombre or nombre == "NAN" or nombre == "NONE":
                errors.append(f"Fila {idx + 2}: Nombre Básico vacío para la referencia '{ref}'.")
                continue

            cursor.execute(
                """
                INSERT OR REPLACE INTO referencia_basicos (referencia, nombre_basico, fecha_cargue, usuario)
                VALUES (?, ?, ?, ?)
                """,
                (ref, nombre, now_str, usuario),
            )
            saved_count += 1

        conn.commit()
    except Exception as exc:
        errors.append(f"Error al guardar en base de datos local: {exc}")
    finally:
        conn.close()

    return {"total": len(df), "saved": saved_count, "errors": errors}


def get_referencia_basicos() -> pd.DataFrame:
    conn = connect()
    try:
        return pd.read_sql_query(
            """
            SELECT 
                referencia AS Referencia,
                nombre_basico AS [Nombre Básico],
                fecha_cargue AS [Fecha Cargue],
                usuario AS [Usuario Cargue]
            FROM referencia_basicos
            ORDER BY fecha_cargue DESC, referencia ASC
            """,
            conn,
        )
    finally:
        conn.close()


def get_basicos_dict() -> dict[str, str]:
    conn = connect()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT referencia, nombre_basico FROM referencia_basicos")
        rows = cursor.fetchall()
        return {str(r[0]).strip().upper(): str(r[1]).strip() for r in rows if r[0]}
    finally:
        conn.close()


def delete_referencia_basico(referencia: str) -> bool:
    conn = connect()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM referencia_basicos WHERE referencia = ?", (referencia.strip().upper(),))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def clear_all_referencia_basicos() -> bool:
    conn = connect()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM referencia_basicos")
        conn.commit()
        return True
    finally:
        conn.close()


def get_fulfillment_by_reference() -> pd.DataFrame:
    conn = connect()
    try:
        df_ped = pd.read_sql_query(
            """
            SELECT 
                UPPER(TRIM(referencia_stf)) AS Referencia,
                UPPER(TRIM(COALESCE(color_stf, ''))) AS Color,
                SUM(cantidad_pedida) AS Pedido
            FROM orders_pedido_detalle
            GROUP BY UPPER(TRIM(referencia_stf)), UPPER(TRIM(COALESCE(color_stf, '')))
            """,
            conn,
        )
        df_emb = pd.read_sql_query(
            """
            SELECT 
                UPPER(TRIM(referencia_stf)) AS Referencia,
                UPPER(TRIM(COALESCE(color_stf, ''))) AS Color,
                SUM(cantidad_embarcada) AS Liberado
            FROM orders_embarque_detalle
            GROUP BY UPPER(TRIM(referencia_stf)), UPPER(TRIM(COALESCE(color_stf, '')))
            """,
            conn,
        )
    except Exception:
        df_ped = pd.DataFrame(columns=["Referencia", "Color", "Pedido"])
        df_emb = pd.DataFrame(columns=["Referencia", "Color", "Liberado"])
    finally:
        conn.close()

    if df_ped.empty and df_emb.empty:
        return pd.DataFrame(columns=["Referencia", "Color", "Pedido", "Liberado"])

    merged = pd.merge(df_ped, df_emb, on=["Referencia", "Color"], how="outer").fillna(0)
    merged["Pedido"] = merged["Pedido"].astype(int)
    merged["Liberado"] = merged["Liberado"].astype(int)
    return merged
