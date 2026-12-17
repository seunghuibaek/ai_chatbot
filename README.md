# AI 허브

Gemini / Claude / Perplexity 멀티 AI 기반 종합 지원 플랫폼

## 시스템 구성

| 레이어 | 기술 스택 |
|--------|----------|
| Backend | Python 3.11+ / FastAPI |
| Database | PostgreSQL 14+ |
| AI Engine | Google Gemini 2.5 Flash (기본) / Anthropic Claude / Perplexity |
| Frontend | HTML5 / Bootstrap 5 / Vanilla JS |
| Scraper | Playwright (Chromium headless) |

서버 정보
python 3.13.18

---

## 빠른 시작

### 1. PostgreSQL 데이터베이스 생성

CLI에서 데이터베이스 생성 후 스키마 적용:

```powershell
createdb -U postgres ai_hub
psql -U postgres -d ai_hub -f "C:/works/database/schema.sql"
```

### 2. 환경변수 설정

`backend` 폴더 안에 `.env.example`을 복사하여 `.env` 파일을 만들고 값을 설정합니다.

```
backend/.env.example  →  backend/.env  (복사 후 값 수정)
```

**.env 필수 설정:**
```
DB_HOST=localhost
DB_PORT=5432
DB_USER=postgres
DB_PASSWORD=your_postgres_password
DB_NAME=db_hub

GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-2.5-flash

SECRET_KEY=your-random-64-char-secret-key

# Claude API (선택사항 — ai_model=claude 사용 시 필요)
ANTHROPIC_API_KEY=your_anthropic_api_key
CLAUDE_MODEL=claude-sonnet-4-6

# Perplexity API (선택사항 — ai_model=perplexity 사용 시 필요)
PERPLEXITY_API_KEY=your_perplexity_api_key
PERPLEXITY_MODEL=sonar-pro

# 네이버 DataLab 검색 트렌드 (선택사항 — 현재 어떤 라우트에서도 호출되지 않아 비워둬도 무방)
NAVER_CLIENT_ID=your_naver_client_id
NAVER_CLIENT_SECRET=your_naver_client_secret
```

> **Gemini API 키 발급:** https://aistudio.google.com/app/apikey
> **Claude API 키 발급:** https://console.anthropic.com/settings/keys
> **Perplexity API 키 발급:** https://www.perplexity.ai/settings/api
> - 키 생성 시 반드시 **"Create API key in new project"** 선택 (무료 티어 할당량 부여)
> - 기존 프로젝트 선택 시 할당량 0 오류 발생 가능

> **SECRET_KEY 생성:**
> ```powershell
> python -c "import secrets; print(secrets.token_hex(32))"
> ```

### 3. Python 패키지 설치

**가상환경 사용 (권장):**

```powershell
cd "C:\backend"

# 가상환경 생성
python -m venv venv

# 가상환경 활성화 (PowerShell)
.\venv\Scripts\Activate.ps1

# 가상환경 활성화 (CMD)
venv\Scripts\activate.bat

# 패키지 설치
pip install -r requirements.txt
```

> PowerShell에서 스크립트 실행 오류 시:
> `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`

**가상환경 없이 설치:**

```powershell
cd "C:\backend"
pip install -r requirements.txt
```

### 4. Playwright 브라우저 설치 (최초 1회)

**Windows:**
```powershell
playwright install chromium
```

**Linux 서버:**
```bash
playwright install chromium
playwright install-deps chromium   # Chromium 실행에 필요한 시스템 라이브러리 설치
```

> Linux에서 `install-deps`를 생략하면 `libglib`, `libnss` 등 공유 라이브러리 오류가 발생합니다.
> Docker 또는 root 실행 환경에서는 `--no-sandbox` 플래그가 자동으로 적용됩니다.

### 5. DB 컬럼 추가 (최초 1회, 기존 DB가 있는 경우)

