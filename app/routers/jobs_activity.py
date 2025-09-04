# app/routers/jobs_activity.py
from __future__ import annotations
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query, HTTPException
from sqlmodel import Session, select

from ..database import get_session
from ..security import get_current_user, permitted_server_ids
from ..models import User, Job, JobSession

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/activity")
def job_activity(
    job_name: str = Query(
        ..., min_length=1, description="Nombre (o parte) del job a buscar"
    ),
    days: int = Query(
        7, ge=1, le=90, description="Rango de días hacia atrás para la actividad"
    ),
    run_by: Optional[str] = Query(
        None, description="Filtrar por 'quién ejecutó' (contiene, case-insensitive)"
    ),
    server_id: Optional[int] = Query(
        None, description="Opcional: limitar a un server específico"
    ),
    limit: int = Query(
        500, ge=1, le=2000, description="Límite máximo de sesiones a devolver"
    ),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    """
    Devuelve actividad de sesiones recientes (desde DB) filtrada por:
    - nombre parcial del job,
    - rango de días,
    - 'run_by' opcional,
    - y permisos por server (usuarios no admin solo ven sus servidores).
    """

    # --- Permisos por server ---
    if user.is_admin:
        allowed: Optional[set[int]] = None
    else:
        allowed = set(permitted_server_ids(user, session))
        # Si pidió un server específico que no está permitido -> 404 (no revelar)
        if server_id is not None and server_id not in allowed:
            raise HTTPException(status_code=404, detail="Not found")
        # Si no tiene permisos para ningún server -> lista vacía
        if not allowed:
            return []

    since = datetime.utcnow() - timedelta(days=days)

    # --- Base query ---
    q = (
        select(
            JobSession,
            Job.name.label("job_name"),
            Job.server_id.label("server_id"),
        )
        .join(Job, JobSession.job_id == Job.id)
        .where(JobSession.start_time >= since)
        .where(Job.name.ilike(f"%{job_name}%"))
        .order_by(JobSession.start_time.desc())
        .limit(limit)
    )

    # --- Filtros por server ---
    if server_id is not None:
        q = q.where(Job.server_id == server_id)
    elif allowed is not None:
        q = q.where(Job.server_id.in_(allowed))

    # --- Filtro por 'run_by' (contains, case-insensitive) ---
    if run_by:
        q = q.where(JobSession.run_by.ilike(f"%{run_by}%"))

    rows = session.exec(q).all()

    # --- Salida normalizada ---
    out: List[Dict[str, Any]] = []
    for js, jname, sid in rows:
        out.append(
            {
                "job_id": js.job_id,
                "job_name": jname,
                "server_id": sid,
                "session_uid": js.session_uid,
                "run_by": js.run_by,
                "status": js.status,
                "start_time": js.start_time,
                "end_time": js.end_time,
                "duration_sec": js.duration_sec,
                "processed_gb": js.processed_gb,
                "read_gb": js.read_gb,
                "transferred_gb": js.transferred_gb,
            }
        )
    return out
