import pyodbc
import sqlite3
import sys
from services.paths import sqlite_path
from services.env import env_value, load_app_env

def setup_dreler_db():
    load_app_env()
    server = env_value("SQL_SERVER", "NAZGUL\\SB23")
    driver = env_value("SQL_DRIVER", "ODBC Driver 17 for SQL Server")
    
    print(f"Conectando a SQL Server: {server}...")
    
    # 1. Crear Base de Datos DrelerBD si no existe
    master_conn_str = f"DRIVER={{{driver}}};SERVER={server};DATABASE=master;Trusted_Connection=yes;TrustServerCertificate=yes"
    conn_master = pyodbc.connect(master_conn_str, autocommit=True)
    cursor_master = conn_master.cursor()
    
    cursor_master.execute("SELECT name FROM sys.databases WHERE name = 'DrelerBD'")
    if not cursor_master.fetchone():
        print("Creando base de datos 'DrelerBD' en SQL Server...")
        cursor_master.execute("CREATE DATABASE DrelerBD")
        print("Base de datos 'DrelerBD' creada exitosamente.")
    else:
        print("La base de datos 'DrelerBD' ya existe en SQL Server.")
    cursor_master.close()
    conn_master.close()

    # 2. Crear Tablas en DrelerBD
    dreler_conn_str = f"DRIVER={{{driver}}};SERVER={server};DATABASE=DrelerBD;Trusted_Connection=yes;TrustServerCertificate=yes"
    conn_sql = pyodbc.connect(dreler_conn_str, autocommit=True)
    cursor_sql = conn_sql.cursor()

    print("Creando esquema de tablas en DrelerBD...")
    ddl_scripts = [
        """
        IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'ulucu_camera_mapping')
        BEGIN
            CREATE TABLE dbo.ulucu_camera_mapping (
                device_sn NVARCHAR(100) PRIMARY KEY,
                ulucu_store_name NVARCHAR(255) NULL,
                sucursal NVARCHAR(100) NOT NULL,
                estado_dispositivo NVARCHAR(50) DEFAULT 'ONLINE',
                creado_en NVARCHAR(50) NOT NULL,
                actualizado_en NVARCHAR(50) NOT NULL
            );
        END
        """,
        """
        IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'ulucu_traffic_records')
        BEGIN
            CREATE TABLE dbo.ulucu_traffic_records (
                id INT IDENTITY(1,1) PRIMARY KEY,
                device_sn NVARCHAR(100) NULL,
                sucursal NVARCHAR(100) NOT NULL,
                fecha NVARCHAR(20) NOT NULL,
                hora INT NOT NULL DEFAULT 0,
                entradas INT NOT NULL DEFAULT 0,
                salidas INT NOT NULL DEFAULT 0,
                conteo_neto INT NOT NULL DEFAULT 0,
                hombres INT NOT NULL DEFAULT 0,
                mujeres INT NOT NULL DEFAULT 0,
                peatones_pasillo INT NOT NULL DEFAULT 0,
                sincronizado_en NVARCHAR(50) NOT NULL,
                CONSTRAINT UQ_ulucu_traffic UNIQUE (sucursal, fecha, hora, device_sn)
            );
        END
        ELSE
        BEGIN
            IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.ulucu_traffic_records') AND name = 'hombres')
                ALTER TABLE dbo.ulucu_traffic_records ADD hombres INT NOT NULL DEFAULT 0;
            IF NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.ulucu_traffic_records') AND name = 'mujeres')
                ALTER TABLE dbo.ulucu_traffic_records ADD mujeres INT NOT NULL DEFAULT 0;
        END
        """,
        """
        IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'ulucu_customer_logs')
        BEGIN
            CREATE TABLE dbo.ulucu_customer_logs (
                id INT IDENTITY(1,1) PRIMARY KEY,
                customer_id NVARCHAR(100) NOT NULL,
                device_sn NVARCHAR(100) NULL,
                sucursal NVARCHAR(100) NOT NULL,
                arrive_time NVARCHAR(50) NOT NULL,
                genero NVARCHAR(20) NULL,
                rango_edad NVARCHAR(50) NULL,
                tipo_miembro NVARCHAR(50) NULL,
                sincronizado_en NVARCHAR(50) NOT NULL,
                CONSTRAINT UQ_ulucu_customer UNIQUE (customer_id, arrive_time, device_sn)
            );
        END
        """,
        """
        IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'ulucu_sync_log')
        BEGIN
            CREATE TABLE dbo.ulucu_sync_log (
                id INT IDENTITY(1,1) PRIMARY KEY,
                tipo_sync NVARCHAR(50) NOT NULL DEFAULT 'AUTOPILOT_5MIN',
                fecha_inicio NVARCHAR(50) NOT NULL,
                fecha_fin NVARCHAR(50) NOT NULL,
                registros_procesados INT NOT NULL DEFAULT 0,
                estado NVARCHAR(50) NOT NULL DEFAULT 'EXITOSO',
                detalle_error NVARCHAR(MAX) NULL,
                ejecutado_en NVARCHAR(50) NOT NULL
            );
        END
        """
    ]
    for ddl in ddl_scripts:
        cursor_sql.execute(ddl)

    print("Tablas creadas/verificadas en DrelerBD.")

    # 3. Migrar registros de SQLite (wally_agent.sqlite) a SQL Server (DrelerBD)
    sq_path = sqlite_path()
    if sq_path.exists():
        print(f"Leyendo datos desde SQLite ({sq_path})...")
        conn_lite = sqlite3.connect(sq_path)
        conn_lite.row_factory = sqlite3.Row
        cursor_lite = conn_lite.cursor()

        # Migrar ulucu_camera_mapping
        try:
            mappings = cursor_lite.execute("SELECT * FROM ulucu_camera_mapping").fetchall()
            for m in mappings:
                keys = m.keys()
                dev_sn = m['device_sn']
                st_name = m['ulucu_store_name'] if 'ulucu_store_name' in keys else dev_sn
                suc = m['sucursal']
                est = m['estado_dispositivo'] if 'estado_dispositivo' in keys else 'ONLINE'
                cr = m['creado_en'] if 'creado_en' in keys else '2026-09-11'
                ac = m['actualizado_en'] if 'actualizado_en' in keys else '2026-09-11'
                cursor_sql.execute("""
                    IF NOT EXISTS (SELECT 1 FROM dbo.ulucu_camera_mapping WHERE device_sn = ?)
                    INSERT INTO dbo.ulucu_camera_mapping (device_sn, ulucu_store_name, sucursal, estado_dispositivo, creado_en, actualizado_en)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (dev_sn, dev_sn, st_name, suc, est, cr, ac))
            print(f"Migrados {len(mappings)} registros de mapeo de cámaras.")
        except Exception as e:
            print(f"Info mapeos: {e}")

        # Migrar ulucu_traffic_records
        try:
            records = cursor_lite.execute("SELECT * FROM ulucu_traffic_records").fetchall()
            migrated_records = 0
            for r in records:
                keys = r.keys()
                dev_sn = r['device_sn'] if 'device_sn' in keys else 'MAIN_CAM'
                suc = r['sucursal']
                fec = r['fecha']
                hor = r['hora']
                ent = r['entradas']
                sal = r['salidas']
                net = r['conteo_neto'] if 'conteo_neto' in keys else (ent - sal)
                peat = r['peatones_pasillo'] if 'peatones_pasillo' in keys else 0
                sinc = r['sincronizado_en'] if 'sincronizado_en' in keys else '2026-09-11'

                try:
                    cursor_sql.execute("""
                        IF NOT EXISTS (SELECT 1 FROM dbo.ulucu_traffic_records WHERE sucursal = ? AND fecha = ? AND hora = ? AND ISNULL(device_sn, '') = ISNULL(?, ''))
                        INSERT INTO dbo.ulucu_traffic_records (device_sn, sucursal, fecha, hora, entradas, salidas, conteo_neto, peatones_pasillo, sincronizado_en)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        suc, fec, hor, dev_sn,
                        dev_sn, suc, fec, hor, ent, sal, net, peat, sinc
                    ))
                    migrated_records += 1
                except Exception as ex_item:
                    pass
            print(f"Migrados {migrated_records} registros de tráfico.")
        except Exception as e:
            print(f"Info registros tráfico: {e}")

        # Migrar ulucu_sync_log
        try:
            logs = cursor_lite.execute("SELECT * FROM ulucu_sync_log").fetchall()
            for l in logs:
                keys = l.keys()
                t_sync = l['tipo_sync'] if 'tipo_sync' in keys else 'AUTOPILOT_5MIN'
                f_ini = l['fecha_inicio'] if 'fecha_inicio' in keys else '2026-09-11'
                f_fin = l['fecha_fin'] if 'fecha_fin' in keys else '2026-09-11'
                proc = l['registros_procesados'] if 'registros_procesados' in keys else 0
                est = l['estado'] if 'estado' in keys else 'EXITOSO'
                err = l['detalle_error'] if 'detalle_error' in keys else None
                ejec = l['ejecutado_en'] if 'ejecutado_en' in keys else '2026-09-11'

                cursor_sql.execute("""
                    INSERT INTO dbo.ulucu_sync_log (tipo_sync, fecha_inicio, fecha_fin, registros_procesados, estado, detalle_error, ejecutado_en)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (t_sync, f_ini, f_fin, proc, est, err, ejec))
            print(f"Migrados {len(logs)} registros de log de sincronización.")
        except Exception as e:
            print(f"Info sync logs: {e}")

        conn_lite.close()

    cursor_sql.close()
    conn_sql.close()
    print("Setup y migración a DrelerBD en SQL Server completados con éxito.")

if __name__ == "__main__":
    setup_dreler_db()