기존 `support_programs` 테이블에 아래 컬럼을 추가해야 합니다:

```sql
ALTER TABLE support_programs
  ADD COLUMN IF NOT EXISTS pbanc_sn VARCHAR(50) UNIQUE,
  ADD COLUMN IF NOT EXISTS attach_url TEXT,
  ADD COLUMN IF NOT EXISTS project_executor VARCHAR(300),
  ADD COLUMN IF NOT EXISTS source_url VARCHAR(500);

CREATE INDEX IF NOT EXISTS ix_support_programs_pbanc_sn ON support_programs (pbanc_sn);
```

> 신규 설치라면 `init_db.py`가 자동으로 전체 스키마를 생성하므로 이 단계를 건너뜁니다.

### 6. DB 초기화 (최초 1회)

```powershell
cd "C:\works\backend"
python init_db.py
```

성공 시 출력:
```
▶ 테이블 생성 중...
  ✓ 테이블 생성 완료
  ✓ 기본 관리자 계정 생성됨
    아이디: admin
    비밀번호: 1111
✅ 초기화 완료!
```

### 7. 서버 실행 

```powershell
cd "C:\works\backend"
python run.py
```

서버 주소: http://localhost:8000

> `[INFO] Application startup complete.` 메시지가 나오면 정상 실행된 것입니다.

---

## 자주 발생하는 오류

| 오류 | 원인 | 해결 방법 |
|------|------|----------|
| `ModuleNotFoundError: No module named 'sqlalchemy'` | 패키지 미설치 | `pip install -r requirements.txt` 실행 |
| `ModuleNotFoundError: No module named 'playwright'` | 패키지 미설치 | `pip install -r requirements.txt` 후 `playwright install chromium` |
| `Error: Executable doesn't exist` | Chromium 미설치 | `playwright install chromium` 실행 |
| `error while loading shared libraries: libglib` (Linux) | 시스템 라이브러리 미설치 | `playwright install-deps chromium` 실행 |
| `Running as root without --no-sandbox is not supported` (Linux) | 코드 자동 처리됨 | Linux에서 `--no-sandbox` 자동 적용, 재현 시 서버 재시작 |
| `ValidationError: ... Extra inputs are not permitted` | `.env`에 `config.py`의 `Settings`가 선언하지 않은 변수가 남아있음 (예: 기능 제거 후에도 남은 옛 변수) | `.env`에서 해당 변수 줄 삭제, 또는 `config.py`에 필드 추가 |
| `ValueError: password cannot be longer than 72 bytes` | passlib + bcrypt 4.1+ 호환 문제 | 최신 코드 사용 (bcrypt 직접 사용으로 교체됨) |
| `404 models/gemini-1.5-flash is not found` | 구버전 모델명 | `.env`의 `GEMINI_MODEL=gemini-2.5-flash` 로 변경 |
| `429 Quota exceeded / limit: 0` | API 키가 할당량 0인 프로젝트에 연결됨 | AI Studio에서 **"Create API key in new project"** 로 새 키 발급 |
| `password authentication failed for user` | DB 비밀번호 오류 | `.env`의 `DB_PASSWORD` 확인 |
| `database "ai_hub" does not exist` | DB 미생성 | `createdb ai_hub` 후 `schema.sql` 실행 |
| PowerShell 스크립트 실행 오류 | 실행 정책 제한 | `Set-ExecutionPolicy RemoteSigned -Scope CurrentUser` |
| 관리자 문의내역에서 답변이 표시 안 됨 | 구버전 conversations.html | 최신 코드 사용 (답변 캐시 처리로 수정됨) |

---

## 서비스 URL

