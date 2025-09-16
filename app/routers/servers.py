# app/routers/servers.py
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import Session, select

from ..database import get_session
from ..security import get_current_user
from ..models import Server, ServerCreate, ServerRead, User

router = APIRouter(prefix="/servers", tags=["servers"])

# ---------- Helpers ----------
def _assert_admin(u: User):
    if not u.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Solo administradores"
        )

def _apply_patch(s: Server, data: Dict[str, Any]):
    for key in ("name", "base_url", "username", "password", "verify_tls", "enabled"):
        if key in data:
            setattr(s, key, data[key])

# ---------- Endpoints ----------
@router.get("", response_model=List[ServerRead])
def list_servers(
    enabled: Optional[bool] = Query(
        default=None, description="Filtra por enabled=true/false si se indica"
    ),
    session: Session = Depends(get_session),
    current: User = Depends(get_current_user),
):
    """
    Lista servidores. Cualquier usuario autenticado puede verlos para poblar filtros.
    El enforcement de acceso por servidor se hace en los endpoints de datos (reports/veeam).
    """
    q = select(Server).order_by(Server.id)
    if enabled is not None:
        q = q.where(Server.enabled == enabled)
    rows = session.exec(q).all()
    return [ServerRead.model_validate(x) for x in rows]

@router.get("/{server_id}", response_model=ServerRead)
def get_server(
    server_id: int,
    session: Session = Depends(get_session),
    current: User = Depends(get_current_user),
):
    s = session.get(Server, server_id)
    if not s:
        raise HTTPException(status_code=404, detail="Servidor no existe")
    return ServerRead.model_validate(s)

@router.post("", response_model=ServerRead, status_code=201)
def create_server(
    payload: ServerCreate,
    session: Session = Depends(get_session),
    current: User = Depends(get_current_user),
):
    _assert_admin(current)
    exists = session.exec(select(Server).where(Server.name == payload.name)).first()
    if exists:
        raise HTTPException(status_code=400, detail="Ya existe un servidor con ese nombre")
    s = Server(**payload.model_dump())
    session.add(s)
    session.commit()
    session.refresh(s)
    return ServerRead.model_validate(s)

@router.patch("/{server_id}", response_model=ServerRead)
def update_server(
    server_id: int,
    patch: Dict[str, Any],
    session: Session = Depends(get_session),
    current: User = Depends(get_current_user),
):
    _assert_admin(current)
    s = session.get(Server, server_id)
    if not s:
        raise HTTPException(status_code=404, detail="Servidor no existe")
    _apply_patch(s, patch or {})
    session.add(s)
    session.commit()
    session.refresh(s)
    return ServerRead.model_validate(s)

@router.delete("/{server_id}", status_code=204)
def delete_server(
    server_id: int,
    session: Session = Depends(get_session),
    current: User = Depends(get_current_user),
):
    _assert_admin(current)
    s = session.get(Server, server_id)
    if not s:
        return
    session.delete(s)
    session.commit()
    return
