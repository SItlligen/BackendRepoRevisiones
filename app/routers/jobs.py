# app/routers/jobs.py
from __future__ import annotations
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlmodel import Session

from ..database import get_session
from ..security import get_current_user
from ..models import User
from ..services.jobs_service import (
    sync_jobs_service,
    list_jobs_service,
    export_rows,
    export_jobs_json,
    export_jobs_csv,
    job_detail_service,
)

# (Opcional) Endpoints “rápidos” directos a la API de Veeam (sin DB).
# Si quieres exponerlos, descomenta los imports y los handlers más abajo.
# from ..deps import get_veeam, veeam_fast_params, FastParams
# from ..services.veeam import VeeamClient

router = APIRouter(prefix="/jobs", tags=["jobs"])


# --------------------------- SYNC ---------------------------
@router.post("/sync")
async def sync_jobs(
    limit_sessions: int = Query(
        1, ge=0, le=20, description="Cuántas sesiones por job guardar"
    ),
    server_id: Optional[int] = Query(
        None, description="Sincroniza contra un Server específico"
    ),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    """
    Sincroniza jobs desde Veeam y guarda/actualiza en la base de datos.
    La lógica vive en services.jobs_service.sync_jobs_service.
    """
    return await sync_jobs_service(session, user, limit_sessions, server_id)


# --------------------------- LIST ---------------------------
@router.get("")
def list_jobs(
    server_id: Optional[int] = Query(None, description="Filtra por server.id"),
    include_users: bool = Query(
        True, description="Incluye nombres de usuarios asociados al server del job"
    ),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    """Devuelve los jobs visibles para el usuario actual."""
    return list_jobs_service(session, user, server_id, include_users)


# --------------------------- EXPORT ---------------------------
@router.get("/export")
def export_jobs(
    fmt: str = Query("json", pattern="^(json|csv)$"),
    include_server: bool = Query(
        False, description="Incluye server_name/server_id en la exportación"
    ),
    server_id: Optional[int] = Query(None, description="Filtra por server.id"),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    """
    Exporta los jobs visibles para el usuario en JSON o CSV.
    """
    rows = export_rows(session, user, server_id)

    if fmt == "json":
        return export_jobs_json(session, rows, include_server)

    csv_txt = export_jobs_csv(session, rows, include_server)
    return Response(
        content=csv_txt,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="veeam-jobs.csv"'},
    )


# --------------------------- DETAIL ---------------------------
@router.get("/{job_id}")
def job_detail(
    job_id: str,
    last: int = Query(
        10, ge=0, le=50, description="Número de sesiones a devolver (últimas)"
    ),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    """Detalle de un job + últimas sesiones."""
    return job_detail_service(session, user, job_id, last)


# -----------------------------------------------------------------
# (OPCIONAL) Endpoints “rápidos” que leen directo de la API Veeam,
# ideales para dashboards fluidos con métricas (GB, estado, etc.)
# Requieren tener app/deps.py y services/veeam/__init__.py
# -----------------------------------------------------------------
# @router.get("/fast")
# async def jobs_fast(
#     fp: FastParams = Depends(veeam_fast_params),
#     veeam: VeeamClient = Depends(get_veeam),
# ):
#     """
#     Foto rápida: última sesión por job (con processed/read/transferred GB).
#     No toca la base de datos; usa cache corta en memoria.
#     """
#     return await veeam.list_jobs_fast(days=fp.days, session_limit=fp.session_limit)
#
# @router.get("/last-stats")
# async def jobs_last_stats(
#     fp: FastParams = Depends(veeam_fast_params),
#     veeam: VeeamClient = Depends(get_veeam),
# ):
#     """
#     Versión ultrarrápida: última sesión por job con métricas clave.
#     """
#     return await veeam.job_last_stats(days=fp.days, session_limit=fp.session_limit)
