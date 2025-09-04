# app/services/veeam/aggregates.py
from __future__ import annotations
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta

from ..veeam_helpers import as_dt
from .sessions import _looks_data_moving, _norm  # reutilizamos helpers

class AggregatesMixin:
    def _infer_simple_outcome(self, s: Dict[str, Any]) -> Optional[str]:
        def norm(x): return (str(x) if x is not None else "").strip().lower()

        st = norm(s.get("status"))
        if st:
            if "error" in st or "fail" in st: return "error"
            if "warn" in st: return "warning"
            if "success" in st or st == "ok" or "completed" in st: return "success"
            if "running" in st or "inprogress" in st or "in progress" in st: return "running"

        res = s.get("result") or s.get("lastResult")
        def read_block(b: Any) -> str:
            if isinstance(b, dict):
                v = b.get("result") or b.get("status") or b.get("state") or b.get("message")
                return norm(v)
            return norm(b)
        rb = read_block(res) if res is not None else ""
        if rb:
            if "error" in rb or "fail" in rb: return "error"
            if "warn" in rb: return "warning"
            if "success" in rb or rb == "ok" or "completed" in rb: return "success"

        st2 = norm(s.get("state"))
        if "error" in st2 or "fail" in st2: return "error"
        if "warn" in st2: return "warning"
        if "running" in st2 or "inprogress" in st2 or "in progress" in st2: return "running"
        if "stopped" in st2 or "finished" in st2 or "completed" in st2: return "success"
        return None

    @staticmethod
    def _as_iso(dt: Optional[datetime]) -> Optional[str]:
        return dt.isoformat() if isinstance(dt, datetime) else None

    def _stats_triplet(self, s: Dict[str, Any]) -> tuple[float, float, float]:
        st = (s.get("statistics") or s.get("progress") or {}) if isinstance(s, dict) else {}
        processed = st.get("processedData") or st.get("processed") or s.get("processed")
        read = st.get("readData") or st.get("read") or s.get("dataRead")
        xfer = st.get("transferredData") or st.get("transferred") or s.get("transferred")
        pg = self._gb(processed) or 0.0
        rg = self._gb(read) or 0.0
        tg = self._gb(xfer) or 0.0
        return float(pg), float(rg), float(tg)

    async def _maybe_enrich_from_detail(self, s: Dict[str, Any], current: dict) -> None:
        try:
            sid = s.get("id") or s.get("sessionId")
            if not sid:
                return
            if (current.get("processed_gb", 0) or 0) > 0: return
            if (current.get("read_gb", 0) or 0) > 0: return
            if (current.get("transferred_gb", 0) or 0) > 0: return
            totals = await self.session_totals(sid)
            if not isinstance(totals, dict): return
            current["processed_gb"]   = float(totals.get("processed_gb") or 0.0)
            current["read_gb"]        = float(totals.get("read_gb") or 0.0)
            current["transferred_gb"] = float(totals.get("transferred_gb") or 0.0)
            if (current.get("last_duration_sec") or 0) == 0:
                current["last_duration_sec"] = int(totals.get("duration_sec") or 0)
            if (current.get("last_result") or "unknown") == "unknown":
                st = totals.get("status")
                if isinstance(st, str) and st:
                    current["last_result"] = st
        except Exception:
            pass

    async def list_jobs_fast(self, days: int = 90, session_limit: int = 400) -> List[dict]:
        sessions = await self._recent_sessions_cached(limit=session_limit)
        cutoff = datetime.utcnow() - timedelta(days=max(0, days))
        by_job: dict[str, dict] = {}

        for s in sessions:
            st = as_dt(s.get("startTime") or s.get("creationTime"))
            if st and st < cutoff:
                continue
            jid = s.get("jobId") or s.get("jobUid") or s.get("jobUID") or s.get("relatedJobId")
            if not jid:
                continue
            cur = by_job.get(jid)
            if cur and cur.get("_st") and st and st <= cur["_st"]:
                continue
            outcome = self._infer_simple_outcome(s) or "unknown"
            en = as_dt(s.get("endTime") or s.get("finishTime"))
            duration = int((en - st).total_seconds()) if (st and en) else 0
            processed_gb, read_gb, transferred_gb = self._stats_triplet(s)
            row = {
                "id": jid,
                "name": (s.get("name") or s.get("jobName") or "Job").strip(),
                "type": s.get("sessionType") or s.get("type") or "Unknown",
                "enabled": True,
                "last_result": outcome,
                "last_start": self._as_iso(st),
                "last_end": self._as_iso(en),
                "last_duration_sec": duration,
                "processed_gb": processed_gb,
                "read_gb": read_gb,
                "transferred_gb": transferred_gb,
                "user_display": (self._pick_run_by(s) or None),
                "_st": st or datetime.min,
            }
            await self._maybe_enrich_from_detail(s, row)
            by_job[jid] = row

        out = list(by_job.values())
        out.sort(key=lambda x: (x.get("last_start") or ""), reverse=True)
        return out

    async def job_last_stats(
        self,
        days: int = 90,
        session_limit: int = 800,
        data_only: bool = False,
        min_gb: float = 0.0,
        types_csv: Optional[str] = None,
    ) -> List[Dict]:
        """
        Para cada job, su última sesión con métricas; GB/duración sin nulls.
        Si data_only=True, filtra por tipos “data-moving” y por min_gb (tras enriquecer si hace falta).
        """
        sessions = await self._recent_sessions_cached(limit=session_limit)
        cutoff = datetime.utcnow() - timedelta(days=max(0, days))
        best: dict[str, dict] = {}

        types = None
        if types_csv:
            types = {t.strip().lower() for t in types_csv.split(",") if t.strip()}

        for s in sessions:
            st = as_dt(s.get("startTime") or s.get("creationTime"))
            if st and st < cutoff:
                continue
            jid = s.get("jobId") or s.get("jobUid") or s.get("jobUID") or s.get("relatedJobId")
            if not jid:
                continue
            prev = best.get(jid)
            if prev and prev["_st"] and st and st <= prev["_st"]:
                continue

            outcome = self._infer_simple_outcome(s) or "unknown"
            processed_gb, read_gb, transferred_gb = self._stats_triplet(s)

            row = {
                "job_id": jid,
                "job_name": (s.get("name") or s.get("jobName") or "Job").strip(),
                "type": s.get("sessionType") or s.get("type") or "Unknown",
                "status": outcome,
                "run_by": self._pick_run_by(s),
                "start": self._as_iso(st),
                "processed_gb": processed_gb,
                "read_gb": read_gb,
                "transferred_gb": transferred_gb,
                "_st": st or datetime.min,
                "_raw": s,
            }

            # Enriquecer si hace falta (para poder filtrar por GB reales)
            await self._maybe_enrich_from_detail(s, row)

            # Filtros data_only/min_gb/types
            if data_only:
                stype = s.get("sessionType") or s.get("type")
                if types is not None:
                    if _norm(stype) not in types:
                        continue
                else:
                    if not _looks_data_moving(stype, row["job_name"]):
                        continue
                total_gb = (row["processed_gb"] or 0.0) + (row["read_gb"] or 0.0) + (row["transferred_gb"] or 0.0)
                if float(total_gb) < float(min_gb):
                    continue

            best[jid] = row

        out = list(best.values())
        for r in out:
            r.pop("_raw", None)
            r.pop("_st", None)
        out.sort(key=lambda x: (x.get("start") or ""), reverse=True)
        return out

    async def activity_by_user(self, days: int = 30, session_limit: int = 600) -> List[dict]:
        sessions = await self._recent_sessions_cached(limit=session_limit)
        cutoff = datetime.utcnow() - timedelta(days=max(0, days))
        agg: dict[str, dict] = {}

        for s in sessions:
            st = as_dt(s.get("startTime") or s.get("creationTime"))
            if st and st < cutoff:
                continue

            who = self._pick_run_by(s) or "desconocido"
            outcome = (self._infer_simple_outcome(s) or "").lower()

            a = agg.setdefault(who, {
                "user": who,
                "sessions": 0,
                "success": 0,
                "warning": 0,
                "error": 0,
                "processed_gb": 0.0,
                "read_gb": 0.0,
                "transferred_gb": 0.0,
            })

            a["sessions"] += 1
            if "error" in outcome or "fail" in outcome:
                a["error"] += 1
            elif "warn" in outcome:
                a["warning"] += 1
            elif "success" in outcome or outcome == "ok":
                a["success"] += 1

            pg, rg, tg = self._stats_triplet(s)
            a["processed_gb"] += pg
            a["read_gb"] += rg
            a["transferred_gb"] += tg

        out = list(agg.values())
        out.sort(key=lambda x: (-x["sessions"], x["user"]))
        return out
