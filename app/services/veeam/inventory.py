# app/services/veeam/inventory.py
from __future__ import annotations
from typing import List, Dict, Any
from ..veeam_helpers import to_list

class InventoryMixin:
    async def _list_simple(self, path: str, limit: int) -> List[Dict[str, Any]]:
        data = await self._get_json(f"{self.base_url}{path}", params={"limit": limit})
        items = to_list(data) if data is not None else []
        return items if isinstance(items, list) else []

    async def list_backups(self, limit: int = 1000):            return await self._list_simple("/api/v1/backups", limit)
    async def list_restore_points(self, limit: int = 2000):     return await self._list_simple("/api/v1/restorePoints", limit)
    async def list_repositories(self, limit: int = 1000):       return await self._list_simple("/api/v1/repositories", limit)
    async def list_proxies(self, limit: int = 1000):            return await self._list_simple("/api/v1/proxies", limit)
    async def list_managed_servers(self, limit: int = 1000):    return await self._list_simple("/api/v1/managedServers", limit)
    async def list_protection_groups(self, limit: int = 1000):  return await self._list_simple("/api/v1/protectionGroups", limit)
    async def list_pg_computers(self, pg_id: str, limit: int = 2000):
        return await self._list_simple(f"/api/v1/protectionGroups/{pg_id}/computers", limit)
    async def list_tenants(self, limit: int = 1000):            return await self._list_simple("/api/v1/tenants", limit)

    # ✅ Agregado: mounts de Content Publication (con fallbacks)
    async def get_all_content_publication_mounts(self, limit: int = 2000) -> List[Dict[str, Any]]:
        # endpoint más común
        data = await self._get_json(f"{self.base_url}/api/v1/contentPublicationMounts", params={"limit": limit})
        items = to_list(data)
        if items:
            return items
        # fallbacks (por si la build usa otra ruta)
        for path in ("/api/v1/contentMounts", "/api/v1/publicationMounts"):
            data = await self._get_json(f"{self.base_url}{path}", params={"limit": limit})
            items = to_list(data)
            if items:
                return items
        return []
