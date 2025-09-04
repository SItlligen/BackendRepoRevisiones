# app/services/crypto.py
from __future__ import annotations
from typing import Optional
from cryptography.fernet import Fernet, InvalidToken
from ..config import settings

CIPHERTEXT_PREFIX = "fernet::"

def _get_fernet() -> Fernet:
    # <<< AQUÍ EL CAMBIO: usamos crypto_key, no encryption_key >>>
    key = (settings.crypto_key or "").strip()
    if not key:
        raise RuntimeError(
            "Falta CRYPTO_KEY en la configuración (.env). "
            "Genera una con: python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'"
        )
    return Fernet(key.encode("utf-8"))

def is_ciphertext(value: Optional[str]) -> bool:
    if not value:
        return False
    return str(value).startswith(CIPHERTEXT_PREFIX)

def encrypt_secret(plain: str) -> str:
    if plain is None:
        return plain
    f = _get_fernet()
    token = f.encrypt(plain.encode("utf-8")).decode("utf-8")
    return f"{CIPHERTEXT_PREFIX}{token}"

def decrypt_secret(ciphertext: str) -> str:
    if not is_ciphertext(ciphertext):
        raise ValueError("El valor no parece cifrado con nuestro formato.")
    token = ciphertext[len(CIPHERTEXT_PREFIX):]
    f = _get_fernet()
    try:
        return f.decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken as e:
        raise ValueError("Token de cifrado inválido o clave incorrecta.") from e

def try_decrypt_secret(value: Optional[str]) -> Optional[str]:
    if not value:
        return value
    return decrypt_secret(value) if is_ciphertext(value) else value

def mask_secret(value: Optional[str]) -> str:
    if not value:
        return ""
    s = str(value)
    if len(s) <= 4:
        return "****"
    return s[:2] + "****" + s[-2:]
