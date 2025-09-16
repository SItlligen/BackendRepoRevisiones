# app/routers/auth.py
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlmodel import Session

from ..database import get_session
from ..security import (
    get_current_user,
    create_access_token,
    verify_password,
    hash_password,
    get_user_by_username,
)
from ..models import User, UserServer
from ..config import settings

router = APIRouter(prefix="/auth", tags=["auth"])

# ========= Schemas =========
class LoginReq(BaseModel):
    username: str
    password: str

class LoginResp(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: Dict[str, Any]

class SeedReq(BaseModel):
    username: str
    password: str
    full_name: Optional[str] = None
    is_admin: bool = False
    server_ids: List[int] = []

# ========= Helpers =========
def _user_public(u: User) -> Dict[str, Any]:
    """
    Campos públicos que el front necesita. No exponemos hashes ni flags internos.
    Incluye client_codes para que el UI pueda depurar más fácil si hace falta.
    """
    out: Dict[str, Any] = {
        "id": u.id,
        "username": u.username,
        "full_name": u.full_name,
        "is_admin": bool(u.is_admin),
        "is_active": bool(u.is_active),
    }
    # client_codes es TEXT JSON en modelos.py; lo exponemos solo si existe
    if hasattr(u, "client_codes"):
        out["client_codes"] = u.client_codes
    return out

# ========= Endpoints =========
@router.post("/login", response_model=LoginResp)
def login(data: LoginReq, session: Session = Depends(get_session)):
    """
    Login con JSON: {"username": "...", "password": "..."}.
    Devuelve JWT y datos públicos del usuario.
    """
    user = get_user_by_username(session, data.username)
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña inválidos",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Usuario inactivo")

    token = create_access_token(
        str(user.id),
        claims={"is_admin": bool(user.is_admin), "username": user.username},
    )
    return {"access_token": token, "token_type": "bearer", "user": _user_public(user)}

@router.post("/token")
def login_token(
    form_data: OAuth2PasswordRequestForm = Depends(),
    session: Session = Depends(get_session),
):
    """
    Login estilo OAuth2 (form-urlencoded) para compatibilidad:
    username=...&password=...
    Responde: {"access_token": "...", "token_type": "bearer"}
    """
    user = get_user_by_username(session, form_data.username)
    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña inválidos",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Usuario inactivo")

    token = create_access_token(
        str(user.id),
        claims={"is_admin": bool(user.is_admin), "username": user.username},
    )
    return {"access_token": token, "token_type": "bearer"}

@router.get("/me")
def me(user: User = Depends(get_current_user)):
    """Perfil público del usuario autenticado."""
    return _user_public(user)

@router.post("/logout")
def logout(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Cierra sesión y marca al usuario como offline inmediato.
    Limpia last_seen para que no cuente dentro del TTL de 'online'.
    """
    current_user.last_seen = None
    session.add(current_user)
    session.commit()
    return {"ok": True}

@router.post("/dev/create-user")
def dev_create_user(payload: SeedReq, session: Session = Depends(get_session)):
    """
    Semilla de desarrollo. Requiere ENABLE_AUTH_SEED=true.
    Crea usuario y asocia servers opcionales.
    """
    if not settings.enable_auth_seed:
        raise HTTPException(status_code=403, detail="Semilla deshabilitada")

    if get_user_by_username(session, payload.username):
        raise HTTPException(status_code=400, detail="El usuario ya existe")

    u = User(
        username=payload.username,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        is_admin=payload.is_admin,
        is_active=True,
    )
    session.add(u)
    session.flush()  # obtiene u.id

    for sid in payload.server_ids:
        session.add(UserServer(user_id=u.id, server_id=sid))

    session.commit()
    return {"ok": True, "id": u.id}
