# app/services/veeam.py
from __future__ import annotations

import os
import json
from pathlib import Path
from typing import Any, Mapping, Optional, Dict, List

import httpx

try:
    # para helpers que ya tienes
    from app.services.veeam_helpers import to_list
except Exception:
    from .veeam_helpers import to_list  # type: ignore


_TOKEN_CACHE_CANDIDATES = [
    # guarda/lee el token aquí para que lo reutilice veeam_client.py
    Path(__file__).resolve().parents[1] / "token_cache.json",
    Path(__file__).resolve().parents[1] / "token_cache" / "token_cache.json",
]


def _read_token_cache() -> Optional[str]:
    for p in _TOKEN_CACHE_CANDIDATES:
        try:
            if p.is_file():
                data = json.loads(p.read_text(encoding="utf-8"))
                tok = data.get("access_token") or data.get("token") or data.get("accessToken")
                if tok:
                    return str(tok)
        except Exception:
            continue
    return None


def _write_token_cache(token: str) -> None:
    # asegura carpeta
    for p in _TOKEN_CACHE_CANDIDATES:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"access_token": token}, ensure_ascii=False, indent=2), encoding="utf-8")
            return
        except Exception:
            continue


class VeeamClient:
    """
    Cliente liviano para la API REST de Veeam B&R (v1).
    - Usa header 'x-api-version' (de .env VEEAM_API_VERSION; default '1.2-rev1').
    - Soporta auth por token directo o login por usuario/contraseña.
    - Compatible con endpoints “enriched” y fast.
    """

    def __init__(
        self,
        *,
        base_url: Optional[str] = None,
        verify_tls: Optional[bool] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        access_token: Optional[str] = None,
        api_version: Optional[str] = None,
        timeout: Optional[float] = None,
        auth_mode: Optional[str] = None,
    ) -> None:
        # Preferimos valores explícitos; si vienen None, caemos al entorno (.env)
        self.base_url: str = (base_url or os.getenv("VEEAM_BASE_URL") or "").rstrip("/")
        if not self.base_url:
            raise RuntimeError("VEEAM_BASE_URL no configurado")

        if verify_tls is None:
            self.verify_ssl: bool = os.getenv("VEEAM_VERIFY_TLS", "false").strip().lower() not in ("0", "false", "no")
        else:
            self.verify_ssl = bool(verify_tls)

        self.username: Optional[str] = username or os.getenv("VEEAM_USERNAME") or None
        self.password: Optional[str] = password or os.getenv("VEEAM_PASSWORD") or None

        # token: preferimos parámetro, luego env, luego cache en disco
        self.access_token: Optional[str] = (
            access_token
            or os.getenv("VEEAM_ACCESS_TOKEN")
            or _read_token_cache()
            or None
        )

        self.api_version: str = api_version or os.getenv("VEEAM_API_VERSION") or "1.2-rev1"
        self.timeout: float = float(os.getenv("VEEAM_TIMEOUT") or (timeout or 60))
        self.auth_mode: str = (auth_mode or os.getenv("VEEAM_AUTH_MODE") or "auto").lower()

    # ---------------- Core HTTP ----------------

    def _headers(self, extra: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
        h: Dict[str, str] = {
            "Accept": "application/json",
            "x-api-version": self.api_version,
        }
        if self.access_token:
            h["Authorization"] = f"Bearer {self.access_token}"
        if extra:
            h.update({k: str(v) for k, v in extra.items()})
        return h

    async def _request(
        self,
        method: str,
        path_or_url: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json_body: Any = None,
        headers: Optional[Mapping[str, str]] = None,
        retry_on_401: bool = True,
    ) -> httpx.Response:
        url = path_or_url if path_or_url.startswith("http") else f"{self.base_url}/{path_or_url.lstrip('/')}"
        async with httpx.AsyncClient(verify=self.verify_ssl, timeout=self.timeout) as c:
            r = await c.request(method.upper(), url, params=params, json=json_body, headers=self._headers(headers))
            if r.status_code == 401 and retry_on_401 and self._can_login():
                # intenta login y reintenta una vez
                await self._login_refresh()
                r = await c.request(method.upper(), url, params=params, json=json_body, headers=self._headers(headers))
            r.raise_for_status()
            return r

    async def _get_json(self, url_or_path: str, *, params: Optional[Mapping[str, Any]] = None) -> Any:
        r = await self._request("GET", url_or_path, params=params)
        ct = (r.headers.get("content-type") or "").lower()
        return r.json() if "json" in ct else r.text

    # ---------------- Auth helpers ----------------

    def _can_login(self) -> bool:
        if self.auth_mode == "token":
            return False
        return bool(self.username and self.password)

    async def _login_refresh(self) -> None:
        """
        Realiza login contra /api/oauth2/token (grant_type=password) y guarda token en cache.
        Respeta x-api-version. Si falla, deja self.access_token como estaba.
        """
        if not self._can_login():
            return

        token_url = f"{self.base_url}/api/oauth2/token"
        data = {
            "grant_type": "password",
            "username": self.username,
            "password": self.password,
            "scope": "*",
        }
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "x-api-version": self.api_version,
        }

        async with httpx.AsyncClient(verify=self.verify_ssl, timeout=self.timeout) as c:
            resp = await c.post(token_url, data=data, headers=headers)
            resp.raise_for_status()
            js = resp.json() if "json" in (resp.headers.get("content-type") or "").lower() else {}
            tok = js.get("access_token")
            if tok:
                self.access_token = tok
                _write_token_cache(tok)

    # ---------------- Convenience (lo usan tus endpoints) ----------------

    async def server_time(self) -> Dict[str, Any]:
        """
        Devuelve hora del VBR. Algunas builds exponen /api/v1/serverTime.
        """
        try:
            j = await self._get_json("/api/v1/serverTime")
            return j if isinstance(j, dict) else {"serverTime": j}
        except Exception:
            # fallback a /api/v1/server-time si existiera en alguna build
            try:
                j = await self._get_json("/api/v1/server-time")
                return j if isinstance(j, dict) else {"serverTime": j}
            except Exception:
                return {"serverTime": None}

    async def get_all_content_publication_mounts(self) -> List[Dict[str, Any]]:
        """
        Best-effort para mounts de publicación de contenido.
        Probamos varios paths comunes y normalizamos a lista.
        """
        candidates = [
            "/api/v1/contentPublication/mounts",
            "/api/v1/content-publication/mounts",
            "/api/v1/contentHub/publicationMounts",
        ]
        for p in candidates:
            try:
                j = await self._get_json(p, params={"limit": 2000})
                lst = to_list(j)
                if lst:
                    return lst
            except Exception:
                continue
        return []

    async def last_session_for_job(self, job_id: str) -> Any:
        # GET /api/v1/jobs/{jobId}/sessions?limit=1
        path = f"/api/v1/jobs/{job_id}/sessions"
        try:
            j = await self._get_json(path, params={"limit": 1})
            items = (j or {}).get("data") or (j or {}).get("items") or []
            return items[0] if items else {}
        except Exception:
            return {}

    async def session_totals(self, session_id: str) -> Dict[str, Any]:
        # GET /api/v1/sessions/{id}/statistics (nombres de campos varían según build)
        path = f"/api/v1/sessions/{session_id}/statistics"
        try:
            j = await self._get_json(path)
            if not isinstance(j, dict):
                return {}
            return {
                "status": j.get("status"),
                "duration_sec": j.get("duration") or j.get("durationSec") or 0,
                "processed_gb": j.get("processedGb") or j.get("processed_gb") or 0.0,
                "read_gb": j.get("readGb") or j.get("read_gb") or 0.0,
                "transferred_gb": j.get("transferredGb") or j.get("transferred_gb") or 0.0,
                "start": j.get("start") or j.get("startTime"),
            }
        except Exception:
            return {}

    async def next_run_for_job(self, job_id: str) -> Any:
        # GET /api/v1/jobs/{jobId}
        path = f"/api/v1/jobs/{job_id}"
        try:
            j = await self._get_json(path)
            return (j or {}).get("nextRun") or (j or {}).get("next_run")
        except Exception:
            return None
