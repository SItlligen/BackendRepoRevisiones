# app/database.py
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator, Dict, Any, Optional
import os

from sqlmodel import SQLModel, Session, create_engine

from .config import settings

# 1) Fuente de la URL: .env / variables de entorno (BaseSettings ya lee env)
DATABASE_URL: str = (settings.database_url or os.getenv("DATABASE_URL", "")).strip()

if not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL no está definido. Ejemplo Postgres: "
        "postgresql+psycopg://user:pass@host:5432/dbname  "
        "o en dev: sqlite:///./dev.db (con ALLOW_SQLITE_DEV=1)."
    )

# 2) Construcción del engine según backend
ENGINE_KW: Dict[str, Any] = dict(
    echo=False,
    pool_pre_ping=True,
)

engine = None

if DATABASE_URL.startswith("sqlite"):
    # Solo permitir SQLite si ALLOW_SQLITE_DEV=1 (evita usarlo por accidente en prod)
    if str(settings.allow_sqlite_dev).strip() not in {"1", "true", "True"}:
        raise RuntimeError(
            "SQLite está deshabilitado por defecto. "
            "Para usarlo en desarrollo, exporta ALLOW_SQLITE_DEV=1"
        )
    connect_args = {"check_same_thread": False}
    engine = create_engine(DATABASE_URL, connect_args=connect_args, **ENGINE_KW)
else:
    # Postgres (psycopg v3) u otro RDBMS
    PG_KW: Dict[str, Any] = dict(
        pool_size=10,
        max_overflow=20,
        pool_recycle=1800,
    )
    engine = create_engine(DATABASE_URL, **ENGINE_KW, **PG_KW)


def init_db() -> None:
    """
    Crea tablas si los modelos existen.
    """
    try:
        import app.models  # registra metadata de modelos
    except Exception:
        # si falla, igual intentamos crear (por si ya estaba importado)
        pass
    SQLModel.metadata.create_all(engine)


# ---- Dependency de FastAPI ----
def get_session() -> Iterator[Session]:
    """Provee una sesión por request."""
    with Session(engine) as session:
        yield session


# ---- Context manager para servicios ----
@contextmanager
def session_scope() -> Iterator[Session]:
    """Uso manual en scripts/servicios."""
    with Session(engine) as session:
        yield session
