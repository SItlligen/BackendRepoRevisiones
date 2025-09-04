from typing import Any, Dict, Tuple
import time

class TTLCache:
    """Cachecita en memoria, simple, con expiración en segundos."""
    def __init__(self) -> None:
        self._store: Dict[str, Tuple[Any, float]] = {}

    def get(self, key: str) -> Any:
        rec = self._store.get(key)
        if not rec:
            return None
        val, exp = rec
        if exp and exp < time.time():
            self._store.pop(key, None)
            return None
        return val

    def set(self, key: str, val: Any, ttl: int) -> None:
        self._store[key] = (val, time.time() + max(ttl, 1))
