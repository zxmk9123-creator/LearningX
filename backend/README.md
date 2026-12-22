# LearningX / NIT 백엔드 MVP

교수자 서명 교안만을 근거로 학생의 **질문 → 역질문 → 직접 수정**을 지원하는 FastAPI 백엔드입니다.

## 현재 지원 범위
- **서버 신원 검증**: HS256 단기 액세스 토큰, DB에 존재하는 활성 사용자만 허용
- **과목 ACL**: 교수자 자료 등록/승인, 학생은 자신이 등록된 과목의 코칭만 가능
- **대용량 교안 업로드**: 서버리스에서는 100MB 이하 PDF/PPTX를 Neon S3 presigned PUT으로 직접 업로드하고 별도 DB 작업에서 분석. 로컬용 구형 multipart는 유지
- **교수자 서명**: v1.6.2 `verified_coaching.approve` 호출. 수업 AI 허용 플래그는 서명과 별개
- **코칭**: Frozen runtime의 허용 근거 검색/미승인 페이지 차단/JSON 검증/타임아웃 Fallback
- **데이터**: PostgreSQL 권장, 개발용 SQLite; 질문/수정 이력과 감사 이벤트 기록

## 검증 엔진 경로

현재 개발 브랜치에는 `backend/nit_engine`에 NIT v1.6.2 소스가 이식되어 있습니다. 기존 `NIT_ENGINE_ROOT` 환경변수로 고정된 원본 엔진 경로를 지정할 수도 있습니다. 검증이 끝난 원본 NIT 패키지를 서버의 비공개 경로에 설치하고 `NIT_ENGINE_ROOT`를 지정해야 합니다. 아래 구조가 존재해야 합니다.

```text
NIT_ENGINE_ROOT/
  scripts/ingest.py
  scripts/evidence_gate.py
  scripts/verified_coaching.py
  runtime/gateway.py
  runtime/judge.py
  runtime/reply.py
```

엔진 필수 파일을 확인하지 못하면 업로드·승인·코칭 API는 **503 fail-closed**입니다. 임의 간이 파서로 우회하지 마세요. 기존 교안과 사용자 업로드 파일은 공개 GitHub 저장소에 올리지 않습니다.

## Frozen engine 설치

기존 검증 패키지 `NIT_Pilot_Readiness_Minimal_Patch.zip`을 확보한 뒤 저장소 루트에서 아래 명령을 실행합니다. 설치 스크립트는 패키지 SHA-256을 고정 검증하며, 기존 엔진 파일을 덮어쓰지 않습니다.

```bash
python backend/scripts/install_frozen_engine.py /path/to/NIT_Pilot_Readiness_Minimal_Patch.zip --dest backend/.engines/nit-pilot-pinned
export NIT_ENGINE_ROOT="$(pwd)/backend/.engines/nit-pilot-pinned"
```

이 엔진 디렉터리는 Git 추적 대상이 아닙니다. 설치한 소스의 사용 허가·보안 확인과 운영 환경 배포 절차는 별도 검토가 필요합니다.

## 로컬 실행

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export NIT_JWT_SECRET='CHANGE_TO_STRONG_RANDOM_SECRET_AT_LEAST_32_BYTES'
export NIT_REVIEW_SIGNING_KEY='CHANGE_TO_ANOTHER_STRONG_RANDOM_SECRET_AT_LEAST_32_BYTES'
export NIT_ENGINE_ROOT='/absolute/path/to/reviewed-and-installed-engine'
export NIT_STORAGE_DIR='/private/learningx-lessons'
export DATABASE_URL='sqlite:///./learningx_dev.sqlite3'
export NIT_LLM_BASE_URL='https://YOUR_PROVIDER/v1'
export NIT_LLM_MODEL='auto'
export NIT_LLM_API_KEY='SET_SERVER_SIDE_ONLY'
python -m learningx.admin create-user --email professor@example.edu --role faculty
python -m learningx.admin create-user --email student@example.edu --role student
python -m learningx.admin issue-token --email professor@example.edu --minutes 60
uvicorn learningx.api:app --host 127.0.0.1 --port 8000
```

토큰은 **운영자가 신원을 확인한 후** 안전한 환경에서 발급하는 파일럿용 임시 인증 방식입니다. 웹에서 자체 회원가입/토큰 발급은 지원하지 않습니다. 실제 서비스에는 학교 SSO/OIDC와 로그인 UI가 필요합니다. API 키 및 인증 토큰을 코드·브라우저·로그에 기록하지 마세요.

PostgreSQL 환경에는 `postgresql+psycopg://...`을 사용하세요. 서버리스 배포는 영구 Neon Object Storage, 실행기 인증키 및 별도 분석 디스패처가 필요합니다. Vercel 함수의 /tmp를 영구 저장소로 간주하지 마세요.

