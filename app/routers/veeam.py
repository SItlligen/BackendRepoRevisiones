# app/routers/veeam.py
from __future__ import annotations
from typing import List, Dict, Any
from fastapi import APIRouter, Depends, Query

from ..deps import get_veeam
from ..services.veeam_client import VeeamClient

router = APIRouter(prefix="/veeam", tags=["veeam"])

@router.get("/content-publication-mounts", response_model=List[Dict[str, Any]])
async def content_publication_mounts(
    limit: int = Query(0, ge=0, le=1000, description="Si >0, limita el número de items devueltos"),
    cli: VeeamClient = Depends(get_veeam),
):
    """
    Listado de content publication mounts desde VBR.
    - Usa get_veeam (respeta permisos y server/elegido).
    - Devuelve [] si hay error (compat hacia atrás).
    """
    try:
        data = await cli.get_all_content_publication_mounts()
        return data[:limit] if limit and isinstance(data, list) else data
    except Exception:
        return []
