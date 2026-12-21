# 통합 백엔드 OCI 배포 (`server` 브랜치)

이 브랜치만 OCI 배포 설정을 관리합니다. `main`은 통합본 코드를 유지합니다.
FastAPI `main:app`, PostgreSQL, CPU AI 모델 3개, Caddy HTTPS 프록시를 실행합니다.

## 로컬 실행

Python 3.12와 PostgreSQL이 필요합니다. 다른 운영체제에서 받은 `.venv`는 재사용하지 말고 새로 만듭니다.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
createdb capstone_auth_dev
psql -d capstone_auth_dev -f capstone_db_setup.sql
export CAPSTONE_DB_PASSWORD='로컬 PostgreSQL 비밀번호'
python run.py
```

첫 실행 시 `migrations/`의 인증 세션·이메일 인증 스키마가 자동 적용됩니다. 회원가입 인증메일을 실제로
발송하려면 `python configure_mail.py`를 실행해 Gmail 앱 비밀번호를 설정합니다. 생성되는
`mail-settings.local.json`은 비밀정보이므로 Git과 제출 ZIP에 포함하지 않습니다.

API는 기본적으로 `http://127.0.0.1:8000`에서 실행되며 상태는
`http://127.0.0.1:8000/api/v1/health`에서 확인합니다.

## OCI 준비

- Docker Engine + Compose 플러그인, Git LFS를 설치합니다.
- AI 모델 메모리를 감안해 RAM 8GB 이상을 권장하며 실제 사용량을 확인해 조정합니다.
- API 도메인의 DNS A 레코드를 OCI 공인 IP로 연결합니다. IPv6를 쓰지 않으면 잘못된 AAAA 레코드를 제거합니다.
- OCI NSG/보안 목록과 OS 방화벽에서 TCP 80/443을 허용합니다. SSH 22는 관리할 IP에만 허용합니다.
- API 8000과 PostgreSQL 5432는 외부로 공개하지 않습니다.

## 최초 실행

```bash
git clone --branch server https://github.com/KNUT-Capstone-Design/KNUT-Capstone-Design-BE.git
cd KNUT-Capstone-Design-BE
git lfs install --local
git lfs pull
python3 scripts/check_models.py
cp .env.example .env
# .env의 POSTGRES_PASSWORD, API_DOMAIN, CAPSTONE_CORS_ORIGINS를 실제 값으로 수정
docker compose config --quiet
docker compose up --build -d --wait --wait-timeout 600
docker compose ps
```

`API_DOMAIN`은 `api.158.180.66.142.nip.io`처럼 호스트 이름만 넣습니다.
`CAPSTONE_CORS_ORIGINS`에는 `https://knut-capstone-design-fe-grn6.vercel.app`처럼 프론트의 정확한 origin을 넣습니다.
여러 주소는 쉼표로 구분합니다. Vercel Preview도 사용하면 필요한 주소만 추가합니다.
프론트 Vercel 환경변수 `NEXT_PUBLIC_API_BASE_URL`은 `https://api.158.180.66.142.nip.io`으로 설정합니다. `/api/v1`은 붙이지 않습니다.

```bash
curl --fail https://api.158.180.66.142.nip.io/api/v1/health
docker compose logs --tail=100 api proxy
```

health가 200이면 DB 테이블과 모델 3개의 준비가 끝난 상태입니다.
모델은 Git LFS에서 받은 실제 파일을 이미지에 포함하며, 이미지 빌드 때 SHA-256을 검증합니다.
GPU 없이 CPU로 실행하고 모델 중복 적재를 막기 위해 Uvicorn worker는 1개로 유지합니다.

## 이전 서버에서 전환할 때

기존 `app.main:app`, `DATABASE_URL`, `ALLOWED_ORIGINS`, JWT 설정과 Alembic은 이 통합본에서 사용하지 않습니다.
`.env.example`에 맞춰 `.env`를 갱신하세요. 기존 `.env`와 DB는 먼저 백업하세요.
기존 Compose가 실행 중이라면 같은 프로젝트 디렉터리에서 `docker compose down`으로 중지 후 새 버전을 올립니다.
**`docker compose down -v`는 실행하지 마세요.**

기존 인증 전용 DB와 통합본의 테이블 구조가 달라 새 `integrated_postgres_data` 볼륨을 사용합니다.
기존 `postgres_data` 볼륨과 그 데이터는 유지하지만 자동 이관하지 않습니다.
새 DB에는 `capstone_db_setup.sql`이 최초 한 번 실행되어 교육 사례와 퀴즈를 생성합니다.
기존 사용자 계정은 새 DB로 자동 이동하지 않으므로 필요하면 별도 이관 작업을 해야 합니다.
DB 초기화 SQL은 빈 볼륨에서만 자동 실행됩니다. 기존 DB에 재실행하지 마세요.
이미 초기화된 볼륨에서는 `.env`의 DB 비밀번호만 바꿔도 DB 비밀번호가 변경되지는 않습니다.

## 업데이트

```bash
git switch server
git pull --ff-only origin server
git lfs pull
python3 scripts/check_models.py
docker compose up --build -d --wait --wait-timeout 600
```

도메인·비밀번호는 `.env`로 관리하고 커밋하지 않습니다. DB 스키마 변경은 별도 마이그레이션이 필요합니다.

OCI에서는 공식 CPU 휠이 제공되는 torchvision 0.29.1과 torch 2.15.0을 사용합니다.
이 패키지 차이는 `server` 브랜치에만 적용하며 원본 AI 모델 파일은 변경하지 않습니다.