| 서비스 | URL |
|--------|-----|
| 메인 페이지 | http://localhost:8000 |
| AI 자연어 검색 | http://localhost:8000/index.html |
| 지원사업 추천 | http://localhost:8000/pages/support.html |
| 점포 분석 | http://localhost:8000/pages/store-analysis.html |
| 교육 콘텐츠 | http://localhost:8000/pages/education.html |
| 홍보콘텐츠 생성 | http://localhost:8000/pages/marketing.html |
| 사업계획서 작성 | http://localhost:8000/pages/business-plan.html |
| **관리자 로그인** | http://localhost:8000/_manager/login.html |
| 지원사업 관리 | http://localhost:8000/_manager/support.html |
| 점포 분석 (관리자) | http://localhost:8000/_manager/store-analysis.html |
| API 문서 (Swagger) | http://localhost:8000/api/docs |

---

## 관리자 초기 계정

> ⚠️ 최초 로그인 후 반드시 비밀번호를 변경하세요!

- 아이디: `admin`
- 비밀번호: `1111!`

---

## 주요 기능

### 고객 서비스 (비회원, 개인정보 저장 없음)

1. **AI 자연어 검색** - 특화 검색. `ai_model` 파라미터로 `gemini`(기본값) / `claude` / `perplexity` 선택 가능. Gemini는 Google Search 그라운딩, Claude는 web_search 도구, Perplexity는 자체 웹 검색 내장
2. **지원사업 AI 추천** - 업종·업태 기반 중앙부처· 지원사업 맞춤 추천
3. **AI 점포 진단** - 네이버 플레이스 URL 입력 → 백그라운드에서 리뷰 자동 수집 → AI가 고객만족도 점수·긍정/부정 트렌드·즉시 실행 과제를 생성 (비동기 작업, 결과는 폴링으로 조회)
4. **온라인 교육 콘텐츠** - AI활용법·SNS홍보·고객관리·세무노무 콘텐츠
5. **홍보콘텐츠 자동 생성** - SNS문구·카드뉴스·이벤트홍보·해시태그 자동 생성
6. **사업계획서 작성 지원** - 공모사업 신청용 사업계획서 초안 자동 생성
7. **AI 채팅 위젯** - 우측 하단 플로팅 채팅 상담 (좋아요/싫어요 피드백)
8. **소진공 지원사업 등록** - 공고 URL 입력 시 Playwright로 자동 스크래핑 후 DB 저장, 소진공 배지 표시

### 관리자 기능

1. **로그인 시스템** - IP 제한, 계정 잠금 (5회 실패 시 30분 잠금)
2. **대시보드** - 오늘 문의수, FAQ 활용률, 만족도, 주간 추이 차트
3. **FAQ 관리** - 자주 묻는 질문 등록/수정/삭제, AI API 비용 절감
4. **교육 콘텐츠 관리** - 교육 콘텐츠 등록/수정/삭제, 카테고리·유형·URL 관리
5. **지원사업 관리** - URL 스크래핑 등록, 저장된 지원사업 수정/삭제/활성화 (`파일명|URL` 형식 첨부파일, 사용자 페이지 클릭 링크 표시)
6. **점포 진단 (관리자)** - 네이버 플레이스 URL 직접 진단, 고객만족도 점수·긍정/부정 트렌드·즉시 실행 과제 확인
7. **문의 내역** - 전체 대화 기록 및 AI 답변 전문 확인, 대화→FAQ 저장 기능, **엑셀 다운로드** (질문·답변 포함, 서비스/날짜 필터 적용된 전체 내역을 `.xlsx`로 저장)
8. **통계** - 기간별 추이, 서비스별 분포, 만족도 분석, API 사용량 (상단 7일/30일/1년 버튼에 연동), **연별/월별/일별 토큰 사용량·질문 수 탭** (일별 30일 · 월별 12개월 · 연별 5년, 한국시간 기준, 질문 수는 `conversations` 행 수)
9. **계정 관리** - 관리자 계정 추가/잠금해제/활성화
10. **IP 관리** - 허용 IP 화이트리스트

---

## URL 스크래핑

