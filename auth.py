import os
import sqlite3
from datetime import datetime, timedelta, timezone
import bcrypt
import jwt
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from config import DB_NAME, resolve_role_access

load_dotenv()

SECRET_KEY = os.environ.get("SECRET_KEY")
REFRESH_SECRET_KEY = os.environ.get("REFRESH_SECRET_KEY")
ACCESS_TOKEN_EXPIRE_MINUTES = 15
REFRESH_TOKEN_EXPIRE_DAYS = 7
ALGORITHM = "HS256"

router = APIRouter()


def hash_password(password: str) -> str:
    pwd_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))


def create_token(data: dict, expires_delta: timedelta, secret: str = SECRET_KEY):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + expires_delta
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, secret, algorithm=ALGORITHM)


class LoginSchema(BaseModel):
    username: str
    password: str


@router.post("/api/login")
async def login(credentials: LoginSchema):
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        cursor.execute(
            """
            SELECT
                u.*,
                ro.name AS role,
                ro.access AS role_access,
                rm.name AS room
            FROM users AS u
            LEFT JOIN roles AS ro ON u.role_id = ro.id
            LEFT JOIN rooms AS rm ON u.room_id = rm.id
            WHERE u.username = ?
            """,
            (credentials.username,),
        )
        user = cursor.fetchone()
    finally:
        conn.close()

    if not user or not verify_password(credentials.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Username atau password salah.",
        )

    effective_access = resolve_role_access(user["role"], user["role_access"])

    token_payload = {"sub": user["username"], "role": user["role"]}
    access_token = create_token(
        token_payload, timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    refresh_token = create_token(
        token_payload,
        timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
        secret=REFRESH_SECRET_KEY,
    )

    res = JSONResponse(
        content={
            "status": "success",
            "message": "Login berhasil",
            "role": user["role"],
            "access": effective_access,
        }
    )

    res.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        samesite="lax",
        secure=True,
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    res.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        samesite="lax",
        secure=True,
        max_age=REFRESH_TOKEN_EXPIRE_DAYS * 86400,
    )
    return res


@router.post("/api/logout")
async def logout():
    res = JSONResponse(content={"status": "success", "message": "Berhasil logout"})
    res.delete_cookie("access_token")
    res.delete_cookie("refresh_token")
    return res