# app/services/jobs_service.py
from __future__ import annotations
from typing import Optional, List, Dict, Any, Tuple
from sqlmodel import Session, select
from fastapi import HTTPException
from sqlalchemy import false
import io, csv, json

from ..models import Job, JobSession, User, UserServer, Server as Srv
from ..security import permitted_server_ids
from ..services.veeam_client import VeeamClient
from ..services.crypto import try_decrypt_secret


# ----------------- Helpers de consulta/autorización -----------------

def authorized_jobs_query(session: Session, user: User, server_id: Optional[int]):
    """
    - No admin: sólo jobs de servers permitidos (+ jobs sin server_id).
    - Admin: todos, con filtro opcional por server_id.
    """
    q = select(Job).order_by(Job.name)

    if not user.is_admin:
        allowed = permitted_server_ids(user, session)
        if allowed:
            q = q.where(Job.server_id.in_(allowed) | (Job.server_id.is_(None)))
        else:
            q = q.where(Job.server_id.is_(None))

        if server_id is not None:
            if server_id not in allowed:
                return select(Job).where(false())
            q = q.where(Job.server_id == server_id)
    else:
        if server_id is not None:
            q = q.where(Job.server_id == server_id)

    return q


def build_user_maps_for_servers(
    session: Session, server_ids: set[int], current_user: User
) -> Tuple[Dict[int, List[str]], Dict[int, List[str]]]:
    usernames_by_server: Dict[int, List[str]] = {}
    fullnames_by_server: Dict[int, List[str]] = {}

    if not server_ids:
        return usernames_by_server, fullnames_by_server

    if current_user.is_admin:
        rows = session.exec(
            select(User.username, User.full_name, UserServer.server_id)
            .join(UserServer, UserServer.user_id == User.id)
            .where(UserServer.server_id.in_(server_ids))
        ).all()
        for uname, fname, sid in rows:
            usernames_by_server.setdefault(sid, []).append(uname)
            fullnames_by_server.setdefault(sid, []).append((fname or uname))
    else:
        for sid in server_ids:
            usernames_by_server[sid] = [current_user.username]
            fullnames_by_server[sid] = [current_user.full_name or current_user.username]
    return usernames_by_server, fullnames_by_server


def job_to_enriched_dict(
    j: Job,
    user: User,
    unames: Dict[int, List[str]],
    fnames: Dict[int, List[str]],
) -> Dict[str, Any]:
    item = j.model_dump()
    sid = j.server_id

    if sid is not None:
        names = unames.get(sid, [])
        fulls = fnames.get(sid, [])
    else:
        names = [] if user.is_admin else [user.username]
        fulls = [] if user.is_admin else [user.full_name or user.username]

    item["usernames"] = names
    item["user_full_names"] = fulls
    item["user_display"] = ", ".join(fulls) if user.is_admin else (user.full_name or user.username)
    return item


# ----------------- Services (lógica) -----------------

def list_jobs_service(
    session: Session,
    user: User,
    server_id: Optional[int],
    include_users: bool,
):
    rows: List[Job] = session.exec(authorized_jobs_query(session, user, server_id)).all()
    if not include_users:
        return rows

    server_ids = {j.server_id for j in rows if j.server_id is not None}
    unames, fnames = build_user_maps_for_servers(session, server_ids, user)
    return [job_to_enriched_dict(j, user, unames, fnames) for j in rows]


def job_detail_service(
    session: Session,
    user: User,
    job_id: str,
    last: int,
) -> Dict[str, Any]:
    job = session.get(Job, job_id)
    if not job:
        raise HTTPException(404, "Job no encontrado")

    allowed = permitted_server_ids(user, session)
    if not user.is_admin and job.server_id is not None and job.server_id not in allowed:
        raise HTTPException(404, "Job no encontrado")

    q = (
        select(JobSession)
        .where(JobSession.job_id == job_id)
        .order_by(JobSession.start_time.desc())
        .limit(last)
    )
    sessions = session.exec(q).all()
    return {"job": job, "sessions": sessions}


def export_rows(session: Session, user: User, server_id: Optional[int]) -> List[Job]:
    return session.exec(authorized_jobs_query(session, user, server_id)).all()


def export_jobs_json(session: Session, rows: List[Job], include_server: bool):
    if not include_server:
        return rows

    srv_map = {s.id: s.name for s in session.exec(select(Srv)).all()}
    out = []
    for j in rows:
        d = j.model_dump()
        d["server_id"] = j.server_id
        d["server_name"] = srv_map.get(j.server_id) if j.server_id is not None else None
        out.append(d)
    return out


def export_jobs_csv(session: Session, rows: List[Job], include_server: bool) -> str:
    srv_map = {s.id: s.name for s in session.exec(select(Srv)).all()}
    buf = io.StringIO()
    w = csv.writer(buf)

    headers = (["server_id", "server_name"] if include_server else []) + [
        "id", "name", "type", "enabled", "last_result", "last_start", "last_end",
        "duration_sec", "processed_gb", "read_gb", "transferred_gb",
    ]
    w.writerow(headers)

    for j in rows:
        prefix = (
            [j.server_id or "", srv_map.get(j.server_id, "") if j.server_id else ""]
            if include_server else []
        )
        w.writerow(prefix + [
            j.id, j.name, j.type or "", j.enabled,
            j.last_result or "", j.last_start or "", j.last_end or "",
            j.last_duration_sec or 0, j.processed_gb or 0, j.read_gb or 0, j.transferred_gb or 0,
        ])

    return buf.getvalue()


