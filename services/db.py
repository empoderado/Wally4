from __future__ import annotations

import warnings
import re
from collections import OrderedDict
from datetime import date, timedelta
from threading import RLock
from time import monotonic

import pandas as pd

from services.paths import APP_DIR
from services.env import env_value, load_app_env

try:
    import pyodbc
except ImportError:  # pragma: no cover
    pyodbc = None

try:
    import sqlalchemy as sa
    import urllib.parse
except ImportError:  # pragma: no cover
    sa = None
    urllib = None


warnings.filterwarnings("ignore", message="pandas only supports SQLAlchemy")

VIEW_VENTAS = "dbo.VwFacturaConImpuesto"
VIEW_EXISTENCIA = "dbo.VwExistencia"
VIEW_ENTRADAS = "dbo.VwEntradasInventario"
VIEW_CRM = "dbo.VwClienteResumenCRM"
VIEW_AUDITORIA_CAMBIO_VENDEDOR = "dbo.vw_AuditoriaCambioVendedor"
VIEW_COLABORADORES_TURNO = "dbo.VwColaboradoresTurno"
VIEW_USUARIO_ROL = "dbo.WallyUsuarioRol"
VIEW_PERMISO_ROL = "dbo.WallyPermisoRol"
VIEW_REF_PRECIO = "dbo.VwRef_Precio"
AUTHORIZED_VIEWS = {
    VIEW_VENTAS,
    VIEW_EXISTENCIA,
    VIEW_ENTRADAS,
    VIEW_CRM,
    VIEW_AUDITORIA_CAMBIO_VENDEDOR,
    VIEW_COLABORADORES_TURNO,
    VIEW_USUARIO_ROL,
    VIEW_PERMISO_ROL,
    VIEW_REF_PRECIO,
}
VIEW_BRANCH_COLUMNS = {
    VIEW_VENTAS: "Sucursal",
    VIEW_EXISTENCIA: "Sucursal",
    VIEW_ENTRADAS: "Sucursal",
    VIEW_CRM: "SucursalPreferida",
    VIEW_AUDITORIA_CAMBIO_VENDEDOR: "Sucursal",
}
REQUIRED_SQL_DATABASE = "WallyBD"
QUERY_CACHE_TTL_SECONDS = 600
QUERY_CACHE_MAX_ENTRIES = 64
_QUERY_CACHE: OrderedDict[tuple[str, tuple], tuple[float, pd.DataFrame]] = OrderedDict()
_QUERY_CACHE_LOCK = RLock()


def load_environment() -> None:
    load_app_env()


def use_mock_data() -> bool:
    load_environment()
    if app_environment() == "production":
        return False
    return mock_data_requested()


def mock_data_requested() -> bool:
    load_environment()
    return env_value("USE_MOCK_DATA", "no").lower() in {"yes", "si", "true", "1"}


def data_source_label() -> str:
    return "Datos simulados" if use_mock_data() else "SQL Server real"


def app_environment() -> str:
    load_environment()
    return env_value("APP_ENV", "production").lower() or "production"


def connection_string() -> str:
    load_environment()
    driver = resolve_sql_driver(env_value("SQL_DRIVER", "ODBC Driver 17 for SQL Server"))
    server = env_value("SQL_SERVER")
    database = env_value("SQL_DATABASE")
    username = env_value("SQL_USERNAME")
    password = env_value("SQL_PASSWORD")
    trusted = env_value("SQL_TRUSTED_CONNECTION", "yes").lower() in {"yes", "true", "1", "si"}
    if not server or not database:
        raise RuntimeError(f"Configure SQL_SERVER y SQL_DATABASE en {APP_DIR / '.env'}")
    if app_environment() == "production" and database.lower() != REQUIRED_SQL_DATABASE.lower():
        raise RuntimeError(f"Wally4 solo puede conectarse a {REQUIRED_SQL_DATABASE}. SQL_DATABASE actual: {database}")
    parts = [f"DRIVER={{{driver}}}", f"SERVER={server}", f"DATABASE={database}", "TrustServerCertificate=yes"]
    if trusted:
        parts.append("Trusted_Connection=yes")
    else:
        parts.extend([f"UID={username}", f"PWD={password}"])
    return ";".join(parts)


def resolve_sql_driver(preferred_driver: str) -> str:
    if pyodbc is None:
        return preferred_driver
    installed = set(pyodbc.drivers())
    if preferred_driver in installed:
        return preferred_driver
    for candidate in ("ODBC Driver 18 for SQL Server", "ODBC Driver 17 for SQL Server", "SQL Server"):
        if candidate in installed:
            return candidate
    return preferred_driver


_SQLALCHEMY_ENGINE = None
_ENGINE_LOCK = RLock()


def get_sqlalchemy_engine():
    global _SQLALCHEMY_ENGINE
    if sa is None or urllib is None:
        return None
    if _SQLALCHEMY_ENGINE is None:
        with _ENGINE_LOCK:
            if _SQLALCHEMY_ENGINE is None:
                raw_conn = connection_string()
                conn_url = "mssql+pyodbc:///?odbc_connect=" + urllib.parse.quote_plus(raw_conn)
                _SQLALCHEMY_ENGINE = sa.create_engine(
                    conn_url,
                    pool_size=15,
                    max_overflow=25,
                    pool_pre_ping=True,
                    pool_recycle=3600,
                    fast_executemany=True,
                )
    return _SQLALCHEMY_ENGINE


def get_connection():
    if pyodbc is None:
        raise RuntimeError("Falta instalar pyodbc. Ejecute pip install -r requirements.txt.")
    return pyodbc.connect(connection_string(), timeout=30)


def dreler_connection_string() -> str:
    load_environment()
    driver = resolve_sql_driver(env_value("SQL_DRIVER", "ODBC Driver 17 for SQL Server"))
    server = env_value("SQL_SERVER", "NAZGUL\\SB23")
    database = "DrelerBD"
    username = env_value("SQL_USERNAME")
    password = env_value("SQL_PASSWORD")
    trusted = env_value("SQL_TRUSTED_CONNECTION", "yes").lower() in {"yes", "true", "1", "si"}
    parts = [f"DRIVER={{{driver}}}", f"SERVER={server}", f"DATABASE={database}", "TrustServerCertificate=yes"]
    if trusted:
        parts.append("Trusted_Connection=yes")
    else:
        parts.extend([f"UID={username}", f"PWD={password}"])
    return ";".join(parts)


def get_dreler_db_connection():
    if pyodbc is None:
        raise RuntimeError("Falta instalar pyodbc. Ejecute pip install -r requirements.txt.")
    return pyodbc.connect(dreler_connection_string(), timeout=15)


def _query_cache_key(query: str, params: tuple) -> tuple[str, tuple]:
    normalized_params = tuple((type(value).__qualname__, repr(value)) for value in params)
    return query, normalized_params


