from __future__ import annotations

import base64
import hashlib
import logging
import math
import time
from typing import Any, Dict, List, Optional
import requests

from services.env import env_value

logger = logging.getLogger(__name__)

DEFAULT_ULUCU_BASE_URL = "https://open-api.apac-ulucu.com"
# Código fijo oficial de Ulucu para el endpoint face/customer_list
CUSTOMER_LIST_PATH = "/h/KeOaP/face/customer_list"
VISIBLE_STORES_PATH = "/h/LpGAe/auth/visible_stores"
BOUND_DEVICES_PATH = "/h/42dmf/v1/device/bound_list"


def generate_ulucu_auth_header(app_id: str, app_secret: str, uri: str, get_params_str: str = "") -> str:
    """
    Genera el encabezado Authorization de ULUCU firmado exactamente sobre la misma
    cadena de parámetros GET URL-encoded que se envía en la petición HTTPS:
    base64_encode(appid + ":" + md5(secret + appid + uri + GET_parameter_string))
    """
    raw_signature_str = f"{app_secret}{app_id}{uri}{get_params_str}"
    md5_hash = hashlib.md5(raw_signature_str.encode("utf-8")).hexdigest().lower()
    combined_str = f"{app_id}:{md5_hash}"
    b64_encoded = base64.b64encode(combined_str.encode("utf-8")).decode("utf-8")
    return f"Basic {b64_encoded}"


