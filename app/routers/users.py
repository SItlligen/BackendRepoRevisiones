# app/routers/users.py
from typing import List, Optional
from datetime import datetime, timedelta
import os
import json

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlmodel import Session, select, delete

from ..database import get_session
from ..security import get_current_user, hash_password
from ..models import User, UserServer, Server

router = APIRouter(prefix="/users", tags=["users"])

# TTL (en segundos) para considerar "conectado"
ONLINE_TTL_SEC = int(os.getenv("ONLINE_TTL_SEC", "30"))

# ==== Schemas ====
class UserOut(BaseModel):
    id: int
    username: str
    full_name: Optional[str] = None
    is_admin: bool
    is_active: bool
    server_ids: List[int] = Field(default_factory=list)
    online: bool
    last_seen: Optional[str] = None  # ISO8601
    client_codes: List[str] = Field(default_factory=list)  # NUEVO

class UserCreate(BaseModel):
    username: str
    full_name: Optional[str] = None
    password: str = Field(min_length=6)
    is_admin: bool = False
    is_active: bool = True
    server_ids: List[int] = Field(default_factory=list)
    # IMPORTANTE: por defecto vacío (no comodín implícito)
    client_codes: List[str] = Field(default_factory=list)  # NUEVO

class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    is_admin: Optional[bool] = None
    is_active: Optional[bool] = None
    server_ids: Optional[List[int]] = None
    client_codes: Optional[List[str]] = None  # NUEVO

class PasswordUpdate(BaseModel):
    password: str = Field(min_length=6)

# ==== Helpers ====
def _user_to_out(session: Session, u: User, *, now: Optional[datetime] = None) -> UserOut:
    rows = session.exec(
        select(UserServer.server_id).where(UserServer.user_id == u.id)
    ).all()
    server_ids = [r[0] if isinstance(r, (tuple, list)) else r for r in rows]

    _now = now or datetime.utcnow()
    online = False
    if getattr(u, "last_seen", None) is not None:
        # last_seen se guarda naive (UTC). Comparamos con utcnow() naive.
        online = (_now - u.last_seen) <= timedelta(seconds=ONLINE_TTL_SEC)

    # Parsear client_codes (texto JSON -> list)
    try:
        codes = json.loads(u.client_codes) if getattr(u, "client_codes", None) else []
        if not isinstance(codes, list):
            codes = []
    except Exception:
        codes = []

    return UserOut(
        id=u.id,
        username=u.username,
        full_name=u.full_name,
        is_admin=u.is_admin,
        is_active=u.is_active,
        server_ids=server_ids,
        online=online,
        # Exportamos como ISO y añadimos "Z" para indicar UTC.
        last_seen=(u.last_seen.isoformat() + "Z") if u.last_seen else None,
        client_codes=[str(c) for c in codes],  # NUEVO
    )

def _assert_admin(u: User):
    if not u.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Solo administradores"
        )

def _validate_servers_exist(session: Session, server_ids: List[int]):
    if not server_ids:
        return
    rows = session.exec(
        select(Server.id).where(Server.id.in_(server_ids))
    ).all()
    found = set([r[0] if isinstance(r, (tuple, list)) else r for r in rows])
    missing = [sid for sid in server_ids if sid not in found]
    if missing:
        raise HTTPException(status_code=400, detail=f"server_ids inexistentes: {missing}")

def _validate_codes_for_user(is_admin: bool, codes: List[str]) -> List[str]:
    """
    - Admin: puede tener lista vacía o incluir '*' si quiere.
    - No-admin: lista OBLIGATORIA, y NO puede incluir '*'.
    """
    norm = [str(c).strip().lower() for c in (codes or []) if str(c).strip()]
    if is_admin:
        return norm  # sin restricciones
    if not norm:
        raise HTTPException(status_code=400, detail="client_codes requerido para usuarios no admin")
    if "*" in norm:
        raise HTTPException(status_code=400, detail="'*' solo permitido para administradores")
    return norm

