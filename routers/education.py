from uuid import UUID, uuid4
from typing import Literal
from fastapi import APIRouter, Depends, Query
from routers.auth import require_user
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
import psycopg
from psycopg.rows import dict_row
from database import connect_auth_db

router = APIRouter()

EducationCategory = Literal[
    "delivery",
    "invitation_obituary",
    "public_agency",
    "finance",
    "investment",
    "impersonation",
    "apk_install",
]

@router.get("/api/v1/education/cases")
def list_education_cases(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    category: EducationCategory | None = None,
):
    request_id = str(uuid4())
    headers = {"X-Request-ID": request_id}

    try:
        with connect_auth_db() as conn:
            conn.execute(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            )
            with conn.cursor(row_factory=dict_row) as cursor:
                condition = "WHERE published = TRUE"
                params = ()
                if category is not None:
                    condition += " AND category = %s"
                    params = (category,)

                cursor.execute(
                    f"SELECT COUNT(*) AS total FROM education_cases {condition}",
                    params,
                )
                total = cursor.fetchone()["total"]

                items = []
                offset = (page - 1) * page_size
                if offset < total:
                    cursor.execute(
                        f"""
                        SELECT id::text AS id, category, title, summary
                        FROM education_cases
                        {condition}
                        ORDER BY sort_order, id
                        LIMIT %s OFFSET %s
                        """,
                        (*params, page_size, offset),
                    )
                    items = cursor.fetchall()
    except (psycopg.Error, KeyError):
        return JSONResponse(
            status_code=503,
            headers={**headers, "Cache-Control": "no-store"},
            content={
                "request_id": request_id,
                "error": {
                    "code": "SERVICE_UNAVAILABLE",
                    "message": "교육 사례를 불러올 수 없습니다.",
                    "field": None,
                    "retryable": True,
                },
            },
        )

    return JSONResponse(
        headers=headers,
        content={
            "request_id": request_id,
            "data": {
                "items": items,
                "page": page,
                "page_size": page_size,
                "total": total,
            },
        },
    )


@router.get("/api/v1/education/cases/{id}", dependencies=[Depends(require_user)])
def get_education_case(id: str):
    request_id = str(uuid4())
    headers = {"X-Request-ID": request_id}

    def error_response(status_code, code, message, field=None, retryable=False):
        return JSONResponse(
            status_code=status_code,
            headers={**headers, "Cache-Control": "no-store"},
            content={
                "request_id": request_id,
                "error": {
                    "code": code,
                    "message": message,
                    "field": field,
                    "retryable": retryable,
                },
            },
        )

    try:
        case_id = UUID(id)
    except ValueError:
        return error_response(
            422, "VALIDATION_ERROR", "사례 ID는 UUID 형식이어야 합니다.", "id"
        )

    try:
        with connect_auth_db() as conn:
            with conn.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    """
                    SELECT id::text AS id, category, title, summary,
                           example_message, suspicious_points, damage_process,
                           prevention, response_steps
                    FROM education_cases
                    WHERE id = %s AND published = TRUE
                    """,
                    (case_id,),
                )
                case = cursor.fetchone()
    except (psycopg.Error, KeyError):
        return error_response(
            503, "SERVICE_UNAVAILABLE", "교육 사례를 불러올 수 없습니다.",
            retryable=True,
        )

    if case is None:
        return error_response(
            404, "CONTENT_NOT_FOUND", "공개된 교육 사례를 찾을 수 없습니다.", "id"
        )

    return JSONResponse(
        headers=headers,
        content={"request_id": request_id, "data": case},
    )
