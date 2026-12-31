import sqlite3
from datetime import timedelta

import jwt
from fastapi import Depends, HTTPException, Request, Response, status

from auth import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    ALGORITHM,
    REFRESH_SECRET_KEY,
    REFRESH_TOKEN_EXPIRE_DAYS,
    SECRET_KEY,
    create_token,
)
from config import DB_NAME, resolve_role_access


def verify_token(token: str, secret: str):
    """Mendekode dan memvalidasi JWT token."""
    try:
        payload = jwt.decode(token, secret, algorithms=[ALGORITHM])
        return payload, None
    except jwt.ExpiredSignatureError:
        return None, "expired"
    except jwt.PyJWTError:
        return None, "invalid"


async def get_current_user(request: Request, response: Response) -> dict:
    """Mengambil data pengguna + hak akses dari role di SQLite & auto-refresh token jika expired."""
    access_token = request.cookies.get("access_token")
    refresh_token = request.cookies.get("refresh_token")

    payload, error = (
        verify_token(access_token, str(SECRET_KEY))
        if access_token
        else (None, "missing")
    )

    if error in ["expired", "missing"]:
        if not refresh_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sesi telah berakhir, silakan login kembali.",
            )

        refresh_payload, refresh_error = verify_token(
            refresh_token, str(REFRESH_SECRET_KEY)
        )
        if refresh_error or not refresh_payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token tidak valid atau expired. Silakan login ulang.",
            )

        username = refresh_payload["sub"]
        role = refresh_payload["role"]
        user_payload = {"sub": username, "role": role}

        new_access_token = create_token(
            user_payload, timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
        )
        new_refresh_token = create_token(
            user_payload,
            timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
            secret=REFRESH_SECRET_KEY,
        )

        response.set_cookie(
            key="access_token",
            value=new_access_token,
            httponly=True,
            samesite="lax",
            secure=True,
            max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )
        response.set_cookie(
            key="refresh_token",
            value=new_refresh_token,
            httponly=True,
            samesite="lax",
            secure=True,
            max_age=REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        )
    elif error == "invalid" or not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token autentikasi tidak valid.",
        )
    else:
        username = payload["sub"]

    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        cursor.execute(
            """
            SELECT
                u.id,
                u.username,
                r.name AS role,
                r.access AS role_access,
                rm.name AS room
            FROM users u
            INNER JOIN roles r ON u.role_id = r.id
            INNER JOIN rooms rm ON u.room_id = rm.id
            WHERE u.username = ?
            """,
            (username,),
        )
        user = cursor.fetchone()
    finally:
        conn.close()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Pengguna tidak ditemukan dalam sistem.",
        )

    user_dict = dict(user)
    role_access = user_dict.pop("role_access", None)
    user_dict["access"] = resolve_role_access(user_dict.get("role"), role_access)
    return user_dict


def require_access(feature_key: str):
    """Dependency untuk mengunci endpoint tertentu berdasarkan key hak akses pada role."""
    async def _checker(current_user: dict = Depends(get_current_user)) -> dict:
        if (current_user.get("role") or "").lower() == "admin":
            return current_user
        if not current_user.get("access", {}).get(feature_key, False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Akses ditolak. Fitur '{feature_key}' tidak diaktifkan untuk jabatan Anda.",
            )
        return current_user

    return _checker