from __future__ import annotations

import logging
from datetime import datetime, date
import uuid
import pandas as pd

from services import db
from services.local_store import connect

LOGGER = logging.getLogger(__name__)


def init_toma_fisica_tables() -> None:
    """Inicializa las tablas necesarias para tomas físicas en SQLite si no existen."""
    conn = connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS toma_fisica_sesiones (
                id_sesion TEXT PRIMARY KEY,
                sucursal TEXT NOT NULL,
                auditor_principal TEXT NOT NULL,
                testigo TEXT NOT NULL,
                fecha_auditoria TEXT NOT NULL,
                hora_inicio TEXT NOT NULL,
                hora_cierre TEXT,
                estado TEXT NOT NULL DEFAULT 'EN_PROCESO',
                tipo_inventario TEXT NOT NULL DEFAULT 'COMPLETA',
                notas TEXT,
                creado_en TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS toma_fisica_lecturas (
                id_lectura INTEGER PRIMARY KEY AUTOINCREMENT,
                id_sesion TEXT NOT NULL,
                dispositivo_id TEXT NOT NULL,
                metodo TEXT NOT NULL,
                cod_barras TEXT,
                referencia TEXT NOT NULL,
                talla TEXT NOT NULL,
                color TEXT NOT NULL,
                cantidad INTEGER NOT NULL DEFAULT 1,
                registrado_en TEXT NOT NULL,
                FOREIGN KEY (id_sesion) REFERENCES toma_fisica_sesiones(id_sesion)
            );
            """
        )
        try:
            conn.execute("ALTER TABLE toma_fisica_sesiones ADD COLUMN tipo_inventario TEXT NOT NULL DEFAULT 'COMPLETA'")
        except Exception:
            pass
        conn.commit()
    finally:
        conn.close()


def create_session(
    sucursal: str,
    auditor_principal: str,
    testigo: str,
    fecha_auditoria: str | None = None,
    notas: str = "",
    tipo_inventario: str = "COMPLETA",
) -> str:
    """Crea una nueva sesión de auditoría física de inventario (tipo_inventario: 'COMPLETA' o 'PARCIAL')."""
    init_toma_fisica_tables()
    now = datetime.now()
    if not fecha_auditoria:
        fecha_auditoria = now.strftime("%Y-%m-%d")
    hora_inicio = now.strftime("%H:%M:%S")
    
    suc_code = "".join(c for c in sucursal if c.isalnum()).upper()[:6] or "SUC"
    date_code = now.strftime("%Y%m%d")
    short_uid = uuid.uuid4().hex[:4].upper()
    id_sesion = f"AUD-{suc_code}-{date_code}-{short_uid}"

    tipo_norm = "PARCIAL" if "PARCIAL" in str(tipo_inventario).upper() else "COMPLETA"

    conn = connect()
    try:
        conn.execute(
            """
            INSERT INTO toma_fisica_sesiones 
            (id_sesion, sucursal, auditor_principal, testigo, fecha_auditoria, hora_inicio, hora_cierre, estado, tipo_inventario, notas, creado_en)
            VALUES (?, ?, ?, ?, ?, ?, NULL, 'EN_PROCESO', ?, ?, ?)
            """,
            (
                id_sesion,
                sucursal.strip(),
                auditor_principal.strip(),
                testigo.strip(),
                fecha_auditoria,
                hora_inicio,
                tipo_norm,
                notas.strip(),
                now.strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    
    return id_sesion


def list_sessions(sucursal: str | None = None, solo_activas: bool = False, search_query: str | None = None) -> list[dict]:
    """Lista las sesiones registradas con filtro de búsqueda opcional por ID de auditoría o sucursal."""
    init_toma_fisica_tables()
    conn = connect()
    try:
        where_clause = []
        params = []
        if sucursal and sucursal.strip():
            where_clause.append("sucursal = ?")
            params.append(sucursal.strip())
        if solo_activas:
            where_clause.append("estado = 'EN_PROCESO'")
        if search_query and search_query.strip():
            q = f"%{search_query.strip()}%"
            where_clause.append("(id_sesion LIKE ? OR sucursal LIKE ? OR auditor_principal LIKE ? OR testigo LIKE ?)")
            params.extend([q, q, q, q])

        query = "SELECT * FROM toma_fisica_sesiones"
        if where_clause:
            query += " WHERE " + " AND ".join(where_clause)
        query += " ORDER BY creado_en DESC"

        cur = conn.execute(query, params)
        rows = [dict(r) for r in cur.fetchall()]
        return rows
    finally:
        conn.close()


def get_session_header(id_sesion: str) -> dict | None:
    """Obtiene el encabezado de una sesión por su ID."""
    init_toma_fisica_tables()
    conn = connect()
    try:
        cur = conn.execute("SELECT * FROM toma_fisica_sesiones WHERE id_sesion = ?", (id_sesion,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def finish_session(id_sesion: str, notas: str | None = None) -> bool:
    """Marca una sesión como FINALIZADA registrando la hora de cierre."""
    init_toma_fisica_tables()
    conn = connect()
    try:
        now_str = datetime.now().strftime("%H:%M:%S")
        if notas is not None:
            conn.execute(
                "UPDATE toma_fisica_sesiones SET estado = 'FINALIZADA', hora_cierre = ?, notas = ? WHERE id_sesion = ?",
                (now_str, notas.strip(), id_sesion),
            )
        else:
            conn.execute(
                "UPDATE toma_fisica_sesiones SET estado = 'FINALIZADA', hora_cierre = ? WHERE id_sesion = ?",
                (now_str, id_sesion),
            )
        conn.commit()
        return True
    finally:
        conn.close()


def get_latest_active_session(sucursal: str | None = None) -> dict | None:
    """Retorna la última sesión en proceso (activa) para autorecuperación."""
    sessions = list_sessions(sucursal=sucursal, solo_activas=True)
    return sessions[0] if sessions else None


def create_backup_json(id_sesion: str) -> bytes:
    """Genera una copia de respaldo JSON instantánea de la sesión y todas sus lecturas acumuladas."""
    import json
    header = get_session_header(id_sesion) or {}
    scans_df = get_session_scans(id_sesion)
    scans_list = scans_df.to_dict(orient="records") if not scans_df.empty else []
    
    backup_data = {
        "timestamp_backup": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "header": header,
        "total_lecturas_registradas": len(scans_list),
        "lecturas": scans_list,
    }
    return json.dumps(backup_data, indent=2, ensure_ascii=False).encode("utf-8")


def lookup_barcode_info(sucursal: str, cod_barras: str) -> dict | None:
    """Busca los detalles de un producto (Referencia, Talla, Color) por código de barras."""
    code = cod_barras.strip()
    if not code:
        return None
    try:
        df = db.read_sql(
            f"""
            SELECT TOP 1
                Referencia,
                ISNULL(Talla, 'UNICA') AS Talla,
                ISNULL(Color, 'VARIOS') AS Color,
                CodBarras
            FROM {db.VIEW_EXISTENCIA}
            WHERE (CodBarras = ? OR Referencia = ?)
            """,
            [code, code],
        )
        if not df.empty:
            row = df.iloc[0]
            return {
                "referencia": str(row["Referencia"]),
                "talla": str(row["Talla"]),
                "color": str(row["Color"]),
                "cod_barras": str(row["CodBarras"]) if pd.notna(row["CodBarras"]) else code,
            }
    except Exception as e:
        LOGGER.warning("Error buscando código de barras %s: %s", code, e)

    return None


def record_scan(
    id_sesion: str,
    dispositivo_id: str,
    cod_barras: str,
    cantidad: int = 1,
    ref_override: str | None = None,
    talla_override: str | None = None,
    color_override: str | None = None,
) -> dict:
    """Registra una lectura por código de barras."""
    init_toma_fisica_tables()
    session = get_session_header(id_sesion)
    if not session:
        raise ValueError(f"La sesión {id_sesion} no existe.")

    cod = cod_barras.strip()
    info = lookup_barcode_info(session["sucursal"], cod)

    referencia = ref_override or (info["referencia"] if info else cod)
    talla = talla_override or (info["talla"] if info else "UNICA")
    color = color_override or (info["color"] if info else "VARIOS")

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = connect()
    try:
        conn.execute(
            """
            INSERT INTO toma_fisica_lecturas
            (id_sesion, dispositivo_id, metodo, cod_barras, referencia, talla, color, cantidad, registrado_en)
            VALUES (?, ?, 'ESCANER', ?, ?, ?, ?, ?, ?)
            """,
            (id_sesion, dispositivo_id.strip(), cod, referencia, talla, color, int(cantidad), now_str),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "id_sesion": id_sesion,
        "dispositivo_id": dispositivo_id,
        "metodo": "ESCANER",
        "cod_barras": cod,
        "referencia": referencia,
        "talla": talla,
        "color": color,
        "cantidad": cantidad,
        "encontrado_en_catalogo": info is not None,
    }


def record_manual_entry(
    id_sesion: str,
    dispositivo_id: str,
    referencia: str,
    talla: str,
    color: str,
    cantidad: int,
) -> dict:
    """Registra un ingreso manual para prendas sin código de barras."""
    init_toma_fisica_tables()
    session = get_session_header(id_sesion)
    if not session:
        raise ValueError(f"La sesión {id_sesion} no existe.")

    ref = referencia.strip().upper()
    tal = talla.strip().upper() or "UNICA"
    col = color.strip().upper() or "VARIOS"
    qty = max(1, int(cantidad))

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = connect()
    try:
        conn.execute(
            """
            INSERT INTO toma_fisica_lecturas
            (id_sesion, dispositivo_id, metodo, cod_barras, referencia, talla, color, cantidad, registrado_en)
            VALUES (?, ?, 'MANUAL', NULL, ?, ?, ?, ?, ?)
            """,
            (id_sesion, dispositivo_id.strip(), ref, tal, col, qty, now_str),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "id_sesion": id_sesion,
        "dispositivo_id": dispositivo_id,
        "metodo": "MANUAL",
        "cod_barras": "",
        "referencia": ref,
        "talla": tal,
        "color": col,
        "cantidad": qty,
    }


def get_session_scans(id_sesion: str) -> pd.DataFrame:
    """Retorna el historial completo de lecturas hechas en una sesión."""
    init_toma_fisica_tables()
    conn = connect()
    try:
        df = pd.read_sql_query(
            """
            SELECT 
                id_lectura,
                dispositivo_id AS Dispositivo,
                metodo AS Metodo,
                COALESCE(cod_barras, '') AS CodBarras,
                referencia AS Referencia,
                talla AS Talla,
                color AS Color,
                cantidad AS Cantidad,
                registrado_en AS RegistradoEn
            FROM toma_fisica_lecturas
            WHERE id_sesion = ?
            ORDER BY id_lectura DESC
            """,
            conn,
            params=[id_sesion],
        )
        return df
    finally:
        conn.close()


def get_theoretical_stock(sucursal: str) -> pd.DataFrame:
    """Obtiene las existencias físicas teóricas registradas en el sistema para una sucursal."""
    try:
        df = db.read_sql(
            f"""
            SELECT
                Referencia,
                ISNULL(Talla, 'UNICA') AS Talla,
                ISNULL(Color, 'VARIOS') AS Color,
                MAX(CodBarras) AS CodBarras,
                SUM(ExistenciaFisica) AS ExistenciaTeorica
            FROM {db.VIEW_EXISTENCIA}
            WHERE Sucursal = ?
            GROUP BY Referencia, Talla, Color
            """,
            [sucursal.strip()],
        )
        return df
    except Exception as e:
        LOGGER.warning("Error obteniendo existencias teóricas para %s: %s", sucursal, e)
        return pd.DataFrame(columns=["Referencia", "Talla", "Color", "CodBarras", "ExistenciaTeorica"])


def calculate_inventory_comparison(id_sesion: str, modo: str = "ACUMULADO") -> tuple[pd.DataFrame, dict]:
    """
    Compara las existencias teóricas del sistema contra los conteos físicos escaneados en la sesión.
    Soporta modo 'ACUMULADO' (agrupado por Referencia, Color, Talla) y 'DETALLADO' (por cada evento de lectura).
    Retorna (df_comparativo, dict_metricas).
    """
    header = get_session_header(id_sesion)
    cols_order = [
        "Referencia",
        "Color",
        "Talla",
        "CodBarras",
        "ExistenciaSistema",
        "ConteoFisico",
        "Diferencia",
        "EstadoItem",
        "FaltanteUnidades",
        "SobranteUnidades",
        "ExistenciaTeorica",
    ]

    if not header:
        empty_df = pd.DataFrame(columns=cols_order)
        empty_metrics = {
            "total_fisico": 0,
            "total_teorico": 0,
            "total_sobrantes": 0,
            "total_faltantes": 0,
            "exactitud_pct": 0.0,
            "total_items": 0,
            "items_conformes": 0,
            "items_diferencia": 0,
            "total_dispositivos": 0,
        }
        return empty_df, empty_metrics

    sucursal = header["sucursal"]
    df_teorico = get_theoretical_stock(sucursal)
    
    modo_norm = modo.strip().upper() if modo else "ACUMULADO"

    conn = connect()
    try:
        if "DETALLADO" in modo_norm:
            df_fisico = pd.read_sql_query(
                """
                SELECT 
                    id_lectura AS IDLectura,
                    registrado_en AS HoraLectura,
                    dispositivo_id AS Dispositivo,
                    metodo AS MetodoLectura,
                    referencia AS Referencia,
                    color AS Color,
                    talla AS Talla,
                    COALESCE(cod_barras, '') AS CodBarras,
                    cantidad AS ConteoFisico
                FROM toma_fisica_lecturas
                WHERE id_sesion = ?
                ORDER BY id_lectura ASC
                """,
                conn,
                params=[id_sesion],
            )
        else:
            df_fisico = pd.read_sql_query(
                """
                SELECT 
                    referencia AS Referencia,
                    color AS Color,
                    talla AS Talla,
                    MAX(COALESCE(cod_barras, '')) AS CodBarrasEscaneado,
                    SUM(cantidad) AS ConteoFisico,
                    COUNT(DISTINCT dispositivo_id) AS DispositivosParticipantes
                FROM toma_fisica_lecturas
                WHERE id_sesion = ?
                GROUP BY referencia, color, talla
                """,
                conn,
                params=[id_sesion],
            )

        cur_disp = conn.execute(
            "SELECT COUNT(DISTINCT dispositivo_id) FROM toma_fisica_lecturas WHERE id_sesion = ?",
            (id_sesion,),
        )
        row_disp = cur_disp.fetchone()
        total_dispositivos = row_disp[0] if (row_disp and row_disp[0]) else 1
    finally:
        conn.close()

    if df_teorico.empty and df_fisico.empty:
        merged = pd.DataFrame(columns=cols_order)
    else:
        if "DETALLADO" in modo_norm:
            if df_fisico.empty:
                merged = pd.DataFrame(columns=["IDLectura", "HoraLectura", "Dispositivo", "MetodoLectura", *cols_order])
            else:
                merged = pd.merge(
                    df_fisico,
                    df_teorico,
                    on=["Referencia", "Color", "Talla"],
                    how="left",
                )
                if "CodBarras_x" in merged.columns:
                    merged["CodBarras"] = merged["CodBarras_x"].fillna(merged.get("CodBarras_y", "")).fillna("")
                    merged.drop(columns=[c for c in ["CodBarras_x", "CodBarras_y"] if c in merged.columns], inplace=True)
        else:
            tipo_inv = header.get("tipo_inventario", "COMPLETA").strip().upper() if header else "COMPLETA"
            how_merge = "right" if "PARCIAL" in tipo_inv else "outer"

            if df_teorico.empty:
                merged = df_fisico.rename(columns={"CodBarrasEscaneado": "CodBarras"}).copy()
                merged["ExistenciaTeorica"] = 0
            elif df_fisico.empty:
                merged = df_teorico.copy() if how_merge == "outer" else pd.DataFrame(columns=cols_order)
                merged["ConteoFisico"] = 0
                if "CodBarras" not in merged.columns:
                    merged["CodBarras"] = ""
            else:
                merged = pd.merge(
                    df_teorico,
                    df_fisico,
                    on=["Referencia", "Color", "Talla"],
                    how=how_merge,
                )
                if "CodBarras" not in merged.columns:
                    merged["CodBarras"] = merged.get("CodBarrasEscaneado", "")
                else:
                    merged["CodBarras"] = merged["CodBarras"].fillna(merged.get("CodBarrasEscaneado", "")).fillna("")

                if "CodBarrasEscaneado" in merged.columns:
                    merged.drop(columns=["CodBarrasEscaneado"], inplace=True)

        for col_name in ["ExistenciaTeorica", "ConteoFisico", "CodBarras", "Referencia", "Color", "Talla"]:
            if col_name not in merged.columns:
                merged[col_name] = 0 if col_name in ["ExistenciaTeorica", "ConteoFisico"] else ""

        merged["ExistenciaTeorica"] = merged["ExistenciaTeorica"].fillna(0).astype(int)
        merged["ExistenciaSistema"] = merged["ExistenciaTeorica"]
        merged["ConteoFisico"] = merged["ConteoFisico"].fillna(0).astype(int)
        merged["CodBarras"] = merged["CodBarras"].fillna("")
        merged["Diferencia"] = merged["ConteoFisico"] - merged["ExistenciaTeorica"]

        def _get_estado(dif: int) -> str:
            if dif < 0:
                return "FALTANTE"
            elif dif > 0:
                return "SOBRANTE"
            return "CONFORME"

        merged["EstadoItem"] = merged["Diferencia"].apply(_get_estado)
        merged["FaltanteUnidades"] = merged["Diferencia"].apply(lambda d: abs(d) if d < 0 else 0)
        merged["SobranteUnidades"] = merged["Diferencia"].apply(lambda d: d if d > 0 else 0)

        # Ordenar columnas preferentes: Referencia, Color, Talla, CodBarras, ExistenciaSistema, ConteoFisico, Diferencia, EstadoItem
        all_cols = [c for c in cols_order if c in merged.columns] + [c for c in merged.columns if c not in cols_order]
        merged = merged[all_cols]
        merged.sort_values(by=["EstadoItem", "Referencia", "Color", "Talla"], ascending=[True, True, True, True], inplace=True)

    total_fisico = int(merged["ConteoFisico"].sum()) if not merged.empty else 0
    total_teorico = int(merged["ExistenciaTeorica"].sum()) if not merged.empty else 0
    total_sobrantes = int(merged["SobranteUnidades"].sum()) if not merged.empty else 0
    total_faltantes = int(merged["FaltanteUnidades"].sum()) if not merged.empty else 0
    total_items = len(merged)
    items_conformes = len(merged[merged["EstadoItem"] == "CONFORME"]) if not merged.empty else 0
    items_diferencia = total_items - items_conformes

    exactitud_pct = (items_conformes / total_items * 100.0) if total_items > 0 else 100.0

    metricas = {
        "total_fisico": total_fisico,
        "total_teorico": total_teorico,
        "total_sobrantes": total_sobrantes,
        "total_faltantes": total_faltantes,
        "exactitud_pct": exactitud_pct,
        "total_items": total_items,
        "items_conformes": items_conformes,
        "items_diferencia": items_diferencia,
        "total_dispositivos": total_dispositivos,
    }

    return merged, metricas


def get_totals_by_state(df_comp: pd.DataFrame) -> pd.DataFrame:
    """
    Genera la tabla de totales acumulada por Estado (CONFORME, SOBRANTE, FALTANTE) más la fila de TOTAL GLOBAL.
    """
    cols = ["Estado", "CantidadItems", "ExistenciaSistema", "ConteoFisico", "Diferencia"]
    if df_comp.empty:
        return pd.DataFrame(columns=cols)

    estados = ["CONFORME", "SOBRANTE", "FALTANTE"]
    rows = []

    for est in estados:
        sub = df_comp[df_comp["EstadoItem"] == est] if "EstadoItem" in df_comp.columns else pd.DataFrame()
        cant_items = len(sub)
        exist_sys = int(sub["ExistenciaSistema"].sum()) if "ExistenciaSistema" in sub.columns else (int(sub["ExistenciaTeorica"].sum()) if "ExistenciaTeorica" in sub.columns else 0)
        conteo_fis = int(sub["ConteoFisico"].sum()) if "ConteoFisico" in sub.columns else 0
        dif = int(sub["Diferencia"].sum()) if "Diferencia" in sub.columns else 0

        rows.append({
            "Estado": est,
            "CantidadItems": cant_items,
            "ExistenciaSistema": exist_sys,
            "ConteoFisico": conteo_fis,
            "Diferencia": dif,
        })

    tot_items = sum(r["CantidadItems"] for r in rows)
    tot_sys = sum(r["ExistenciaSistema"] for r in rows)
    tot_fis = sum(r["ConteoFisico"] for r in rows)
    tot_dif = sum(r["Diferencia"] for r in rows)

    rows.append({
        "Estado": "TOTAL GLOBAL",
        "CantidadItems": tot_items,
        "ExistenciaSistema": tot_sys,
        "ConteoFisico": tot_fis,
        "Diferencia": tot_dif,
    })

    return pd.DataFrame(rows)


def generate_adjustment_documents(id_sesion: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Genera dos DataFrames correspondientes a los documentos que afectan faltantes y sobrantes:
    1. Entrada por Ajuste de Inventario (Sobrantes)
    2. Salida por Ajuste de Inventario (Faltantes)
    """
    header = get_session_header(id_sesion)
    sucursal = header["sucursal"] if header else "SUCURSAL"
    fecha = header["fecha_auditoria"] if header else datetime.now().strftime("%Y-%m-%d")

    df_comp, _ = calculate_inventory_comparison(id_sesion)

    doc_sobrante_num = f"AJ-SOB-{id_sesion.split('-')[-1]}"
    doc_faltante_num = f"AJ-FAL-{id_sesion.split('-')[-1]}"

    cols = ["Documento", "TipoMovimiento", "Sucursal", "Fecha", "Referencia", "Talla", "Color", "CodBarras", "CantidadAjuste", "Observacion"]

    if df_comp.empty:
        return pd.DataFrame(columns=cols), pd.DataFrame(columns=cols)

    sobrantes_df = df_comp[df_comp["SobranteUnidades"] > 0].copy()
    faltantes_df = df_comp[df_comp["FaltanteUnidades"] > 0].copy()

    if not sobrantes_df.empty:
        doc_sobrantes = pd.DataFrame({
            "Documento": doc_sobrante_num,
            "TipoMovimiento": "ENTRADA_AJUSTE_SOBRANTE",
            "Sucursal": sucursal,
            "Fecha": fecha,
            "Referencia": sobrantes_df["Referencia"],
            "Talla": sobrantes_df["Talla"],
            "Color": sobrantes_df["Color"],
            "CodBarras": sobrantes_df["CodBarras"],
            "CantidadAjuste": sobrantes_df["SobranteUnidades"],
            "Observacion": f"Ajuste por Sobrante detectado en Toma Física {id_sesion}",
        })
    else:
        doc_sobrantes = pd.DataFrame(columns=cols)

    if not faltantes_df.empty:
        doc_faltantes = pd.DataFrame({
            "Documento": doc_faltante_num,
            "TipoMovimiento": "SALIDA_AJUSTE_FALTANTE",
            "Sucursal": sucursal,
            "Fecha": fecha,
            "Referencia": faltantes_df["Referencia"],
            "Talla": faltantes_df["Talla"],
            "Color": faltantes_df["Color"],
            "CodBarras": faltantes_df["CodBarras"],
            "CantidadAjuste": faltantes_df["FaltanteUnidades"],
            "Observacion": f"Ajuste por Faltante detectado en Toma Física {id_sesion}",
        })
    else:
        doc_faltantes = pd.DataFrame(columns=cols)

    return doc_sobrantes, doc_faltantes


def clear_all_audit_sessions() -> int:
    """Elimina todas las sesiones de auditoría física y sus lecturas de prueba/simulación."""
    init_toma_fisica_tables()
    conn = connect()
    try:
        conn.execute("DELETE FROM toma_fisica_lecturas")
        cur = conn.execute("DELETE FROM toma_fisica_sesiones")
        count = cur.rowcount
        conn.commit()
        return count
    finally:
        conn.close()
