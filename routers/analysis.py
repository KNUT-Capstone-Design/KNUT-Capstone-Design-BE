import io
from unicodedata import category
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import cv2
import numpy as np
from fastapi import APIRouter, File, UploadFile
from fastapi.responses import JSONResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from services.detector import detector

router = APIRouter(prefix='/api/v1/analysis')


class UrlRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    url: str


class MessageRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    message: str


class InputError(ValueError):
    def __init__(self, code, message, field, status=422):
        self.code, self.message, self.field, self.status = code, message, field, status


def error(code, message, field=None, status=422):
    return JSONResponse(status_code=status, content={
        'request_id': str(uuid4()),
        'error': {'code': code, 'message': message, 'field': field, 'retryable': status == 503},
    })


def normalize_url(value):
    value = value.strip()
    if not 1 <= len(value) <= 2048 or any(category(char) == 'Cc' or char.isspace() for char in value):
        raise InputError('INVALID_URL', 'HTTP 또는 HTTPS 형식의 URL을 2,048자 이내로 입력하세요.', 'url')
    try:
        parsed = urlsplit(value)
        port = parsed.port
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None or parsed.password is not None:
            raise ValueError()
        hostname = parsed.hostname.lower().encode('idna').decode('ascii')
        if ':' in hostname:
            hostname = '[' + hostname + ']'
        netloc = hostname + (f':{port}' if port is not None else '')
        return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))
    except (ValueError, UnicodeError):
        raise InputError('INVALID_URL', '올바른 HTTP 또는 HTTPS 주소를 입력하세요.', 'url') from None


async def read_image(file, allow_webp=False):
    expected = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG'}
    media = {'PNG': 'image/png', 'JPEG': 'image/jpeg', 'WEBP': 'image/webp'}
    if allow_webp:
        expected['.webp'] = 'WEBP'
    suffix = '.' + (file.filename or '').rsplit('.', 1)[-1].lower()
    if suffix not in expected or file.content_type != media[expected[suffix]]:
        raise InputError('UNSUPPORTED_MEDIA_TYPE', '지원되는 형식의 이미지 파일을 선택하세요.', 'file', 415)
    value = await file.read(10_000_001)
    if len(value) > 10_000_000:
        raise InputError('PAYLOAD_TOO_LARGE', '이미지는 최대 10MB까지 올릴 수 있습니다.', 'file', 413)
    try:
        with Image.open(io.BytesIO(value)) as image:
            if image.format != expected[suffix] or getattr(image, 'is_animated', False):
                raise InputError('INVALID_IMAGE', '파일 형식이 일치하는 정지 이미지를 올려주세요.', 'file')
            if not (1 <= image.width <= 4096 and 1 <= image.height <= 4096):
                raise InputError('IMAGE_DIMENSIONS_EXCEEDED', '이미지의 가로와 세로는 각각 4,096픽셀 이하여야 합니다.', 'file')
            image.load()
            return value, image.width, image.height
    except Image.DecompressionBombError:
        raise InputError('IMAGE_DIMENSIONS_EXCEEDED', '이미지 크기가 너무 큽니다.', 'file') from None
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise InputError('INVALID_IMAGE', '이미지 파일을 읽을 수 없습니다.', 'file') from None


@router.post('/url')
def analyze_url(request: UrlRequest):
    return detector.analyze('url', normalize_url(request.url))


@router.post('/message')
def analyze_message(request: MessageRequest):
    if not request.message.strip() or len(request.message) > 5000:
        raise InputError('VALIDATION_ERROR', '문자 내용을 1~5,000자로 입력하세요.', 'message')
    return detector.analyze('message', request.message)


def analyze_qr_bytes(value, width, height):
    pixels = cv2.imdecode(np.frombuffer(value, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    qr = cv2.QRCodeDetector()
    found, corners = qr.detectMulti(pixels)
    if found and len(corners) > 1:
        raise InputError('MULTIPLE_QR_CODES', 'QR 코드가 하나만 보이도록 잘라서 올려주세요.', 'file')
    try:
        result = detector.analyze('qr', value)
    except UnicodeDecodeError:
        raise InputError('QR_CONTENT_UNSUPPORTED', 'QR 내용을 텍스트로 읽을 수 없습니다.', 'file') from None
    except ValueError as exc:
        raise InputError(str(exc), '이미지에서 QR 코드를 읽을 수 없습니다.', 'file') from None
    result['data']['details'].update(image_width=width, image_height=height)
    return result


@router.post('/qr')
async def analyze_qr(file: UploadFile = File(...)):
    try:
        value, width, height = await read_image(file)
        return await run_in_threadpool(analyze_qr_bytes, value, width, height)
    finally:
        await file.close()


@router.post('/deepfake')
async def analyze_deepfake(file: UploadFile = File(...)):
    try:
        value, width, height = await read_image(file, allow_webp=True)
        return await run_in_threadpool(detector.analyze, 'deepfake', value)
    finally:
        await file.close()