관리자가 공고 URL을 입력하면 Playwright(Chromium headless)로 상세 정보를 수집해 DB에 저장합니다. 상세 조회 API는 로그인 없이도 동일한 데이터를 응답하므로 별도 로그인 없이 동작합니다.

### 동작 방식

1. 관리자 API `POST /api/support/scrape-url` 호출 (Bearer 토큰 필요)
2. URL 형식으로 유관기관 공고조회(`extldPbanc/PBLN_...`) / 소진공 공고조회(`#/pbanc/숫자`) 판별 후 공고 상세 페이지 이동 → API 응답 인터셉트로 JSON 데이터 수집
3. JSON 캡처 실패 시 HTML 구조(dl/dt/dd, table)로 폴백 스크래핑 (유관기관 공고조회만 해당)
4. 동일 `pbanc_sn`이 이미 존재하면 업데이트, 없으면 신규 저장

### Linux 서버 호환성

| 환경 | 자동 적용 플래그 | 비고 |
|------|----------------|------|
| Linux (공통) | `--disable-dev-shm-usage` | `/dev/shm` 부족 방지 |
| Linux Docker / root 실행 | `--no-sandbox` 추가 | 샌드박스 오류 방지 |
| Windows | 추가 플래그 없음 | 기본 동작 |

> `sys.platform`을 런타임에 감지하므로 코드 변경 없이 Windows·Linux 모두 동작합니다.

### 저장되는 필드

| 필드 | 내용 |
|------|------|
| 공고명 | title |
| 소관기관 | organization |
| 지원분야(대) | category |
| 지원분야(중) | industry_type |
| 지원대상 | target_type |
| 공고내용 | description |
| 지원금액 | support_amount |
| 신청기간 | application_period |
| 신청링크 | apply_url |
| 첨부파일 | attach_url (`파일명\|URL` 형식, 여러 개는 줄바꿈 구분) |
| 문의처 | contact_info |
| 사업수행기관 | project_executor |
| 원본 URL | source_url |

### 관련 API 엔드포인트

| 메서드 | 경로 | 설명 | 인증 |
|--------|------|------|------|
| `POST` | `/api/support/scrape-url` | URL 스크래핑 후 DB 저장 | 관리자 |
| `GET` | `/api/admin/support-programs` | 전체 목록 조회 (비활성화 포함, 전체 필드) | 관리자 |
| `GET` | `/api/support/programs` | 활성화된 목록 조회 (사용자용) | 불필요 |
| `PUT` | `/api/support/programs/{id}` | 지원사업 수정 | 관리자 |
| `DELETE` | `/api/support/programs/{id}` | 지원사업 삭제 | 관리자 |

### 사용 예시 (PowerShell)

```powershell
# 1. 관리자 토큰 발급
$token = (Invoke-RestMethod -Uri "http://localhost:8000/api/admin/login" `
  -Method POST -ContentType "application/json" `
  -Body '{"username":"admin","password":"1111"}').access_token

# 2. URL 스크래핑 및 저장
Invoke-RestMethod -Uri "http://localhost:8000/api/support/scrape-url" `
  -Method POST -ContentType "application/json" `
  -Headers @{Authorization="Bearer $token"} `
  -Body '{"url":"https://www.sbiz24.kr/#/extldPbanc/PBLN_000000000122493"}'

# 3. 전체 목록 조회 (비활성화 포함)
Invoke-RestMethod -Uri "http://localhost:8000/api/admin/support-programs" `
  -Headers @{Authorization="Bearer $token"}

# 4. 지원사업 삭제
Invoke-RestMethod -Uri "http://localhost:8000/api/support/programs/1" `
  -Method DELETE -Headers @{Authorization="Bearer $token"}
