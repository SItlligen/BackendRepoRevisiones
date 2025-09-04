# app/routers/veeam_jobs.py
from __future__ import annotations
from typing import Optional
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Depends

from ..deps import get_veeam  # NO requerimos get_current_user aquí
from ..services.veeam_client import VeeamClient
from ..services.veeam_helpers import as_dt

router = APIRouter(prefix="/veeam", tags=["veeam"])

# ----------------------------
# HEALTH / SERVER INFO
# ----------------------------
@router.get("/health")
async def health(cli: VeeamClient = Depends(get_veeam)):
    st = await cli.server_time()
    return {"ok": True, "serverTime": st}

@router.get("/server-time")
async def server_time(cli: VeeamClient = Depends(get_veeam)):
    return await cli.server_time()

# ----------------------------
# JOBS: SEARCH / LIST / ACTIVITY
# ----------------------------
@router.get("/jobs/search")
async def jobs_search(
    q: str = Query("", description="Texto a buscar en el nombre del job"),
    limit: int = Query(100, ge=1, le=5000),
    cli: VeeamClient = Depends(get_veeam),
):
    out = await cli.search_jobs(q, limit=min(5000, limit))
    # Deduplicar por id
    seen, dedup = set(), []
    for p in out:
        pid = p.get("id")
        if not pid or pid in seen:
            continue
        seen.add(pid)
        dedup.append(p)
    return dedup[:limit]

@router.get("/jobs")
async def list_jobs(
    limit: int = Query(200, ge=1, le=2000),
    recent_only: bool = Query(False, description="Si true, usa sesiones recientes"),
    days: int = Query(30, ge=1, le=365),
    cli: VeeamClient = Depends(get_veeam),
):
    if recent_only:
        return await cli.list_jobs_from_recent_sessions(days=days, limit=limit)
    raw = await cli.list_jobs(limit=limit)
    return [cli.normalize_job(j) for j in raw]

@router.get("/jobs/activity")
async def jobs_activity(
    job_name: str = Query("", description="Nombre contiene (p.ej. 'Backup')"),
    days: int = Query(7, ge=1, le=365),
    run_by: Optional[str] = Query(None, description="Filtra por usuario/initiator (contenga)"),
    limit: int = Query(500, ge=1, le=5000),
    data_only: bool = Query(True, description="Solo sesiones con datos"),
    min_gb: float = Query(0.01, ge=0.0, description="Umbral mínimo de GB"),
    types: Optional[str] = Query(None, description="CSV de tipos exactos (lowercase), ej: 'backup,replicajob'"),
    cli: VeeamClient = Depends(get_veeam),
):
    """
    Actividad de jobs cuyo nombre contiene 'job_name'. Si data_only=True, solo devuelve sesiones con GB>min_gb.
    """
    # Usamos tu método optimizado que hidrata/infiere:
    sessions = await cli.list_activity(job_name_contains=job_name, days=days, run_by=run_by, limit=limit*3)
    if data_only or types or min_gb > 0.0:
        # Filtro data-moving:
        want_types = {t.strip().lower() for t in (types or "").split(",") if t.strip()} or None
        filtered = []
        for s in sessions:
            jn = (s.get("job_name") or s.get("name") or "").strip()
            stype = (s.get("type") or s.get("sessionType") or "").strip().lower()
            if want_types is not None and stype not in want_types:
                continue
            # Traer números finales (ya normalizados en list_activity -> normalize_session)
            total = float(s.get("processed_gb") or 0.0) + float(s.get("read_gb") or 0.0) + float(s.get("transferred_gb") or 0.0)
            if data_only:
                if total < float(min_gb):
                    # Intento de enriquecimiento puntual
                    sid = s.get("session_uid") or s.get("id") or s.get("sessionId")
                    if sid:
                        tot = await cli.session_totals(str(sid))
                        if isinstance(tot, dict):
                            total = float(tot.get("processed_gb", 0.0)) + float(tot.get("read_gb", 0.0)) + float(tot.get("transferred_gb", 0.0))
                if total < float(min_gb):
                    continue
            filtered.append(s)
            if len(filtered) >= limit:
                break
        sessions = filtered

    sessions.sort(key=lambda x: (as_dt(x.get("start_time")) or datetime.min), reverse=True)
    return sessions[:limit]

