from math import ceil
from time import monotonic

from fastapi import Request
from uuid import uuid4
from fastapi.responses import JSONResponse


ANALYSIS_ROUTES = {
    ("POST", "/api/v1/analysis/url"),
    ("POST", "/api/v1/analysis/message"),
    ("POST", "/api/v1/analysis/qr"),
    ("POST", "/api/v1/analysis/deepfake"),
}
AUTH_ROUTES = {
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/change-password"),
}
EMAIL_SEND_ROUTE = ("POST", "/api/v1/auth/email/send-code")
EMAIL_VERIFY_ROUTE = ("POST", "/api/v1/auth/email/verify")
EDUCATION_QUIZ_ROUTES = {
    ("GET", "/api/v1/education/cases"),
    ("GET", "/api/v1/quizzes/current"),
    ("POST", "/api/v1/quizzes/grade"),
}
EDUCATION_DETAIL_PREFIX = "/api/v1/education/cases/"

request_counts: dict[tuple[str, str], int] = {}
request_window = -1


async def enforce_request_limits(request: Request, call_next):
    global request_window

    path = request.url.path.rstrip("/")
    route = (request.method, path)
    case_id = path.removeprefix(EDUCATION_DETAIL_PREFIX)
    is_case_detail = (
        request.method == "GET"
        and path.startswith(EDUCATION_DETAIL_PREFIX)
        and bool(case_id)
        and "/" not in case_id
    )

    if route == EMAIL_SEND_ROUTE:
        group, limit = "email_send", 5
    elif route == EMAIL_VERIFY_ROUTE:
        group, limit = "email_verify", 20
    elif route in AUTH_ROUTES:
        group, limit = "auth", 20
    elif route in ANALYSIS_ROUTES:
        group, limit = "analysis", 20
    elif route in EDUCATION_QUIZ_ROUTES or is_case_detail:
        group, limit = "education_quiz", 60
    else:
        return await call_next(request)

    now = monotonic()
    window = int(now // 60)
    if window != request_window:
        request_counts.clear()
        request_window = window

    ip = request.client.host if request.client else "unknown"
    key = (ip, group)
    count = request_counts.get(key, 0)

    if count >= limit:
        request_id = str(uuid4())
        return JSONResponse(
            status_code=429,
            headers={
                "X-Request-ID": request_id,
                "Cache-Control": "no-store",
                "Retry-After": str(ceil((window + 1) * 60 - now)),
            },
            content={
                "request_id": request_id,
                "error": {
                    "code": "RATE_LIMITED",
                    "message": "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.",
                    "field": None,
                    "retryable": True,
                },
            },
        )

    request_counts[key] = count + 1
    if group == "education_quiz":
        import asyncio

        try:
            response = await asyncio.wait_for(call_next(request), timeout=5)
        except TimeoutError:
            request_id = str(uuid4())
            return JSONResponse(
                status_code=503,
                headers={
                    "X-Request-ID": request_id,
                    "Cache-Control": "no-store",
                },
                content={
                    "request_id": request_id,
                    "error": {
                        "code": "SERVICE_UNAVAILABLE",
                        "message": "교육·퀴즈 요청 처리 시간이 초과됐습니다.",
                        "field": None,
                        "retryable": True,
                    },
                },
            )
    else:
        response = await call_next(request)

    response.headers["Cache-Control"] = "no-store"
    return response

