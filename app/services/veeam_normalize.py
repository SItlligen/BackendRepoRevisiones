# app/services/veeam_normalize.py
from __future__ import annotations
from typing import Optional, Dict, Any
from .veeam_helpers import as_dt, gb

def _pick_run_by(s: Dict[str, Any]) -> Optional[str]:
    """Heurística para detectar quién ejecutó la sesión."""
    cand = None

    initiator = s.get("initiator") or s.get("startedBy") or s.get("triggeredBy")
    if isinstance(initiator, dict):
        cand = (
            initiator.get("userName")
            or initiator.get("username")
            or initiator.get("name")
            or initiator.get("account")
        )

    cand = cand or s.get("userName") or s.get("username") or s.get("createdBy") or s.get("owner") or s.get("ownerName")

    details = s.get("details") or s.get("summary") or {}
    if not cand and isinstance(details, dict):
        cand = details.get("user") or details.get("initiator") or details.get("startedBy")

    if isinstance(cand, str):
        cand = cand.strip()
    return cand or None


# --------- outcome con prioridad correcta y más fuentes ---------
def _normalize_outcome(s: Dict[str, Any]) -> str:
    """
    Devuelve 'success' | 'warning' | 'error' | 'stopped' | 'running' | 'unknown'
    Prioriza un resultado explícito por sobre estados operativos.
    Orden de búsqueda (de mayor a menor prioridad):
      1) s.result / s.lastResult (dict o string)
      2) s.summary.result / s.details.result (dict o string)
      3) s.status (string)
      4) s.state (string)
    Además, si en el 'message' aparece 'warning'/'error', se refleja.
    """
    def norm(x: Any) -> str:
        return (str(x) if x is not None else "").strip().lower()

    # 1) Resultado detallado “oficial” o inyectado
    res = s.get("result") or s.get("lastResult")

    # 2) Algunas versiones lo ponen dentro de summary/details
    if not res:
        summ = s.get("summary") or s.get("details")
        if isinstance(summ, dict):
            res = summ.get("result") or summ.get("lastResult")

    def read_result_block(block: Any) -> str:
        if isinstance(block, dict):
            # campos típicos: result | status | state | message | outcome | resultType
            out = (
                block.get("result")
                or block.get("status")
                or block.get("state")
                or block.get("outcome")
                or block.get("resultType")
                or block.get("message")
            )
            return norm(out)
        return norm(block)

    outcome = read_result_block(res) if res else ""

    # 3) Si no salió de result/result*, mirar status/state planos
    if not outcome:
        outcome = norm(s.get("status")) or norm(s.get("state"))

    # 4) Mapear sinónimos frecuentes
    syn_success = {
        "success", "succeeded", "ok", "completed successfully", "completed", "finished",
        "passed", "done", "complete", "completed without warnings"
    }
    syn_warning = {
        "warning", "warnings", "completed with warnings", "partial success", "completed warning"
    }
    syn_error = {
        "error", "errors", "failed", "failure", "stopped with error", "fatal", "terminated with error"
    }
    syn_running = {"running", "inprogress", "in progress", "processing", "working"}

    o = outcome
    if o in syn_success:
        return "success"
    if o in syn_warning:
        return "warning"
    if o in syn_error:
        return "error"
    if o in syn_running:
        return "running"

    # 5) Estados operativos “neutros” (si no hay mejor dato)
    if o in {"stopped", "stopping", "queued", "pending"}:
        return "stopped"

    # 6) Si había mensaje embebido con clave de severidad
    if isinstance(res, dict):
        msg = norm(res.get("message"))
        if "warning" in msg:
            return "warning"
        if "error" in msg or "fail" in msg:
            return "error"

    return "unknown"


def normalize_job(j: dict) -> dict:
    return {
        "veeam_uid": j.get("id") or j.get("jobId") or j.get("uid") or j.get("uid64"),
        "name": j.get("name") or j.get("jobName"),
        "type": j.get("type") or j.get("jobType"),
        "enabled": bool(j.get("isEnabled", True)),
        "raw": j,
    }


def normalize_session(s: dict) -> dict:
    # Outcome con prioridad al resultado (el client pudo inyectar 'result')
    status = _normalize_outcome(s)

    # Horas UTC (como suelen venir)
    st = as_dt(s.get("startTime") or s.get("creationTime"))
    en = as_dt(s.get("endTime") or s.get("finishTime"))
    dur = int((en - st).total_seconds()) if (st and en) else 0  # <- nunca None

    # Horas locales del VBR (inyectadas por el client)
    st_local = as_dt(s.get("_startLocal")) if s.get("_startLocal") else None
    en_local = as_dt(s.get("_endLocal"))   if s.get("_endLocal")   else None

    # Stats (pueden venir en statistics o progress; el client ahora fusiona stats del detalle)
    stats = s.get("statistics") or s.get("progress") or {}
    processed = stats.get("processed") or stats.get("processedData") or s.get("processed")
    read = stats.get("read") or stats.get("readData") or s.get("dataRead")
    transferred = stats.get("transferred") or stats.get("transferredData") or s.get("transferred")

    # Contadores
    success_cnt = s.get("success") or stats.get("success")
    warning_cnt = s.get("warning") or stats.get("warnings")
    error_cnt   = s.get("error")   or stats.get("errors")

    # Si no hay contadores, inferir desde el status
    if success_cnt is None and warning_cnt is None and error_cnt is None:
        if status == "success":
            success_cnt, warning_cnt, error_cnt = 1, 0, 0
        elif status == "warning":
            success_cnt, warning_cnt, error_cnt = 0, 1, 0
        elif status == "error":
            success_cnt, warning_cnt, error_cnt = 0, 0, 1
        else:
            success_cnt, warning_cnt, error_cnt = 0, 0, 0

    # Ajuste final: evita 'stopped'/'unknown' si sabemos que terminó sin alertas
    if status in {"stopped", "unknown"}:
        if int(error_cnt or 0) > 0:
            status = "error"
        elif int(warning_cnt or 0) > 0:
            status = "warning"
        else:
            # Si tiene fin o duración y no hay alertas → tratar como success
            status = "success" if (en or dur) else status

    # Métricas en GB: nunca None (caen a 0.0)
    processed_gb = gb(processed) or 0.0
    read_gb = gb(read) or 0.0
    transferred_gb = gb(transferred) or 0.0

    return {
        "session_uid": s.get("id") or s.get("sessionId"),
        "status": status,                    # <- 'success'/'warning'/'error'/'running'
        "start_time": st,                    # UTC (FastAPI lo serializa ISO)
        "end_time": en,                      # UTC
        "start_time_local": st_local,        # Local del VBR (si disponible)
        "end_time_local": en_local,          # Local del VBR (si disponible)
        "duration_sec": dur,                 # <- nunca None
        "success": int(success_cnt or 0),
        "warning": int(warning_cnt or 0),
        "error": int(error_cnt or 0),
        "processed_gb": processed_gb,        # <- nunca None
        "read_gb": read_gb,                  # <- nunca None
        "transferred_gb": transferred_gb,    # <- nunca None
        "run_by": _pick_run_by(s),
        "raw": s,
    }
