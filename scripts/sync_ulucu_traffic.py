from __future__ import annotations

import argparse
import logging
from logging.handlers import RotatingFileHandler
import sys
from datetime import date, timedelta
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from services.env import load_app_env
from services.local_store import init_store
from services.paths import LOGS_DIR, ensure_dirs
from services.traffic_service import log_sync_execution, sync_traffic_data


def configure_logging() -> logging.Logger:
    ensure_dirs()
    logger = logging.getLogger("wally.ulucu_sync")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = RotatingFileHandler(
            LOGS_DIR / "ulucu_sync.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    return logger


def main() -> int:
    parser = argparse.ArgumentParser(description="Sincroniza tráfico de cámaras ULUCU para Wally4.")
    parser.add_argument("--days-back", type=int, default=3, help="Cantidad de días previos a incluir además de hoy (default: 3).")
    args = parser.parse_args()

    load_app_env()
    init_store()
    logger = configure_logging()

    today = date.today()
    start_day = today - timedelta(days=max(0, args.days_back))
    start_str = start_day.strftime("%Y-%m-%d")
    end_str = today.strftime("%Y-%m-%d")

    logger.info("Iniciando sincronización programada ULUCU [%s -> %s]", start_str, end_str)
    try:
        res = sync_traffic_data(start_str, end_str)
        success = bool(res.get("success"))
        total = int(res.get("total_records", 0) or 0)
        message = str(res.get("message", ""))
        log_sync_execution(
            tipo_sync="TASK_30MIN",
            fecha_inicio=start_str,
            fecha_fin=end_str,
            registros_procesados=total,
            estado="EXITOSO" if success else "CON_ADVERTENCIA",
            detalle_error=message,
        )
        logger.info("Resultado sincronización ULUCU: success=%s records=%d msg=%s", success, total, message)
        return 0 if success else 1
    except Exception as exc:
        logger.exception("Error fatal en sincronización programada ULUCU: %s", exc)
        try:
            log_sync_execution(
                tipo_sync="TASK_30MIN",
                fecha_inicio=start_str,
                fecha_fin=end_str,
                registros_procesados=0,
                estado="ERROR",
                detalle_error=str(exc),
            )
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
