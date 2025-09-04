# app/deps.py
from __future__ import annotations
from typing import AsyncGenerator, Optional
import os

from fastapi import Depends, Query

# OJO: este import asume que ya tienes el wrapper modular
# en app/services/veeam/__init__.py que expone VeeamClient
from .services.veeam import VeeamClient


# --- Cliente Veeam ---------------------------------------------------------
async def get_veeam() -> AsyncGenerator[VeeamClient, None]:
    """
    Devuelve una instancia de VeeamClient configurada desde settings/env.
    No guarda estado entre requests (httpx se crea por call dentro del cliente).
    """
    # Si quieres, aquí podrías forzar overrides por env en caliente:
    base_url = os.getenv("VEEAM_BASE_URL")
    verify_tls = os.getenv("VEEAM_VERIFY_TLS")
    username = os.getenv("VEEAM_USERNAME")
    password = os.getenv("VEEAM_PASSWORD")
    access_token = os.getenv("VEEAM_ACCESS_TOKEN")

    client = VeeamClient(
        base_url=base_url or None,
        verify_tls=(verify_tls.lower() == "true") if isinstance(verify_tls, str) else None,
        username=username or None,
        password=password or None,
        access_token=access_token or None,
    )
    try:
        yield client
    finally:
        # El VeeamClient no mantiene conexiones abiertas persistentes,
        # así que no hay que cerrar nada aquí.
        pass


# --- Helpers de consulta comunes ------------------------------------------
def clamp(n: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, n))


async def q_days(
    days: int = Query(7, ge=1, le=365, description="Rango de días hacia atrás"),
) -> int:
    return clamp(days, 1, 365)


async def q_limit_sessions(
    limit: int = Query(400, ge=1, le=2000, description="Límite de sesiones a traer de Veeam"),
) -> int:
    # Normalizamos a los valores que usa el cliente para cachear y performar bien.
    return clamp(limit, 50, 2000)


# Si en algún endpoint quieres parametrizar el TTL de la cache corta en memoria:
async def q_ttl(
    ttl: int = Query(20, ge=0, le=300, description="TTL (segundos) para cache corta en memoria"),
) -> int:
    return clamp(ttl, 0, 300)


# Ejemplo de dependencia compuesta para “fast endpoints” (opcional):
class FastParams:
    def __init__(self, days: int, session_limit: int, ttl: int):
        self.days = days
        self.session_limit = session_limit
        self.ttl = ttl


async def veeam_fast_params(
    days: int = Depends(q_days),
    session_limit: int = Depends(q_limit_sessions),
    ttl: int = Depends(q_ttl),
) -> FastParams:
    return FastParams(days=days, session_limit=session_limit, ttl=ttl)
