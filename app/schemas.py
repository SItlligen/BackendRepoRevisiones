# app/schemas.py
from typing import Any, Optional, List
from pydantic import BaseModel, Field


# =========================
# SERVIDORES
# =========================
class ServerCreate(BaseModel):
    name: str
    base_url: str
    username: str
    password: str
    verify_tls: bool = False
    enabled: bool = True


class ServerUpdate(BaseModel):
    name: Optional[str] = None
    base_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    verify_tls: Optional[bool] = None
    enabled: Optional[bool] = None


class ServerRead(BaseModel):
    id: int
    name: str
    base_url: str
    username: str
    verify_tls: bool
    enabled: bool

# =========================
# REPORTES (internos de 8000)
# =========================
class ReportRead(BaseModel):
    id: int
    created_at: str
    source: str
    email_sent: bool
    payload_json: Any = Field(..., description="Objeto del reporte")
