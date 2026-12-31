import json
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from auth_middleware import get_current_user
from config import DB_NAME, normalize_access

router = APIRouter()


class RoleCreateSchema(BaseModel):
    name: str
    access: dict[str, bool] = Field(default_factory=dict)


class AccessUpdateSchema(BaseModel):
    access: dict[str, bool] = Field(default_factory=dict)


@router.post("/roles", status_code=status.HTTP_201_CREATED)
async def create_role(
    role_data: RoleCreateSchema,
    current_user: dict = Depends(get_current_user),
):
    if current_user.get("role") not in ["admin", "direktur", "developer"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akses ditolak. Hanya administrator yang dapat membuat role.",
        )

    role_name = role_data.name.strip().lower()
    if not role_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nama role tidak boleh kosong.",
        )
    if role_name == "admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Role 'admin' adalah role sistem dan tidak dapat dibuat ulang.",
        )

    merged_access = normalize_access(role_data.access)
    access_json = json.dumps(merged_access)

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT id FROM roles WHERE LOWER(name) = ?", (role_name,))
        if cursor.fetchone():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Role '{role_name}' sudah terdaftar.",
            )

        cursor.execute(
            "INSERT INTO roles (name, access) VALUES (?, ?)",
            (role_name, access_json),
        )
        conn.commit()
        new_role_id = cursor.lastrowid
    finally:
        conn.close()

    return {
        "status": "success",
        "message": f"Role '{role_name}' berhasil dibuat.",
        "data": {"id": new_role_id, "name": role_name, "access": merged_access},
    }


@router.put("/roles/{role_name}/access", status_code=status.HTTP_200_OK)
async def update_role_access(
    role_name: str,
    payload: AccessUpdateSchema,
    current_user: dict = Depends(get_current_user),
):
    if current_user.get("role") not in ["admin", "direktur", "developer"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akses ditolak.",
        )

    target_role = role_name.strip().lower()
    if target_role == "admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Hak akses role sistem 'admin' selalu aktif dan tidak dapat diubah.",
        )

    normalized_access = normalize_access(payload.access)
    access_json = json.dumps(normalized_access)

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE roles SET access = ? WHERE LOWER(name) = ?",
            (access_json, target_role),
        )
        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Role '{target_role}' tidak ditemukan.",
            )
        conn.commit()
    finally:
        conn.close()

    return {
        "status": "success",
        "message": f"Hak akses role '{target_role}' berhasil diperbarui.",
        "data": {"name": target_role, "access": normalized_access},
    }


@router.delete("/roles/{role_name}", status_code=status.HTTP_200_OK)
async def delete_role(
    role_name: str,
    current_user: dict = Depends(get_current_user),
):
    if current_user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akses ditolak. Hanya administrator yang dapat menghapus role.",
        )

    target_role = role_name.strip().lower()
    if target_role == "admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Role bawaan '{target_role}' tidak dapat dihapus.",
        )

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys = ON;")

    try:
        cursor.execute("SELECT id FROM roles WHERE LOWER(name) = ?", (target_role,))
        role_row = cursor.fetchone()
        if not role_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Role '{target_role}' tidak ditemukan.",
            )

        role_id = role_row[0]
        cursor.execute("SELECT COUNT(*) FROM users WHERE role_id = ?", (role_id,))
        user_count = cursor.fetchone()[0]
        if user_count > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Role '{target_role}' masih digunakan oleh {user_count} pengguna.",
            )

        cursor.execute("DELETE FROM roles WHERE id = ?", (role_id,))
        conn.commit()
    finally:
        conn.close()

    return {
        "status": "success",
        "message": f"Role '{target_role}' berhasil dihapus.",
    }