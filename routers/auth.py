from uuid import UUID, uuid4
from typing import Literal
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
import psycopg
from psycopg.rows import dict_row
from database import connect_auth_db

router = APIRouter()

from hashlib import pbkdf2_hmac
from secrets import token_bytes, compare_digest
from psycopg.errors import UniqueViolation

class RegisterRequest(BaseModel):
    email: str
    password: str


def hash_password(password: str) -> str:
    salt = token_bytes(16)
    iterations = 600_000
    digest = pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


@router.post("/api/v1/auth/register", status_code=201)
def register(request: RegisterRequest):
    email = request.email.strip().lower()

    if not email or not request.password.strip():
        return JSONResponse(
            status_code=422,
            content={"message": "이메일과 비밀번호를 입력하세요."},
        )

    try:
        with connect_auth_db() as conn:
            user_id, = conn.execute(
                "INSERT INTO users (email, password_hash) VALUES (%s, %s) RETURNING id",
                (email, hash_password(request.password)),
            ).fetchone()
    except UniqueViolation:
        return JSONResponse(
            status_code=409,
            content={"message": "이미 가입된 이메일입니다."},
        )

    return {"id": user_id, "email": email}


class LoginRequest(BaseModel):
    email: str
    password: str


def verify_password(password: str, stored_hash: str) -> bool:
    algorithm, iterations, salt, expected_digest = stored_hash.split("$")
    if algorithm != "pbkdf2_sha256":
        return False

    actual_digest = pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        int(iterations),
    )
    return compare_digest(actual_digest, bytes.fromhex(expected_digest))


@router.post("/api/v1/auth/login")
def login(request: LoginRequest):
    email = request.email.strip().lower()

    with connect_auth_db() as conn:
        user = conn.execute(
            """
            SELECT id, email, password_hash
            FROM users
            WHERE email = %s AND status = 'active' AND withdrawn_at IS NULL
            """,
            (email,),
        ).fetchone()

    if user is None or not verify_password(request.password, user[2]):
        return JSONResponse(
            status_code=401,
            content={"message": "이메일 또는 비밀번호가 올바르지 않습니다."},
        )

    return {"id": user[0], "email": user[1]}
