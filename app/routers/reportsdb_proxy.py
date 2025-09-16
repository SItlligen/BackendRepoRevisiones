# app/routers/reportsdb_proxy.py
from __future__ import annotations
from typing import Any, Dict, List, Optional
import json
import httpx

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

from ..config import settings
from ..security import get_current_user, permitted_server_ids
from ..database import get_session
from ..models import User
from ..services.veeam_helpers import extract_client_code

router = APIRouter(prefix="/reportsdb", tags=["reports: proxy"])


def _norm_codes(value) -> List[str]:
    """Acepta list | str JSON | None → lista normalizada en minúsculas."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(x).lower() for x in value]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(x).lower() for x in parsed]
        except Exception:
            pass
        return [value.lower()]
    return []


def _require_reports_base() -> str:
    base = (getattr(settings, "reportsdb_base_url", "") or "").strip()
    if not base:
        raise HTTPException(
            status_code=500,
            detail="Config faltante: setea REPORTSDB_BASE_URL en backend/.env",
        )
    return base.rstrip("/")


@router.get("/reports")
async def list_reports_proxy(
    limit: int = Query(50, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    server_id: Optional[int] = Query(
        default=None,
        description="ID de servidor a filtrar; si lo envía un no-admin y no lo tiene asignado → 403",
    ),
    code: Optional[str] = Query(
        default=None,
        description="Filtro por código (c20, c15, ...) — solo aplica para admin",
    ),
    current: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """
    Proxy a FastApi_main /reports con filtrado por código (c20, c15...).
    Además:
      - Si viene 'server_id':
          * admin → permitido
          * no-admin → debe estar dentro de sus servidores permitidos, si no 403.
      - Si el origen acepta server_id, se lo pasamos en la URL (best-effort).
      - 'code' es un filtro EXCLUSIVO para admin, aplicado en el proxy.
    """
    # --- Enforcement por servidor (si se envía) ---
    if server_id is not None and not bool(current.is_admin):
        allowed = set(permitted_server_ids(current, session))
        if server_id not in allowed:
            raise HTTPException(status_code=403, detail="Servidor no permitido")

    base = _require_reports_base()

    # Passthrough de server_id si viene (por si el origen lo soporta)
    q = f"limit={limit}&offset={offset}"
    if server_id is not None:
        q += f"&server_id={server_id}"
    url = f"{base}/reports?{q}"

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(url)
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="FastApi_main no disponible")

    if r.status_code != 200:
        raise HTTPException(status_code=502, detail="FastApi_main no disponible")

    data = r.json()

    # --- Filtrado por código de cliente ---
    codes = _norm_codes(getattr(current, "client_codes", None))
    is_admin = bool(getattr(current, "is_admin", False))  # NO usar '*' como admin

    # Admin con 'code' → filtrar por ese code explícito
    if is_admin and isinstance(code, str) and code.strip():
        want = code.strip().lower()
        out: List[Dict[str, Any]] = []
        for it in (data if isinstance(data, list) else []):
            name = (it.get("backup_job") or it.get("name") or "").strip()
            found = (extract_client_code(name) or "").lower()
            if found == want:
                out.append(it)
        return out

    # No-admin → filtrar por sus códigos (ignorando '*')
    if not is_admin:
        allowed_codes = {c for c in codes if c != "*"}
        if not allowed_codes:
            return []  # sin códigos válidos => sin resultados
        out: List[Dict[str, Any]] = []
        for it in (data if isinstance(data, list) else []):
            name = (it.get("backup_job") or it.get("name") or "").strip()
            found = (extract_client_code(name) or "").lower()
            if found in allowed_codes:
                out.append(it)
        return out

    # Admin sin 'code' → sin filtro adicional
    return data


@router.get("/reports/{report_id}")
async def get_report_proxy(
    report_id: str,
    server_id: Optional[int] = Query(
        default=None,
        description="Opcional; si lo envía un no-admin y no lo tiene asignado → 403",
    ),
    code: Optional[str] = Query(
        default=None,
        description="Filtro por código (c20, c15, ...) — solo aplica para admin",
    ),
    current: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """
    Proxy a FastApi_main /reports/{id} con validación:
      - Si viene 'server_id' y no es admin, debe ser uno permitido por el usuario.
      - Para admin, si viene 'code', el detalle debe corresponder a ese code.
      - Para no-admin, validación por 'backup_job' en el detalle contra códigos del usuario.
    """
    if server_id is not None and not bool(current.is_admin):
        allowed = set(permitted_server_ids(current, session))
        if server_id not in allowed:
            raise HTTPException(status_code=403, detail="Servidor no permitido")

    base = _require_reports_base()
    # Best-effort: pasamos server_id si viene
    url = f"{base}/reports/{report_id}"
    if server_id is not None:
        url = f"{url}?server_id={server_id}"

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(url)
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="FastApi_main no disponible")

    if r.status_code == 404:
        raise HTTPException(status_code=404, detail="Reporte no existe")
    if r.status_code != 200:
        raise HTTPException(status_code=502, detail="FastApi_main no disponible")

    data = r.json()

    # Determinar code del detalle
    name = None
    if isinstance(data, dict):
        d = data.get("data") or {}
        name = d.get("backup_job") or data.get("backup_job") or d.get("name")
    found_code = (extract_client_code(name or "") or "").lower()

    # Admin con 'code' → debe coincidir
    if bool(getattr(current, "is_admin", False)) and isinstance(code, str) and code.strip():
        if found_code == code.strip().lower():
            return data
        raise HTTPException(status_code=404, detail="Reporte no coincide con el código solicitado")

    # No-admin → validar contra sus códigos (ignorando '*')
    codes = _norm_codes(getattr(current, "client_codes", None))
    if bool(getattr(current, "is_admin", False)):
        return data  # admin sin 'code' ve todo
    allowed_codes = {c for c in codes if c != "*"}
    if found_code and (found_code in allowed_codes):
        return data

    raise HTTPException(status_code=404, detail="Reporte no autorizado")
