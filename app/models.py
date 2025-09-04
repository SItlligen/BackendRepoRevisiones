# app/models.py
from datetime import datetime
from typing import Optional
from uuid import uuid4
from sqlmodel import SQLModel, Field

# Usuarios y accesos
class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(index=True, sa_column_kwargs={"unique": True})
    full_name: Optional[str] = None
    password_hash: str
    is_active: bool = True
    is_admin: bool = False

class UserServer(SQLModel, table=True):
    user_id: int = Field(foreign_key="user.id", primary_key=True)
    server_id: int = Field(foreign_key="server.id", primary_key=True)

# Servidores
class ServerBase(SQLModel):
    name: str
    base_url: str
    username: str
    password: str
    verify_tls: bool = False
    enabled: bool = True

class Server(ServerBase, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)

class ServerCreate(ServerBase):
    pass

class ServerRead(ServerBase):
    id: int

# Reportes
class Report(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    source: str
    payload_json: str
    email_sent: bool = False

# Jobs y sesiones
class Job(SQLModel, table=True):
    id: str = Field(default_factory=lambda: str(uuid4()), primary_key=True)
    veeam_uid: Optional[str] = Field(default=None, index=True)
    name: str
    type: Optional[str] = None
    enabled: Optional[bool] = True
    server_id: Optional[int] = Field(default=None, foreign_key="server.id", index=True)

    # Resumen última sesión
    last_result: Optional[str] = None
    last_start: Optional[datetime] = None
    last_end: Optional[datetime] = None
    last_duration_sec: Optional[int] = None

    # Métricas
    processed_gb: Optional[float] = None
    read_gb: Optional[float] = None
    transferred_gb: Optional[float] = None

    # JSON del job en texto
    raw: Optional[str] = None

class JobSession(SQLModel, table=True):
    id: str = Field(default_factory=lambda: str(uuid4()), primary_key=True)
    job_id: str = Field(foreign_key="job.id")

    # Para consultas rápidas
    server_id: Optional[int] = Field(default=None, foreign_key="server.id", index=True)
    session_uid: Optional[str] = None
    status: Optional[str] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    duration_sec: Optional[int] = None
    success: Optional[int] = None
    warning: Optional[int] = None
    error: Optional[int] = None
    processed_gb: Optional[float] = None
    read_gb: Optional[float] = None
    transferred_gb: Optional[float] = None

    # NUEVO: quién ejecutó
    run_by: Optional[str] = None

    # JSON de la sesión en texto
    raw: Optional[str] = None