def _read_sql_uncached(query: str, params: tuple) -> pd.DataFrame:
    if use_mock_data():
        return mock_read_sql(query, params=params)
    
    engine = get_sqlalchemy_engine()
    if engine is not None:
        try:
            return pd.read_sql(query, engine, params=params, dtype_backend="pyarrow")
        except Exception:
            # Fallback seguro con pyodbc tradicional
            pass

    conn = get_connection()
    try:
        return pd.read_sql(query, conn, params=params)
    finally:
        conn.close()


def _apply_branch_scope(query: str) -> str:
    from services.branches import sql_excluded_branch_values

    excluded_values = sql_excluded_branch_values()
    user_branch = None
    try:
        import streamlit as st
        if st.session_state.get("authenticated") and st.session_state.get("user_role") == "Encargado Tienda":
            user_branch = st.session_state.get("user_branch")
    except Exception:
        pass

    if not excluded_values and not user_branch:
        return query

    literals = sql_literal_list(excluded_values) if excluded_values else "''"
    scope_names = {
        VIEW_VENTAS: "WallyScopeVentas",
        VIEW_EXISTENCIA: "WallyScopeExistencia",
        VIEW_ENTRADAS: "WallyScopeEntradas",
        VIEW_CRM: "WallyScopeCRM",
        VIEW_AUDITORIA_CAMBIO_VENDEDOR: "WallyScopeAuditoria",
    }
    scoped = query
    ctes = []
    for view_name, column_name in VIEW_BRANCH_COLUMNS.items():
        if view_name.lower() not in query.lower():
            continue
        if view_name == VIEW_EXISTENCIA and user_branch:
            continue
        scope_name = scope_names[view_name]
        
        if user_branch:
            # Eliminar comillas simples por seguridad contra inyección de SQL
            safe_branch = user_branch.replace("'", "").upper().strip()
            condition = (
                f"UPPER(LTRIM(RTRIM(CAST({column_name} AS varchar(250))))) = '{safe_branch}'"
            )
        else:
            condition = (
                f"UPPER(LTRIM(RTRIM(CAST({column_name} AS varchar(250))))) "
                f"NOT IN ({literals})"
            )
        
        ctes.append(f"{scope_name} AS (SELECT * FROM {view_name} WHERE {condition})")
        scoped = re.sub(re.escape(view_name), scope_name, scoped, flags=re.IGNORECASE)
    if not ctes:
        return query
    stripped = scoped.lstrip()
    leading = scoped[: len(scoped) - len(stripped)]
    if stripped.lower().startswith("with "):
        return f"{leading}WITH {', '.join(ctes)}, {stripped[5:]}"
    return f"{leading}WITH {', '.join(ctes)} {stripped}"


def read_sql(query: str, params: tuple | list | None = None, apply_branch_filter: bool = True) -> pd.DataFrame:
    if not is_safe_select(query):
        raise PermissionError("Por favor por seguridad primero discuteelo con el administrador.")
    effective_query = _apply_branch_scope(query) if apply_branch_filter else query
    normalized_params = tuple(params or ())
    cache_key = _query_cache_key(effective_query, normalized_params)
    now = monotonic()
    with _QUERY_CACHE_LOCK:
        cached = _QUERY_CACHE.get(cache_key)
        if cached and cached[0] > now:
            _QUERY_CACHE.move_to_end(cache_key)
            return cached[1].copy(deep=True)
        if cached:
            _QUERY_CACHE.pop(cache_key, None)

    result = _read_sql_uncached(effective_query, normalized_params)
    with _QUERY_CACHE_LOCK:
        expired_keys = [key for key, (expires_at, _) in _QUERY_CACHE.items() if expires_at <= now]
        for key in expired_keys:
            _QUERY_CACHE.pop(key, None)
        _QUERY_CACHE[cache_key] = (monotonic() + QUERY_CACHE_TTL_SECONDS, result.copy(deep=True))
        _QUERY_CACHE.move_to_end(cache_key)
        while len(_QUERY_CACHE) > QUERY_CACHE_MAX_ENTRIES:
            _QUERY_CACHE.popitem(last=False)
    return result


def clear_query_cache() -> None:
    with _QUERY_CACHE_LOCK:
        _QUERY_CACHE.clear()


