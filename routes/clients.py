import sqlite3

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel

from auth_middleware import get_current_user
from config import DB_NAME

router = APIRouter()


class RenameClientSchema(BaseModel):
    device_id: str
    new_name: str


def update_client_name_in_db(device_id: str, new_name: str) -> bool:
    """Memperbarui kolom 'name' pada tabel 'clients'. Mengembalikan True jika ada baris berubah."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE clients SET name = ? WHERE id = ?",
            (new_name, device_id),
        )
        conn.commit()
        return cursor.rowcount > 0
    except Exception as e:
        conn.rollback()
        print(f"[!] Error update_client_name_in_db: {e}", flush=True)
        raise
    finally:
        conn.close()


@router.put("/stream-settings")
async def api_update_stream_settings(
    request: Request,
    response: Response,
    payload: dict,
):
    user = await get_current_user(request, response)
    if user.get("role") not in ["admin", "direktur", "developer"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akses ditolak.",
        )

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        if "grid" in payload:
            grid = payload["grid"]
            cursor.execute(
                """
                UPDATE stream_settings
                SET quality = ?, scale_width = ?, scale_height = ?, interval = ?
                WHERE mode = 'grid'
                """,
                (
                    grid["quality"],
                    grid["scale_width"],
                    grid["scale_height"],
                    grid["interval"],
                ),
            )

        if "fullscreen" in payload:
            fs = payload["fullscreen"]
            cursor.execute(
                """
                UPDATE stream_settings
                SET quality = ?, scale_width = ?, scale_height = ?, interval = ?
                WHERE mode = 'fullscreen'
                """,
                (
                    fs["quality"],
                    fs["scale_width"],
                    fs["scale_height"],
                    fs["interval"],
                ),
            )

        conn.commit()

        from main import broadcast_stream_config

        await broadcast_stream_config()

        return {
            "status": "success",
            "message": "Konfigurasi stream berhasil diperbarui dan disiarkan.",
        }
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Gagal memperbarui konfigurasi: {str(e)}",
        )
    finally:
        conn.close()


@router.put("/clients/rename")
async def api_rename_client(payload: RenameClientSchema):
    device_id = payload.device_id.strip()
    new_name = payload.new_name.strip()

    if not device_id or not new_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Device ID dan Nama Baru harus diisi.",
        )

    try:
        updated = update_client_name_in_db(device_id, new_name)
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Perangkat tidak ditemukan.",
            )

        from main import connected_students, sio

        if device_id in connected_students:
            connected_students[device_id]["name"] = new_name

        await sio.emit(
            "student_renamed",
            {"device_id": device_id, "hostname": new_name},
            room="teachers",
        )

        return {
            "status": "success",
            "message": "Nama PC berhasil diperbarui.",
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Gagal mengubah nama PC: {str(e)}",
        )