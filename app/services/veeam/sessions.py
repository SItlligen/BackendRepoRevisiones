# app/services/veeam/sessions.py
from __future__ import annotations
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime, timedelta

from ..veeam_helpers import to_list, as_dt

# Tipos que normalmente NO mueven datos
DATA_EXCLUDE_TYPES = {
    "configurationbackup", "configurationresynchronize",
    "securitycomplianceanalyzer", "security&compliance analyzer", "securityanalyzer",
    "surebackup", "deletebackup"
}

# Si el tipo incluye alguna de estas palabras, asumimos que SÍ mueve datos
DATA_INCLUDE_KEYWORDS = {"backup", "replica", "agent"}

def _norm(s: Optional[str]) -> str:
    return (str(s) if s is not None else "").strip().lower()

def _looks_data_moving(job_type_or_session_type: Optional[str], job_name: Optional[str] = None) -> bool:
    jt = _norm(job_type_or_session_type)
    jn = _norm(job_name)
    if not jt and not jn:
        return False
    # excluir tipos "utilitarios"
    if jt in DATA_EXCLUDE_TYPES or jn in DATA_EXCLUDE_TYPES:
        return False
    # incluir si menciona backup/replica/agent
    bag = jt + " " + jn
    return any(k in bag for k in DATA_INCLUDE_KEYWORDS)