def save_colaborador_turno(id_empleado: int, turno: str) -> None:
    if use_mock_data():
        return
    query = """
        MERGE dbo.ColaboradorTurno AS target
        USING (SELECT ? AS idEmpleado, ? AS Turno) AS source
        ON (target.idEmpleado = source.idEmpleado)
        WHEN MATCHED THEN
            UPDATE SET target.Turno = source.Turno, target.FechaActualizado = GETDATE()
        WHEN NOT MATCHED THEN
            INSERT (idEmpleado, Turno, FechaActualizado)
            VALUES (source.idEmpleado, source.Turno, GETDATE());
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(query, (id_empleado, turno))
        conn.commit()
    finally:
        conn.close()
    clear_query_cache()


def save_colaborador_estado(id_empleado: int, activo: bool) -> None:
    if use_mock_data():
        return
    query = "UPDATE StudioF.dbo.Empleado SET FlagStatus = ? WHERE idEmpleado = ?"
    flag_val = 1 if activo else 0
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(query, (flag_val, id_empleado))
        conn.commit()
    finally:
        conn.close()
    clear_query_cache()


def is_safe_select(query: str) -> bool:
    normalized = " ".join(query.strip().lower().split())
    forbidden = [" insert ", " update ", " delete ", " drop ", " alter ", " exec ", " execute ", " merge ", " truncate "]
    if not normalized.startswith("select") and not normalized.startswith("with"):
        return False
    padded = f" {normalized} "
    if any(token in padded for token in forbidden):
        return False
    if references_blocked_database_or_object(normalized):
        return False
    return uses_only_authorized_views(normalized)


def uses_only_authorized_views(normalized_query: str) -> bool:
    if is_allowed_system_query(normalized_query):
        return True
    referenced_views = {
        view.lower()
        for view in AUTHORIZED_VIEWS
        if view.lower() in normalized_query
    }
    allowed_extra = {"studiof.dbo.promocion", "studiof.dbo.promocionarticuloaplica"}
    if not referenced_views and not any(tbl in normalized_query for tbl in allowed_extra):
        return False

    cte_names = extract_cte_names(normalized_query)
    source_objects = extract_source_objects(normalized_query)
    if not source_objects:
        return True
    for source in source_objects:
        normalized_source = normalize_sql_identifier(source)
        if normalized_source in cte_names:
            continue
        if normalized_source in allowed_extra:
            continue
        if normalized_source not in referenced_views:
            return False
    return True


def is_allowed_system_query(normalized_query: str) -> bool:
    return normalized_query in {
        "select db_name() as basedatos, @@servername as servidor",
        "select @@servername as servidor, db_name() as basedatos",
    }


def references_blocked_database_or_object(normalized_query: str) -> bool:
    clean_q = normalized_query.replace("studiof.dbo.promocionarticuloaplica", "").replace("studiof.dbo.promocion", "")
    if "studiof." in clean_q:
        return True
    if re.search(r"\b[a-z_][\w]*\.[a-z_][\w]*\.[a-z_][\w]*\b", clean_q):
        return True
    return False


def extract_cte_names(normalized_query: str) -> set[str]:
    if not normalized_query.startswith("with "):
        return set()
    return {
        normalize_sql_identifier(match.group(1))
        for match in re.finditer(r"(?:with|,)\s+([a-z_][\w]*)\s+as\s*\(", normalized_query)
    }


def extract_source_objects(normalized_query: str) -> list[str]:
    sources: list[str] = []
    pattern = re.compile(r"\b(?:from|join|apply)\s+([a-z_][\w]*(?:\.[a-z_][\w]*){0,2}|\[[^\]]+\](?:\.\[[^\]]+\]){0,2})")
    for match in pattern.finditer(normalized_query):
        sources.append(match.group(1))
    return sources


def normalize_sql_identifier(identifier: str) -> str:
    return identifier.replace("[", "").replace("]", "").lower()


def test_connection() -> tuple[bool, str]:
    if use_mock_data():
        return True, "Modo desarrollo activo: usando datos simulados, sin conexion a SQL Server."
    try:
        df = read_sql("SELECT DB_NAME() AS BaseDatos, @@SERVERNAME AS Servidor")
        row = df.iloc[0]
        return True, f"Conexion correcta: {row['Servidor']} / {row['BaseDatos']}"
    except Exception as exc:
        return False, str(exc)


def min_max_date() -> tuple[date, date]:
    df = read_sql(f"SELECT MIN(CAST(Fecha AS date)) AS MinFecha, MAX(CAST(Fecha AS date)) AS MaxFecha FROM {VIEW_VENTAS}")
    today = date.today()
    if df.empty or pd.isna(df.iloc[0]["MaxFecha"]):
        return today, today
    return pd.to_datetime(df.iloc[0]["MinFecha"]).date(), pd.to_datetime(df.iloc[0]["MaxFecha"]).date()


def default_sales_date() -> date:
    today = date.today()
    if use_mock_data():
        return today
    try:
        df = read_sql(
            f"""
            SELECT
                CASE
                    WHEN EXISTS (
                        SELECT 1
                        FROM {VIEW_VENTAS}
                        WHERE CAST(Fecha AS date) = CAST(GETDATE() AS date)
                    )
                    THEN CAST(GETDATE() AS date)
                    ELSE (
                        SELECT MAX(CAST(Fecha AS date))
                        FROM {VIEW_VENTAS}
                        WHERE CAST(Fecha AS date) < CAST(GETDATE() AS date)
                    )
                END AS FechaDefault
            """
        )
        if not df.empty and not pd.isna(df.iloc[0]["FechaDefault"]):
            return pd.to_datetime(df.iloc[0]["FechaDefault"]).date()
    except Exception:
        pass
    return today - timedelta(days=1)


def distinct_values(view_name: str, column_name: str, where: str = "1=1") -> list[str]:
    query = f"""
        SELECT DISTINCT {column_name} AS Valor
        FROM {view_name}
        WHERE {where}
          AND {column_name} IS NOT NULL
          AND LTRIM(RTRIM(CAST({column_name} AS varchar(250)))) <> ''
        ORDER BY {column_name}
    """
    df = read_sql(query)
    return [str(v) for v in df["Valor"].dropna().tolist()]


def sql_literal_list(values: list[str]) -> str:
    safe = [str(v).replace("'", "''") for v in values if str(v).strip()]
    return ", ".join(f"'{v}'" for v in safe)


def date_params(start_date: date, end_date: date) -> tuple[str, str]:
    return start_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d")


def mock_read_sql(query: str, params: tuple | list | None = None) -> pd.DataFrame:
    normalized = " ".join(query.lower().split())
    params = list(params or [])
    today = date.today().isoformat()
    if "@@servername" in normalized or "db_name()" in normalized:
        return pd.DataFrame([{"BaseDatos": "WallyBD Mock", "Servidor": "Modo desarrollo"}])
    if "min(cast(fecha as date))" in normalized and "max(cast(fecha as date))" in normalized:
        return pd.DataFrame([{"MinFecha": date(2023, 1, 1), "MaxFecha": date.today()}])
    if "select distinct" in normalized and " as valor" in normalized:
        if "sucursal" in normalized:
            return pd.DataFrame({"Valor": ["OAKLAND", "PRADERA", "CHIQUIMULA", "MAJADAS", "NARANJO MALL"]})
        if "linea" in normalized:
            return pd.DataFrame({"Valor": ["JEAN", "BLUSA", "BODY"]})
        if "descriptioprenda" in normalized or "descriptipop" in normalized:
            return pd.DataFrame({"Valor": ["JEAN", "BLUSA", "BODY"]})
        if "vendedor" in normalized:
            return pd.DataFrame({"Valor": ["MARIA VALLE", "ASHLEY GOMEZ", "EMILIN OADILLA"]})
        return pd.DataFrame({"Valor": []})
    if "from dbo.vw_auditoriacambiovendedor" in normalized:
        audit_rows = pd.DataFrame(
            [
                {
                    "idSucursal": 1,
                    "idMovimientoInv": 10001,
                    "Numero": "FV-10001",
                    "Fecha": today,
                    "idUsuario": 12,
                    "idEmpleadoCajero": 501,
                    "Total": 2450.0,
                    "VendedorInicial": 501,
                    "VendedorFinalBIT": 518,
                    "FlagCambioVendedor": 1,
                    "FechaPrimerRegistro": today,
                    "UsuarioPrimerRegistro": "caja01",
                    "FechaUltimoCambio": today,
                    "UsuarioUltimoCambio": "supervisor01",
                    "FechaPrimerPago": today,
                    "FechaUltimoPago": today,
                    "CantidadPagos": 1,
                    "FlagCambioPosteriorPago": 1,
                    "FechaUltimoCierre": today,
                    "FlagCambioPosteriorCierre": 0,
                    "CantidadEventosBIT": 3,
                    "CantidadCambiosDetectados": 2,
                    "MinutosHastaUltimoCambio": 84,
                    "FlagCambioTardio": 1,
                    "FlagPosibleNotaCredito": 0,
                },
                {
                    "idSucursal": 2,
                    "idMovimientoInv": 10002,
                    "Numero": "NC-10002",
                    "Fecha": today,
                    "idUsuario": 15,
                    "idEmpleadoCajero": 602,
                    "Total": -475.0,
                    "VendedorInicial": 602,
                    "VendedorFinalBIT": 602,
                    "FlagCambioVendedor": 0,
                    "FechaPrimerRegistro": today,
                    "UsuarioPrimerRegistro": "caja02",
                    "FechaUltimoCambio": today,
                    "UsuarioUltimoCambio": "caja02",
                    "FechaPrimerPago": today,
                    "FechaUltimoPago": today,
                    "CantidadPagos": 1,
                    "FlagCambioPosteriorPago": 0,
                    "FechaUltimoCierre": today,
                    "FlagCambioPosteriorCierre": 1,
                    "CantidadEventosBIT": 2,
                    "CantidadCambiosDetectados": 1,
                    "MinutosHastaUltimoCambio": 25,
                    "FlagCambioTardio": 0,
                    "FlagPosibleNotaCredito": 1,
                },
            ]
        )
        if "group by usuarioultimocambio" in normalized:
            return pd.DataFrame(
                [
                    {
                        "UsuarioUltimoCambio": "supervisor01",
                        "Documentos": 1,
                        "CambiosVendedor": 1,
                        "CambiosPosteriorPago": 1,
                        "CambiosPosteriorCierre": 0,
                        "MontoAuditado": 2450.0,
                    },
                    {
                        "UsuarioUltimoCambio": "caja02",
                        "Documentos": 1,
                        "CambiosVendedor": 0,
                        "CambiosPosteriorPago": 0,
                        "CambiosPosteriorCierre": 1,
                        "MontoAuditado": -475.0,
                    },
                ]
            )
        if "count_big(*) as documentos" in normalized and "group by" not in normalized:
            return pd.DataFrame(
                [
                    {
                        "Documentos": 2,
                        "CambiosVendedor": 1,
                        "CambiosPosteriorPago": 1,
                        "CambiosPosteriorCierre": 1,
                        "CambiosTardios": 1,
                        "PosiblesNotasCredito": 1,
                        "MontoAuditado": 1975.0,
                    }
                ]
            )
        return audit_rows
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by sucursal, cast(idvendedor as varchar(50)), vendedor" in normalized:
        return _filter_mock_by_params(
            pd.DataFrame(
                [
                    {"Sucursal": "OAKLAND", "IdVendedor": "101", "Asesor": "MARIA VALLE", "Unidades": 39, "VentaQ": 24014.0, "Facturas": 21, "MargenQ": 14200.0},
                    {"Sucursal": "OAKLAND", "IdVendedor": "102", "Asesor": "ASHLEY GOMEZ", "Unidades": 38, "VentaQ": 23124.0, "Facturas": 19, "MargenQ": 13650.0},
                    {"Sucursal": "PRADERA", "IdVendedor": "103", "Asesor": "EMILIN OADILLA", "Unidades": 24, "VentaQ": 12304.0, "Facturas": 21, "MargenQ": 7300.0},
                    {"Sucursal": "PRADERA", "IdVendedor": "104", "Asesor": "KAREN LOPEZ", "Unidades": 25, "VentaQ": 15678.0, "Facturas": 19, "MargenQ": 8900.0},
                ]
            ),
            params,
        )
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by sucursal" in normalized:
        return _filter_mock_by_params(
            pd.DataFrame(
            [
                _sales_mock_row("Sucursal", "OAKLAND", 38250.0, 61, 25, 22850.0),
                _sales_mock_row("Sucursal", "PRADERA", 27450.0, 48, 21, 16250.0),
                _sales_mock_row("Sucursal", "CHIQUIMULA", 21100.0, 37, 18, 12500.0),
                _sales_mock_row("Sucursal", "MAJADAS", 18500.0, 30, 14, 11000.0),
                _sales_mock_row("Sucursal", "NARANJO MALL", 13200.0, 22, 10, 7750.0),
            ]
            ),
            params,
        )
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by vendedor" in normalized:
        return pd.DataFrame(
            [
                _sales_mock_row("Vendedor", "MARIA VALLE", 24780.0, 40, 18, 14500.0),
                _sales_mock_row("Vendedor", "ASHLEY GOMEZ", 21350.0, 35, 16, 12400.0),
                _sales_mock_row("Vendedor", "EMILIN OADILLA", 16890.0, 27, 12, 9800.0),
            ]
        )
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by codembarqueabreviado" in normalized:
        return pd.DataFrame(
            [
                _sales_mock_row("CodEmbarqueAbreviado", "E13-26", 31000.0, 52, 22, 18100.0),
                _sales_mock_row("CodEmbarqueAbreviado", "E11-26", 28750.0, 45, 20, 16700.0),
                _sales_mock_row("CodEmbarqueAbreviado", "E9-26", 19800.0, 31, 14, 11200.0),
            ]
        )
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by linea" in normalized:
        return pd.DataFrame(
            [
                _sales_mock_row("Linea", "JEAN", 45100.0, 70, 32, 26800.0),
                _sales_mock_row("Linea", "BLUSA", 30300.0, 58, 27, 17700.0),
                _sales_mock_row("Linea", "BODY", 18100.0, 25, 12, 10200.0),
            ]
        )
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by referencia" in normalized:
        return pd.DataFrame(
            [
                _sales_mock_row("Referencia", "S506345", 22400.0, 38, 18, 13200.0),
                _sales_mock_row("Referencia", "DFS740180A", 18100.0, 29, 14, 10400.0),
                _sales_mock_row("Referencia", "S163469", 14300.0, 22, 11, 8600.0),
            ]
        )
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by descriptipoprenda" in normalized:
        return pd.DataFrame(
            [
                _sales_mock_row("DescripTipoPrenda", "JEAN", 38200.0, 61, 28, 22400.0),
                _sales_mock_row("DescripTipoPrenda", "BLUSA", 29100.0, 50, 24, 17000.0),
                _sales_mock_row("DescripTipoPrenda", "BODY", 17200.0, 27, 13, 9800.0),
            ]
        )
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by color" in normalized:
        return pd.DataFrame(
            [
                _sales_mock_row("Color", "NEGRO", 21400.0, 36, 17, 12500.0),
                _sales_mock_row("Color", "NAVY", 18800.0, 29, 14, 11000.0),
                _sales_mock_row("Color", "BLANCO", 12100.0, 20, 10, 6900.0),
            ]
        )
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by talla" in normalized:
        return pd.DataFrame(
            [
                _sales_mock_row("Talla", "S", 18200.0, 31, 15, 10600.0),
                _sales_mock_row("Talla", "M", 16400.0, 28, 13, 9700.0),
                _sales_mock_row("Talla", "L", 10800.0, 18, 9, 6100.0),
            ]
        )
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by cuenta, cliente" in normalized:
        rows = [
            {"Cuenta": "1234567", "Cliente": "CLIENTE VIP OAKLAND", "VentaNetaQ": 18500.0, "Unidades": 29, "Facturas": 6, "UltimaCompra": today},
            {"Cuenta": "7654321", "Cliente": "CLIENTE PREMIUM PRADERA", "VentaNetaQ": 14200.0, "Unidades": 21, "Facturas": 8, "UltimaCompra": today},
            {"Cuenta": "4567890", "Cliente": "CLIENTE FRECUENTE MAJADAS", "VentaNetaQ": 9900.0, "Unidades": 14, "Facturas": 10, "UltimaCompra": today},
            {"Cuenta": "1122334", "Cliente": "CLIENTE RECURRENTE CHIQUIMULA", "VentaNetaQ": 7600.0, "Unidades": 11, "Facturas": 7, "UltimaCompra": today},
            {"Cuenta": "9988776", "Cliente": "CLIENTE ONLINE", "VentaNetaQ": 6200.0, "Unidades": 9, "Facturas": 5, "UltimaCompra": today},
        ]
        if "order by facturas desc" in normalized:
            rows = sorted(rows, key=lambda row: (row["Facturas"], row["VentaNetaQ"]), reverse=True)
        else:
            rows = sorted(rows, key=lambda row: row["VentaNetaQ"], reverse=True)
        return pd.DataFrame(
            rows
        )
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by cliente" in normalized:
        return pd.DataFrame(
            [
                _sales_mock_row("Cliente", "CLIENTE VIP OAKLAND", 18500.0, 29, 6, 10900.0),
                _sales_mock_row("Cliente", "CLIENTE PREMIUM PRADERA", 14200.0, 21, 8, 8200.0),
                _sales_mock_row("Cliente", "CLIENTE FRECUENTE MAJADAS", 9900.0, 14, 10, 5700.0),
            ]
        )
    if "from dbo.vwfacturaconimpuesto" in normalized and "group by year" in normalized:
        return pd.DataFrame(
            [
                {"Anio": 2023, "VentaNetaQ": 7520000.0, "Unidades": 13250, "Facturas": 6100},
                {"Anio": 2024, "VentaNetaQ": 8210000.0, "Unidades": 14800, "Facturas": 6740},
                {"Anio": 2025, "VentaNetaQ": 9180000.0, "Unidades": 16320, "Facturas": 7350},
                {"Anio": 2026, "VentaNetaQ": 3975000.0, "Unidades": 7020, "Facturas": 3180},
            ]
        )
    if "sum(isnull(ventanetaq" in normalized and "from dbo.vwfacturaconimpuesto" in normalized:
        return pd.DataFrame(
            [
                {
                    "VentaNetaQ": 128450.0,
                    "Unidades": 214,
                    "Facturas": 96,
                    "VentaBruta": 143200.0,
                    "DescuentoQ": 14750.0,
                    "CostoTotal": 51200.0,
                    "MargenQ": 77250.0,
                    "Fecha": today,
                }
            ]
        )
    if "from dbo.vwexistencia" in normalized and "group by codembarqueabreviado" in normalized:
        return pd.DataFrame(
            [
                {"CodEmbarqueAbreviado": "E13-26", "Existencia": 729, "TVida": 8},
                {"CodEmbarqueAbreviado": "E10-26", "Existencia": 697, "TVida": 21},
                {"CodEmbarqueAbreviado": "E9-26", "Existencia": 622, "TVida": 28},
            ]
        )
    if "from dbo.vwexistencia" in normalized and "group by referencia, color" in normalized:
        return pd.DataFrame(
            [
                {"Referencia": "S506345", "Color": "NAVY", "ExistenciaFisica": 5, "ExistenciaDisponible": 5, "TVida": 98},
                {"Referencia": "S506345", "Color": "NEGRO", "ExistenciaFisica": 3, "ExistenciaDisponible": 2, "TVida": 98},
            ]
        )
    if "from dbo.vwexistencia" in normalized and "group by color" in normalized:
        return pd.DataFrame(
            [
                {"Color": "NAVY", "ExistenciaFisica": 120, "ExistenciaDisponible": 112, "TVida": 45},
                {"Color": "NEGRO", "ExistenciaFisica": 95, "ExistenciaDisponible": 90, "TVida": 38},
                {"Color": "BLANCO", "ExistenciaFisica": 64, "ExistenciaDisponible": 60, "TVida": 52},
            ]
        )
    if "from dbo.vwexistencia" in normalized and "group by talla" in normalized:
        return pd.DataFrame(
            [
                {"Talla": "S", "ExistenciaFisica": 140, "ExistenciaDisponible": 132, "TVida": 45},
                {"Talla": "M", "ExistenciaFisica": 118, "ExistenciaDisponible": 110, "TVida": 45},
                {"Talla": "L", "ExistenciaFisica": 80, "ExistenciaDisponible": 75, "TVida": 45},
            ]
        )
    if "from dbo.vwexistencia" in normalized and "group by linea" in normalized:
        return pd.DataFrame(
            [
                {"Linea": "JEAN", "ExistenciaFisica": 2600, "ExistenciaDisponible": 2480, "TVida": 22},
                {"Linea": "BLUSA", "ExistenciaFisica": 2100, "ExistenciaDisponible": 1990, "TVida": 31},
                {"Linea": "BODY", "ExistenciaFisica": 820, "ExistenciaDisponible": 790, "TVida": 18},
            ]
        )
    if "from dbo.vwexistencia" in normalized and "referencia" in normalized and "where" in normalized:
        return pd.DataFrame(
            [
                {"Sucursal": "PRADERA", "Referencia": "S506345", "Talla": "XS", "Color": "NAVY", "CodEmbarqueAbreviado": "E2-26", "ExistenciaFisica": 2, "ExistenciaDisponible": 2, "TVida": 98},
                {"Sucursal": "PRADERA", "Referencia": "S506345", "Talla": "S", "Color": "NAVY", "CodEmbarqueAbreviado": "E2-26", "ExistenciaFisica": 3, "ExistenciaDisponible": 3, "TVida": 98},
            ]
        )
    if "from dbo.vwexistencia" in normalized:
        return pd.DataFrame(
            [
                {"Sucursal": "OAKLAND", "Existencia": 2992},
                {"Sucursal": "CHIQUIMULA", "Existencia": 1998},
                {"Sucursal": "PRADERA", "Existencia": 2104},
            ]
        )
    if "from dbo.vwcolaboradoresturno" in normalized:
        return pd.DataFrame(
            [
                {
                    "CODIGO": 7,
                    "Documento": "2171073770101",
                    "Fecha Creacion": "2024-01-15 08:30:00",
                    "Nombre": "Maria Lourdes Hernandez",
                    "Cargo": "Vendedor",
                    "Sucursal": "OAKLAND",
                    "Turno": "Diurno",
                    "Fecha de alta": "2024-02-01 10:00:00",
                    "Activo": True,
                },
                {
                    "CODIGO": 15,
                    "Documento": "3464862540101",
                    "Fecha Creacion": "2024-01-20 09:15:00",
                    "Nombre": "Rosana Patricia Tercero Garcia",
                    "Cargo": "Cajero",
                    "Sucursal": "PRADERA",
                    "Turno": "Mixto",
                    "Fecha de alta": "2024-02-05 11:30:00",
                    "Activo": True,
                },
                {
                    "CODIGO": 19,
                    "Documento": "3629106500101",
                    "Fecha Creacion": "2024-01-22 14:00:00",
                    "Nombre": "ELIZABETH CU RAMIREZ",
                    "Cargo": "Bodeguero",
                    "Sucursal": "PORTAL PETAPA",
                    "Turno": "Nocturno",
                    "Fecha de alta": None,
                    "Activo": False,
                },
            ]
        )
    if "from dbo.vwref_precio" in normalized:
        return pd.DataFrame(
            [
                {"Referencia": "S506345", "Precio": 899.00},
                {"Referencia": "DFS740180A", "Precio": 1099.00},
                {"Referencia": "S163469", "Precio": 699.00},
            ]
        )
    if "from dbo.vwclienteresumencrm" in normalized:
        if "count(distinct numerocliente)" in normalized:
            return pd.DataFrame(
                [
                    {
                        "TotalClientes": 1450,
                        "ClientesActivos": 620,
                        "ClientesEnRiesgo": 340,
                        "ClientesInactivos": 490,
                    }
                ]
            )
        return pd.DataFrame(
            [
                {
                    "NumeroCliente": "C001",
                    "NitDpi": "1234567",
                    "Cliente": "CLIENTE VIP OAKLAND",
                    "Telefono": "5555-1111",
                    "Celular": "5555-1111",
                    "Email": "vip@example.com",
                    "FechaUltimaCompra": today,
                    "DiasSinCompra": 75,
                    "SegmentoSinCompra": "61 a 90 dias",
                    "SucursalPreferida": "OAKLAND",
                    "VendedorUltimaFactura": "MARIA VALLE",
                    "FacturasTotales": 12,
                    "UnidadesTotales": 38,
                    "VentaNetaTotal": 28400.0,
                    "UnidadesFullPrecio": 30,
                    "UnidadesPromocion": 8,
                    "PorcentajeFullPrecio": 78.9,
                    "PorcentajePromocion": 21.1,
                }
            ]
        )
    if "from dbo.vwentradasinventario" in normalized:
        return pd.DataFrame(
            [
                {
                    "Sucursal": "OAKLAND",
                    "Referencia": "S506345",
                    "Linea": "JEAN",
                    "CodEmbarqueAbreviado": "E13-26",
                    "UnidadesEntrada": 120,
                    "Entradas": 120,
                    "FechaEntrada": today,
                    "MinFechaEntrada": today,
                }
            ]
        )
    return pd.DataFrame()


def _sales_mock_row(dimension: str, value: str, venta: float, unidades: int, facturas: int, margen: float) -> dict:
    return {
        dimension: value,
        "Venta": venta,
        "VentaNetaQ": venta,
        "Unidades": unidades,
        "Facturas": facturas,
        "Margen": margen,
        "MargenQ": margen,
        "TicketPromedio": venta / facturas if facturas else 0,
        "UPT": unidades / facturas if facturas else 0,
        "VrUnidadPromedio": venta / unidades if unidades else 0,
        "PorcMargen": margen / (venta / 1.12) if venta else 0,
    }


def _filter_mock_by_params(df: pd.DataFrame, params: list) -> pd.DataFrame:
    if df.empty or "Sucursal" not in df.columns:
        return df
    branches = {str(param).upper() for param in params if isinstance(param, str)}
    known = {"OAKLAND", "PRADERA", "CHIQUIMULA", "MAJADAS", "NARANJO MALL", "AMERICAS", "ON-LINE", "BASSHERT", "ESCUINTLA"}
    selected = branches & known
    if not selected:
        return df
    return df[df["Sucursal"].str.upper().isin(selected)].reset_index(drop=True)


def get_crm_kpis(start_date: date, end_date: date, branch: str = "") -> dict:
    from datetime import date
    start_str, end_str = date_params(start_date, end_date)
    branch_clean = branch.strip() if branch else ""
    is_all_branches = not branch_clean or branch_clean.lower() in ("todas", "todos", "all")

    branch_sales = "" if is_all_branches else f"AND LOWER(RTRIM(LTRIM(Sucursal))) = LOWER(RTRIM(LTRIM('{branch_clean}')))"
    branch_crm = "" if is_all_branches else f"AND LOWER(RTRIM(LTRIM(SucursalPreferida))) = LOWER(RTRIM(LTRIM('{branch_clean}')))"

    # 1. Clientes Nuevos (primera compra registrada dentro del rango seleccionado)
    sql_new = f"""
        SELECT COUNT(DISTINCT Cliente) AS ClientesNuevos
        FROM dbo.VwFacturaConImpuesto
        WHERE Cliente IS NOT NULL AND RTRIM(LTRIM(Cliente)) <> ''
        {branch_sales}
        GROUP BY Cliente
        HAVING CAST(MIN(FechaDocumento) AS DATE) BETWEEN '{start_str}' AND '{end_str}'
    """
    try:
        df_new = read_sql(sql_new, apply_branch_filter=False)
        clientes_nuevos = len(df_new)
    except Exception:
        clientes_nuevos = 0

    # 2. Resumen General de CRM
    sql_summary = f"""
        SELECT 
            COUNT(DISTINCT NumeroCliente) AS TotalClientes,
            ISNULL(SUM(CASE WHEN DiasSinCompra <= 60 THEN 1 ELSE 0 END), 0) AS ClientesActivos,
            ISNULL(SUM(CASE WHEN DiasSinCompra BETWEEN 61 AND 120 THEN 1 ELSE 0 END), 0) AS ClientesEnRiesgo,
            ISNULL(SUM(CASE WHEN DiasSinCompra > 120 THEN 1 ELSE 0 END), 0) AS ClientesInactivos
        FROM {VIEW_CRM}
        WHERE 1=1 {branch_crm}
    """
    try:
        df_sum = read_sql(sql_summary, apply_branch_filter=False)
        tot = int(df_sum["TotalClientes"].iloc[0]) if not df_sum.empty and pd.notna(df_sum["TotalClientes"].iloc[0]) else 0
        act = int(df_sum["ClientesActivos"].iloc[0]) if not df_sum.empty and pd.notna(df_sum["ClientesActivos"].iloc[0]) else 0
        riesgo = int(df_sum["ClientesEnRiesgo"].iloc[0]) if not df_sum.empty and pd.notna(df_sum["ClientesEnRiesgo"].iloc[0]) else 0
        inact = int(df_sum["ClientesInactivos"].iloc[0]) if not df_sum.empty and pd.notna(df_sum["ClientesInactivos"].iloc[0]) else 0
    except Exception:
        tot = act = riesgo = inact = 0

    return {
        "nuevos": clientes_nuevos,
        "total": tot,
        "activos": act,
        "riesgo": riesgo,
        "inactivos": inact,
    }


def validar_credenciales_windows(username: str, password: str, domain: str = ".") -> bool:
    """
    Valida credenciales contra las cuentas locales de Windows Server.
    En modo MOCK, acepta claves de prueba locales.
    """
    if use_mock_data():
        user_lower = username.lower().strip()
        if user_lower in {"administrator", "encargado", "propietario"} and password == "admin":
            return True
        return False

    import ctypes
    try:
        advapi32 = ctypes.windll.advapi32
        kernel32 = ctypes.windll.kernel32
        token = ctypes.c_void_p()
        
        # LOGON32_LOGON_INTERACTIVE = 2, LOGON32_PROVIDER_DEFAULT = 0
        success = advapi32.LogonUserW(
            ctypes.c_wchar_p(username),
            ctypes.c_wchar_p(domain),
            ctypes.c_wchar_p(password),
            2,
            0,
            ctypes.byref(token)
        )
        if success:
            kernel32.CloseHandle(token)
            return True
        return False
    except Exception as exc:
        print(f"Error al validar credenciales en Windows Server: {exc}")
        return False


def get_usuario_rol(username: str) -> dict | None:
    """
    Obtiene el rol y la sucursal asignada de un usuario desde la base de datos.
    """
    user_clean = username.lower().strip()
    
    if use_mock_data():
        import sqlite3
        from services.local_store import connect as connect_sqlite
        conn = connect_sqlite()
        try:
            row = conn.execute(
                "SELECT WindowsUsername, Rol, SucursalAsignada FROM app_usuario_rol WHERE LOWER(WindowsUsername) = ?",
                (user_clean,)
            ).fetchone()
            if row:
                return {
                    "WindowsUsername": row["WindowsUsername"],
                    "Rol": row["Rol"],
                    "SucursalAsignada": row["SucursalAsignada"]
                }
            return None
        finally:
            conn.close()

    # Modo SQL Server Real
    query = "SELECT WindowsUsername, Rol, SucursalAsignada FROM dbo.WallyUsuarioRol WHERE LOWER(WindowsUsername) = ?"
    df = read_sql(query, params=[user_clean], apply_branch_filter=False)
    if not df.empty:
        row = df.iloc[0]
        return {
            "WindowsUsername": row["WindowsUsername"],
            "Rol": row["Rol"],
            "SucursalAsignada": row["SucursalAsignada"] if pd.notna(row["SucursalAsignada"]) else None
        }
    return None


def load_role_pages() -> dict[str, set[str]]:
    """
    Carga dinámicamente el mapa de roles y sus páginas permitidas desde la base de datos.
    """
    if use_mock_data():
        from services.local_store import connect as connect_sqlite
        conn = connect_sqlite()
        try:
            df = pd.read_sql("SELECT Rol, Pagina FROM app_permiso_rol", conn)
        finally:
            conn.close()
    else:
        # Modo SQL Server Real
        query = "SELECT Rol, Pagina FROM dbo.WallyPermisoRol"
        df = read_sql(query, apply_branch_filter=False)

    role_pages = {}
    if not df.empty:
        for rol, group in df.groupby("Rol"):
            role_pages[str(rol)] = set(group["Pagina"].dropna().astype(str).tolist())
            
    return role_pages


def list_usuarios_roles() -> pd.DataFrame:
    """
    Obtiene el listado completo de usuarios y sus roles asignados.
    """
    if use_mock_data():
        from services.local_store import connect as connect_sqlite
        conn = connect_sqlite()
        try:
            df = pd.read_sql("SELECT WindowsUsername, Rol, SucursalAsignada, ActualizadoPor, FechaActualizacion FROM app_usuario_rol", conn)
            return df
        finally:
            conn.close()

    # Modo SQL Server Real
    query = "SELECT WindowsUsername, Rol, SucursalAsignada, ActualizadoPor, FechaActualizacion FROM dbo.WallyUsuarioRol"
    return read_sql(query, apply_branch_filter=False)


def save_usuario_rol(username: str, rol: str, sucursal: str | None, editor: str) -> None:
    """
    Guarda o actualiza un usuario y su rol en la base de datos.
    """
    user_clean = username.lower().strip()
    suc_clean = sucursal.strip() if sucursal else None
    
    if use_mock_data():
        from services.local_store import connect as connect_sqlite
        conn = connect_sqlite()
        try:
            conn.execute(
                """
                INSERT INTO app_usuario_rol (WindowsUsername, Rol, SucursalAsignada, ActualizadoPor, FechaActualizacion)
                VALUES (?, ?, ?, ?, datetime('now'))
                ON CONFLICT(WindowsUsername) DO UPDATE SET
                    Rol = excluded.Rol,
                    SucursalAsignada = excluded.SucursalAsignada,
                    ActualizadoPor = excluded.ActualizadoPor,
                    FechaActualizacion = excluded.FechaActualizacion
                """,
                (user_clean, rol, suc_clean, editor)
            )
            conn.commit()
        finally:
            conn.close()
        clear_query_cache()
        return

    # Modo SQL Server Real
    conn = get_connection()
    try:
        cursor = conn.cursor()
        query = """
            MERGE dbo.WallyUsuarioRol AS target
            USING (SELECT ? AS WindowsUsername) AS source
            ON target.WindowsUsername = source.WindowsUsername
            WHEN MATCHED THEN
                UPDATE SET Rol = ?, SucursalAsignada = ?, ActualizadoPor = ?, FechaActualizacion = GETDATE()
            WHEN NOT MATCHED THEN
                INSERT (WindowsUsername, Rol, SucursalAsignada, ActualizadoPor, FechaActualizacion)
                VALUES (source.WindowsUsername, ?, ?, ?, GETDATE());
        """
        cursor.execute(query, (user_clean, rol, suc_clean, editor, rol, suc_clean, editor))
        conn.commit()
    finally:
        conn.close()
    clear_query_cache()


def delete_usuario_rol(username: str) -> None:
    """
    Elimina un usuario y su rol de la base de datos.
    """
    user_clean = username.lower().strip()
    
    if use_mock_data():
        from services.local_store import connect as connect_sqlite
        conn = connect_sqlite()
        try:
            conn.execute("DELETE FROM app_usuario_rol WHERE LOWER(WindowsUsername) = ?", (user_clean,))
            conn.commit()
        finally:
            conn.close()
        clear_query_cache()
        return

    # Modo SQL Server Real
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM dbo.WallyUsuarioRol WHERE LOWER(WindowsUsername) = ?", (user_clean,))
        conn.commit()
    finally:
        conn.close()
    clear_query_cache()


def get_current_session_client_port() -> int | None:
    """
    Obtiene el puerto cliente WebSocket efímero de la sesión de Streamlit actual.
    """
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        from streamlit.runtime import Runtime
        
        ctx = get_script_run_ctx()
        if ctx is None:
            return None
        
        rt = Runtime.instance()
        session_info = rt._session_mgr.get_active_session_info(ctx.session_id)
        if session_info is None or session_info.client is None:
            return None
            
        client = session_info.client
        request = getattr(client, "request", None)
        if request is None:
            return None
            
        # remote port
        peer = request.connection.stream.socket.getpeername()
        return peer[1]
    except Exception:
        return None


def get_pid_from_client_port(client_port: int, server_port: int) -> int | None:
    """
    Busca el PID del proceso local (el navegador) que se conecta al puerto del servidor
    desde el puerto efímero de origen. Usa netstat de Windows.
    """
    import subprocess
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        
        output = subprocess.check_output(
            ["netstat", "-ano", "-p", "tcp"],
            startupinfo=startupinfo,
            text=True,
            errors="ignore"
        )
        
        for line in output.splitlines():
            parts = line.strip().split()
            if len(parts) >= 5 and parts[0] == "TCP":
                local_addr = parts[1]
                remote_addr = parts[2]
                pid = parts[4]
                
                if ":" in local_addr and ":" in remote_addr:
                    lport = int(local_addr.split(":")[-1])
                    rport = int(remote_addr.split(":")[-1])
                    
                    if lport == server_port and rport == client_port:
                        return int(pid)
    except Exception as exc:
        print(f"Error en get_pid_from_client_port: {exc}")
    return None


def get_username_from_pid(pid: int) -> str | None:
    """
    Extrae el nombre de usuario de Windows Server asociado al PID mediante tasklist.
    Retorna el nombre del usuario en minúsculas y sin prefijos de dominio.
    """
    import subprocess
    import csv
    import io
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        
        output = subprocess.check_output(
            ["tasklist", "/v", "/fi", f"pid eq {pid}", "/fo", "csv"],
            startupinfo=startupinfo,
            text=True,
            encoding="utf-8",
            errors="ignore"
        )
        
        reader = csv.reader(io.StringIO(output.strip()))
        rows = list(reader)
        if len(rows) >= 2:
            row = rows[1]
            if len(row) >= 7:
                username = row[6].strip()
                if username and username != "N/D":
                    if "\\" in username:
                        return username.split("\\")[-1].lower().strip()
                    return username.lower().strip()
    except Exception as exc:
        print(f"Error en get_username_from_pid: {exc}")
    return None


def detectar_usuario_sso_rdp() -> str | None:
    """
    Detecta automáticamente el nombre de usuario de Windows Server del navegador
    que está visitando la aplicación en tiempo de ejecución.
    """
    import streamlit as st
    st.session_state.sso_debug = {}
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        from streamlit.runtime import Runtime
        
        ctx = get_script_run_ctx()
        if ctx is None:
            st.session_state.sso_debug["error"] = "Context is None"
            return None
            
        rt = Runtime.instance()
        session_info = rt._session_mgr.get_active_session_info(ctx.session_id)
        if session_info is None:
            st.session_state.sso_debug["error"] = "session_info is None"
            return None
            
        if session_info.client is None:
            st.session_state.sso_debug["error"] = "session_info.client is None"
            return None
            
        client = session_info.client
        st.session_state.sso_debug["client_class"] = str(type(client))
        
        request = getattr(client, "request", None)
        if request is None:
            st.session_state.sso_debug["error"] = f"client.request is None. Client attributes: {str(dir(client))}"
            return None
            
        connection = getattr(request, "connection", None)
        if connection is None:
            st.session_state.sso_debug["error"] = "request.connection is None"
            return None
            
        st.session_state.sso_debug["connection_class"] = str(type(connection))
        
        context = getattr(connection, "context", None)
        if context is None:
            st.session_state.sso_debug["error"] = "connection.context is None"
            return None
            
        address = getattr(context, "address", None)
        if not address or not isinstance(address, (list, tuple)) or len(address) < 2:
            st.session_state.sso_debug["error"] = f"context.address is invalid: {address}"
            return None
            
        client_port = address[1]
        
        # Obtener puerto del servidor desde la cabecera Host
        host_header = getattr(request, "host", "")
        if ":" in host_header:
            try:
                server_port = int(host_header.split(":")[-1])
            except ValueError:
                server_port = 8504
        else:
            server_port = 8504
            
        st.session_state.sso_debug["client_port"] = client_port
        st.session_state.sso_debug["server_port"] = server_port
        
        pid = get_pid_from_client_port(client_port, server_port)
        st.session_state.sso_debug["pid"] = pid
        
        if pid is not None:
            username = get_username_from_pid(pid)
            st.session_state.sso_debug["username"] = username
            return username
        else:
            st.session_state.sso_debug["error"] = "PID not found from ports (netstat did not match)"
    except Exception as exc:
        import traceback
        st.session_state.sso_debug["error"] = f"Exception: {exc}"
        st.session_state.sso_debug["traceback"] = traceback.format_exc()
        print(f"Error en detectar_usuario_sso_rdp: {exc}")
    return None


def list_local_windows_users_details() -> list[dict]:
    """
    Lista todos los usuarios locales activos habilitados en Windows Server.
    Retorna una lista de diccionarios con las llaves:
    WindowsUsername, FullName, Description.
    """
    if use_mock_data():
        # En modo mock, simular usuarios locales (incluyendo STUDIO01, STUDIO04, etc.)
        # para que desarrollo tenga una paridad perfecta con producción.
        return [
            {"WindowsUsername": "administrator", "FullName": "Super Administrador", "Description": "Cuenta de administración de Wally"},
            {"WindowsUsername": "encargado", "FullName": "OAKLAND CAJA1", "Description": "Encargado Oakland Mall"},
            {"WindowsUsername": "propietario", "FullName": "Propietario", "Description": "Propietario de la Cadena"},
            {"WindowsUsername": "sistemas", "FullName": "Jefe de Sistemas", "Description": "Soporte de TI"},
            {"WindowsUsername": "studio01", "FullName": "ZACAPA", "Description": "Sucursal Zacapa"},
            {"WindowsUsername": "studio04", "FullName": "OAKLAND CAJA1", "Description": "OAKLAND CAJA1"},
            {"WindowsUsername": "studio05", "FullName": "OAKLAND CAJA2", "Description": "OAKLAND CAJA2"},
            {"WindowsUsername": "studio07", "FullName": "PRADERA", "Description": "Sucursal Pradera"},
            {"WindowsUsername": "studio08", "FullName": "JEFE ADMINISTRATIVA", "Description": "LOURDES HERNANDEZ"},
            {"WindowsUsername": "studio30", "FullName": "STUDIO30", "Description": "NARANJO MALL"},
            {"WindowsUsername": "studio33", "FullName": "JEFE DE ZONA", "Description": "JEFE DE ZONA"}
        ]
        
    import subprocess
    import json
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        
        output = subprocess.check_output(
            ["powershell", "-Command", "Get-LocalUser | Select-Object Name, FullName, Description, Enabled | ConvertTo-Json"],
            startupinfo=startupinfo,
            text=True,
            errors="ignore"
        )
        
        if not output.strip():
            return []
            
        data = json.loads(output)
        if not isinstance(data, list):
            data = [data]
            
        users = []
        for item in data:
            name = item.get("Name", "")
            if not name:
                continue
            name_clean = name.strip().lower()
            enabled = item.get("Enabled", False)
            
            # Filtrar cuentas especiales
            if not enabled:
                continue
            if name_clean in ["defaultaccount", "guest", "wdagutilityaccount", "sshd", "codexsandboxoffline", "codexsandboxonline"]:
                continue
                
            users.append({
                "WindowsUsername": name_clean,
                "FullName": item.get("FullName", "") or "",
                "Description": item.get("Description", "") or ""
            })
            
        return sorted(users, key=lambda x: x["WindowsUsername"])
    except Exception as exc:
        print(f"Error al obtener listado de usuarios de Windows Server: {exc}")
        # Retornar lista básica por defecto
        return [
            {"WindowsUsername": "administrator", "FullName": "Super Administrador", "Description": "Admin local"},
            {"WindowsUsername": "encargado", "FullName": "OAKLAND CAJA1", "Description": "Encargado de Oakland"},
            {"WindowsUsername": "propietario", "FullName": "Propietario", "Description": "Propietario General"}
        ]
