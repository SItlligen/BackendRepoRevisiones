# app/routers/veeam_backups.py
from typing import Any, Dict, Optional, List, Union
from uuid import UUID
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session
from ..database import get_session
from ..models import User, Server
from ..security import get_current_user, permitted_server_ids
from ..services.veeam_client import request_json
from ..services.veeam_helpers import as_dt

router = APIRouter(prefix="/veeam/backups", tags=["veeam-backups"])


# ----------------- helpers -----------------
def _pick_server_id(session: Session, user: User, server_id: Optional[int]) -> int:
    allowed = permitted_server_ids(user, session)
    if server_id is not None:
        if server_id not in allowed:
            raise HTTPException(status_code=404, detail="Server not found")
        return server_id
    if len(allowed) == 1:
        return allowed[0]
    if len(allowed) == 0:
        raise HTTPException(status_code=404, detail="No servers permitted")
    raise HTTPException(status_code=400, detail="server_id is required")


def _server_or_404(session: Session, sid: int) -> Server:
    s = session.get(Server, sid)
    if not s:
        raise HTTPException(404, "Server not found")
    return s


def _iso(v: Optional[Union[str, datetime]]) -> Optional[str]:
    """Devuelve ISO8601 si es str/datetime; si falla -> None."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, str):
        dt = as_dt(v)
        return dt.isoformat() if isinstance(dt, datetime) else v
    return None


def _bytes_to_gib(n: Optional[Union[int, float]]) -> float:
    try:
        return float(n or 0) / (1024.0**3)
    except Exception:
        return 0.0


async def _files_metrics(sid: int, backup_id: str) -> Dict[str, Any]:
    """Calcula métricas SOLO desde /backupFiles de un backup."""
    raw = await request_json(
        sid,
        "GET",
        f"/api/v1/backups/{backup_id}/backupFiles",
        params={"limit": 2000},
    )
    rows: List[Dict[str, Any]] = raw.get("data") if isinstance(raw, dict) else []
    total_data = 0
    total_backup = 0
    dedup_acc = 0.0
    comp_acc = 0.0
    dedup_n = 0
    comp_n = 0
    last_time: Optional[datetime] = None
    full_count = 0
    inc_count = 0
    other_count = 0

    for r in rows:
        total_data += int(r.get("dataSize") or 0)
        total_backup += int(r.get("backupSize") or 0)
        if r.get("dedupRatio") is not None:
            dedup_acc += float(r["dedupRatio"])
            dedup_n += 1
        if r.get("compressRatio") is not None:
            comp_acc += float(r["compressRatio"])
            comp_n += 1

        # última ejecución = max(creationTime) de los backupFiles
        ct = as_dt(r.get("creationTime"))
        if isinstance(ct, datetime):
            if last_time is None or ct > last_time:
                last_time = ct

        # clasificar por extensión (aprox): .vbk = full, .vib = incremental
        name = str(r.get("name") or "").lower()
        if name.endswith(".vbk"):
            full_count += 1
        elif name.endswith(".vib"):
            inc_count += 1
        else:
            other_count += 1

    return {
        "processed_gb": round(_bytes_to_gib(total_data), 2),   # ≈ data antes de compresión/dedup
        "transferred_gb": round(_bytes_to_gib(total_backup), 2),  # ≈ tamaño en repositorio
        "read_gb": round(_bytes_to_gib(total_data), 2),        # sin 'read' en Backups -> usamos dataSize como proxy
        "avg_dedup_ratio": round(dedup_acc / dedup_n, 2) if dedup_n else None,
        "avg_compress_ratio": round(comp_acc / comp_n, 2) if comp_n else None,
        "last_run": _iso(last_time),
        "full_count": full_count,
        "incremental_count": inc_count,
        "other_count": other_count,
        "files_count": len(rows),
    }


# =====================================================================
#  ENRICHED (ruta estática PRIMERO para evitar capturas por {backup_id})
# =====================================================================
@router.get("/enriched")
async def list_backups_enriched(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    server_id: Optional[int] = Query(None, description="VBR server_id"),
    limit: int = Query(200, ge=1, le=2000),   # <-- SUBE EL TOPE
    search: Optional[str] = Query(None, description="Filtro por nombre (contenga)"),
):

    """
    Lista de backups + métricas derivadas de backupFiles:
      - last_run (max creationTime de los files)
      - processed_gb/read_gb/transferred_gb
      - promedios de dedup/compress y conteos de tipos de file
    """
    sid = _pick_server_id(session, user, server_id)
    _server_or_404(session, sid)

    raw = await request_json(sid, "GET", "/api/v1/backups", params={"limit": limit})
    items: List[Dict[str, Any]] = raw.get("data", [])
    if search:
        q = search.strip().lower()
        items = [b for b in items if q in (str(b.get("name", "")).lower())]

    out: List[Dict[str, Any]] = []
    for b in items[:limit]:
        bid = str(b.get("id") or "")
        metrics = await _files_metrics(sid, bid) if bid else {}

        out.append({
            "backup_id": bid,
            "name": b.get("name"),
            "job_id": (b.get("jobId") or None),
            "creation_time": b.get("creationTime"),
            "last_run": metrics.get("last_run"),
            "next_run": None,  # NO disponible en Backups
            "status": "unknown",  # Backups no expone estado agregado
            "duration_sec": None,
            "processed_gb": metrics.get("processed_gb"),
            "read_gb": metrics.get("read_gb"),
            "transferred_gb": metrics.get("transferred_gb"),
            # extras útiles si los quieres mostrar
            "avg_dedup_ratio": metrics.get("avg_dedup_ratio"),
            "avg_compress_ratio": metrics.get("avg_compress_ratio"),
            "files_count": metrics.get("files_count"),
            "full_count": metrics.get("full_count"),
            "incremental_count": metrics.get("incremental_count"),
            "other_count": metrics.get("other_count"),
            "raw": b,
        })

    return out


@router.get("/{backup_id}/enriched")
async def get_backup_enriched(
    backup_id: UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    server_id: Optional[int] = Query(None),
):
    """
    Detalle de un backup + métricas desde backupFiles.
    """
    sid = _pick_server_id(session, user, server_id)
    _server_or_404(session, sid)

    b = await request_json(sid, "GET", f"/api/v1/backups/{backup_id}")
    if not isinstance(b, dict) or not b.get("id"):
        raise HTTPException(404, "Backup no encontrado")

    metrics = await _files_metrics(sid, str(backup_id))

    return {
        "backup_id": b.get("id"),
        "name": b.get("name"),
        "job_id": (b.get("jobId") or None),
        "creation_time": b.get("creationTime"),
        "last_run": metrics.get("last_run"),
        "next_run": None,
        "status": "unknown",
        "duration_sec": None,
        "processed_gb": metrics.get("processed_gb"),
        "read_gb": metrics.get("read_gb"),
        "transferred_gb": metrics.get("transferred_gb"),
        "avg_dedup_ratio": metrics.get("avg_dedup_ratio"),
        "avg_compress_ratio": metrics.get("avg_compress_ratio"),
        "files_count": metrics.get("files_count"),
        "full_count": metrics.get("full_count"),
        "incremental_count": metrics.get("incremental_count"),
        "other_count": metrics.get("other_count"),
        "raw": b,
    }


# =========================================================
#  Endpoints “raw” (después de los estáticos)
# =========================================================
@router.get("")
async def list_backups(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    server_id: Optional[int] = Query(None, description="VBR server_id"),
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
    search: Optional[str] = Query(None, description="Filtrar por nombre (contiene, case-insensitive)"),
) -> Dict[str, Any]:
    sid = _pick_server_id(session, user, server_id)
    _server_or_404(session, sid)

    raw = await request_json(sid, "GET", "/api/v1/backups", params={"skip": skip, "limit": limit})

    if search:
        q = search.strip().lower()
        data = raw.get("data") or []
        filtered = [b for b in data if q in str(b.get("name", "")).lower()]
        raw["data"] = filtered
        if isinstance(raw.get("pagination"), dict):
            raw["pagination"]["count"] = len(filtered)
        elif "total" in raw:
            raw["total"] = len(filtered)

    return raw


@router.get("/{backup_id}")
async def get_backup(
    backup_id: UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    server_id: Optional[int] = Query(None),
):
    sid = _pick_server_id(session, user, server_id)
    _server_or_404(session, sid)
    return await request_json(sid, "GET", f"/api/v1/backups/{backup_id}")


@router.get("/{backup_id}/backupFiles")
async def get_backup_files(
    backup_id: UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    server_id: Optional[int] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=2000),
):
    sid = _pick_server_id(session, user, server_id)
    _server_or_404(session, sid)
    return await request_json(
        sid, "GET", f"/api/v1/backups/{backup_id}/backupFiles",
        params={"skip": skip, "limit": limit}
    )


@router.get("/{backup_id}/objects")
async def get_backup_objects(
    backup_id: UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    server_id: Optional[int] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
):
    sid = _pick_server_id(session, user, server_id)
    _server_or_404(session, sid)
    return await request_json(
        sid, "GET", f"/api/v1/backups/{backup_id}/objects",
        params={"skip": skip, "limit": limit}
    )


@router.post("/{backup_id}/downloadBackupMeta")
async def download_backup_meta(
    backup_id: UUID,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    server_id: Optional[int] = Query(None),
):
    # Deshabilitado por decisión de producto
    raise HTTPException(status_code=410, detail="Descarga de metadata deshabilitada.")