async def sync_jobs_service(
    session: Session,
    user: User,
    limit_sessions: int,
    server_id: Optional[int],
) -> Dict[str, Any]:
    """
    /jobs/sync con soporte de credenciales por servidor y persistencia de run_by.
    """
    allowed = permitted_server_ids(user, session)
    if server_id is not None and (not user.is_admin and server_id not in allowed):
        raise HTTPException(403, "No autorizado para este servidor")

    base_url = verify_tls = username = password = None
    if server_id is not None:
        s = session.get(Srv, server_id)
        if not s or not s.enabled:
            raise HTTPException(400, "Servidor inválido o deshabilitado")
        base_url = s.base_url
        verify_tls = s.verify_tls
        username = s.username
        password = try_decrypt_secret(s.password)  # descifra si corresponde

    vc = VeeamClient(base_url=base_url, verify_tls=verify_tls, username=username, password=password)
    jobs = await vc.list_jobs()
    saved = 0

    for j in jobs:
        nj = vc.normalize_job(j)
        if not nj.get("veeam_uid") or not nj.get("name"):
            continue

        # UPSERT Job
        db_job = session.exec(select(Job).where(Job.veeam_uid == nj["veeam_uid"])).first()
        if not db_job:
            db_job = Job(
                veeam_uid=nj["veeam_uid"],
                name=nj.get("name"),
                type=nj.get("type"),
                enabled=nj.get("enabled", True),
                raw=json.dumps(nj.get("raw", {}), ensure_ascii=False),
                server_id=server_id if server_id is not None else None,
            )
            session.add(db_job)
            session.flush()
        else:
            db_job.name = nj.get("name", db_job.name)
            db_job.type = nj.get("type", db_job.type)
            db_job.enabled = nj.get("enabled", db_job.enabled)
            if server_id is not None:
                db_job.server_id = server_id
            if isinstance(nj.get("raw"), dict):
                db_job.raw = json.dumps(nj["raw"], ensure_ascii=False)

        # Sesiones
        if limit_sessions > 0:
            sess = await vc.list_job_sessions(nj["veeam_uid"], limit=limit_sessions)
            norm = [vc.normalize_session(s) for s in (sess or [])]

            if norm:
                last = norm[0]
                db_job.last_result = (last.get("status") or "") or db_job.last_result
                db_job.last_start = last.get("start_time") or db_job.last_start
                db_job.last_end = last.get("end_time") or db_job.last_end
                db_job.last_duration_sec = last.get("duration_sec") or db_job.last_duration_sec
                if last.get("processed_gb") is not None:
                    db_job.processed_gb = last.get("processed_gb")
                if last.get("read_gb") is not None:
                    db_job.read_gb = last.get("read_gb")
                if last.get("transferred_gb") is not None:
                    db_job.transferred_gb = last.get("transferred_gb")

            for s in norm:
                sid = s.get("session_uid")
                if not sid:
                    continue
                db_s = session.exec(select(JobSession).where(JobSession.session_uid == sid)).first()
                if not db_s:
                    db_s = JobSession(
                        job_id=db_job.id,
                        session_uid=sid,
                        status=s.get("status"),
                        start_time=s.get("start_time"),
                        end_time=s.get("end_time"),
                        duration_sec=s.get("duration_sec"),
                        success=s.get("success"),
                        warning=s.get("warning"),
                        error=s.get("error"),
                        processed_gb=s.get("processed_gb"),
                        read_gb=s.get("read_gb"),
                        transferred_gb=s.get("transferred_gb"),
                        run_by=s.get("run_by"),  # ⬅️ persistimos quién ejecutó
                        raw=json.dumps(s.get("raw", s), ensure_ascii=False),
                        server_id=server_id,
                    )
                    session.add(db_s)
                else:
                    db_s.status = s.get("status", db_s.status)
                    db_s.start_time = s.get("start_time", db_s.start_time)
                    db_s.end_time = s.get("end_time", db_s.end_time)
                    db_s.duration_sec = s.get("duration_sec", db_s.duration_sec)
                    db_s.success = s.get("success", db_s.success)
                    db_s.warning = s.get("warning", db_s.warning)
                    db_s.error = s.get("error", db_s.error)
                    if s.get("processed_gb") is not None:
                        db_s.processed_gb = s.get("processed_gb")
                    if s.get("read_gb") is not None:
                        db_s.read_gb = s.get("read_gb")
                    if s.get("transferred_gb") is not None:
                        db_s.transferred_gb = s.get("transferred_gb")
                    if s.get("run_by") is not None:
                        db_s.run_by = s.get("run_by")  # ⬅️ actualización
                    if isinstance(s.get("raw"), (dict, list)):
                        db_s.raw = json.dumps(s["raw"], ensure_ascii=False)
                    if server_id is not None:
                        db_s.server_id = server_id

        saved += 1

    session.commit()
    return {"saved": saved}
