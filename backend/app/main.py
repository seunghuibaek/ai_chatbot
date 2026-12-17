import os
import logging
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.openapi.docs import get_swagger_ui_html, get_redoc_html
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy.orm import Session
from app.routes import chat, search, admin, support, store_analysis, education, marketing, business_plan
from app.database import engine, Base, get_db
from app.services import auth_service

logging.basicConfig(level=logging.INFO)

# Create all tables
Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="AI 허브 API",
    description="AI 기반 종합 지원 플랫폼 (Google Gemini 2.0 Flash)",
    version="1.0.0",
    # 문서는 관리자 인증 뒤에서만 제공하므로 기본 라우트는 끄고 아래에서 직접 등록
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    openapi_tags=[
        {"name": "chat",          "description": "AI 채팅 상담 · Gemini 기반, FAQ 캐시 적용"},
        {"name": "search",        "description": "AI 자연어 검색 · 공공·언론·연구자료 기준 프리픽스 자동 적용"},
        {"name": "support",       "description": "지원사업 추천 및 sbiz24 URL 스크래핑 관리 (scrape-url·CRUD는 관리자 전용)"},
        {"name": "store",         "description": "점포 분석 · 네이버 플레이스 리뷰·평점 기반 강점/개선/홍보전략"},
        {"name": "education",     "description": "교육 콘텐츠 조회 및 조회수 기록"},
        {"name": "marketing",     "description": "홍보 콘텐츠 자동 생성 · SNS문구·카드뉴스·이벤트·해시태그"},
        {"name": "business_plan", "description": "사업계획서 초안 자동 생성 · 공모사업 신청용"},
        {"name": "admin",         "description": "관리자 전용 API · 모든 엔드포인트에 Bearer 토큰 필요 (POST /api/admin/login 으로 발급)"},
    ],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat.router)
app.include_router(search.router)
app.include_router(admin.router)
app.include_router(support.router)
app.include_router(store_analysis.router)
app.include_router(education.router)
app.include_router(marketing.router)
app.include_router(business_plan.router)


_docs_basic = HTTPBasic(realm="API Docs")


def _require_docs_admin(
    request: Request,
    credentials: HTTPBasicCredentials = Depends(_docs_basic),
    db: Session = Depends(get_db),
):
    """관리자 계정(ID/비밀번호)으로 HTTP Basic 인증. 로그인 API와 같은 잠금·IP 제한 규칙을 적용."""
    ip = request.client.host if request.client else "unknown"
    ok, msg, _ = auth_service.authenticate(db, credentials.username, credentials.password, ip)
    if not ok:
        raise HTTPException(
            status_code=401, detail=msg, headers={"WWW-Authenticate": 'Basic realm="API Docs"'}
        )


@app.get("/api/openapi.json", include_in_schema=False, dependencies=[Depends(_require_docs_admin)])
async def openapi_json():
    return JSONResponse(app.openapi())


@app.get("/api/docs", include_in_schema=False, dependencies=[Depends(_require_docs_admin)])
async def swagger_docs():
    return get_swagger_ui_html(openapi_url="/api/openapi.json", title=f"{app.title} - Docs")


@app.get("/api/redoc", include_in_schema=False, dependencies=[Depends(_require_docs_admin)])
async def redoc_docs():
    return get_redoc_html(openapi_url="/api/openapi.json", title=f"{app.title} - ReDoc")


@app.get("/api/health")
async def health():
    return {"status": "healthy", "service": "AI 허브"}


# 프런트 공개 페이지(index.html, pages/)는 노출하지 않고 관리자 화면(_manager)만 서빙
frontend_path = os.path.join(os.path.dirname(__file__), "..", "..", "frontend")
assets_path = os.path.join(frontend_path, "assets")
manager_path = os.path.join(frontend_path, "_manager")


@app.get("/", include_in_schema=False)
async def root_redirect():
    return RedirectResponse(url="/_manager/login.html")


if os.path.isdir(assets_path):
    app.mount("/assets", StaticFiles(directory=assets_path), name="assets")
if os.path.isdir(manager_path):
    app.mount("/_manager", StaticFiles(directory=manager_path, html=True), name="manager")
