# app/services/crypto.py
"""
Funciones de cifrado simétrico con Fernet para secretos (p.ej. contraseñas de Veeam).
- Idempotencia: no cifra dos veces (detecta prefijo).
- Manejo seguro de claves vía CRYPTO_KEY (.env)
"""

from __future__ import annotations
from typing import Optional

import base64
from cryptography.fernet import Fernet, InvalidToken
from ..config import settings

CIPHERTEXT_PREFIX = "fernet::"


def _get_fernet() -> Fernet:
    """
    Instancia Fernet desde settings.crypto_key (Base64-url, 32 bytes).
    Lanza RuntimeError si no existe o es inválida.
    """
    key = (settings.crypto_key or "").strip()
    if not key:
        raise RuntimeError(
            "Falta CRYPTO_KEY en la configuración (.env). "
            "Genera una con: python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'"
        )
    # Validar que la clave sea base64-url decodificable y de longitud correcta.
    try:
        raw = base64.urlsafe_b64decode(key)
    except Exception as e:
        raise RuntimeError("CRYPTO_KEY no es base64-url válido.") from e
    if len(raw) != 32:
        raise RuntimeError("CRYPTO_KEY inválida: el material decodificado debe ser de 32 bytes.")

    return Fernet(key.encode("utf-8"))


def validate_crypto_key() -> None:
    """
    Útil para verificar al arranque; no retorna nada si todo OK.
    """
    _get_fernet()


def is_ciphertext(value: Optional[str]) -> bool:
    if not value:
        return False
    return str(value).startswith(CIPHERTEXT_PREFIX)


def encrypt_secret(plain: Optional[str]) -> Optional[str]:
    """
    Cifra un secreto en texto claro. Idempotente:
      - None o "" -> se devuelve igual.
      - Si ya tiene prefijo fernet::, se devuelve tal cual (no doble cifra).
    """
    if plain is None or plain == "":
        return plain
    s = str(plain)
    if is_ciphertext(s):
        return s
    f = _get_fernet()
    token = f.encrypt(s.encode("utf-8")).decode("utf-8")
    return f"{CIPHERTEXT_PREFIX}{token}"


def decrypt_secret(ciphertext: str) -> str:
    """
    Descifra un secreto. Lanza ValueError si:
      - no tiene prefijo esperado, o
      - el token/clave es inválido.
    """
    if not is_ciphertext(ciphertext):
        raise ValueError("El valor no parece cifrado con nuestro formato (faltante prefijo fernet::).")
    token = ciphertext[len(CIPHERTEXT_PREFIX):]
    f = _get_fernet()
    try:
        return f.decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken as e:
        raise ValueError("Token de cifrado inválido o clave incorrecta.") from e


def try_decrypt_secret(value: Optional[str]) -> Optional[str]:
    """
    Descifra si está cifrado; de lo contrario lo devuelve tal cual.
    """
    if not value:
        return value
    return decrypt_secret(value) if is_ciphertext(value) else value


def mask_secret(value: Optional[str]) -> str:
    """
    Enmascara un secreto para logs/UI.
    """
    if not value:
        return ""
    s = str(value)
    if len(s) <= 4:
        return "****"
    return s[:2] + "****" + s[-2:]


def reencrypt_if_plain(value: Optional[str]) -> Optional[str]:
    """
    Si el valor está en claro, lo cifra y lo devuelve; si ya está cifrado o es vacío, lo devuelve igual.
    Útil para rutinas de saneamiento en lote.
    """
    if value is None or value == "":
        return value
    return encrypt_secret(value)
