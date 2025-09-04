# app/services/veeam/jobs.py
from __future__ import annotations
from typing import Dict, Any, Optional, List
from datetime import datetime, timedelta

from ..veeam_helpers import to_list, as_dt

class JobsMixin:
    """
    Métodos de Jobs + utilidades de sesiones.
    + next_run_for_job(job_id): intenta leer próxima ejecución desde /jobs/{id}.
    + last_session_for_job(job_id): ya está en BaseVeeamClient (si usas ese helper puedes reusarlo).
    """

    # ---------- Métricas por sesión (detalle + taskSessions) ----------
    async def session_totals(self, session_id: str) -> Dict[str, Any]:
        """
        Devuelve métricas sumadas de la sesión:
          processed_gb, read_gb, transferred_gb, duration_sec, status, start, end
        """
        detail = await self._get_json(f"{self.base_url}/api/v1/sessions/{session_id}")
        if not isinstance(detail, dict):
            return {
                "processed_gb": 0.0, "read_gb": 0.0, "transferred_gb": 0.0,
                "duration_sec": 0, "status": "unknown",
                "start": None, "end": None,
            }

        # Stats del detalle, si vienen
        stats = detail.get("statistics") or detail.get("progress") or {}
        processed = stats.get("processedData") or stats.get("processed")
        read = stats.get("readData") or stats.get("read")
        xfer = stats.get("transferredData") or stats.get("transferred")

        processed_gb = self._gb(processed) or 0.0
        read_gb = self._gb(read) or 0.0
        xfer_gb = self._gb(xfer) or 0.0

        # Tiempos
        st = as_dt(detail.get("startTime") or detail.get("creationTime"))
        en = as_dt(detail.get("endTime") or detail.get("finishTime"))
        duration = int((en - st).total_seconds()) if (st and en) else 0

        # Si no hubo bytes a nivel sesión, intentar sumar por taskSessions
        if processed_gb == 0.0 and read_gb == 0.0 and xfer_gb == 0.0:
            tasks = await self._get_json(f"{self.base_url}/api/v1/sessions/{session_id}/taskSessions")
            for t in to_list(tasks):
                tstats = t.get("statistics") or t.get("progress") or {}
                processed_gb += self._gb(tstats.get("processedData") or tstats.get("processed")) or 0.0
                read_gb      += self._gb(tstats.get("readData") or tstats.get("read")) or 0.0
                xfer_gb      += self._gb(tstats.get("transferredData") or tstats.get("transferred")) or 0.0

        # Status “mejor esfuerzo”
        status = None
        if isinstance(detail.get("result"), dict):
            status = detail["result"].get("result") or detail["result"].get("status") or detail["result"].get("state")
        status = (status or detail.get("status") or detail.get("state") or "").strip() or "unknown"
        s = status.lower()
        if "error" in s or "fail" in s: status = "error"
        elif "warn" in s: status = "warning"
        elif "running" in s or "inprogress" in s: status = "running"
        elif "success" in s or s == "ok" or "completed" in s or "finished" in s: status = "success"
        else: status = "unknown"

        return {
            "processed_gb": round(float(processed_gb), 2),
            "read_gb": round(float(read_gb), 2),
            "transferred_gb": round(float(xfer_gb), 2),
            "duration_sec": int(duration),
            "status": status,
            "start": st.isoformat() if isinstance(st, datetime) else None,
            "end": en.isoformat() if isinstance(en, datetime) else None,
        }

    # ---------- Lista “config” de jobs (preferida para autocompletes) ----------
    async def list_jobs(self, limit: int = 500) -> List[dict]:
        items = await self._first_json((
            f"{self.base_url}/api/v1/jobs?limit={limit}",
            f"{self.base_url}/api/v1/backupJobs?limit={limit}",
            f"{self.base_url}/api/v1/replicaJobs?limit={limit}",
        ))
        if isinstance(items, list) and items:
            return items

        # Fallback 1: /jobs/states
        arr = to_list(await self._get_json(f"{self.base_url}/api/v1/jobs/states", params={"limit": limit}))
        if isinstance(arr, list) and arr:
            out = [{
                "id": s.get("id") or s.get("jobId") or s.get("uid") or s.get("uid64"),
                "name": s.get("name") or s.get("jobName"),
                "type": s.get("type") or s.get("jobType"),
                "isEnabled": s.get("isEnabled", True),
                "state": s,
            } for s in arr]
            if out:
                return out

        # Fallback 2: derivar desde /sessions
        arr = to_list(await self._get_json(f"{self.base_url}/api/v1/sessions", params={"limit": 200}))
        if isinstance(arr, list) and arr:
            by_job: Dict[str, dict] = {}
            for s in arr:
                jid = s.get("jobId") or s.get("jobUID") or s.get("jobUid")
                if not jid:
                    continue
                by_job.setdefault(jid, {
                    "id": jid,
                    "name": s.get("name") or s.get("jobName") or "Job",
                    "type": s.get("sessionType") or s.get("type") or "Unknown",
                    "isEnabled": True,
                    "fromSessions": True,
                })
            if by_job:
                return list(by_job.values())
        return []

    # ---------- Jobs “rápidos” desde sesiones cacheadas ----------
    async def list_jobs_from_recent_sessions(self, days: int = 30, limit: int = 1000) -> List[dict]:
        from .aggregates import AggregatesMixin  # sólo para claridad
        return await self.list_jobs_fast(days=days, session_limit=limit)

    # ---------- Obtener un job por id ----------
    async def get_job(self, job_id: str) -> Optional[dict]:
        items = await self._first_json((
            f"{self.base_url}/api/v1/jobs/{job_id}",
            f"{self.base_url}/api/v1/backupJobs/{job_id}",
            f"{self.base_url}/api/v1/replicaJobs/{job_id}",
        ))
        if isinstance(items, dict):
            return items

        for j in await self.list_jobs(limit=2000):
            cid = j.get("id") or j.get("jobId") or j.get("uid") or j.get("uid64")
            if cid and str(cid).lower() == str(job_id).lower():
                return j

        for endpoint in ("jobs/states", "sessions"):
            data = await self._get_json(
                f"{self.base_url}/api/v1/{endpoint}",
                params={"limit": 2000 if endpoint == "jobs/states" else 500},
            )
            for s in (to_list(data) if isinstance(data, (list, dict)) else []):
                cid = s.get("id") or s.get("jobId") or s.get("uid") or s.get("uid64") or s.get("jobUid") or s.get("jobUID")
                if cid and str(cid).lower() == str(job_id).lower():
                    return s
        return None

    # ---------- Buscar ----------
    async def search_jobs(self, name_contains: str, limit: int = 1000) -> List[dict]:
        name = (name_contains or "").strip().lower()
        seen, out = set(), []
        for coll in (await self.list_jobs(limit=limit),):
            for j in to_list(coll):
                nm = (j.get("name") or j.get("jobName") or "").strip()
                if name and name not in nm.lower():
                    continue
                jid = j.get("id") or j.get("jobId") or j.get("uid") or j.get("uid64")
                key = str(jid or nm).lower()
                if key in seen:
                    continue
                seen.add(key)
                out.append({"id": jid, "name": nm})
                if len(out) >= limit:
                    return out
        sess = to_list(await self._get_json(f"{self.base_url}/api/v1/sessions", params={"limit": limit}))
        for s in sess:
            nm = (s.get("name") or s.get("jobName") or "").strip()
            if name and name not in nm.lower():
                continue
            jid = s.get("jobId") or s.get("jobUid") or s.get("jobUID")
            key = str(jid or nm).lower()
            if key in seen:
                continue
            seen.add(key)
            out.append({"id": jid, "name": nm})
            if len(out) >= limit:
                break
        return out

    # ---------- Actividad ----------
    async def list_activity(self, job_name_contains: str, days: int = 7, run_by: Optional[str] = None, limit: int = 500) -> List[dict]:
        name = (job_name_contains or "").strip().lower()
        who = (run_by or "").strip().lower()

        raw = to_list(await self._get_json(f"{self.base_url}/api/v1/sessions", params={"limit": max(limit, 1000)}))
        cutoff = datetime.utcnow() - timedelta(days=max(0, days or 0))

        # Filtrado básico
        filtered = []
        for s in raw:
            nm = (s.get("name") or s.get("jobName") or "").strip()
            if name and name not in nm.lower():
                continue
            st = as_dt(s.get("startTime") or s.get("creationTime"))
            if st and st < cutoff:
                continue
            rb = (self._pick_run_by(s) or "").lower()
            if who and who not in rb:
                continue
            filtered.append(s)

        # Hidratar y normalizar
        hydrated: List[dict] = []
        for s in filtered[:limit]:
            sid = s.get("id") or s.get("sessionId")
            # Si el detalle existe, fusiónalo
            detail = await self._get_json(f"{self.base_url}/api/v1/sessions/{sid}") if sid else None
            self._merge_detail_into_session(s, detail)

            # Inferencia de resultado si falta
            if not s.get("result"):
                try:
                    events = await self._get_session_events_any(sid, limit=50) if hasattr(self, "_get_session_events_any") and sid else []
                except Exception:
                    events = []
                inferred = self._infer_outcome_from(detail, events, s.get("state") or s.get("status"))
                if inferred:
                    s["result"] = {"result": inferred.title()}
                    s["status"] = inferred

            from ..veeam_normalize import normalize_session
            hydrated.append(normalize_session(s))

        return hydrated

    # ---------- Detalle de job ----------
    async def job_detail(self, job_id: str, limit: int = 20) -> Dict[str, Any]:
        job = await self._get_json(f"{self.base_url}/api/v1/jobs/{job_id}") or {}

        sessions = to_list(await self._get_json(f"{self.base_url}/api/v1/sessions", params={"limit": 1000}))
        sessions = [s for s in sessions if (s.get("jobId") == job_id or s.get("relatedJobId") == job_id)]
        sessions.sort(key=lambda s: (as_dt(s.get("startTime") or s.get("creationTime")) or datetime.min), reverse=True)
        sessions = sessions[:limit]

        from ..veeam_normalize import normalize_session
        norm_sessions = [normalize_session(s) for s in sessions]

        if norm_sessions:
            last = norm_sessions[0]
            job_out = {
                "id": job.get("id") or job_id,
                "name": job.get("name") or job.get("jobName") or "Job",
                "type": job.get("type") or job.get("jobType") or (sessions[0].get("sessionType") if sessions else None),
                "enabled": not bool(job.get("isDisabled", False)),
                "last_result": last.get("status"),
                "last_start": last.get("start_time"),
                "last_end": last.get("end_time"),
            }
        else:
            job_out = {
                "id": job.get("id") or job_id,
                "name": job.get("name") or job.get("jobName") or "Job",
                "type": job.get("type") or job.get("jobType"),
                "enabled": not bool(job.get("isDisabled", False)),
                "last_result": None,
                "last_start": None,
                "last_end": None,
            }

        return {"job": job_out, "sessions": norm_sessions}

    # ---------- NUEVO: próxima ejecución ----------
    async def next_run_for_job(self, job_id: str) -> Optional[str]:
        """
        Best-effort: intenta leer en /jobs/{id} campos típicos de próxima ejecución.
        Devuelve ISO si disponible, o None si el servidor no expone la info.
        """
        j = await self.get_job(job_id)
        if not isinstance(j, dict):
            return None

        # candidatos típicos
        for key in ("nextRun", "nextRunTime", "nextExecutionTime", "nextStartTime"):
            val = j.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()

        sched = j.get("schedule") or j.get("scheduling") or {}
        if isinstance(sched, dict):
            for key in ("nextRun", "nextRunTime", "nextExecutionTime", "nextStartTime"):
                val = sched.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()

        # algunos devuelven un bloque "periodicity"/"daily"/"weekly" con "nextOccurrence"
        for cand in ("periodicity", "daily", "weekly", "monthly"):
            blk = sched.get(cand) if isinstance(sched, dict) else None
            if isinstance(blk, dict):
                val = blk.get("nextOccurrence") or blk.get("nextRunTime")
                if isinstance(val, str) and val.strip():
                    return val.strip()

        return None