```

---

## 관리자 문의 내역·통계 API

| 메서드 | 경로 | 설명 | 인증 |
|--------|------|------|------|
| `GET` | `/api/admin/conversations` | 문의 내역 조회 (페이지네이션, `service_type`·`date_from`·`date_to` 필터) | 관리자 |
| `GET` | `/api/admin/conversations/export` | 위와 동일한 필터로 질문·답변 전체를 `.xlsx` 다운로드 | 관리자 |
| `GET` | `/api/admin/statistics?period=week\|month\|year` | 통계 조회. `api_stats`·추이·고유 IP는 `period`에 따르고, `usage`(일/월/연별 토큰·호출·질문 수)는 `period`와 무관 | 관리자 |

> 엑셀 내보내기는 `openpyxl`을 사용합니다 (`requirements.txt`에 포함). 기존 환경은 `pip install -r requirements.txt`를 다시 실행하세요.

---

## 네이버 플레이스 점포 자동 진단(사용 안함)

네이버 플레이스 URL을 입력하면 백그라운드 작업으로 리뷰를 수집하고, AI가 리뷰를 분석해 진단 보고서를 생성합니다. 분석에 시간이 걸리므로(약 30~60초) 작업을 즉시 시작시키고 결과는 폴링으로 조회하는 비동기 방식입니다.

### 동작 방식

1. 사용자가 `POST /api/store/diagnosis/start`에 네이버 플레이스 URL 전달 → `job_id` 즉시 반환, 분석은 `BackgroundTasks`로 백그라운드 실행
2. `place_id` 추출 후 기본 정보(상호명·업종·주소·전화)와 방문자 리뷰 텍스트를 병렬로 수집 (`naver_scraper.py`, Playwright)
3. 수집한 리뷰를 AI에 전달해 진단서 생성 (`openai_service.py` — 파일명과 달리 현재는 내부적으로 Gemini API(`gemini_service._generate`)를 호출하며, OpenAI API는 호출하지 않음)
4. 프런트엔드는 `GET /api/store/diagnosis/{job_id}`를 3초 간격(최대 120초)으로 폴링하다가 `status: completed`가 되면 결과 렌더링

> 작업 상태는 메모리(`dict`)에만 저장되므로 서버 재시작 시 진행 중이던 작업 기록은 사라집니다. 다중 워커/재배포 환경에서는 동작하지 않으므로, 운영 규모가 커지면 Redis 등 외부 저장소로 교체가 필요합니다.

### AI 진단 보고서 구성

| 필드 | 내용 |
|------|------|
| customer_satisfaction_score | 고객 만족도 점수 (0~100, AI 추정) |
| positive_trends | 긍정적인 점 3가지 |
| negative_trends | 개선이 필요한 점 3가지 |
| action_items | 사장님이 당장 해야 할 행동 지침 3가지 |

> 과거 버전에 있던 "별점·리뷰수·키워드 다양성·정보 완성도" 기반 100점 산식 점수와 네이버 DataLab 검색 트렌드 연동은 현재 진단 파이프라인에서는 사용하지 않습니다. 관련 코드(`scrape_naver_place`/`calc_score`, `datalab_service.py`)는 남아있지만 어떤 라우트에서도 호출되지 않는 상태입니다.

### 관련 API 엔드포인트

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `POST` | `/api/store/diagnosis/start` | 진단 시작 (백그라운드 실행, job_id 즉시 반환) |
| `GET`  | `/api/store/diagnosis/{job_id}` | 진단 상태·결과 조회 (폴링) |
| `POST` | `/api/store/analyze` | 수동 입력 점포 분석 (Gemini) |

### 사용 예시 (PowerShell)

```powershell
# 1. 진단 시작 → job_id 발급
$start = Invoke-RestMethod -Uri "http://localhost:8000/api/store/diagnosis/start" `
  -Method POST -ContentType "application/json" `
  -Body '{"place_url":"https://naver.me/GsBOsf0q"}'

