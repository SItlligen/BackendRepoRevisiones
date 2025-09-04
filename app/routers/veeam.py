# app/routers/veeam.py
from typing import Dict, Any, List
from fastapi import APIRouter, Query
from ..services.veeam_client import VeeamClient

router = APIRouter(prefix="/veeam", tags=["veeam"])

def get_client() -> VeeamClient:
    """Instancia del cliente Veeam (evita repetir código)."""
    return VeeamClient()

@router.get("/server-time", response_model=Dict[str, Any])
async def server_time():
    """Hora del servidor VBR."""
    return await get_client().server_time()

@router.get("/content-publication-mounts", response_model=List[dict])
async def content_publication_mounts(
    limit: int = Query(0, ge=0, le=1000, description="Si >0, limita el número de items devueltos"),
):
    """Listado de content publication mounts. Devuelve [] en caso de error (compat)."""
    try:
        data = await get_client().get_all_content_publication_mounts()
        return data[:limit] if limit and isinstance(data, list) else data
    except Exception:
        return []
