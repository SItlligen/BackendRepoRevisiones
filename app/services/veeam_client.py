# app/services/veeam_client.py
from __future__ import annotations

from typing import Any, Mapping, Optional, Dict, Tuple
import os
import json
import asyncio
from pathlib import Path

import httpx

# ============================================================
#  Compat: intenta re-exportar VeeamClient real si existe
# ============================================================
try:
    # ruta normal
    from app.services.veeam import VeeamClient as _RealVeeamClient  # type: ignore
except Exception:
    try:
        # ruta relativa
        from .veeam import VeeamClient as _RealVeeamClient  # type: ignore
    except Exception:
        _RealVeeamClient = None  # type: ignore

if _RealVeeamClient is not None:
    VeeamClient = _RealVeeamClient  # type: ignore
else:
    class VeeamClient:  # type: ignore
        """Stub solo para que los imports no fallen si no tienes app/services/veeam.py."""
        def __init__(self, *a, **k):
            raise RuntimeError(
                "VeeamClient no está disponible (falta app/services/veeam.py). "
                "Este stub existe solo para compatibilidad de import."
            )

# ============================================================
#  Config / settings
# ============================================================
try:
    from app.config import settings  # ejecución normal
except Exception:
    from ..config import settings  # type: ignore

try:
    from app.services.crypto import try_decrypt_secret
except Exception:
    from ..services.crypto import try_decrypt_secret  # type: ignore

try:
    from app.database import session_scope
    from app.models import Server
except Exception:
    from ..database import session_scope  # type: ignore
    from ..models import Server  # type: ignore

try:
    from app.services.veeam_helpers import parse_bool  # robust boolean parsing
except Exception:
    from .veeam_helpers import parse_bool  # type: ignore

__all__ = ["request", "request_json", "VeeamClient"]

# ============================================================
#  Mem-cache de tokens y locks
# ============================================================
# clave: (base_url, username)  -> token
_MEM_TOKENS: Dict[Tuple[str, str], str] = {}
# locks por (base_url, username) para evitar logins simultáneos
_MEM_LOCKS: Dict[Tuple[str, str], asyncio.Lock] = {}

# ============================================================
#  Utilidades
# ============================================================
def _api_version() -> str:
    """x-api-version a usar con Veeam REST API."""
    return (
        getattr(settings, "veeam_api_version", None)
        or os.getenv("VEEAM_API_VERSION")
        or "1.2-rev1"
    )

def _load_token_cache_file() -> Optional[str]:
    """
    Si tienes un token persistido en disco para pruebas/demos,
    intenta leerlo de estos lugares.
    """
    for p in [
        Path(__file__).resolve().parents[1] / "token_cache.json",
        Path(__file__).resolve().parents[1] / "token_cache" / "token_cache.json",
        Path(__file__).resolve().parents[2] / "app" / "token_cache.json",
    ]:
        if p.is_file():
            try:
                data = json.load(p.open("r", encoding="utf-8"))
                return (
                    data.get("access_token")
                    or data.get("token")
                    or data.get("accessToken")
                )
            except Exception:
                pass
    return None

# -------------------- helpers Server/env --------------------
def _get_server_row(server_id: Optional[int]) -> Optional[Server]:
    if server_id is None:
        return None
    try:
        with session_scope() as s:
            return s.get(Server, server_id)
    except Exception:
        return None

def _resolve_from_row(row: Optional[Server]) -> Tuple[Optional[str], Optional[bool], Optional[str], Optional[str], Optional[str]]:
    """
    Extrae de la fila Server:
      - base_url
      - verify_tls
      - username
      - password (desencriptado)
      - token (si existe en el modelo)
    """
    if not row:
        return None, None, None, None, None

    base_url = (getattr(row, "base_url", None) or "").strip() or None
    verify_tls = bool(getattr(row, "verify_tls", False))

    username = (getattr(row, "username", None) or "").strip() or None
    raw_pwd  = getattr(row, "password", None)
    password = try_decrypt_secret(raw_pwd) if raw_pwd else None

    token = None
    for k in ("api_token", "token", "bearer_token", "access_token"):
        if hasattr(row, k) and getattr(row, k):
            token = str(getattr(row, k)).strip()
            break

    return base_url, verify_tls, username, password, token

