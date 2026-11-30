from uuid import UUID, uuid4
from typing import Literal
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
import psycopg
from psycopg.rows import dict_row
from database import connect_auth_db

router = APIRouter()

@router.get("/api/v1/quizzes/current")
def get_current_quiz():
    request_id = str(uuid4())
    headers = {"X-Request-ID": request_id}

    try:
        with connect_auth_db() as conn:
            with conn.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    """
                    SELECT s.version AS quiz_version, s.title,
                           COALESCE((
                               SELECT jsonb_agg(
                                   jsonb_build_object(
                                       'id', q.id,
                                       'position', q.position,
                                       'kind', q.kind,
                                       'prompt', q.prompt,
                                       'options', COALESCE((
                                           SELECT jsonb_agg(
                                               jsonb_build_object(
                                                   'id', o.id,
                                                   'label', o.label
                                               ) ORDER BY o.position
                                           )
                                           FROM quiz_options o
                                           WHERE o.question_id = q.id
                                       ), '[]'::jsonb)
                                   ) ORDER BY q.position
                               )
                               FROM quiz_questions q
                               WHERE q.quiz_version = s.version
                           ), '[]'::jsonb) AS questions
                    FROM quiz_sets s
                    WHERE s.published = TRUE AND s.is_current = TRUE
                    """
                )
                quiz = cursor.fetchone()
    except (psycopg.Error, KeyError):
        return JSONResponse(
            status_code=503,
            headers={**headers, "Cache-Control": "no-store"},
            content={
                "request_id": request_id,
                "error": {
                    "code": "SERVICE_UNAVAILABLE",
                    "message": "퀴즈를 불러올 수 없습니다.",
                    "field": None,
                    "retryable": True,
                },
            },
        )

    if quiz is None:
        return JSONResponse(
            status_code=404,
            headers={**headers, "Cache-Control": "no-store"},
            content={
                "request_id": request_id,
                "error": {
                    "code": "CONTENT_NOT_FOUND",
                    "message": "현재 공개된 퀴즈가 없습니다.",
                    "field": None,
                    "retryable": False,
                },
            },
        )

    return JSONResponse(
        headers=headers,
        content={"request_id": request_id, "data": quiz},
    )


class QuizAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question_id: UUID
    option_id: UUID


class QuizGradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quiz_version: str = Field(min_length=1, max_length=64)
    answers: list[QuizAnswer] = Field(min_length=10, max_length=10)


@router.post("/api/v1/quizzes/grade")
def grade_quiz(request: QuizGradeRequest):
    request_id = str(uuid4())
    headers = {"X-Request-ID": request_id, "Cache-Control": "no-store"}

    def error_response(status, code, message, field=None, retryable=False):
        return JSONResponse(
            status_code=status,
            headers=headers,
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
        with connect_auth_db() as conn:
            with conn.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    """
                    SELECT q.id AS question_id, q.explanation,
                           c.id AS related_case_id,
                           ARRAY(
                               SELECT o.id FROM quiz_options o
                               WHERE o.question_id = q.id
                           ) AS option_ids,
                           (
                               SELECT o.id FROM quiz_options o
                               WHERE o.question_id = q.id AND o.is_correct
                           ) AS correct_option_id
                    FROM quiz_sets s
                    LEFT JOIN quiz_questions q ON q.quiz_version = s.version
                    LEFT JOIN education_cases c
                        ON c.id = q.related_case_id AND c.published
                    WHERE s.version = %s AND s.published
                    ORDER BY q.position
                    """,
                    (request.quiz_version,),
                )
                questions = cursor.fetchall()
    except (psycopg.Error, KeyError):
        return error_response(
            503, "SERVICE_UNAVAILABLE", "채점 정보를 불러올 수 없습니다.",
            retryable=True,
        )

    if not questions:
        return error_response(
            409, "QUIZ_VERSION_UNAVAILABLE",
            "채점할 수 없는 퀴즈 버전입니다.", "quiz_version",
        )

    if len(questions) != 10 or any(
        q["correct_option_id"] is None for q in questions
    ):
        return error_response(
            503, "SERVICE_UNAVAILABLE", "퀴즈 채점 정보가 준비되지 않았습니다.",
            retryable=True,
        )

    selected = {answer.question_id: answer.option_id for answer in request.answers}
    if len(selected) != 10 or any(
        selected.get(q["question_id"]) not in q["option_ids"] for q in questions
    ):
        return error_response(
            422, "VALIDATION_ERROR",
            "각 문제에 속한 보기를 하나씩 선택해 주세요.", "answers",
        )

    results = []
    for question in questions:
        question_id = question["question_id"]
        selected_id = selected[question_id]
        correct_id = question["correct_option_id"]
        related_id = question["related_case_id"]
        results.append({
            "question_id": str(question_id),
            "selected_option_id": str(selected_id),
            "correct_option_id": str(correct_id),
            "is_correct": selected_id == correct_id,
            "explanation": question["explanation"],
            "related_case_id": str(related_id) if related_id else None,
        })

    correct_count = sum(result["is_correct"] for result in results)
    return JSONResponse(
        headers=headers,
        content={
            "request_id": request_id,
            "data": {
                "quiz_version": request.quiz_version,
                "total_count": 10,
                "correct_count": correct_count,
                "score": correct_count * 10,
                "results": results,
            },
        },
    )
