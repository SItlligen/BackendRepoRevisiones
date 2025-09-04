# app/database.py
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator, Dict, Any

from sqlmodel import SQLModel, Session, create_engine

# Usamos settings para leer .env (postgres en tu caso)
from .config import settings

DATABASE_URL: str = settings.database_url or "sqlite:///./app.db"

_connect_args: Dict[str, Any] = {}
if DATABASE_URL.startswith("sqlite"):
    _connect_args = {"check_same_thread": False}

engine = create_engine(
    DATABASE_URL,
    echo=False,
    connect_args=_connect_args,
)

def init_db() -> None:
    """
    Crea tablas si los modelos existen. No falla si el paquete models aún no está completo.
    """
    try:
        import app.models  # asegura registrar metadata
    except Exception:
        pass
    SQLModel.metadata.create_all(engine)

# ---- Dependency de FastAPI ----
def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session

# ---- Context manager para servicios ----
@contextmanager
def session_scope() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