def _resolve_from_env() -> Tuple[Optional[str], bool, Optional[str], Optional[str], Optional[str]]:
    """
    Fallbacks desde settings/.env
    """
    base_url = (
        getattr(settings, "veeam_base_url", None)
        or os.getenv("VEEAM_BASE_URL")
        or ""
    ).strip() or None

    verify_tls_env = getattr(settings, "veeam_verify_tls", None)
    if verify_tls_env is None:
        verify_tls = parse_bool(os.getenv("VEEAM_VERIFY_TLS", "true"))
    else:
        verify_tls = bool(verify_tls_env)

    username = (
        getattr(settings, "veeam_username", None)
        or os.getenv("VEEAM_USERNAME")
        or ""
    ).strip() or None
    password = (
        getattr(settings, "veeam_password", None)
        or os.getenv("VEEAM_PASSWORD")
        or ""
    ).strip() or None

    token = (
        getattr(settings, "veeam_access_token", None)
        or os.getenv("VEEAM_ACCESS_TOKEN")
        or os.getenv("VEEAM_TOKEN")
        or os.getenv("VEEAM_BEARER_TOKEN")
        or _load_token_cache_file()
        or ""
    ).strip() or None

    return base_url, verify_tls, username, password, token

async def _login_password_grant(base_url: str, username: str, password: str, verify_tls: bool) -> str:
    """
    OAuth2 Password Grant de Veeam.
    """
    url = base_url.rstrip("/") + "/api/oauth2/token"
    data = {"grant_type": "password", "username": username, "password": password, "scope": "*"}
    headers = {
        "Accept": "application/json",
        "x-api-version": _api_version(),
        "Content-Type": "application/x-www-form-urlencoded",
    }
    timeout = float(os.getenv("VEEAM_TIMEOUT", getattr(settings, "veeam_timeout", 120)))
    async with httpx.AsyncClient(timeout=timeout, verify=verify_tls) as client:
        r = await client.post(url, data=data, headers=headers)
        r.raise_for_status()
        j = r.json()
        tok = j.get("access_token")
        if not tok:
            raise RuntimeError("Veeam OAuth no devolvió access_token")
        return str(tok)

async def _resolve_base_token_verify(server_id: Optional[int]) -> Tuple[str, Optional[str], bool, Optional[str], Optional[str]]:
    """
    Determina:
      - base_url
      - token (si ya hay uno)
      - verify_tls
      - username/password (si existen) para poder refrescar si hace falta
    """
    row = _get_server_row(server_id)
    base_row, verify_row, user_row, pass_row, token_row = _resolve_from_row(row)
    base_env, verify_env, user_env, pass_env, token_env = _resolve_from_env()

    base_url  = base_row or base_env
    if not base_url:
        raise RuntimeError("VEEAM_BASE_URL no configurado (ni en Server ni en .env).")

    verify_tls = verify_row if verify_row is not None else verify_env
    token      = token_row or token_env
    username   = user_row or user_env
    password   = pass_row or pass_env

    # Primer login si no hay token pero sí credenciales
    if not token and username and password:
        key = (base_url, username)
        lock = _MEM_LOCKS.setdefault(key, asyncio.Lock())
        async with lock:
            token = _MEM_TOKENS.get(key)
            if not token:
                token = await _login_password_grant(base_url, username, password, verify_tls)
                _MEM_TOKENS[key] = token

    # Merge con token cacheado si existe
    if username:
        cached = _MEM_TOKENS.get((base_url, username))
        if cached:
            token = cached

    return base_url, token, bool(verify_tls), username, password