@router.get("/jobs/last-stats")
async def jobs_last_stats(
    days: int = Query(90, ge=1, le=365),
    session_limit: int = Query(800, ge=50, le=5000),
    data_only: bool = Query(True, description="Solo jobs cuya última sesión movió datos"),
    min_gb: float = Query(0.01, ge=0.0),
    types: Optional[str] = Query(None, description="CSV de tipos exactos (lowercase) para la sesión"),
    cli: VeeamClient = Depends(get_veeam),
):
    return await cli.job_last_stats(
        days=days,
        session_limit=session_limit,
        data_only=data_only,
        min_gb=min_gb,
        types_csv=types,
    )

# ----------------------------
# DETALLE DE JOB Y SESIÓN
# ----------------------------
@router.get("/jobs/{job_id}")
async def get_job(job_id: str, cli: VeeamClient = Depends(get_veeam)):
    j = await cli.get_job(job_id)
    if not j:
        raise HTTPException(404, "Job no encontrado")
    return cli.normalize_job(j)

@router.get("/jobs/{job_id}/sessions")
async def job_sessions(
    job_id: str,
    limit: int = Query(10, ge=1, le=200),
    cli: VeeamClient = Depends(get_veeam),
):
    raw = await cli.list_job_sessions(job_id, limit=limit)
    return [cli.normalize_session(s) for s in raw]

@router.get("/sessions/{session_id}/detail")
async def session_detail(session_id: str, cli: VeeamClient = Depends(get_veeam)):
    det = await cli.get_session_detail(session_id)
    if det is None:
        raise HTTPException(404, "Detalle no encontrado")
    return det

@router.get("/sessions/{session_id}/events")
async def session_events(session_id: str, limit: int = 200, cli: VeeamClient = Depends(get_veeam)):
    return await cli.get_session_events(session_id, limit=limit)

@router.get("/sessions/{session_id}/with-stats")
async def session_with_stats(session_id: str, cli: VeeamClient = Depends(get_veeam)):
    data = await cli.get_session_with_stats(session_id)
    if not isinstance(data, dict):
        raise HTTPException(404, "Sesión no encontrada")
    return data

# ----------------------------
# NUEVOS ENDPOINTS “DATA-ONLY”
# ----------------------------
@router.get("/sessions/data-recent")
async def sessions_data_recent(
    days: int = Query(7, ge=1, le=365),
    limit: int = Query(200, ge=1, le=2000),
    min_gb: float = Query(0.01, ge=0.0),
    types: Optional[str] = Query(None, description="CSV (lowercase) ej: 'backup,replicajob,agentbackupjob'"),
    job_name_contains: str = Query("", description="Filtro por nombre de job (contenga)"),
    cli: VeeamClient = Depends(get_veeam),
):
    return await cli.list_data_sessions(days=days, limit=limit, min_gb=min_gb, types_csv=types, job_name_contains=job_name_contains)

@router.get("/users/{user}/activity")
async def user_activity(
    user: str,
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(200, ge=1, le=2000),
    min_gb: float = Query(0.0, ge=0.0),
    types: Optional[str] = Query(None, description="CSV (lowercase) ej: 'backup,replicajob'"),
    cli: VeeamClient = Depends(get_veeam),
):
    """
    Historial del usuario (run_by contiene `user`), solo sesiones “data-moving”,
    con posibilidad de umbral de GB.
    """
    return await cli.list_user_activity(user=user, days=days, limit=limit, min_gb=min_gb, types_csv=types)
