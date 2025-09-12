# app/services/veeam_encryption.py
from __future__ import annotations
from typing import Optional, Any, Mapping, Dict

from .veeam_client import request_json

# Rutas en VBR 11/12/13 (API v1.1/v1.2/v1.3)
TOP_PASSWORDS = "api/v1/encryptionPasswords"
TOP_KMS       = "api/v1/kmsServers"

# Fallback legacy que algunas builds exponían (v12/v11)
LEG_PASSWORDS = "api/v1/backupInfrastructure/encryptionPasswords"
LEG_KMS       = "api/v1/backupInfrastructure/kmsServers"


async def _call_with_fallback(
    server_id: Optional[int],
    method: str,
    path_primary: str,
    path_legacy: str,
    *,
    params: Mapping[str, Any] | None = None,
    json: Any = None,
):
    """
    Intenta la ruta primaria; si el backend devuelve 404, prueba la ruta legacy.
    En cualquier otro error, relanza (el router lo convertirá a JSON legible).
    """
    try:
        return await request_json(
            server_id, method, path_primary, params=params, json=json
        )
    except RuntimeError as e:
        msg = str(e)
        # request_json formatea: "Veeam API 404 en GET https://...: <texto>"
        if " 404 " in msg or " 404 en " in msg:
            return await request_json(
                server_id, method, path_legacy, params=params, json=json
            )
        raise


# =========================
#   Encryption Passwords
# =========================

async def veeam_list_encryption_passwords(
    server_id: Optional[int],
    *,
    limit: int = 200,
    skip: int = 0,
):
    params = {"limit": limit, "skip": skip}
    return await _call_with_fallback(server_id, "GET", TOP_PASSWORDS, LEG_PASSWORDS, params=params)


async def veeam_get_encryption_password(server_id: Optional[int], enc_id: str):
    return await _call_with_fallback(
        server_id, "GET", f"{TOP_PASSWORDS}/{enc_id}", f"{LEG_PASSWORDS}/{enc_id}"
    )


async def veeam_add_encryption_password(server_id: Optional[int], body: Mapping[str, Any]):
    # v1.2: { "name": "...", "password": "...", "hint": "..." }
    return await _call_with_fallback(
        server_id, "POST", TOP_PASSWORDS, LEG_PASSWORDS, json=body
    )


async def veeam_edit_encryption_password(server_id: Optional[int], enc_id: str, body: Mapping[str, Any]):
    # v1.2: normalmente permite actualizar "hint". Renombrar puede no estar soportado.
    return await _call_with_fallback(
        server_id, "PUT", f"{TOP_PASSWORDS}/{enc_id}", f"{LEG_PASSWORDS}/{enc_id}", json=body
    )


async def veeam_remove_encryption_password(server_id: Optional[int], enc_id: str):
    return await _call_with_fallback(
        server_id, "DELETE", f"{TOP_PASSWORDS}/{enc_id}", f"{LEG_PASSWORDS}/{enc_id}"
    )


async def _get_existing_hint(server_id: Optional[int], enc_id: str) -> Optional[str]:
    """
    Lee el secreto y devuelve su 'hint' si existe.
    Útil para rotación en API 1.2 (que exige hint no vacío).
    """
    try:
        obj = await veeam_get_encryption_password(server_id, enc_id)
    except Exception:
        return None
    if isinstance(obj, dict):
        h = obj.get("hint")
        if isinstance(h, str):
            h = h.strip()
            return h or None
    return None


async def veeam_change_encryption_password(
    server_id: Optional[int],
    enc_id: str,
    new_password: str,
    *,
    hint: Optional[str] = None,  # v1.2 lo requiere NO vacío
):
    """
    v1.2: /changePassword exige 'password' y 'hint'.
    - Si no pasas 'hint', intentamos reutilizar el hint actual del secreto.
    - Si aún así no hay hint, lanzamos un error claro.
    """
    use_hint = (hint or "").strip()
    if not use_hint:
        use_hint = await _get_existing_hint(server_id, enc_id) or ""

    if not use_hint:
        raise RuntimeError(
            "La API requiere 'hint' no vacío para rotar la contraseña (v1.2). "
            "Envía 'hint' explícitamente o define uno en el secreto antes de rotar."
        )

    payload: Dict[str, Any] = {"password": new_password, "hint": use_hint}
    return await _call_with_fallback(
        server_id,
        "POST",
        f"{TOP_PASSWORDS}/{enc_id}/changePassword",
        f"{LEG_PASSWORDS}/{enc_id}/changePassword",
        json=payload,
    )


# ===========
#   KMS
# ===========

async def veeam_list_kms_servers(server_id: Optional[int], *, limit: int = 200, skip: int = 0):
    params = {"limit": limit, "skip": skip}
    return await _call_with_fallback(server_id, "GET", TOP_KMS, LEG_KMS, params=params)


async def veeam_get_kms_server(server_id: Optional[int], kms_id: str):
    return await _call_with_fallback(
        server_id, "GET", f"{TOP_KMS}/{kms_id}", f"{LEG_KMS}/{kms_id}"
    )


async def veeam_add_kms_server(server_id: Optional[int], body: Mapping[str, Any]):
    return await _call_with_fallback(
        server_id, "POST", TOP_KMS, LEG_KMS, json=body
    )


async def veeam_edit_kms_server(server_id: Optional[int], kms_id: str, body: Mapping[str, Any]):
    return await _call_with_fallback(
        server_id, "PUT", f"{TOP_KMS}/{kms_id}", f"{LEG_KMS}/{kms_id}", json=body
    )


async def veeam_remove_kms_server(server_id: Optional[int], kms_id: str):
    return await _call_with_fallback(
        server_id, "DELETE", f"{TOP_KMS}/{kms_id}", f"{LEG_KMS}/{kms_id}"
    )


async def veeam_change_kms_certificate(server_id: Optional[int], kms_id: str, body: Mapping[str, Any]):
    return await _call_with_fallback(
        server_id,
        "POST",
        f"{TOP_KMS}/{kms_id}/changeCertificate",
        f"{LEG_KMS}/{kms_id}/changeCertificate",
        json=body,
    )
