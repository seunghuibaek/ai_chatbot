import time
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
from app.config import settings
from app.database import get_db
from app.schemas import MarketingRequest
from app.services import gemini_service, faq_service

router = APIRouter(prefix="/api/marketing", tags=["marketing"])


@router.post("/generate", summary="홍보 콘텐츠 생성",
             description="점포명·업종·콘텐츠 유형(SNS문구·카드뉴스·이벤트·해시태그)을 입력하면 Gemini가 홍보 문구를 자동 생성합니다.")
async def generate_marketing(req_body: MarketingRequest, request: Request, db: Session = Depends(get_db)):
    start = time.time()
    ip = request.client.host if request.client else "unknown"

    info = {
        "store_name": req_body.store_name,
        "store_type": req_body.store_type,
        "content_type": req_body.content_type,
        "target": req_body.target,
        "special_feature": req_body.special_feature,
        "promotion": req_body.promotion,
    }

    answer, tokens = gemini_service.generate_marketing(info)
    elapsed = int((time.time() - start) * 1000)

    conv = faq_service.log_conversation(
        db, req_body.session_id,
        f"홍보콘텐츠 생성: {req_body.store_name} ({req_body.content_type})",
        answer, "marketing", False, None, elapsed, ip,
    )

    if tokens > 0:
        faq_service.log_api_usage(db, "marketing", tokens, settings.GEMINI_MODEL)

    return {
        "content": answer,
        "content_type": req_body.content_type,
        "conversation_id": conv.id,
        "response_time_ms": elapsed,
    }
