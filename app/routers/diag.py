# app/routers/diag.py
from fastapi import APIRouter
from ..services.veeam_client import VeeamClient

router = APIRouter(prefix="/diag", tags=["diagnostics"])

@router.get("/veeam")
async def diag_veeam():
    vc = VeeamClient()
    out = {
        "base_url": vc.base_url,
        "api_version": vc.api_version,
        "auth_mode": getattr(vc, "auth_mode", None) or "settings.veeam_auth_mode",
        "checks": {}
    }
    # serverTime
    try:
        st = await vc.server_time()
        out["checks"]["server_time_ok"] = True
        out["checks"]["server_time"] = st
    except Exception as e:
        out["checks"]["server_time_ok"] = False
        out["checks"]["server_time_error"] = f"{type(e).__name__}: {e}"

    # jobs
    try:
        jobs = await vc.list_jobs(limit=200)
        out["checks"]["jobs_count"] = len(jobs or [])
        if jobs:
            out["checks"]["first_job"] = {
                "id": jobs[0].get("id") or jobs[0].get("jobId") or jobs[0].get("uid"),
                "name": jobs[0].get("name") or jobs[0].get("jobName"),
                "type": jobs[0].get("type") or jobs[0].get("jobType"),
            }
            # sesiones del primero (si hay id)
            jid = out["checks"]["first_job"]["id"]
            if jid:
                try:
                    sess = await vc.list_job_sessions(jid, limit=5)
                    out["checks"]["first_job_sessions"] = len(sess or [])
                except Exception as e:
                    out["checks"]["first_job_sessions_error"] = f"{type(e).__name__}: {e}"
    except Exception as e:
        out["checks"]["jobs_error"] = f"{type(e).__name__}: {e}"

    return out