# ==== Endpoints ====
@router.get("", response_model=List[UserOut])
def list_users(
    session: Session = Depends(get_session),
    current: User = Depends(get_current_user),
):
    _assert_admin(current)
    now = datetime.utcnow()
    users = session.exec(select(User).order_by(User.id)).all()
    return [_user_to_out(session, u, now=now) for u in users]

@router.post("", response_model=UserOut, status_code=201)
def create_user(
    payload: UserCreate,
    session: Session = Depends(get_session),
    current: User = Depends(get_current_user),
):
    _assert_admin(current)

    exists = session.exec(
        select(User).where(User.username == payload.username)
    ).first()
    if exists:
        raise HTTPException(status_code=400, detail="El username ya existe")

    _validate_servers_exist(session, payload.server_ids)

    # Validación de códigos por rol
    norm_codes = _validate_codes_for_user(payload.is_admin, payload.client_codes)

    u = User(
        username=payload.username,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        is_admin=payload.is_admin,
        is_active=payload.is_active,
        last_seen=None,  # se actualizará en el primer request autenticado
        client_codes=json.dumps(norm_codes),  # sin comodín implícito
    )
    session.add(u)
    session.flush()  # para tener u.id

    for sid in payload.server_ids:
        session.add(UserServer(user_id=u.id, server_id=sid))

    session.commit()
    session.refresh(u)
    return _user_to_out(session, u)

@router.get("/{user_id}", response_model=UserOut)
def get_user(
    user_id: int,
    session: Session = Depends(get_session),
    current: User = Depends(get_current_user),
):
    _assert_admin(current)
    u = session.get(User, user_id)
    if not u:
        raise HTTPException(status_code=404, detail="Usuario no existe")
    return _user_to_out(session, u)

@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    payload: UserUpdate,
    session: Session = Depends(get_session),
    current: User = Depends(get_current_user),
):
    _assert_admin(current)
    u = session.get(User, user_id)
    if not u:
        raise HTTPException(status_code=404, detail="Usuario no existe")

    if payload.full_name is not None:
        u.full_name = payload.full_name
    if payload.is_admin is not None:
        u.is_admin = payload.is_admin
    if payload.is_active is not None:
        u.is_active = payload.is_active

    if payload.client_codes is not None:
        norm_codes = _validate_codes_for_user(u.is_admin, payload.client_codes)
        u.client_codes = json.dumps(norm_codes)

    if payload.server_ids is not None:
        _validate_servers_exist(session, payload.server_ids)
        current_rows = session.exec(
            select(UserServer.server_id).where(UserServer.user_id == u.id)
        ).all()
        current_ids = set([r[0] if isinstance(r, (tuple, list)) else r for r in current_rows])
        new_ids = set(payload.server_ids)

        to_add = new_ids - current_ids
        to_del = current_ids - new_ids

        if to_del:
            session.exec(
                delete(UserServer)
                .where(UserServer.user_id == u.id)
                .where(UserServer.server_id.in_(to_del))
            )
        for sid in to_add:
            session.add(UserServer(user_id=u.id, server_id=sid))

    session.add(u)
    session.commit()
    session.refresh(u)
    return _user_to_out(session, u)

@router.patch("/{user_id}/password", status_code=204)
def change_password(
    user_id: int,
    payload: PasswordUpdate,
    session: Session = Depends(get_session),
    current: User = Depends(get_current_user),
):
    _assert_admin(current)
    u = session.get(User, user_id)
    if not u:
        raise HTTPException(status_code=404, detail="Usuario no existe")
    u.password_hash = hash_password(payload.password)
    session.add(u)
    session.commit()
    return

@router.delete("/{user_id}", status_code=204)
def delete_user(
    user_id: int,
    session: Session = Depends(get_session),
    current: User = Depends(get_current_user),
):
    _assert_admin(current)
    u = session.get(User, user_id)
    if not u:
        return
    # Elimina asignaciones y el usuario
    session.exec(delete(UserServer).where(UserServer.user_id == u.id))
    session.delete(u)
    session.commit()
    return
