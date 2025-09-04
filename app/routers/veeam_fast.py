# app/routers/veeam_fast.py
from __future__ import annotations
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, Query

from ..deps import get_veeam  # -> devuelve VeeamClient ya configurado
from ..services.veeam_client import VeeamClient

router = APIRouter(prefix="/veeam/fast", tags=["veeam: fast"])


@router.get("/jobs/last-stats")
async def jobs_last_stats(
    days: int = Query(90, ge=1, le=365, description="Ventana de días hacia atrás"),
    session_limit: int = Query(800, ge=50, le=2000, description="Máximo de sesiones a muestrear"),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    """
    Resumen ultrarrápido: última sesión por job con GB, status y run_by.
    Ideal para la grilla principal del frontend.
    """
    return await veeam.job_last_stats(days=days, session_limit=session_limit)


@router.get("/jobs")
async def jobs_fast(
    days: int = Query(90, ge=1, le=365, description="Ventana de días hacia atrás"),
    session_limit: int = Query(400, ge=50, le=2000, description="Máximo de sesiones a muestrear"),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    """
    Foto rápida de jobs a partir de sesiones recientes (1–2 llamadas al VBR).
    Incluye: last_result, last_start/end, duración y GB.
    """
    return await veeam.list_jobs_fast(days=days, session_limit=session_limit)


@router.get("/activity-by-user")
async def activity_by_user(
    days: int = Query(30, ge=1, le=365, description="Ventana de días hacia atrás"),
    session_limit: int = Query(600, ge=50, le=2000, description="Máximo de sesiones a muestrear"),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    """
    Agregado por usuario (quién ejecutó): cantidad de sesiones, breakdown por estado y GB totales.
    Útil para auditoría.
    """
    return await veeam.activity_by_user(days=days, session_limit=session_limit)
