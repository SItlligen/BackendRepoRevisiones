# app/routers/encryption.py
"""
Endpoints de administración para manejo de cifrado/llaves en Veeam B&R:
- Passwords de cifrado
- KMS
Todos requieren usuario admin (router-level dependency).
"""

from __future__ import annotations
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from ..security import get_current_user
from ..models import User
from ..services.veeam_encryption import (
    veeam_list_encryption_passwords,
    veeam_get_encryption_password,
    veeam_add_encryption_password,
    veeam_edit_encryption_password,   # se mantiene el import por compat (aunque respondemos 501)
    veeam_remove_encryption_password,
    veeam_change_encryption_password,
    veeam_list_kms_servers,
    veeam_get_kms_server,
    veeam_add_kms_server,
    veeam_edit_kms_server,
    veeam_remove_kms_server,
    veeam_change_kms_certificate,
)

router = APIRouter(prefix="/veeam/encryption", tags=["veeam-encryption"])


# --------- Guard admin a nivel router ---------
def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Solo administradores")
    return user


# --------- Schemas ---------
class EncPassCreate(BaseModel):
    name: str = Field(min_length=1)
    password: str = Field(min_length=1)
    hint: Optional[str] = Field(default=None, description="Texto de ayuda mostrado en VBR.")
    # alias legacy para compat del frontend:
    description: Optional[str] = Field(default=None, description="Alias de 'hint'.")


class EncPassEdit(BaseModel):
    # ⚠️ En VBR API 1.2 no se soporta PUT para editar metadata (name/hint)
    # Se deja por compat, pero el endpoint devolverá 501.
    name: Optional[str] = None
    hint: Optional[str] = None
    description: Optional[str] = Field(default=None, description="Alias de 'hint'.")


class EncPassRotate(BaseModel):
    # En API 1.2 ChangePassword exige hint también
    password: str = Field(min_length=1)
    hint: str = Field(min_length=1)


class KmsPayload(BaseModel):
    model_config = {"extra": "allow"}


def _merge_hint(*vals: Optional[str]) -> Optional[str]:
    for v in vals:
        if v and v.strip():
            return v.strip()
    return None


# =========================
# Passwords
# =========================
@router.get("/passwords", dependencies=[Depends(require_admin)])
async def list_passwords(
    server_id: Optional[int] = Query(None, description="ID del servidor Veeam"),
):
    try:
        return await veeam_list_encryption_passwords(server_id)
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"Veeam: {e}")


@router.get("/passwords/{enc_id}", dependencies=[Depends(require_admin)])
async def get_password(
    enc_id: str,
    server_id: Optional[int] = Query(None),
):
    try:
        return await veeam_get_encryption_password(server_id, enc_id)
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"Veeam: {e}")


@router.post("/passwords", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
async def add_password(
    body: EncPassCreate,
    server_id: Optional[int] = Query(None),
):
    hint = _merge_hint(body.hint, body.description)
    if not hint:
        raise HTTPException(
            status_code=422,
            detail="El campo 'hint' es obligatorio (puedes enviarlo como 'hint' o 'description').",
        )
    payload = {
        "name": body.name.strip(),
        "password": body.password,
        "hint": hint,
    }
    try:
        return await veeam_add_encryption_password(server_id, payload)
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"Veeam: {e}")


@router.put("/passwords/{enc_id}", dependencies=[Depends(require_admin)])
async def edit_password(
    enc_id: str,
    body: EncPassEdit,
    server_id: Optional[int] = Query(None),
):
    # Muchos VBR con API 1.2 no soportan editar metadata por PUT; devolvemos 501 con instrucción clara.
    raise HTTPException(
        status_code=501,
        detail=(
            "Este servidor Veeam (API 1.2) no soporta editar metadata de la clave por PUT. "
            "Usa POST /veeam/encryption/passwords/{id}/rotate enviando 'password' y 'hint'."
        ),
    )


@router.delete("/passwords/{enc_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin)])
async def remove_password(
    enc_id: str,
    server_id: Optional[int] = Query(None),
):
    try:
        await veeam_remove_encryption_password(server_id, enc_id)
        return
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"Veeam: {e}")


@router.post("/passwords/{enc_id}/rotate", dependencies=[Depends(require_admin)])
async def rotate_password(
    enc_id: str,
    body: EncPassRotate,
    server_id: Optional[int] = Query(None),
):
    try:
        return await veeam_change_encryption_password(
            server_id, enc_id, new_password=body.password, hint=body.hint
        )
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"Veeam: {e}")


# =========================
# KMS
# =========================
@router.get("/kms", dependencies=[Depends(require_admin)])
async def list_kms(
    server_id: Optional[int] = Query(None),
):
    try:
        return await veeam_list_kms_servers(server_id)
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"Veeam: {e}")


@router.get("/kms/{kms_id}", dependencies=[Depends(require_admin)])
async def get_kms(
    kms_id: str,
    server_id: Optional[int] = Query(None),
):
    try:
        return await veeam_get_kms_server(server_id, kms_id)
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"Veeam: {e}")


@router.post("/kms", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
async def add_kms(
    body: KmsPayload,
    server_id: Optional[int] = Query(None),
):
    try:
        return await veeam_add_kms_server(server_id, body.model_dump())
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"Veeam: {e}")


@router.put("/kms/{kms_id}", dependencies=[Depends(require_admin)])
async def edit_kms(
    kms_id: str,
    body: KmsPayload,
    server_id: Optional[int] = Query(None),
):
    try:
        return await veeam_edit_kms_server(server_id, kms_id, body.model_dump())
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"Veeam: {e}")


@router.delete("/kms/{kms_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin)])
async def remove_kms(
    kms_id: str,
    server_id: Optional[int] = Query(None),
):
    try:
        await veeam_remove_kms_server(server_id, kms_id)
        return
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"Veeam: {e}")


@router.post("/kms/{kms_id}/changeCertificate", dependencies=[Depends(require_admin)])
async def change_kms_certificate(
    kms_id: str,
    body: KmsPayload,
    server_id: Optional[int] = Query(None),
):
    try:
        return await veeam_change_kms_certificate(server_id, kms_id, body.model_dump())
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"Veeam: {e}")
