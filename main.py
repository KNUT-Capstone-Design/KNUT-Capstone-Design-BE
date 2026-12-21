import logging
import os
from contextlib import asynccontextmanager
from uuid import uuid4

import psycopg
from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from database import connect_auth_db
from middleware import enforce_request_limits
from routers import analysis, auth, education, quiz
from services.detector import detector

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    try:
        await run_in_threadpool(auth.initialize_schema)
    except (psycopg.Error, KeyError):
        logger.exception('Authentication session schema could not be prepared')
    await run_in_threadpool(detector.load)
    yield


app = FastAPI(title='안심링크 통합 API', lifespan=lifespan)
app.middleware('http')(enforce_request_limits)


@app.middleware('http')
async def response_headers(request, call_next):
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers.setdefault('X-Request-ID', str(uuid4()))
    return response


app.add_middleware(CORSMiddleware,
    allow_origins=os.getenv('CAPSTONE_CORS_ORIGINS', 'http://localhost:3000,http://127.0.0.1:3000').split(','),
    allow_methods=['GET', 'POST'], allow_headers=['Content-Type'],
    expose_headers=['X-Request-ID', 'Retry-After'])

app.include_router(auth.router)
app.include_router(education.router)
for router in (analysis.router, quiz.router):
    app.include_router(router, dependencies=[Depends(auth.require_user)])


@app.exception_handler(analysis.InputError)
async def input_error(request, exc):
    return analysis.error(exc.code, exc.message, exc.field, exc.status)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    malformed = any(item['type'] == 'json_invalid' for item in exc.errors())
    return analysis.error('INVALID_JSON' if malformed else 'VALIDATION_ERROR',
                          '요청 항목의 이름과 값을 확인하세요.', status=400 if malformed else 422)


@app.exception_handler(RuntimeError)
async def model_error(request, exc):
    logger.error('Model request failed: %s', type(exc).__name__)
    return analysis.error('SERVICE_UNAVAILABLE', '분석 모델이 준비되지 않았거나 분석에 실패했습니다.', status=503)


@app.exception_handler(psycopg.Error)
async def db_error(request, exc):
    return analysis.error('SERVICE_UNAVAILABLE', '데이터베이스 연결을 확인해 주세요.', status=503)


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    logger.exception('Request failed')
    return JSONResponse(status_code=500, headers={'Cache-Control': 'no-store'}, content={
        'request_id': str(uuid4()), 'error': {'code': 'INTERNAL_ERROR', 'message': '요청 처리에 실패했습니다. 잠시 후 다시 시도하세요.', 'field': None, 'retryable': True}})


@app.get('/')
def root():
    return {'message': 'Capstone integrated backend is running'}


@app.get('/api/v1/health')
def health():
    try:
        with connect_auth_db() as connection:
            ready = connection.execute("""SELECT
                to_regclass('public.users') IS NOT NULL
                AND to_regclass('public.auth_sessions') IS NOT NULL
                AND to_regclass('public.email_verifications') IS NOT NULL
                AND to_regclass('public.education_cases') IS NOT NULL
                AND to_regclass('public.quiz_sets') IS NOT NULL
                AND to_regclass('public.quiz_questions') IS NOT NULL
                AND to_regclass('public.quiz_options') IS NOT NULL""").fetchone()[0]
    except (psycopg.Error, KeyError):
        ready = False
    if not ready or not detector.ready:
        return analysis.error('SERVICE_UNAVAILABLE', 'DB 또는 AI 모델이 준비되지 않았습니다.', status=503)
    return {'request_id': str(uuid4()), 'data': {'status': 'ok', 'api_version': 'v1'}}
