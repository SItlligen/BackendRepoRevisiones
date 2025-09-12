# app/services/veeam/base.py
from __future__ import annotations
from typing import Dict, Any, Optional, Iterable
from pathlib import Path
from datetime import datetime, timedelta, timezone
import json, time, httpx, os, re, logging
from fastapi import HTTPException

from ...config import settings
from ..veeam_helpers import to_list, as_dt
from ..veeam_normalize import normalize_job as _normalize_job, normalize_session as _normalize_session
from .utils_cache import TTLCache

# ---------- logging (silencio por defecto; VEEAM_DEBUG=1 para ver) ----------
log = logging.getLogger("veeam")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("[VEEAM] %(levelname)s: %(message)s"))
    log.addHandler(_h)
try:
    _DBG = bool(int(os.getenv("VEEAM_DEBUG", "0")))
except Exception:
    _DBG = False
log.setLevel(logging.DEBUG if _DBG else logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("uvicorn").setLevel(logging.WARNING)
logging.getLogger("uvicorn.access").setLevel(logging.ERROR)

# ---------- token cache en archivo ----------
_CACHE_PATH = Path(__file__).resolve().parents[2] / ".token_cache.json"

def _cache_key(base_url: str, username: str) -> str:
    return f"{base_url.strip().lower()}|{username.strip().lower()}"

def _read_cache() -> dict:
    try:
        return json.loads(_CACHE_PATH.read_text(encoding="utf-8")) if _CACHE_PATH.exists() else {}
    except Exception:
        return {}

def _write_cache(data: dict) -> None:
    try:
        _CACHE_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass

_mem_cache = TTLCache()

class BaseVeeamClient:
    """Auth, HTTP, TZ y helpers comunes. Expuesto a los mixins."""
    def __init__(
        self,
        base_url: Optional[str] = None,
        verify_tls: Optional[bool] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        access_token: Optional[str] = None,
    ):
        self.base_url = (base_url or settings.veeam_base_url).rstrip("/")
        self.verify = settings.veeam_verify_tls if verify_tls is None else verify_tls
        self.api_version = settings.veeam_api_version

        self.username = (username or settings.veeam_username).strip()
        self.password = (password or settings.veeam_password).strip()
        self._env_token = (access_token or settings.veeam_access_token).strip()

        self._access_token: Optional[str] = None
        self._refresh_token: Optional[str] = None
        self._expires_at: int = 0

        self._debug = _DBG
        try:
            self._default_timeout = float(os.getenv("VEEAM_TIMEOUT", "120"))
        except Exception:
            self._default_timeout = 120.0

        self._tzinfo: Optional[timezone] = None

    # ---------- Auth ----------
    async def _password_grant(self) -> None:
        url = f"{self.base_url}/api/oauth2/token"
        data = {"grant_type": "password", "username": self.username, "password": self.password}
        headers = {"x-api-version": self.api_version, "Content-Type": "application/x-www-form-urlencoded"}
        async with httpx.AsyncClient(verify=self.verify, timeout=30.0) as c:
            r = await c.post(url, headers=headers, data=data)
        if r.status_code == 401:
            msg = (r.text or "").lower()
            if "locked out" in msg:
                raise HTTPException(401, "Veeam: cuenta bloqueada temporalmente.")
            raise HTTPException(401, "Veeam: usuario/clave inválidos.")
        r.raise_for_status()
        body = r.json()
        self._access_token = body.get("access_token")
        self._refresh_token = body.get("refresh_token")
        expires_in = int(body.get("expires_in", 3600))
        self._expires_at = int(time.time()) + max(60, expires_in - 60)
        self._save_to_cache()

    async def _refresh_grant(self) -> bool:
        if not self._refresh_token:
            return False
        url = f"{self.base_url}/api/oauth2/token"
        data = {"grant_type": "refresh_token", "refresh_token": self._refresh_token}
        headers = {"x-api-version": self.api_version, "Content-Type": "application/x-www-form-urlencoded"}
        async with httpx.AsyncClient(verify=self.verify, timeout=30.0) as c:
            r = await c.post(url, headers=headers, data=data)
        if r.status_code >= 400:
            return False
        body = r.json()
        self._access_token = body.get("access_token")
        self._refresh_token = body.get("refresh_token", self._refresh_token)
        expires_in = int(body.get("expires_in", 3600))
        self._expires_at = int(time.time()) + max(60, expires_in - 60)
        self._save_to_cache()
        return True

    def _load_from_cache(self) -> bool:
        ukey = self.username.strip() or "__tokenonly__"
        entry = _read_cache().get(_cache_key(self.base_url, ukey)) or {}
        self._access_token = entry.get("access_token")
        self._refresh_token = entry.get("refresh_token")
        self._expires_at = int(entry.get("expires_at", 0))
        return bool(self._access_token and (self._expires_at - time.time() > 60))

    def _save_to_cache(self) -> None:
        if not (self._access_token and self._expires_at):
            return
        ukey = self.username.strip() or "__tokenonly__"
        cache = _read_cache()
        cache[_cache_key(self.base_url, ukey)] = {
            "access_token": self._access_token,
            "refresh_token": self._refresh_token or "",
            "expires_at": int(self._expires_at),
        }
        _write_cache(cache)

    async def _auth(self) -> None:
        if self._access_token and (self._expires_at - time.time() > 60):
            return

        mode = settings.veeam_auth_mode
        if mode == "token":
            if not self._env_token:
                raise HTTPException(401, "Falta VEEAM_ACCESS_TOKEN (modo token).")
            self._access_token = self._env_token
            self._expires_at = int(time.time()) + 365 * 24 * 3600
            return

        if self._load_from_cache():
            if (self._expires_at - time.time()) < 120 and await self._refresh_grant():
                return
            if (self._expires_at - time.time()) > 60:
                return

        if mode == "auto" and self._env_token:
            self._access_token = self._env_token
            self._expires_at = int(time.time()) + 3600
            return

        if not self.username or not self.password:
            raise HTTPException(401, "Faltan credenciales Veeam.")
        await self._password_grant()

    async def _headers(self) -> Dict[str, str]:
        await self._auth()
        return {
            "x-api-version": self.api_version,
            "Authorization": f"Bearer {self._access_token}",
            "Accept": "application/json",
        }

    # ---------- HTTP ----------
    async def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        timeout = kwargs.pop("timeout", self._default_timeout)
        if self._debug:
            params = kwargs.get("params")
            log.debug("%s %s%s", method, url, f" params={params}" if params else "")
        async with httpx.AsyncClient(verify=self.verify, timeout=timeout) as c:
            # intento 1
            r = await c.request(method, url, headers=await self._headers(), **kwargs)
            if r.status_code != 401:
                return r
            # reintento suave: refresh_token
            try:
                if await self._refresh_grant():
                    r = await c.request(method, url, headers=await self._headers(), **kwargs)
                    if r.status_code != 401:
                        return r
            except Exception:
                pass
            # reintento fuerte: password grant (si no estamos en modo token)
            try:
                if settings.veeam_auth_mode != "token" and self.username and self.password:
                    await self._password_grant()
                    r = await c.request(method, url, headers=await self._headers(), **kwargs)
            except Exception:
                pass
            return r  # deja que el caller decida (server_time hace raise_for_status)

    async def _get_json(self, url: str, params: Optional[dict] = None, timeout: float = None):
        r = await self._request("GET", url, params=params, timeout=timeout or self._default_timeout)
        if 200 <= r.status_code < 300:
            try:
                return r.json()
            except Exception:
                return None
        return None

    async def _first_json(self, urls: Iterable[str]) -> Optional[Any]:
        for url in urls:
            data = await self._get_json(url)
            items = to_list(data)
            if isinstance(items, list) and items:
                return items
            if isinstance(data, dict) and data:
                return data
        return None

    # ---------- TZ / server time ----------
    async def server_time(self) -> Dict[str, Any]:
        r = await self._request("GET", f"{self.base_url}/api/v1/serverTime", timeout=60.0)
        r.raise_for_status()
        return r.json()

    async def _get_server_tz(self) -> timezone:
        if self._tzinfo is not None:
            return self._tzinfo
        try:
            st = await self.server_time()
            iso = (st.get("serverTime") or "").strip()
            m = re.search(r"([+-])(\d{2}):?(\d{2})$", iso)
            if m:
                sign, hh, mm = m.group(1), int(m.group(2)), int(m.group(3))
                delta = timedelta(hours=hh, minutes=mm)
                if sign == "-":
                    delta = -delta
                self._tzinfo = timezone(delta)
            else:
                self._tzinfo = timezone.utc
        except Exception:
            self._tzinfo = timezone.utc
        return self._tzinfo

    # ---------- helpers compartidos ----------
    @staticmethod
    def _to_local_iso(dt_val: Optional[datetime], tz: timezone) -> Optional[str]:
        if not isinstance(dt_val, datetime):
            return None
        dt = dt_val.replace(tzinfo=dt_val.tzinfo or timezone.utc)
        try:
            return dt.astimezone(tz).isoformat()
        except Exception:
            return None

    @staticmethod
    def _gb(x: Any) -> Optional[float]:
        """
        Convierte a GB de forma robusta:
          - int/float: si es muy grande se asume bytes -> GB, si no ya está en GB.
          - str: acepta "39.2", "39.2 GB", "23.5 GiB", "512 MB", "120 KB", "1048576 B"
          - dict: busca claves típicas en bytes o en strings con unidades.
        """
        if x is None:
            return None
        try:
            if isinstance(x, (int, float)):
                val = float(x)
                return round(val / (1024 ** 3), 2) if val > 10_000_000 else round(val, 2)
            if isinstance(x, str):
                s = x.strip()
                import re
                if re.fullmatch(r"-?\d+(\.\d+)?", s or ""):
                    return round(float(s), 2)
                m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)\s*$", s)
                if m:
                    val = float(m.group(1))
                    unit = m.group(2).lower()
                    if unit in ("gb", "gib", "g", "gig", "gbyte", "gbytes"): return round(val, 2)
                    if unit in ("mb", "mib", "m", "meg", "mbyte", "mbytes"):  return round(val / 1024.0, 2)
                    if unit in ("kb", "kib", "k", "kbyte", "kbytes"):          return round(val / (1024.0 * 1024.0), 2)
                    if unit in ("b", "bytes", "byte"):                          return round(val / (1024.0 ** 3), 2)
                    if unit in ("tb", "tib", "t", "tbyte", "tbytes"):           return round(val * 1024.0, 2)
                return None
            if isinstance(x, dict):
                for k in (
                    "bytes","value","total","processed","processedBytes",
                    "processed_data","processedData","read","readBytes","readData",
                    "transferred","transferredBytes","transferredData","dataRead",
                    "totalSize","processedSize","readSize","transferredSize",
                ):
                    v = x.get(k)
                    if isinstance(v, (int, float)):
                        return round(float(v) / (1024 ** 3), 2)
                    if isinstance(v, str):
                        g = BaseVeeamClient._gb(v)
                        if g is not None:
                            return g
        except Exception:
            return None
        return None

    @staticmethod
    def _pick_run_by(s: Dict[str, Any]) -> str:
        initiator = s.get("initiator") or s.get("startedBy") or s.get("triggeredBy")
        if isinstance(initiator, dict):
            for k in ("userName", "username", "name", "account"):
                if initiator.get(k):
                    return str(initiator[k]).strip()
        for k in ("userName", "username", "createdBy", "owner", "ownerName"):
            if s.get(k):
                return str(s[k]).strip()
        return ""

    @staticmethod
    def _merge_detail_into_session(s: Dict[str, Any], detail: Optional[dict]) -> None:
        if not isinstance(detail, dict):
            return
        s.setdefault("result", detail.get("result"))
        s.setdefault("startTime", detail.get("startTime") or detail.get("creationTime"))
        s.setdefault("endTime", detail.get("endTime") or detail.get("finishTime"))
        dstats = detail.get("statistics") or detail.get("progress") or {}
        if isinstance(dstats, dict):
            s.setdefault("statistics", {})
            if not isinstance(s["statistics"], dict):
                s["statistics"] = {}
            for k in ("processed","processedData","read","readData","transferred","transferredData",
                      "success","warnings","errors"):
                if k in dstats and s["statistics"].get(k) is None:
                    s["statistics"][k] = dstats[k]
            for src, dst in (("success","success"),("warnings","warning"),("errors","error")):
                if s.get(dst) is None and dstats.get(src) is not None:
                    s[dst] = dstats.get(src)

    @staticmethod
    def _infer_outcome_from(detail: Optional[dict], events: list[dict], fallback_state: Optional[str]) -> Optional[str]:
        def norm(x): return (str(x) if x is not None else "").strip().lower()
        if isinstance(detail, dict):
            r = detail.get("result") or detail.get("lastResult")
            if isinstance(r, dict):
                val = r.get("result") or r.get("status") or r.get("state") or r.get("message")
                if val:
                    v = norm(val)
                    if "error" in v or "fail" in v: return "error"
                    if "warn" in v: return "warning"
                    if "success" in v or "ok" in v or "complete" in v: return "success"
        for ev in events:
            lvl = norm(ev.get("level") or ev.get("severity") or ev.get("type"))
            msg = norm(ev.get("message") or ev.get("text") or "")
            if lvl in {"error","critical","fail"} or ("error" in msg or "fail" in msg): return "error"
            if lvl in {"warning","warn"} or "warning" in msg: return "warning"
        st = norm((detail or {}).get("state") or fallback_state)
        if st in {"stopped","completed","finished"}: return "success"
        if st in {"running","inprogress","in progress"}: return "running"
        return None

    # normalizadores
    def normalize_job(self, j: dict) -> dict: return _normalize_job(j)
    def normalize_session(self, s: dict) -> dict: return _normalize_session(s)

    # ---------- helpers para últimas sesiones ----------
    async def last_session_for_job(self, job_id: str) -> dict | None:
        """Devuelve la última sesión (objeto del listado) de un job."""
        url = f"{self.base_url}/api/v1/sessions"
        data = await self._get_json(url, params={"jobId": job_id, "limit": 1})
        items = (data or {}).get("data") if isinstance(data, dict) else None
        return items[0] if isinstance(items, list) and items else None

    # cache para sesiones compartida por los mixins
    async def _recent_sessions_cached(self, limit: int = 400, ttl: int = 20) -> list[dict]:
        key = f"sessions:{limit}"
        val = _mem_cache.get(key)
        if val is not None:
            return val
        data = to_list(await self._get_json(f"{self.base_url}/api/v1/sessions", params={"limit": limit}))
        if not isinstance(data, list): data = []
        _mem_cache.set(key, data, ttl)
        return data

__all__ = ["BaseVeeamClient"]
