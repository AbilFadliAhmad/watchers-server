import sqlite3
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from auth import hash_password
from auth_middleware import get_current_user
from config import DB_NAME

router = APIRouter()


class ProfileUpdateRequest(BaseModel):
    username: Optional[str] = None
    password: Optional[str] = None
    role: Optional[str] = None
    room: Optional[str] = None


class UserCreateSchema(BaseModel):
    username: str = Field(..., min_length=3)
    password: str = Field(..., min_length=3)
    role: str
    room: Optional[str] = "all"


class UserUpdateSchema(BaseModel):
    username: Optional[str] = None
    password: Optional[str] = None
    role: Optional[str] = None
    room: Optional[str] = None


@router.put("/user/profile")
async def update_user_profile(
    payload: ProfileUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["id"]
    current_username = current_user["username"]
    is_admin = current_user["role"] == "admin"

    update_fields = []
    params = []

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys = ON;")

    try:
        if payload.username and payload.username.strip():
            new_username = payload.username.strip()
            if new_username != current_username:
                cursor.execute(
                    "SELECT id FROM users WHERE username = ? AND id != ?",
                    (new_username, user_id),
                )
                if cursor.fetchone():
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Username tersebut sudah digunakan oleh akun lain.",
                    )
                update_fields.append("username = ?")
                params.append(new_username)

        if payload.password and payload.password.strip():
            update_fields.append("password_hash = ?")
            params.append(hash_password(payload.password.strip()))

        if is_admin:
            if payload.role and payload.role.strip():
                role_name = payload.role.strip().lower()
                cursor.execute("SELECT id FROM roles WHERE LOWER(name) = ?", (role_name,))
                role_row = cursor.fetchone()
                if not role_row:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Role '{role_name}' tidak ditemukan.",
                    )
                update_fields.append("role_id = ?")
                params.append(role_row[0])

            if payload.room and payload.room.strip():
                room_name = payload.room.strip().lower()
                cursor.execute("SELECT id FROM rooms WHERE LOWER(name) = ?", (room_name,))
                room_row = cursor.fetchone()
                if not room_row:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Room '{room_name}' tidak ditemukan.",
                    )
                update_fields.append("room_id = ?")
                params.append(room_row[0])

        if not update_fields:
            return {
                "status": "success",
                "message": "Tidak ada perubahan data profil.",
            }

        params.append(user_id)
        cursor.execute(
            f"UPDATE users SET {', '.join(update_fields)} WHERE id = ?",
            tuple(params),
        )
        conn.commit()
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Gagal memperbarui data profil: {str(e)}",
        )
    finally:
        conn.close()

    return {
        "status": "success",
        "message": "Profil berhasil diperbarui.",
        "updated_by_admin": is_admin,
    }


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(user_data: UserCreateSchema):
    username = user_data.username.strip()
    password = user_data.password.strip()
    role_name = user_data.role.strip().lower()
    room_name = (
        user_data.room.strip().lower()
        if user_data.room and user_data.room.strip()
        else "all"
    )

    if not username or not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username dan password tidak boleh kosong.",
        )

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys = ON;")

    try:
        cursor.execute("SELECT id FROM users WHERE username = ?", (username,))
        if cursor.fetchone():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Username '{username}' sudah digunakan.",
            )

        cursor.execute("SELECT id FROM roles WHERE LOWER(name) = ?", (role_name,))
        role_row = cursor.fetchone()
        if not role_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Role '{role_name}' tidak ditemukan.",
            )

        cursor.execute("SELECT id FROM rooms WHERE LOWER(name) = ?", (room_name,))
        room_row = cursor.fetchone()
        if not room_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Room '{room_name}' tidak ditemukan. Buat room terlebih dahulu.",
            )

        new_user_id = str(uuid.uuid4())
        hashed_pwd = hash_password(password)
        cursor.execute(
            """
            INSERT INTO users (id, username, password_hash, role_id, room_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (new_user_id, username, hashed_pwd, role_row[0], room_row[0]),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "status": "success",
        "message": f"User '{username}' berhasil dibuat.",
        "data": {
            "id": new_user_id,
            "username": username,
            "role": role_name,
            "room": room_name,
        },
    }


@router.put("/users/{user_id}", status_code=status.HTTP_200_OK)
async def update_user(user_id: str, user_data: UserUpdateSchema):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys = ON;")

    try:
        cursor.execute("SELECT id FROM users WHERE id = ?", (user_id,))
        if not cursor.fetchone():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User tidak ditemukan.",
            )

        updates = []
        params = []

        if user_data.username and user_data.username.strip():
            new_username = user_data.username.strip()
            cursor.execute(
                "SELECT id FROM users WHERE username = ? AND id != ?",
                (new_username, user_id),
            )
            if cursor.fetchone():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Username '{new_username}' sudah digunakan.",
                )
            updates.append("username = ?")
            params.append(new_username)

        if user_data.password and user_data.password.strip():
            updates.append("password_hash = ?")
            params.append(hash_password(user_data.password.strip()))

        if user_data.role and user_data.role.strip():
            role_name = user_data.role.strip().lower()
            cursor.execute("SELECT id FROM roles WHERE LOWER(name) = ?", (role_name,))
            role_row = cursor.fetchone()
            if not role_row:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Role '{role_name}' tidak ditemukan.",
                )
            updates.append("role_id = ?")
            params.append(role_row[0])

        if user_data.room and user_data.room.strip():
            room_name = user_data.room.strip().lower()
            cursor.execute("SELECT id FROM rooms WHERE LOWER(name) = ?", (room_name,))
            room_row = cursor.fetchone()
            if not room_row:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Room '{room_name}' tidak ditemukan.",
                )
            updates.append("room_id = ?")
            params.append(room_row[0])

        if not updates:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Tidak ada data yang diubah.",
            )

        params.append(user_id)
        cursor.execute(f"UPDATE users SET {', '.join(updates)} WHERE id = ?", params)
        conn.commit()
    finally:
        conn.close()

    return {"status": "success", "message": "Data user berhasil diperbarui."}


@router.delete("/users/{user_id}", status_code=status.HTTP_200_OK)
async def delete_user(user_id: str):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT username FROM users WHERE id = ?", (user_id,))
        user = cursor.fetchone()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User tidak ditemukan.",
            )

        username = user[0]
        cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()
    finally:
        conn.close()

    return {
        "status": "success",
        "message": f"User '{username}' berhasil dihapus.",
    }