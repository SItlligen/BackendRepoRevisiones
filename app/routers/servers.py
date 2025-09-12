# app/routers/servers.py
from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, update, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..database import get_session
from ..models import Server, User, UserServer, Job, JobSession
from ..schemas import ServerCreate, ServerUpdate, ServerRead
from ..security import get_current_user, permitted_server_ids
from ..services.crypto import encrypt_secret, is_ciphertext

router = APIRouter(prefix="/servers", tags=["servers"])

# ----------------- Helpers -----------------
def _ensure_admin(user: User) -> None:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Solo admin")

def _server_or_404(session: Session, server_id: int) -> Server:
    s = session.get(Server, server_id)
    if not s:
        raise HTTPException(status_code=404, detail="Server not found")
    return s

def _ensure_access(user: User, session: Session, server_id: int) -> None:
    if user.is_admin:
        return
    if server_id not in set(permitted_server_ids(user, session)):
        # 404 para no filtrar existencia
        raise HTTPException(status_code=404, detail="Server not found")

def _as_read(s: Server) -> ServerRead:
    return ServerRead(
        id=s.id,
        name=s.name,
        base_url=s.base_url,
        username=s.username,      # nunca exponer password
        verify_tls=s.verify_tls,
        enabled=s.enabled,
    )

def _count(session: Session, stmt) -> int:
    """Cuenta robusta compatible con distintas versiones de SQLAlchemy/SQLModel."""
    res = session.exec(stmt)
    if hasattr(res, "scalar_one_or_none"):
        val = res.scalar_one_or_none()
        return int(val or 0)
    row = res.first()
    if row is None:
        return 0
    if isinstance(row, (list, tuple)):
        return int(row[0])
    try:
        return int(row)
    except Exception:
        try:
            return int(tuple(row)[0])
        except Exception:
            return 0

# ----------------- Endpoints -----------------
@router.get("", response_model=List[ServerRead])
def list_servers(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    """
    Lista servidores visibles para el usuario.
    - Admin: todos
    - No-admin: sólo asignados (UserServer)
    """
    if user.is_admin:
        rows = session.exec(select(Server).order_by(Server.name)).all()
    else:
        ids = permitted_server_ids(user, session)
        if not ids:
            return []
        rows = session.exec(
            select(Server).where(Server.id.in_(ids)).order_by(Server.name)
        ).all()
    return [_as_read(s) for s in rows]

@router.post("", response_model=ServerRead)
def create_server_ep(
    data: ServerCreate,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    """Crea un servidor (password cifrada). Sólo admin."""
    _ensure_admin(user)
    s = Server(
        name=data.name,
        base_url=data.base_url,
        username=data.username,
        password=encrypt_secret(data.password),
        verify_tls=data.verify_tls,
        enabled=data.enabled,
    )
    session.add(s)
    session.commit()
    session.refresh(s)
    return _as_read(s)

@router.get("/{server_id}", response_model=ServerRead)
def get_server(
    server_id: int,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    """Detalle del servidor (sin password). Respeta permisos."""
    s = _server_or_404(session, server_id)
    _ensure_access(user, session, server_id)
    return _as_read(s)

@router.patch("/{server_id}", response_model=ServerRead)
def update_server_partial(
    server_id: int,
    data: ServerUpdate,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    """
    Actualización parcial del servidor.
    Si viene `password`, se re-cifra. Sólo admin.
    """
    _ensure_admin(user)
    s = _server_or_404(session, server_id)

    if data.name is not None:
        s.name = data.name
    if data.base_url is not None:
        s.base_url = data.base_url
    if data.username is not None:
        s.username = data.username
    if data.password is not None:
        s.password = encrypt_secret(data.password)
    if data.verify_tls is not None:
        s.verify_tls = data.verify_tls
    if data.enabled is not None:
        s.enabled = data.enabled

    session.add(s)
    session.commit()
    session.refresh(s)
    return _as_read(s)

@router.delete("/{server_id}")
def delete_server(
    server_id: int,
    force: bool = Query(False, description="Forzar eliminación desasignando usuarios y referencias"),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    """
    Elimina un servidor. Sólo admin.
    - Si hay referencias (UserServer/Job/JobSession) y force=False => 409.
    - Si force=True: borra asociaciones y pone server_id=NULL en Job/JobSession.
    """
    _ensure_admin(user)
    s = _server_or_404(session, server_id)

    users_cnt = _count(session, select(func.count()).select_from(UserServer).where(UserServer.server_id == server_id))
    jobs_cnt  = _count(session, select(func.count()).select_from(Job).where(Job.server_id == server_id))
    sess_cnt  = _count(session, select(func.count()).select_from(JobSession).where(JobSession.server_id == server_id))

    if (users_cnt or jobs_cnt or sess_cnt) and not force:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "No se puede eliminar: hay referencias activas.",
                "user_links": users_cnt,
                "jobs_linked": jobs_cnt,
                "sessions_linked": sess_cnt,
                "hint": "Usa ?force=true para desasignar y eliminar, o quita las referencias primero.",
            },
        )

    try:
        if users_cnt:
            session.exec(delete(UserServer).where(UserServer.server_id == server_id))
        if jobs_cnt:
            session.exec(
                update(Job)
                .where(Job.server_id == server_id)
                .values(server_id=None)
                .execution_options(synchronize_session=False)
            )
        if sess_cnt:
            session.exec(
                update(JobSession)
                .where(JobSession.server_id == server_id)
                .values(server_id=None)
                .execution_options(synchronize_session=False)
            )

        session.delete(s)
        session.commit()
    except IntegrityError as e:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail="No se pudo eliminar por referencias activas (FK). Intenta con ?force=true."
        ) from e

    return {
        "ok": True,
        "unlinked_users": users_cnt,
        "jobs_unlinked": jobs_cnt,
        "sessions_unlinked": sess_cnt,
    }

@router.post("/secure/re-encrypt")
def reencrypt_passwords(
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
):
    """
    Admin-only. Recorre todos los servers y:
      - Si la password está en texto plano -> la cifra y guarda.
      - Si ya está cifrada o vacía -> la salta.
    """
    _ensure_admin(user)

    servers = session.exec(select(Server)).all()
    changed = 0
    skipped = 0

    for s in servers:
        raw = s.password or ""
        if not raw or is_ciphertext(raw):
            skipped += 1
            continue
        s.password = encrypt_secret(raw)
        session.add(s)
        changed += 1

    session.commit()
    return {"total": len(servers), "encrypted_now": changed, "already_encrypted_or_empty": skipped}
