import asyncio
import uuid
import logging
import time
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, HttpUrl
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import StoreAnalysisRequest
from app.services import gemini_service, faq_service
from app.services.naver_scraper import scrape_naver_reviews, get_place_id, _fetch_basic_info
from app.services.openai_service import analyze_reviews_with_ai
from app.config import settings

router = APIRouter(prefix="/api/store", tags=["store"])
logger = logging.getLogger(__name__)

# ── 진단 작업 상태 저장 (in-memory) ─────────────────────────────────────────
# {job_id: {status, url, result, error, created_at, completed_at}}
_jobs: dict[str, dict] = {}


# ─────────────────────────────────────────────────────────────────────────────
# Pydantic 모델
# ─────────────────────────────────────────────────────────────────────────────

class DiagnosisRequest(BaseModel):
    place_url: HttpUrl


# ─────────────────────────────────────────────────────────────────────────────
# 진단 파이프라인 (BackgroundTasks에서 실행)
# ─────────────────────────────────────────────────────────────────────────────

async def _fetch_store_info(url: str) -> dict:
    """place_id 추출 → 기본 정보(이름·업종·주소·전화) 수집."""
    place_id = await asyncio.to_thread(get_place_id, url)
    info = await asyncio.to_thread(_fetch_basic_info, place_id)
    info["place_id"] = place_id
    return info


async def run_diagnosis_pipeline(job_id: str, url: str):
    try:
        logger.info(f"[{job_id}] 진단 파이프라인 시작: {url}")

        # 1. 기본 정보 + 리뷰 병렬 수집
        store_info, reviews = await asyncio.gather(
            _fetch_store_info(url),
            scrape_naver_reviews(url),
        )
        logger.info(f"[{job_id}] 수집 완료 — store={store_info.get('name')}, reviews={len(reviews)}")

        # 2. OpenAI 리뷰 감정 분석 및 진단서 생성
        report = await analyze_reviews_with_ai(reviews)
        logger.info(f"[{job_id}] AI 분석 완료")

        _jobs[job_id].update({
            "status": "completed",
            "result": {
                "store": store_info,
                "review_count": len(reviews),
                "report": report,
            },
            "completed_at": datetime.now().isoformat(),
        })

    except Exception as e:
        logger.error(f"[{job_id}] 파이프라인 오류: {e}", exc_info=True)
        _jobs[job_id].update({
            "status": "failed",
            "error": str(e),
            "completed_at": datetime.now().isoformat(),
        })


# ─────────────────────────────────────────────────────────────────────────────
# 엔드포인트 — 진단 (비동기 백그라운드)
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/diagnosis/start", summary="점포 진단 시작",
             description="네이버 플레이스 URL을 입력하면 백그라운드에서 리뷰 수집 및 AI 분석을 실행합니다. "
                         "job_id를 즉시 반환하며, 결과는 /diagnosis/{job_id} 에서 폴링합니다.")
async def start_diagnosis(payload: DiagnosisRequest, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())
    url = str(payload.place_url)

    _jobs[job_id] = {
        "status": "processing",
        "url": url,
        "result": None,
        "error": None,
        "created_at": datetime.now().isoformat(),
        "completed_at": None,
    }

    background_tasks.add_task(run_diagnosis_pipeline, job_id, url)

    return {
        "status": "processing",
        "job_id": job_id,
        "message": "점포 진단이 시작되었습니다. 잠시만 기다려주세요.",
        "poll_url": f"/api/store/diagnosis/{job_id}",
    }


@router.get("/diagnosis/{job_id}", summary="점포 진단 결과 조회",
            description="start 엔드포인트에서 받은 job_id로 진단 상태 및 결과를 확인합니다. "
                        "status가 'completed'가 될 때까지 폴링하세요.")
async def get_diagnosis_result(job_id: str):
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="진단 작업을 찾을 수 없습니다.")
    return {"job_id": job_id, **job}


# ─────────────────────────────────────────────────────────────────────────────
# 엔드포인트 — 수동 입력 분석 (Gemini 유지)
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/analyze", summary="점포 분석 (수동 입력)",
             description="네이버 플레이스 리뷰·평점 등 점포 정보를 직접 입력하면 Gemini AI가 분석합니다.")
async def analyze_store(req_body: StoreAnalysisRequest, request: Request, db: Session = Depends(get_db)):
    start = time.time()
    ip = request.client.host if request.client else "unknown"

    if req_body.manual_input:
        mi = req_body.manual_input
        store_info = {
            "name": mi.name,
            "category": mi.category,
            "review_count": mi.review_count,
            "reviews": mi.reviews,
            "keywords": mi.keywords,
            "keyword_counts": mi.keyword_counts,
        }
    elif req_body.store_url:
        return {
            "status": "url_only",
            "message": "URL 자동 분석은 /api/store/diagnosis/start 를 사용해주세요.",
            "store_url": req_body.store_url,
        }
    else:
        raise HTTPException(status_code=400, detail="store_url 또는 manual_input 중 하나는 필수입니다.")

    answer, tokens = gemini_service.analyze_store(store_info)
    elapsed = int((time.time() - start) * 1000)

    conv = faq_service.log_conversation(
        db, req_body.session_id,
        f"점포분석: {store_info.get('name', '')}",
        answer, "store_analysis", False, None, elapsed, ip,
    )
    if tokens > 0:
        faq_service.log_api_usage(db, "store_analysis", tokens, settings.GEMINI_MODEL)

    return {
        "store_info": store_info,
        "analysis": answer,
        "conversation_id": conv.id,
        "response_time_ms": elapsed,
    }
