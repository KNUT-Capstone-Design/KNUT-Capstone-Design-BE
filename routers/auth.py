import os
import re
from datetime import datetime, timedelta, timezone
from hashlib import pbkdf2_hmac, sha256
from pathlib import Path
from secrets import compare_digest, randbelow, token_bytes, token_urlsafe

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, ConfigDict, Field, field_validator

from database import connect_auth_db
from services.mail import MailUnavailable, send_verification_code

COOKIE_NAME = 'capstone_session'
COOKIE_PATH = '/'
SESSION_SECONDS = 7 * 24 * 60 * 60


def check_origin(request: Request):
    origin = request.headers.get('origin')
    allowed = {value.strip() for value in os.getenv(
        'CAPSTONE_CORS_ORIGINS', 'http://localhost:3000,http://127.0.0.1:3000'
    ).split(',')}
    allowed.add(str(request.base_url).rstrip('/'))
    if origin and origin not in allowed:
        raise HTTPException(status_code=403, detail='허용되지 않은 요청 출처입니다.')


router = APIRouter(prefix='/api/v1/auth', tags=['회원'], dependencies=[Depends(check_origin)])


def initialize_schema():
    migrations = Path(__file__).resolve().parents[1] / 'migrations'
    with connect_auth_db() as connection:
        for migration in sorted(migrations.glob('*.sql')):
            connection.execute(migration.read_text(encoding='utf-8'))


class EmailRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    email: str = Field(max_length=254)

    @field_validator('email')
    @classmethod
    def validate_email(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r'[^@\s<>;,]+@[^@\s<>;,]+\.[^@\s<>;,]+', value):
            raise ValueError('올바른 이메일 주소를 입력하세요.')
        return value


class VerifyEmailRequest(EmailRequest):
    challenge: str = Field(min_length=40, max_length=64)
    code: str = Field(pattern=r'^[0-9]{6}$')


def lock_email(connection, email):
    acquired, = connection.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))', (email,)).fetchone()
    if not acquired:
        raise HTTPException(429, '이메일 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요.', headers={'Retry-After': '5'})


@router.post('/email/send-code')
def send_code(request: EmailRequest):
    now = datetime.now(timezone.utc)
    with connect_auth_db() as connection:
        lock_email(connection, request.email)
        if connection.execute('SELECT 1 FROM users WHERE email=%s', (request.email,)).fetchone():
            return JSONResponse(status_code=409, content={'message': '이미 가입된 이메일입니다. 로그인해 주세요.'})
        row = connection.execute('SELECT sent_at, window_start, sent_count FROM email_verifications WHERE email=%s FOR UPDATE', (request.email,)).fetchone()
        if row and (now - row[0]).total_seconds() < 60:
            return JSONResponse(status_code=429, headers={'Retry-After': str(max(1, 60 - int((now-row[0]).total_seconds())))}, content={'message': '인증번호 재발송은 60초 후에 가능합니다.'})
        window_start, sent_count = (row[1], row[2]) if row and now-row[1] < timedelta(hours=1) else (now, 0)
        if sent_count >= 5:
            return JSONResponse(status_code=429, content={'message': '이메일당 인증메일은 1시간에 5회까지 보낼 수 있습니다.'})
        challenge, code = token_urlsafe(32), f'{randbelow(1_000_000):06d}'
        encoded_code = hash_password(code)
        try:
            send_verification_code(request.email, code)
        except MailUnavailable as error:
            return JSONResponse(status_code=503, content={'message': str(error)})
        connection.execute('''INSERT INTO email_verifications
            (email, challenge_hash, code_hash, expires_at, sent_at, window_start, sent_count)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(email) DO UPDATE SET challenge_hash=EXCLUDED.challenge_hash,
            code_hash=EXCLUDED.code_hash, expires_at=EXCLUDED.expires_at, sent_at=EXCLUDED.sent_at,
            window_start=EXCLUDED.window_start, sent_count=EXCLUDED.sent_count, attempts=0, proof_hash=NULL''',
            (request.email, token_hash(challenge), encoded_code, now+timedelta(minutes=10), now, window_start, sent_count+1))
    return {'challenge': challenge, 'expires_in': 600, 'resend_after': 60}