# 2. 결과 폴링 (status가 completed/failed가 될 때까지 반복)
Invoke-RestMethod -Uri "http://localhost:8000/api/store/diagnosis/$($start.job_id)"
```

---

## FAQ 캐시 시스템

AI API 비용을 절감하기 위한 FAQ 매칭 시스템:

1. 사용자 질문 → 키워드 추출
2. PostgreSQL 전체 텍스트 검색(to_tsvector/tsquery)으로 후보 FAQ 조회
3. Jaccard 유사도 계산 (`FAQ_SIMILARITY_THRESHOLD`, 기본 0.65)
4. 임계값 초과 시 저장된 답변 반환 (API 호출 없음)
5. 임계값 미달 시 Gemini API 호출

관리자는 대화 내역에서 자주 묻는 질문을 FAQ로 저장할 수 있습니다.

---

## 환경변수 전체 목록

| 변수 | 기본값 | 설명 |
|------|--------|------|
| DB_HOST | localhost | PostgreSQL 호스트 |
| DB_PORT | 5432 | PostgreSQL 포트 |
| DB_USER | postgres | DB 사용자 |
| DB_PASSWORD | - | DB 비밀번호 |
| DB_NAME | ai_hub | DB 이름 |
| GEMINI_API_KEY | - | Google Gemini API 키 |
| GEMINI_MODEL | gemini-2.5-flash | Gemini 모델명 |
| ANTHROPIC_API_KEY | - | Anthropic Claude API 키 (선택사항 — ai_model=claude 사용 시 필요) |
| CLAUDE_MODEL | claude-sonnet-4-6 | Claude 모델명 |
| PERPLEXITY_API_KEY | - | Perplexity API 키 (선택사항 — ai_model=perplexity 사용 시 필요) |
| PERPLEXITY_MODEL | sonar-pro | Perplexity 모델명 |
| SECRET_KEY | - | JWT 서명 키 (랜덤 32자) |
| ACCESS_TOKEN_EXPIRE_MINUTES | 480 | 관리자 토큰 만료 (분) |
| ADMIN_IP_RESTRICTION | False | IP 제한 활성화 여부 |
| FAQ_SIMILARITY_THRESHOLD | 0.65 | FAQ 유사도 임계값 |
| CORS_ORIGINS | http://localhost:3000,... | CORS 허용 도메인 |
| SEARCH_ALLOWED_ORIGINS | https://swsijanghub.kr | `/api/search` 전용 — 허용 도메인이 아닌 Origin/Referer로 호출 시 403 (Bearer 토큰으로도 인증 가능, [CLASSIC_ASP_INTEGRATION.md](CLASSIC_ASP_INTEGRATION.md) 참고) |
| NAVER_CLIENT_ID | - | 네이버 개발자 API Client ID (DataLab 트렌드용으로 추가했으나 현재 어떤 라우트에서도 호출되지 않음) |
| NAVER_CLIENT_SECRET | - | 네이버 개발자 API Client Secret (위와 동일, 현재 미사용) |

---

## 프로젝트 구조

```
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI 앱
│   │   ├── config.py        # 환경변수
│   │   ├── database.py      # DB 연결
│   │   ├── models.py        # SQLAlchemy 모델
│   │   ├── schemas.py       # Pydantic 스키마
│   │   ├── routes/          # API 라우트
│   │   │   ├── chat.py
│   │   │   ├── search.py
│   │   │   ├── admin.py     # 관리자 API (교육 콘텐츠 CRUD 포함)
│   │   │   ├── support.py   # 지원사업 API (scrape-url, programs CRUD)
│   │   │   ├── store_analysis.py
│   │   │   ├── education.py
│   │   │   ├── marketing.py
│   │   │   └── business_plan.py
│   │   └── services/        # 비즈니스 로직
│   │       ├── gemini_service.py      # Gemini API 래퍼 (자연어 검색·점포 분석 등)
│   │       ├── claude_service.py      # Claude API 래퍼 (자연어 검색 — ai_model=claude)
│   │       ├── perplexity_service.py  # Perplexity API 래퍼 (자연어 검색 — ai_model=perplexity)
│   │       ├── openai_service.py    # 점포 진단 리뷰 분석 (이름과 달리 내부적으로 gemini_service 호출, OpenAI 미사용)
│   │       ├── faq_service.py
│   │       ├── auth_service.py      # bcrypt 직접 사용 (passlib 제거)
│   │       ├── sbiz24_scraper.py    # sbiz24 Playwright 스크래퍼 (로그인 불필요, API 인터셉트 → HTML 폴백)
│   │       ├── naver_scraper.py     # 네이버 플레이스 Playwright 스크래퍼 (로그인 불필요)
│   │       └── datalab_service.py  # 네이버 DataLab 검색 트렌드 API (현재 미사용 — 호출하는 라우트 없음)
│   ├── requirements.txt
│   ├── .env.example
│   ├── init_db.py
│   └── run.py
├── frontend/
│   ├── index.html           # 메인 페이지
│   ├── pages/               # 서비스 페이지
│   ├── _manager/            # 관리자 패널 (URL 경로 의도적으로 admin 아님 — 봇 스캔 회피)
│   │   ├── login.html
│   │   ├── dashboard.html
│   │   ├── faq.html
│   │   ├── education.html        # 교육 콘텐츠 관리
│   │   ├── support.html          # 지원사업 관리 (스크래핑 + CRUD)
│   │   ├── store-analysis.html   # 점포 분석 (관리자용)
│   │   ├── conversations.html
│   │   ├── statistics.html
│   │   └── settings.html
│   └── assets/              # CSS, JS
└── database/
    └── schema.sql           # PostgreSQL 스키마
