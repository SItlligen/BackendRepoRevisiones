# app/services/veeam_helpers.py
from __future__ import annotations
from typing import Optional, Any, List
from datetime import datetime, timezone

def parse_bool(v: Any, *, default: bool = False) -> bool:
    """
    Boolean robusto:
      - True  para: True, 1, "1", "true", "yes", "on"
      - False para: False, 0, "0", "false", "no", "off"
      - default si None o string vacío.
    """
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s == "":
        return default
    if s in {"1", "true", "yes", "y", "on"}:
        return True
    if s in {"0", "false", "no", "n", "off"}:
        return False
    # fallback: todo string no vacío → True
    return True

def to_list(x: Any, key: str | None = None) -> List:
    """
    Convierte un payload en lista de forma robusta.
    - Si 'key' viene, intenta primero x[key] si es lista.
    - Si no, prueba llaves comunes: data/results/items/value/list/records.
    - Si x ya es lista, la devuelve.
    - Caso contrario, devuelve [].
    """
    if isinstance(x, list):
        return x
    if isinstance(x, dict):
        if key:
            v = x.get(key)
            if isinstance(v, list):
                return v
        for k in ("data", "results", "items", "value", "list", "records"):
            v = x.get(k)
            if isinstance(v, list):
                return v
    return []

def as_dt(s: Optional[str]):
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except Exception:
        return None

def gb(x) -> Optional[float]:
    try:
        v = float(x)
        # si viene en bytes grande, conviértelo a GB; si ya viene en GB aprox, respétalo
        return round(v / (1024 ** 3), 2) if v > 10_000_000 else round(v, 2)
    except Exception:
        return None
