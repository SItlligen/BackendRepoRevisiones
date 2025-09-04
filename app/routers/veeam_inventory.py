# app/routers/veeam_inventory.py
from __future__ import annotations
from typing import List, Dict, Any

from fastapi import APIRouter, Depends, Query

from ..deps import get_veeam
from ..services.veeam_client import VeeamClient

router = APIRouter(prefix="/veeam/inventory", tags=["veeam: inventory"])


@router.get("/backups")
async def list_backups(
    limit: int = Query(1000, ge=1, le=5000),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    return await veeam.list_backups(limit=limit)


@router.get("/restore-points")
async def list_restore_points(
    limit: int = Query(2000, ge=1, le=10000),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    return await veeam.list_restore_points(limit=limit)


@router.get("/repositories")
async def list_repositories(
    limit: int = Query(1000, ge=1, le=5000),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    return await veeam.list_repositories(limit=limit)


@router.get("/proxies")
async def list_proxies(
    limit: int = Query(1000, ge=1, le=5000),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    return await veeam.list_proxies(limit=limit)


@router.get("/managed-servers")
async def list_managed_servers(
    limit: int = Query(1000, ge=1, le=5000),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    return await veeam.list_managed_servers(limit=limit)


@router.get("/protection-groups")
async def list_protection_groups(
    limit: int = Query(1000, ge=1, le=5000),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    return await veeam.list_protection_groups(limit=limit)


@router.get("/protection-groups/{pg_id}/computers")
async def list_pg_computers(
    pg_id: str,
    limit: int = Query(2000, ge=1, le=10000),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    return await veeam.list_pg_computers(pg_id=pg_id, limit=limit)


@router.get("/tenants")
async def list_tenants(
    limit: int = Query(1000, ge=1, le=5000),
    veeam: VeeamClient = Depends(get_veeam),
) -> List[Dict[str, Any]]:
    return await veeam.list_tenants(limit=limit)