@router.post('/email/verify')
def verify_email(request: VerifyEmailRequest):
    with connect_auth_db() as connection:
        lock_email(connection, request.email)
        row = connection.execute('SELECT challenge_hash, code_hash, expires_at, attempts, proof_hash FROM email_verifications WHERE email=%s FOR UPDATE', (request.email,)).fetchone()
        if not row or not compare_digest(row[0], token_hash(request.challenge)) or row[2] <= datetime.now(timezone.utc):
            return JSONResponse(status_code=400, content={'message': '인증 요청이 만료되었거나 올바르지 않습니다. 인증번호를 다시 받아 주세요.'})
        if row[4] is not None:
            return JSONResponse(status_code=400, content={'message': '이미 확인한 인증번호입니다. 가입을 완료하거나 인증번호를 다시 받아 주세요.'})
        if row[3] >= 5:
            return JSONResponse(status_code=429, content={'message': '인증번호 입력 횟수를 초과했습니다. 인증번호를 다시 받아 주세요.'})
        connection.execute('UPDATE email_verifications SET attempts=attempts+1 WHERE email=%s', (request.email,))
        if not verify_password(request.code, row[1]):
            return JSONResponse(status_code=400, content={'message': '인증번호가 올바르지 않습니다.'})
        proof = token_urlsafe(32)
        connection.execute('UPDATE email_verifications SET proof_hash=%s WHERE email=%s', (token_hash(proof), request.email))
    return {'verification_token': proof}


class Credentials(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator('email')
    @classmethod
    def validate_email(cls, value):
        value = value.strip().lower()
        if not value:
            raise ValueError('이메일을 입력하세요.')
        return value


class RegisterRequest(Credentials):
    password: str = Field(min_length=8, max_length=128)
    verification_token: str = Field(min_length=40, max_length=64)

    @field_validator('email')
    @classmethod
    def validate_registration_email(cls, value):
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', value):
            raise ValueError('올바른 이메일 주소를 입력하세요.')
        return value

    @field_validator('password')
    @classmethod
    def validate_password(cls, value):
        if not value.strip():
            raise ValueError('비밀번호를 입력하세요.')
        return value


def hash_password(password: str) -> str:
    salt = token_bytes(16)
    iterations = 600_000
    digest = pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iterations)
    return f'pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}'


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, iterations, salt, expected_digest = stored_hash.split('$')
        if algorithm != 'pbkdf2_sha256':
            return False
        actual = pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt), int(iterations))
        return compare_digest(actual, bytes.fromhex(expected_digest))
    except (ValueError, TypeError, OverflowError):
        return False


def token_hash(token):
    return sha256(token.encode('utf-8')).hexdigest()


def set_cookie(response, token):
    # Remove the former auth-only cookie when upgrading an existing installation.
    response.delete_cookie(COOKIE_NAME, path='/api/v1/auth', httponly=True, samesite='lax')
    response.set_cookie(
        COOKIE_NAME, token, max_age=SESSION_SECONDS, path=COOKIE_PATH,
        httponly=True, samesite='lax',
        secure=os.getenv('CAPSTONE_COOKIE_SECURE', 'false').lower() == 'true',
    )


def clear_cookie(response):
    response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH, httponly=True, samesite='lax')
    response.delete_cookie(COOKIE_NAME, path='/api/v1/auth', httponly=True, samesite='lax')


@router.post('/register', status_code=201)
def register(request: RegisterRequest):
    try:
        with connect_auth_db() as connection:
            lock_email(connection, request.email)
            verification = connection.execute('SELECT proof_hash, expires_at FROM email_verifications WHERE email=%s FOR UPDATE', (request.email,)).fetchone()
            if not verification or not verification[0] or verification[1] <= datetime.now(timezone.utc) or not compare_digest(verification[0], token_hash(request.verification_token)):
                return JSONResponse(status_code=403, content={'message': '이메일 인증을 먼저 완료해 주세요. 만료된 경우 인증번호를 다시 받아 주세요.'})
            user_id, = connection.execute(
                'INSERT INTO users (email, password_hash, email_verified_at) VALUES (%s, %s, CURRENT_TIMESTAMP) RETURNING id',
                (request.email, hash_password(request.password)),
            ).fetchone()
            connection.execute('UPDATE email_verifications SET proof_hash=NULL, expires_at=CURRENT_TIMESTAMP WHERE email=%s', (request.email,))
    except UniqueViolation:
        return JSONResponse(status_code=409, content={'message': '이미 가입된 이메일입니다.'})
    return {'id': user_id, 'email': request.email}