class ULUCUClient:
    """
    Cliente oficial revisado para la API de ULUCU Open Platform.
    Utiliza las rutas de endpoint fijas (/h/KeOaP/face/customer_list), validación de error code != 0,
    reintento automático en error 701006 (token inválido) y paginación completa.
    """

    def __init__(
        self,
        app_id: Optional[str] = None,
        app_secret: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 15,
        max_retries: int = 3,
    ):
        self.app_id = (app_id or env_value("ULUCU_APP_ID", "")).strip()
        self.app_secret = (app_secret or env_value("ULUCU_APP_SECRET", "")).strip()
        
        base = (base_url or env_value("ULUCU_BASE_URL", DEFAULT_ULUCU_BASE_URL)).strip()
        if base.startswith("http://"):
            base = "https://" + base[7:]
        elif not base.startswith("https://"):
            base = "https://" + base

        self.base_url = base.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries

    @property
    def is_configured(self) -> bool:
        return bool(self.app_id and self.app_secret)

    def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Ejecuta la petición HTTPS inyectando la firma Authorization.
        Valida que res_json['code'] == 0. Reintenta hasta max_retries solo ante errores
        de red, 5xx o token inválido (701006). Errores 403 o 101 fallan de inmediato.
        """
        if not self.is_configured:
            raise ValueError("Credenciales de ULUCU (ULUCU_APP_ID y ULUCU_APP_SECRET) no configuradas.")

        params = dict(params or {})
        if "av" not in params:
            params["av"] = 1

        uri = path if path.startswith("/") else f"/{path}"
        url = f"{self.base_url}{uri}"

        # Armar la cadena de parámetros GET URL-encoded en orden exacto
        ordered_params = sorted(params.items(), key=lambda x: x[0])
        from urllib.parse import urlencode
        get_params_str = urlencode(ordered_params)

        auth_header = generate_ulucu_auth_header(
            app_id=self.app_id,
            app_secret=self.app_secret,
            uri=uri,
            get_params_str=get_params_str,
        )

        headers = {
            "Authorization": auth_header,
            "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
            "Accept": "application/json",
            "User-Agent": "Wally4-ULUCU-Client/1.0",
        }

        full_url = f"{url}?{get_params_str}"
        
        for attempt in range(1, self.max_retries + 1):
            try:
                logger.info(f"Petición ULUCU {method} {full_url} (Intento {attempt}/{self.max_retries})")
                response = requests.request(
                    method=method.upper(),
                    url=full_url,
                    headers=headers,
                    timeout=self.timeout,
                )
                
                # Errores 403 o 101 fallan de inmediato sin reintentar
                if response.status_code in (401, 403):
                    raise PermissionError(f"HTTP {response.status_code} Forbidden/Unauthorized al consultar ULUCU.")
                
                response.raise_for_status()
                res_json = response.json()

                if not isinstance(res_json, dict):
                    raise ValueError(f"Respuesta inválida de ULUCU: {res_json}")

                code = res_json.get("code", -1)
                
                # Si el código de negocio es 0, la respuesta es exitosa
                if code == 0:
                    return res_json

                # Código 701006: Token inválido / expirado (reintentar)
                if code == 701006:
                    if attempt < self.max_retries:
                        logger.warning(f"Error ULUCU 701006 (Token inválido). Reintentando ({attempt}/{self.max_retries})...")
                        time.sleep(1)
                        continue
                    else:
                        raise PermissionError(f"ULUCU Error 701006: Token inválido tras {self.max_retries} intentos.")

                # Cualquier otro code != 0 (ej. 101 request uri err, 305003 device not exist) es error de negocio
                msg = res_json.get("msg") or res_json.get("message") or "Error de la API de Ulucu"
                raise RuntimeError(f"ULUCU API Error code {code}: {msg}")

            except requests.RequestException as e:
                status = getattr(e.response, "status_code", None)
                if status and status < 500 and status not in (401, 403):
                    raise
                if attempt == self.max_retries:
                    logger.error(f"Fallo final de red consultando ULUCU tras {attempt} intentos: {e}")
                    raise
                logger.warning(f"Fallo temporal de red en ULUCU ({e}). Reintentando ({attempt}/{self.max_retries})...")
                time.sleep(1)

        raise RuntimeError("No se pudo completar la petición a ULUCU.")

    def get_customer_list_page(
        self,
        start_arrive_time: str,
        end_arrive_time: str,
        store_ids: Optional[str] = None,
        devices: Optional[str] = None,
        page: int = 1,
        limit: int = 1000,
    ) -> Dict[str, Any]:
        """
        Consulta una página específica del endpoint /h/KeOaP/face/customer_list.
        """
        params = {
            "av": 1,
            "start_arrive_time": start_arrive_time,
            "end_arrive_time": end_arrive_time,
            "page": page,
            "limit": limit,
        }
        if store_ids:
            params["store_ids"] = store_ids
        if devices:
            params["devices"] = devices

        return self._request("GET", CUSTOMER_LIST_PATH, params=params)

    def get_all_customer_list(
        self,
        start_arrive_time: str,
        end_arrive_time: str,
        store_ids: Optional[str] = None,
        devices: Optional[str] = None,
        limit: int = 1000,
    ) -> List[Dict[str, Any]]:
        """
        Recorre TODAS las páginas de la API calculando page_limit = ceil(count / limit)
        y elimina duplicados por el ID único de detección ('id').
        """
        first_resp = self.get_customer_list_page(
            start_arrive_time=start_arrive_time,
            end_arrive_time=end_arrive_time,
            store_ids=store_ids,
            devices=devices,
            page=1,
            limit=limit,
        )

        data_obj = first_resp.get("data", {})
        total_count = 0
        all_records = []
        seen_ids = set()

        if isinstance(data_obj, dict):
            try:
                total_count = int(data_obj.get("count", 0))
            except (ValueError, TypeError):
                total_count = 0

            page_items = data_obj.get("data", [])
            if isinstance(page_items, list):
                for item in page_items:
                    if isinstance(item, dict):
                        rec_id = item.get("id")
                        if rec_id and rec_id in seen_ids:
                            continue
                        if rec_id:
                            seen_ids.add(rec_id)
                        all_records.append(item)

        total_pages = math.ceil(total_count / limit) if total_count > 0 and limit > 0 else 1

        for p in range(2, total_pages + 1):
            next_resp = self.get_customer_list_page(
                start_arrive_time=start_arrive_time,
                end_arrive_time=end_arrive_time,
                store_ids=store_ids,
                devices=devices,
                page=p,
                limit=limit,
            )
            next_data_obj = next_resp.get("data", {})
            if isinstance(next_data_obj, dict):
                page_items = next_data_obj.get("data", [])
                if isinstance(page_items, list):
                    for item in page_items:
                        if isinstance(item, dict):
                            rec_id = item.get("id")
                            if rec_id and rec_id in seen_ids:
                                continue
                            if rec_id:
                                seen_ids.add(rec_id)
                            all_records.append(item)

        return all_records

    def get_customer_flow_record(
        self,
        start_time: str,
        end_time: str,
        device_sn: Optional[str] = None,
        **extra_params,
    ) -> Dict[str, Any]:
        """
        Método wrapper oficial que consulta la lista de flujo de personas de ULUCU.
        """
        start_date = start_time.split()[0] if " " in start_time else start_time
        end_date = end_time.split()[0] if " " in end_time else end_time
        records = self.get_all_customer_list(start_arrive_time=start_date, end_arrive_time=end_date, **extra_params)
        return {"code": 0, "msg": "succ", "data": {"count": len(records), "data": records}}

    def get_bound_cameras(self) -> Dict[str, Any]:
        """
        Obtiene la lista de cámaras físicas vinculadas a la cuenta.
        Endpoint oficial: /h/42dmf/v1/device/bound_list
        """
        return self._request("GET", BOUND_DEVICES_PATH, params={"av": 1})
