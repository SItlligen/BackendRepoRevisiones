# app/services/veeam/__init__.py
from __future__ import annotations

from .base import BaseVeeamClient
from .sessions import SessionsMixin
from .aggregates import AggregatesMixin
from .jobs import JobsMixin
from .inventory import InventoryMixin

class VeeamClient(SessionsMixin, JobsMixin, AggregatesMixin, InventoryMixin, BaseVeeamClient):
    """
    Cliente compuesto:
      - BaseVeeamClient: auth, HTTP, tz y helpers comunes
      - SessionsMixin  : detalle de sesiones, métricas y “data-only” lists
      - JobsMixin      : listados/lookup de jobs y utilidades relacionadas
      - AggregatesMixin: agregados/analytics rápidos (last-stats, por usuario)
      - InventoryMixin : inventario (backups, repos, proxies, etc.)
    MRO: los mixins van primero para que sus métodos (p.ej. session_totals)
    prevalezcan sobre posibles definiciones en Base.
    """
    pass

__all__ = ["VeeamClient"]
