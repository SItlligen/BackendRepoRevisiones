# app/routers/veeam_fast.py
from __future__ import annotations
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, Query, HTTPException
from sqlmodel import Session

from ..deps import get_veeam
from ..services.veeam_client import VeeamClient, request_json
from ..services.veeam_normalize import normalize_job

from ..security import get_current_user, permitted_server_ids
from ..database import get_session
from ..models import User

router = APIRouter(prefix="/veeam/fast", tags=["veeam: fast"])

def _cap(n: Optional[int], lo: int, hi: int, default_: int) -> int:
    try:
        if n is None:
            return default_
        return max(lo, min(hi, int(n)))
    except Exception:
        return default_

@router.get("/ping")
async def fast_ping() -> Dict[str, Any]:
    return {"ok": True}

@router.get("/jobs/last-stats")
async def jobs_last_stats(
    days: int = Query(365, ge=1, le=365, description="Ventana de días hacia atrás"),
    session_limit: Optional[int] = Query(None, ge=50, le=2000, description="Máximo de sesiones a muestrear"),
    limit: Optional[int] = Query(None, ge=1, le=20000, description="Alias legacy de session_limit"),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    sess_lim = _cap(limit if limit is not None else session_limit, 50, 2000, 800)
    try:
        return await veeam.job_last_stats(days=days, session_limit=sess_lim)
    except Exception as e:
        # MUY IMPORTANTE: que no quede como "Network error" en Axios (status undefined)
        raise HTTPException(status_code=502, detail=f"fast/jobs/last-stats failed: {type(e).__name__}: {e}")

@router.get("/jobs")
async def jobs_fast(
    days: int = Query(365, ge=1, le=365, description="Ventana de días hacia atrás"),
    session_limit: Optional[int] = Query(None, ge=50, le=2000, description="Máximo de sesiones a muestrear"),
    limit: Optional[int] = Query(None, ge=1, le=20000, description="Alias legacy de session_limit"),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    sess_lim = _cap(limit if limit is not None else session_limit, 50, 2000, 400)
    try:
        return await veeam.list_jobs_fast(days=days, session_limit=sess_lim)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"fast/jobs failed: {type(e).__name__}: {e}")

@router.get("/activity-by-user")
async def activity_by_user(
    days: int = Query(180, ge=1, le=365, description="Ventana de días hacia atrás"),
    session_limit: Optional[int] = Query(None, ge=50, le=2000, description="Máximo de sesiones a muestrear"),
    limit: Optional[int] = Query(None, ge=1, le=20000, description="Alias legacy de session_limit"),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    sess_lim = _cap(limit if limit is not None else session_limit, 50, 2000, 600)
    try:
        return await veeam.activity_by_user(days=days, session_limit=sess_lim)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"fast/activity-by-user failed: {type(e).__name__}: {e}")

@router.get("/jobs/direct", summary="Lista directa de jobs desde el VBR (normalizada)")
async def jobs_direct(
    server_id: int = Query(..., description="ID del servidor Veeam"),
    limit: int = Query(100, ge=1, le=1000),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    if not user.is_admin:
        allowed = set(permitted_server_ids(user, session))
        if server_id not in allowed:
            raise HTTPException(status_code=404, detail="Not Found")
    try:
        data = await request_json(server_id, "GET", "/api/v1/jobs", params={"limit": limit})
        items = data if isinstance(data, list) else []

        if not items:
            alt = await request_json(server_id, "GET", "/api/v1/jobs/states", params={"limit": limit})
            if isinstance(alt, dict):
                for k in ("data", "results", "items", "value", "list", "records"):
                    v = alt.get(k)
                    if isinstance(v, list):
                        items = v
                        break
            elif isinstance(alt, list):
                items = alt

        out = [normalize_job(j) for j in items if isinstance(j, dict)]
        return out[:limit]
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"fast/jobs/direct failed: {type(e).__name__}: {e}")