@router.post('/login')
def login(credentials: Credentials, request: Request, response: Response):
    with connect_auth_db() as connection:
        user = connection.execute(
            "SELECT id, email, password_hash FROM users WHERE email = %s AND status = 'active' AND withdrawn_at IS NULL FOR UPDATE",
            (credentials.email,),
        ).fetchone()
        stored_hash = user[2] if user else 'pbkdf2_sha256$600000$' + '00' * 16 + '$' + '00' * 32
        matches = verify_password(credentials.password, stored_hash)
        if user is None or not matches:
            return JSONResponse(status_code=401, content={'message': '이메일 또는 비밀번호가 올바르지 않습니다.'})
        old_token = request.cookies.get(COOKIE_NAME)
        if old_token:
            connection.execute('DELETE FROM auth_sessions WHERE token_hash = %s', (token_hash(old_token),))
        connection.execute('DELETE FROM auth_sessions WHERE expires_at <= CURRENT_TIMESTAMP')
        token = token_urlsafe(32)
        connection.execute(
            'INSERT INTO auth_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)',
            (token_hash(token), user[0], datetime.now(timezone.utc) + timedelta(seconds=SESSION_SECONDS)),
        )
    set_cookie(response, token)
    return {'id': user[0], 'email': user[1]}


@router.get('/me')
def me(request: Request):
    user = find_user(request)
    if user:
        return user
    return JSONResponse(status_code=401, content={'message': '로그인이 필요합니다.'})


def require_user(request: Request):
    check_origin(request)
    user = find_user(request)
    if not user:
        raise HTTPException(status_code=401, detail='로그인이 필요합니다.')
    return user


def find_user(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        with connect_auth_db() as connection:
            user = connection.execute(
                """SELECT u.id, u.email FROM auth_sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = %s AND s.expires_at > CURRENT_TIMESTAMP
                  AND u.status = 'active' AND u.withdrawn_at IS NULL""",
                (token_hash(token),),
            ).fetchone()
        if user:
            return {'id': user[0], 'email': user[1]}
    return None


@router.post('/logout', status_code=204)
def logout(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        with connect_auth_db() as connection:
            connection.execute('DELETE FROM auth_sessions WHERE token_hash = %s', (token_hash(token),))
    response = Response(status_code=204)
    clear_cookie(response)
    return response


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator('new_password')
    @classmethod
    def validate_new_password(cls, value):
        if not value.strip():
            raise ValueError('새 비밀번호를 입력하세요.')
        return value


@router.post('/change-password')
def change_password(body: PasswordChangeRequest, request: Request, response: Response, user=Depends(require_user)):
    with connect_auth_db() as connection:
        row = connection.execute("SELECT password_hash FROM users WHERE id=%s AND status='active' AND withdrawn_at IS NULL FOR UPDATE", (user['id'],)).fetchone()
        session = connection.execute('SELECT 1 FROM auth_sessions WHERE user_id=%s AND token_hash=%s AND expires_at>CURRENT_TIMESTAMP FOR UPDATE', (user['id'], token_hash(request.cookies.get(COOKIE_NAME, '')))).fetchone()
        if not row or not session:
            raise HTTPException(401, '로그인이 필요합니다.')
        if not verify_password(body.current_password, row[0]):
            return JSONResponse(status_code=403, content={'message': '현재 비밀번호가 올바르지 않습니다.'})
        if body.new_password == body.current_password:
            return JSONResponse(status_code=400, content={'message': '현재 비밀번호와 다른 새 비밀번호를 입력하세요.'})
        connection.execute('UPDATE users SET password_hash=%s WHERE id=%s', (hash_password(body.new_password), user['id']))
        connection.execute('DELETE FROM auth_sessions WHERE user_id=%s', (user['id'],))
        new_token = token_urlsafe(32)
        connection.execute('INSERT INTO auth_sessions(token_hash,user_id,expires_at) VALUES(%s,%s,%s)', (token_hash(new_token), user['id'], datetime.now(timezone.utc)+timedelta(seconds=SESSION_SECONDS)))
    set_cookie(response, new_token)
    return {'message': '비밀번호를 변경했습니다. 다른 기기의 로그인은 해제되었습니다.'}
