import time
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
from app.config import settings
from app.database import get_db
from app.schemas import BusinessPlanRequest
from app.services import gemini_service, faq_service

router = APIRouter(prefix="/api/business-plan", tags=["business_plan"])


@router.post("/generate", summary="사업계획서 초안 생성",
             description="사업명·업종·목적·기대효과·예산 등을 입력하면 공모사업 신청용 사업계획서 초안을 Gemini가 자동 작성합니다.")
async def generate_business_plan(req_body: BusinessPlanRequest, request: Request, db: Session = Depends(get_db)):
    start = time.time()
    ip = request.client.host if request.client else "unknown"

    info = {
        "program_name": req_body.program_name,
        "business_name": req_body.business_name,
        "business_type": req_body.business_type,
        "purpose": req_body.purpose,
        "content": req_body.content,
        "expected_effect": req_body.expected_effect,
        "budget": req_body.budget,
    }

    answer, tokens = gemini_service.write_business_plan(info)
    elapsed = int((time.time() - start) * 1000)

    conv = faq_service.log_conversation(
        db, req_body.session_id,
        f"사업계획서: {req_body.program_name} - {req_body.business_name}",
        answer, "business_plan", False, None, elapsed, ip,
    )

    if tokens > 0:
        faq_service.log_api_usage(db, "business_plan", tokens, settings.GEMINI_MODEL)

    return {
        "plan": answer,
        "program_name": req_body.program_name,
        "conversation_id": conv.id,
        "response_time_ms": elapsed,
    }
