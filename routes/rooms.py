import sqlite3

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from config import DB_NAME

router = APIRouter()
PROTECTED_ROOMS = {"all", "teachers"}


class RoomCreateSchema(BaseModel):
    name: str = Field(..., min_length=2)


class RoomUpdateSchema(BaseModel):
    name: str = Field(..., min_length=2)


@router.post("/rooms", status_code=status.HTTP_201_CREATED)
async def create_room(room_data: RoomCreateSchema):
    room_name = room_data.name.strip().lower()
    if len(room_name) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nama room minimal 2 karakter.",
        )

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT id FROM rooms WHERE LOWER(name) = ?", (room_name,))
        if cursor.fetchone():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Room '{room_name}' sudah terdaftar.",
            )

        cursor.execute("INSERT INTO rooms (name) VALUES (?)", (room_name,))
        conn.commit()
        new_id = cursor.lastrowid
    finally:
        conn.close()

    return {
        "status": "success",
        "message": f"Room '{room_name}' berhasil dibuat.",
        "data": {"id": new_id, "name": room_name},
    }


@router.put("/rooms/{room_id}", status_code=status.HTTP_200_OK)
async def update_room(room_id: int, room_data: RoomUpdateSchema):
    new_name = room_data.name.strip().lower()
    if len(new_name) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nama room minimal 2 karakter.",
        )

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys = ON;")

    try:
        cursor.execute("SELECT name FROM rooms WHERE id = ?", (room_id,))
        existing_room = cursor.fetchone()
        if not existing_room:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Room tidak ditemukan.",
            )

        old_name = existing_room[0]
        if old_name.lower() in PROTECTED_ROOMS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Nama room default '{old_name}' tidak boleh diubah.",
            )

        cursor.execute(
            "SELECT id FROM rooms WHERE LOWER(name) = ? AND id != ?",
            (new_name, room_id),
        )
        if cursor.fetchone():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Room '{new_name}' sudah ada.",
            )

        cursor.execute("UPDATE rooms SET name = ? WHERE id = ?", (new_name, room_id))
        conn.commit()
    finally:
        conn.close()

    return {
        "status": "success",
        "message": f"Nama room berhasil diubah dari '{old_name}' menjadi '{new_name}'.",
    }


@router.delete("/rooms/{room_id}", status_code=status.HTTP_200_OK)
async def delete_room(room_id: int):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys = ON;")

    try:
        cursor.execute("SELECT name FROM rooms WHERE id = ?", (room_id,))
        room = cursor.fetchone()
        if not room:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Room tidak ditemukan.",
            )

        room_name = room[0]
        if room_name.lower() in PROTECTED_ROOMS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Room default '{room_name}' tidak dapat dihapus.",
            )

        cursor.execute("SELECT COUNT(*) FROM users WHERE room_id = ?", (room_id,))
        user_count = cursor.fetchone()[0]
        if user_count > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Tidak bisa menghapus room '{room_name}' karena masih digunakan oleh {user_count} user.",
            )

        cursor.execute("DELETE FROM rooms WHERE id = ?", (room_id,))
        conn.commit()
    finally:
        conn.close()

    return {
        "status": "success",
        "message": f"Room '{room_name}' berhasil dihapus.",
    }