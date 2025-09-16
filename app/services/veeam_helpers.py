# app/services/veeam_helpers.py
from __future__ import annotations
from typing import Optional, Any, List
from datetime import datetime, timezone
import re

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

# =========================
# NUEVO: extracción de código de cliente (c20, c15, c30, etc.)
# =========================
_PREFIX_RE = re.compile(r"^(c\d{1,3})[\-_]", re.IGNORECASE)
_ANY_RE = re.compile(r"\b(c\d{1,3})\b", re.IGNORECASE)

def extract_client_code(name: str | None) -> Optional[str]:
    """
    Dado un nombre de backup, intenta extraer el prefijo de cliente:
      - 'c20-...' o 'c20_...' → 'c20'
      - fallback: cualquier token 'cNN' en el string.
    Devuelve en minúsculas o None si no encuentra.
    """
    if not name:
        return None
    s = str(name).strip().lower()
    m = _PREFIX_RE.match(s)
    if m:
        return m.group(1)
    m = _ANY_RE.search(s)
    if m:
        return m.group(1)
    return None