```


                             상황                              │
├───────────┼───────────────────────────────────────────────────────────────┤
│ "created" │ 스크래핑 성공, 새 항목 DB 저장                                │
├───────────┼───────────────────────────────────────────────────────────────┤
│ "updated" │ 스크래핑 성공, 기존 항목 업데이트                             │
├───────────┼───────────────────────────────────────────────────────────────┤
│ "partial" │ 스크래핑 실패지만 URL만 저장됨 (detail 필드에 실패 이유 포함) │
└───────────┴───────────────────────────────────────────────────────────────┘

"partial"은 같은 URL이 DB에 없을 때만 반환됩니다. 이미 있으면 아래 에러코드로 떨어집니다.

---
에러 (HTTP 4xx / 5xx)

┌──────┬──────────────────────────────────────────────────────────────────────────┐
│ 코드 │                                   원인                                   │
├──────┼──────────────────────────────────────────────────────────────────────────┤
│ 400  │ AI가 제목을 추출 못함 (ValueError) + 해당 URL이 이미 DB에 존재           │
├──────┼──────────────────────────────────────────────────────────────────────────┤
│ 401  │ 어드민 토큰 무효 또는 계정 비활성화                                      │
├──────┼──────────────────────────────────────────────────────────────────────────┤
│ 403  │ Authorization 헤더 자체가 없음 (HTTPBearer auto_error)                   │
├──────┼──────────────────────────────────────────────────────────────────────────┤
│ 422  │ 요청 바디 형식 오류 (url 필드 누락 등)                                   │
├──────┼──────────────────────────────────────────────────────────────────────────┤
│ 500  │ 기타 예외 (스크래핑 실패: ... 메시지)                                    │
├──────┼──────────────────────────────────────────────────────────────────────────┤
│ 502  │ 페이지 로드/네트워크/SSL 실패 (RuntimeError) + 해당 URL이 이미 DB에 존재 │
└──────┴──────────────────────────────────────────────────────────────────────────┘

---
흐름 요약:

스크래핑 성공 → 200 created / updated
스크래핑 실패
  ├─ 해당 URL이 DB에 없음 → 200 partial (URL만 저장)
  └─ 해당 URL이 이미 DB에 있음 → 400 or 502 (에러)