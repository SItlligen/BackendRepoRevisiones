# app/security.py
from datetime import datetime, timedelta
from typing import Optional, List, Sequence, Any, Dict

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError
from passlib.context import CryptContext
from sqlmodel import Session, select

from .config import settings
from .database import get_session
from .models import User, UserServer, Server

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
# Para Swagger/Docs: el endpoint "estilo OAuth2" es /auth/token
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")

# -----------------------------
# CONTRASEÑAS y Tokens
# -----------------------------
def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(plain, hashed)
    except Exception:
        return False

def create_access_token(
    subject: str,
    *,
    expires_minutes: Optional[int] = None,
    claims: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Crea un JWT con:
      - sub: id del usuario (string)
      - exp: expiración
      - claims opcionales: p.ej. {"is_admin": True, "username": "admin"}
    """
    exp_minutes = expires_minutes or settings.jwt_expire_minutes
    expire = datetime.utcnow() + timedelta(minutes=exp_minutes)
    payload: Dict[str, Any] = {"sub": subject, "exp": expire}
    if claims:
        payload.update(claims)
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)

# -----------------------------
# DB helpers
# -----------------------------
def get_user_by_username(session: Session, username: str) -> Optional[User]:
    return session.exec(select(User).where(User.username == username)).first()

def _first_column(rows: Sequence[Any]) -> List[int]:
    """Convierte resultados (enteros o tuplas/Rows) en lista de ints."""
    if not rows:
        return []
    sample = rows[0]
    if isinstance(sample, (tuple, list)):
        return [r[0] for r in rows]
    return list(rows)

# -----------------------------
# Auth helpers
# -----------------------------
def get_current_user(
    token: str = Depends(oauth2_scheme),
    session: Session = Depends(get_session),
) -> User:
    """
    Lee el JWT, toma `sub` como ID numérico del usuario y lo busca por PK.
    También actualiza `last_seen` para marcar actividad reciente.
    """
    cred_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="No autenticado",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
        sub = payload.get("sub")
        if sub is None:
            raise cred_exc
        try:
            user_id = int(sub)
        except (TypeError, ValueError):
            raise cred_exc
    except JWTError:
        raise cred_exc

    user = session.get(User, user_id)
    if not user or not user.is_active:
        raise cred_exc

    # Heartbeat de actividad: actualiza last_seen (máx. 1 vez por minuto)
    try:
        now = datetime.utcnow()
        if getattr(user, "last_seen", None) is None or (now - user.last_seen).total_seconds() >= 60:
            user.last_seen = now
            session.add(user)
            session.commit()
    except Exception:
        session.rollback()

    return user

def permitted_server_ids(user: User, session: Session) -> List[int]:
    """Devuelve los server_id permitidos para el usuario (o todos si admin)."""
    if user.is_admin:
        rows = session.exec(select(Server.id)).all()
        return _first_column(rows)
    rows = session.exec(
        select(UserServer.server_id).where(UserServer.user_id == user.id)
    ).all()
    return _first_column(rows)