교수자/학생 웹 프론트엔드를 다른 Origin에 올린 경우 `NIT_CORS_ORIGINS=https://your-frontend.example`를 설정합니다. 와일드카드 Origin은 허용하지 않습니다.

## API

| 기능 | 메서드 및 URL | 권한 |
| --- | --- | --- |
| 상태 | GET /health | 공개 |
| 내 수업 | GET /v1/courses/mine | 인증된 회원 |
| 수업 교안 목록 | GET /v1/courses/{id}/materials | 해당 과목 회원 |
| 과목 생성 | POST /v1/courses | 교수자 |
| 학생 등록 | POST /v1/courses/{id}/members | 해당 과목 교수자 |
| 수업 AI 정책 변경 | PUT /v1/courses/{id}/policy | 교수자 |
| 직접 업로드 URL 발급 | POST /v1/courses/{id}/uploads/initiate | 교수자 |
| 업로드 완료·분석 예약 | POST /v1/courses/{id}/uploads/{upload_id}/complete | 교수자 |
| 분석 상태 조회 | GET /v1/courses/{id}/uploads/{upload_id} | 교수자 |
| 분석 작업 실행 | POST /v1/internal/ingest/process | 별도 실행기 키 |
| 기존 교안 업로드 | POST /v1/courses/{id}/materials | 로컬 전용, Vercel 410 |
| 승인 후보 확인 | GET /v1/materials/{id}/candidates | 교수자 |
| 근거 서명 승인 | POST /v1/materials/{id}/approve | 교수자 |
| 질문 및 역질문 | POST /v1/courses/{id}/questions | 해당 과목 학생 |
| 질문 수정 | POST /v1/questions/{id}/revisions | 원 질문 작성자 |
| 내 질문 이력 | GET /v1/courses/{id}/questions/mine | 해당 학생 |

교수자는 후보 목록의 `page`, `block_id`, `block_sha256`을 직접 검토해 승인 요청해야 합니다. 학생 응답에는 교안 원문이 담기지 않습니다.

## 워커의 DB 조회 줄이기 (Neon 컴퓨트 절약)

Northflank 워커(`python -m learningx.northflank_worker`)는 작업이 없을 때 DB를 조회하지 않고, API가 작업을 만들 때 남기는 작은 신호 파일(저장소의 `wake/ingest`, `wake/suitability`, 시각만 담김)만 확인합니다. 신호가 바뀌면 DB를 조회하고, 신호가 없어도 `NIT_WORKER_SAFETY_POLL_SECONDS`(기본 1800초)마다 한 번은 조회합니다. 신호를 읽을 수 없으면 예전처럼 계속 조회하므로 작업이 사라지지는 않습니다. 값을 `0`으로 두면 이 기능이 꺼집니다.

수업이 없는 시간대가 정해져 있다면 `NIT_WORKER_QUIET_HOURS`(예: `0-10`, 기본 한국시간)로 그 시간 동안 조회를 아예 멈출 수 있습니다. 상태 확인에는 DB를 거치지 않는 `/health`를 쓰고 `/health/db`는 쓰지 않아야 컴퓨트가 잠들 수 있습니다.

## 테스트

```bash
cd backend
python -m unittest discover -s tests -v
```

테스트에서는 외부 엔진 호출만 모의 처리하며 **실제 교원 승인 및 FreeLLMAPI 실호출을 증명하지 않습니다**.

## 파일럿 전 차단 요건

1. v1.6.2 frozen engine의 검증된 산출물을 서버에서 재현하고 실제 교수자 신원으로 승인
2. 인증 비밀키 및 FreeLLMAPI 키 새로 발급해 서버 측 보관
3. 20문항 실모델 평가(정답 누설·근거 정확성·실패율) 및 학생별 ACL 테스트
4. TLS, 백업, 요청 한도, 업로드 악성파일 검사, 운영 로그 마스킹, SSO 준비

**이 브랜치를 바로 공개 파일럿 운영 환경이라고 간주하면 안 됩니다.**

## 파일럿 배포 전 검증

개발 브랜치에서 [대용량 교안 P0 업로드·분석 계약](UPLOAD_ARCHITECTURE.md)을 구현 중입니다. **Python Vercel Queues 디스패치·구독 코드를 추가했으며, 배포·실제 메시지 전달은 검증되지 않았습니다.** 오디오 미분석 PPTX의 근거 승인에는 교수자의 명시적 고지가 필요합니다. 32.9MB 실물 PPTX, 367쪽 PDF, 실제 Neon 브라우저 PUT, 워커 timeout 복구, 모델 호출 품질 등 실환경 검증을 완료해야 합니다.