# ============================================================
#  HTTP helpers (con reintento ante 401)
# ============================================================
async def _do_request(
    *,
    base_url: str,
    token: Optional[str],
    verify_ssl: bool,
    method: str,
    path: str,
    params: Optional[Mapping[str, Any]],
    json: Any,
    headers: Optional[Mapping[str, str]],
    timeout: float,
) -> httpx.Response:
    url = base_url.rstrip("/") + "/" + path.lstrip("/")
    final_headers: Dict[str, str] = {
        "Accept": "application/json",
        "x-api-version": _api_version(),
    }
    if token:
        final_headers["Authorization"] = f"Bearer {token}"
    if headers:
        final_headers.update({k: str(v) for k, v in headers.items()})

    tout = float(os.getenv("VEEAM_TIMEOUT", timeout))
    async with httpx.AsyncClient(timeout=tout, verify=verify_ssl) as client:
        resp = await client.request(
            method.upper(), url, params=params, json=json, headers=final_headers
        )
        resp.raise_for_status()
        return resp

async def request(
    server_id: Optional[int],
    method: str,
    path: str,
    *,
    params: Optional[Mapping[str, Any]] = None,
    json: Any = None,
    headers: Optional[Mapping[str, str]] = None,
    timeout: float = 30.0,
) -> httpx.Response:
    """
    Hace la request a la API de Veeam. Si recibe 401, intenta refrescar el token
    (si hay credenciales) y reintenta **una sola vez** de forma automática.
    """
    base_url, token, verify_ssl, username, password = await _resolve_base_token_verify(server_id)

    # 1) Primer intento con el token disponible (o sin token si no hay)
    try:
        return await _do_request(
            base_url=base_url,
            token=token,
            verify_ssl=verify_ssl,
            method=method,
            path=path,
            params=params,
            json=json,
            headers=headers,
            timeout=timeout,
        )
    except httpx.HTTPStatusError as e:
        # Si no es 401, propagamos
        if e.response is None or e.response.status_code != 401:
            raise

        # 401: intentamos refrescar solo si tenemos credenciales
        if not (username and password):
            # No hay con qué refrescar → devolvemos el mismo error 401 (clarito)
            raise RuntimeError(
                f"Veeam API 401 (sin credenciales para refrescar) en {e.request.method} {e.request.url}: {e.response.text}"
            ) from e

        # 2) Intento de refresh bajo lock por (base_url, username)
        key = (base_url, username)
        lock = _MEM_LOCKS.setdefault(key, asyncio.Lock())
        async with lock:
            # doble verificación: quizá otro request ya refrescó
            fresh = _MEM_TOKENS.get(key)
            if not fresh:
                fresh = await _login_password_grant(base_url, username, password, verify_ssl)
                _MEM_TOKENS[key] = fresh

        # 3) Reintento con token renovado
        try:
            return await _do_request(
                base_url=base_url,
                token=fresh,
                verify_ssl=verify_ssl,
                method=method,
                path=path,
                params=params,
                json=json,
                headers=headers,
                timeout=timeout,
            )
        except httpx.HTTPStatusError as e2:
            # Si vuelve a fallar, limpiamos el caché y devolvemos error detallado
            try:
                _MEM_TOKENS.pop(key, None)
            finally:
                pass
            raise RuntimeError(
                f"Veeam API {e2.response.status_code} tras refresh en {e2.request.method} {e2.request.url}: {e2.response.text}"
            ) from e2

async def request_json(
    server_id: Optional[int],
    method: str,
    path: str,
    *,
    params: Optional[Mapping[str, Any]] = None,
    json: Any = None,
    headers: Optional[Mapping[str, str]] = None,
    timeout: float = 30.0,
):
    """
    Igual que request(), pero devolviendo JSON si el Content-Type es JSON.
    """
    try:
        resp = await request(
            server_id, method, path,
            params=params, json=json, headers=headers, timeout=timeout
        )
    except httpx.HTTPStatusError as e:
        # Por si llega aquí algún HTTPStatusError sin envolver
        raise RuntimeError(
            f"Veeam API {e.response.status_code} en {e.request.method} {e.request.url}: {e.response.text}"
        ) from e

    ct = (resp.headers.get("content-type") or "").lower()
    return resp.json() if "json" in ct else resp.text