class SessionsMixin:
    # ---------------------------
    # LECTURAS BÁSICAS DE SESIÓN
    # ---------------------------
    async def _get_session_detail_any(self, session_id: str) -> Optional[dict]:
        items = await self._first_json((
            f"{self.base_url}/api/v1/sessions/{session_id}",
            f"{self.base_url}/api/v1/backupSessions/{session_id}",
            f"{self.base_url}/api/v1/replicaSessions/{session_id}",
        ))
        return items if isinstance(items, dict) else None

    async def _get_session_events_any(self, session_id: str, limit: int = 50) -> List[dict]:
        for path in (f"/api/v1/sessions/{session_id}/events", f"/api/v1/sessions/{session_id}/log"):
            try:
                data = await self._get_json(f"{self.base_url}{path}", params={"limit": limit, "order": "desc"})
                items = to_list(data)
                if isinstance(items, list) and items:
                    return items
            except Exception:
                pass
        return []

    async def _get_session_logs_any(self, session_id: str, limit: int = 200) -> List[dict]:
        data = await self._get_json(
            f"{self.base_url}/api/v1/sessions/{session_id}/logs",
            params={"limit": limit}
        )
        # Algunos servers devuelven {records:[...]} o {data:[...]}
        if isinstance(data, dict):
            if isinstance(data.get("records"), list):
                return data["records"]
            if isinstance(data.get("data"), list):
                return data["data"]
        if isinstance(data, list):
            return data
        return []

    async def list_job_sessions(self, job_uid: str, limit: int = 10) -> List[Dict[str, Any]]:
        items = await self._first_json((
            f"{self.base_url}/api/v1/jobs/{job_uid}/sessions?limit={limit}",
            f"{self.base_url}/api/v1/backupSessions?jobId={job_uid}&limit={limit}",
            f"{self.base_url}/api/v1/replicaSessions?jobId={job_uid}&limit={limit}",
        ))
        if isinstance(items, list) and items:
            out = items[:limit]
        else:
            collected: List[Dict[str, Any]] = []
            for params in (
                {"jobId": job_uid, "limit": limit},
                {"relatedJobId": job_uid, "limit": limit},
                {"jobUid": job_uid, "limit": limit},
                {"jobId": job_uid, "type": "BackupJobSession", "limit": limit},
                {"jobId": job_uid, "type": "ReplicaJobSession", "limit": limit},
            ):
                arr = to_list(await self._get_json(f"{self.base_url}/api/v1/sessions", params=params))
                if not isinstance(arr, list) or not arr:
                    continue

                def _belongs(x: Dict[str, Any]) -> bool:
                    for k in ("jobId", "jobUid", "relatedJobId", "job_id"):
                        if str(x.get(k, "") or "").lower() == str(job_uid).lower():
                            return True
                    return not any(k in x for k in ("jobId", "jobUid", "relatedJobId"))

                collected.extend([s for s in arr if _belongs(s)])
                if len(collected) >= limit:
                    break

            out, seen = [], set()
            for s in collected:
                sid = s.get("id") or s.get("sessionId")
                key = sid if sid is not None else id(s)
                if key in seen:
                    continue
                seen.add(key)
                out.append(s)
            try:
                out.sort(key=lambda x: (as_dt(x.get("startTime") or x.get("creationTime")) or datetime.min), reverse=True)
            except Exception:
                pass
            out = out[:limit]

            if not out:
                job_obj = await self.get_job(job_uid)
                job_name = (job_obj.get("name") or job_obj.get("jobName") or "").strip() if isinstance(job_obj, dict) else ""
                if job_name:
                    recent = await self._get_json(f"{self.base_url}/api/v1/sessions", params={"limit": 300}) or []
                    items = to_list(recent)
                    filtered = [s for s in (items if isinstance(items, list) else []) if (s.get("name") or s.get("jobName") or "").strip() == job_name]
                    try:
                        filtered.sort(key=lambda x: (as_dt(x.get("startTime") or x.get("creationTime")) or datetime.min), reverse=True)
                    except Exception:
                        pass
                    out = filtered[:limit]

        hydrated = []
        for s in out:
            sid = s.get("id") or s.get("sessionId")

            has_result = False
            r = s.get("result") or {}
            if isinstance(r, dict) and any(k in r for k in ("result", "status", "state", "message")):
                has_result = True
            if s.get("status") and str(s["status"]).strip().lower() in {"success", "warning", "error"}:
                has_result = True

            detail = None
            if not has_result or not s.get("statistics"):
                detail = await self._get_session_detail_any(sid) if sid else None
                self._merge_detail_into_session(s, detail)

            if not has_result:
                events = await self._get_session_events_any(sid, limit=50) if sid else []
                if not events:
                    events = await self._get_session_logs_any(sid, limit=200) if sid else []
                inferred = self._infer_outcome_from(detail, events, s.get("state") or s.get("status"))
                if inferred:
                    s.setdefault("result", {})
                    if isinstance(s["result"], dict):
                        s["result"].setdefault("result", inferred.title())
                    else:
                        s["result"] = {"result": inferred.title()}
                    s["status"] = inferred

            hydrated.append(s)

        try:
            tz = await self._get_server_tz()
            for s in hydrated:
                st = as_dt(s.get("startTime") or s.get("creationTime"))
                en = as_dt(s.get("endTime") or s.get("finishTime"))
                s["_startLocal"] = self._to_local_iso(st, tz)
                s["_endLocal"] = self._to_local_iso(en, tz)
        except Exception:
            pass

        return hydrated[:limit]

    # ---------------------------
    # EXTRACCIÓN DE MÉTRICAS GB
    # ---------------------------
    async def _get_task_sessions(self, session_id: str, limit: int = 500) -> List[dict]:
        """
        Lee /sessions/{id}/taskSessions (algunos servers devuelven {data:[...]}).
        Si no hubiese, intentamos /taskSessions?sessionId=<id> como fallback.
        """
        data = await self._get_json(
            f"{self.base_url}/api/v1/sessions/{session_id}/taskSessions",
            params={"limit": limit}
        )
        items: List[dict] = []
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            items = data["data"]
        elif isinstance(data, list):
            items = data

        if not items:
            # Fallback alterno soportado en varios builds
            data2 = await self._get_json(
                f"{self.base_url}/api/v1/taskSessions",
                params={"sessionId": session_id, "limit": limit}
            )
            if isinstance(data2, dict) and isinstance(data2.get("data"), list):
                items = data2["data"]
            elif isinstance(data2, list):
                items = data2

        return items or []

    def _extract_triplet_from_obj(self, obj: Any) -> Tuple[float, float, float]:
        """
        Extrae processed/read/transferred desde layouts comunes:
          - statistics.{processedData|readData|transferredData}
          - statistics.{processed|read|transferred}
          - progress.{processedSize|readSize|transferedSize}
          - campos planos {processed, dataRead|read, transferred}
        Devuelve SIEMPRE en GB y nunca None (cae a 0.0).
        """
        if not isinstance(obj, dict):
            return (0.0, 0.0, 0.0)

        def get_stat(d: dict, *keys):
            for k in keys:
                if k in d and d[k] is not None:
                    return d[k]
            return None

        st = obj.get("statistics") or obj.get("progress") or {}
        processed = get_stat(st, "processedData", "processed", "processedSize") or obj.get("processed")
        read = get_stat(st, "readData", "read", "readSize") or obj.get("dataRead") or obj.get("read")
        # ojo: en taskSessions suele venir "transferedSize" (sin segunda r)
        xfer = get_stat(st, "transferredData", "transferred", "transferedSize") or obj.get("transferred")

        pg = self._gb(processed) or 0.0
        rg = self._gb(read) or 0.0
        tg = self._gb(xfer) or 0.0
        return float(pg), float(rg), float(tg)

    def _sum_task_triplets(self, tasks: List[dict]) -> Tuple[float, float, float]:
        total_p = total_r = total_t = 0.0
        for t in tasks:
            p, r, x = self._extract_triplet_from_obj(t)
            total_p += p
            total_r += r
            total_t += x
        return (round(total_p, 2), round(total_r, 2), round(total_t, 2))

    async def get_session_with_stats(self, session_id: str) -> dict:
        """
        Vista enriquecida de la sesión:
          - status ('success'/'warning'/'error'/'running'/'unknown')
          - start_time/end_time/duration_sec
          - processed_gb/read_gb/transferred_gb  (nunca null; 0.0 si faltan)
          - run_by
        Si la sesión no trae estadísticas, suma desde /taskSessions o /taskSessions?sessionId=...
        """
        base = await self._get_session_detail_any(session_id)
        if not isinstance(base, dict):
            return {
                "session_uid": session_id,
                "status": "unknown",
                "processed_gb": 0.0,
                "read_gb": 0.0,
                "transferred_gb": 0.0,
                "duration_sec": 0,
            }

        # outcome simple
        def norm(x): return (str(x) if x is not None else "").strip().lower()
        status = None
        rblk = base.get("result") or base.get("lastResult")
        if isinstance(rblk, dict):
            status = norm(rblk.get("result") or rblk.get("status") or rblk.get("state") or rblk.get("message"))
        if not status:
            status = norm(base.get("status") or base.get("state"))
        if any(k in (status or "") for k in ("error", "fail")):
            status = "error"
        elif "warn" in (status or ""):
            status = "warning"
        elif any(k in (status or "") for k in ("success", "ok", "complete", "finished", "stopped")):
            status = "success"
        elif any(k in (status or "") for k in ("running", "inprogress", "in progress")):
            status = "running"
        else:
            status = "unknown"

        # tiempos/duración
        st = as_dt(base.get("startTime") or base.get("creationTime"))
        en = as_dt(base.get("endTime") or base.get("finishTime"))
        dur = int((en - st).total_seconds()) if (st and en) else 0

        # estadísticas directas
        p0, r0, t0 = self._extract_triplet_from_obj(base)

        # si falta todo, probar tasks
        if p0 == 0.0 and r0 == 0.0 and t0 == 0.0:
            tasks = await self._get_task_sessions(session_id, limit=500)
            p1, r1, t1 = self._sum_task_triplets(tasks)
            p0, r0, t0 = p1, r1, t1

        run_by = self._pick_run_by(base) or None

        return {
            "session_uid": base.get("id") or session_id,
            "job_id": base.get("jobId") or base.get("jobUid") or base.get("jobUID"),
            "job_name": base.get("name") or base.get("jobName"),
            "session_type": base.get("sessionType") or base.get("type"),
            "status": status,
            "start_time": st.isoformat() if isinstance(st, datetime) else None,
            "end_time": en.isoformat() if isinstance(en, datetime) else None,
            "duration_sec": dur,
            "processed_gb": p0,
            "read_gb": r0,
            "transferred_gb": t0,
            "run_by": run_by,
            "raw": base,
        }

    async def session_totals(self, session_id: str) -> Optional[dict]:
        info = await self.get_session_with_stats(session_id)
        if not isinstance(info, dict):
            return None
        return {
            "processed_gb": float(info.get("processed_gb") or 0.0),
            "read_gb": float(info.get("read_gb") or 0.0),
            "transferred_gb": float(info.get("transferred_gb") or 0.0),
            "duration_sec": int(info.get("duration_sec") or 0),
            "status": (info.get("status") or "unknown"),
        }

    # ---------------------------
    # LISTAS “DATA-ONLY” PARA DASHBOARD / USUARIO
    # ---------------------------
    async def list_data_sessions(
        self,
        days: int = 7,
        limit: int = 500,
        min_gb: float = 0.01,
        types_csv: Optional[str] = None,
        job_name_contains: str = "",
    ) -> List[dict]:
        """
        Devuelve sesiones recientes que MUEVEN datos (tras enriquecer con taskSessions si hace falta).
        Filtros:
          - days: ventana
          - min_gb: umbral mínimo para considerar que hubo datos
          - types_csv: "Backup,Replica" para forzar tipos; si None, usamos heurística
          - job_name_contains: filtro por nombre del job (contenga)
        """
        # Traemos sesiones recientes cacheadas (implementación propia del cliente)
        raw = await self._recent_sessions_cached(limit=2000)
        cutoff = datetime.utcnow() - timedelta(days=max(0, days))

        types = None
        if types_csv:
            types = {t.strip().lower() for t in types_csv.split(",") if t.strip()}

        out: List[dict] = []
        for s in raw:
            st = as_dt(s.get("startTime") or s.get("creationTime"))
            if st and st < cutoff:
                continue

            jname = (s.get("name") or s.get("jobName") or "").strip()
            if job_name_contains and job_name_contains.lower() not in jname.lower():
                continue

            stype = s.get("sessionType") or s.get("type")
            # Filtrado por tipos
            if types is not None:
                if _norm(stype) not in types:
                    continue
            else:
                if not _looks_data_moving(stype, jname):
                    continue

            sid = s.get("id") or s.get("sessionId")
            info = await self.get_session_with_stats(str(sid)) if sid else None
            if not isinstance(info, dict):
                continue

            gb = (info.get("processed_gb") or 0.0) + (info.get("read_gb") or 0.0) + (info.get("transferred_gb") or 0.0)
            if float(gb) < float(min_gb):
                continue

            out.append(info)
            if len(out) >= limit:
                break

        out.sort(key=lambda x: (as_dt(x.get("start_time")) or datetime.min), reverse=True)
        return out

    async def list_user_activity(
        self,
        user: str,
        days: int = 30,
        limit: int = 500,
        min_gb: float = 0.0,
        types_csv: Optional[str] = None,
    ) -> List[dict]:
        """
        Sesiones ejecutadas por 'user' (run_by contiene user), filtradas a data-moving y min_gb.
        """
        who = _norm(user)
        raw = await self._recent_sessions_cached(limit=2000)
        cutoff = datetime.utcnow() - timedelta(days=max(0, days))
        types = None
        if types_csv:
            types = {t.strip().lower() for t in types_csv.split(",") if t.strip()}

        out: List[dict] = []
        for s in raw:
            st = as_dt(s.get("startTime") or s.get("creationTime"))
            if st and st < cutoff:
                continue

            rb = _norm(self._pick_run_by(s))
            if who and who not in rb:
                continue

            stype = s.get("sessionType") or s.get("type")
            jname = (s.get("name") or s.get("jobName") or "").strip()
            if types is not None:
                if _norm(stype) not in types:
                    continue
            else:
                if not _looks_data_moving(stype, jname):
                    continue

            sid = s.get("id") or s.get("sessionId")
            info = await self.get_session_with_stats(str(sid)) if sid else None
            if not isinstance(info, dict):
                continue

            gb = (info.get("processed_gb") or 0.0) + (info.get("read_gb") or 0.0) + (info.get("transferred_gb") or 0.0)
            if float(gb) < float(min_gb):
                continue

            out.append(info)
            if len(out) >= limit:
                break

        out.sort(key=lambda x: (as_dt(x.get("start_time")) or datetime.min), reverse=True)
        return out
