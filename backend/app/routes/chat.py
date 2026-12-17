import time
from fastapi import APIRouter, Depends, Request, HTTPException
from sqlalchemy.orm import Session
from app.config import settings
from app.database import get_db
from app.schemas import ChatRequest, ChatResponse, FeedbackRequest
from app.services import gemini_service, faq_service
from app.models import Feedback

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("/", response_model=ChatResponse, summary="AI 채팅 질문",
             description="질문을 입력하면 FAQ 캐시를 우선 검색하고, 미일치 시 Gemini API로 답변을 생성합니다.")
async def chat(req_body: ChatRequest, request: Request, db: Session = Depends(get_db)):
    start = time.time()
    ip = request.client.host if request.client else "unknown"

    faq = faq_service.find_matching_faq(db, req_body.question, req_body.service_type)

    if faq:
        answer = faq.answer
        used_faq = True
        faq_id = faq.id
        tokens = 0
    else:
        answer, tokens = gemini_service.chat(req_body.question)
        used_faq = False
        faq_id = None

    elapsed = int((time.time() - start) * 1000)

    conv = faq_service.log_conversation(
        db, req_body.session_id, req_body.question, answer,
        req_body.service_type, used_faq, faq_id, elapsed, ip,
    )

    if not used_faq and tokens > 0:
        faq_service.log_api_usage(db, req_body.service_type, tokens, settings.GEMINI_MODEL)

    return ChatResponse(
        answer=answer,
        conversation_id=conv.id,
        used_faq=used_faq,
        response_time_ms=elapsed,
    )


@router.post("/feedback", summary="답변 피드백 제출",
             description="대화 ID에 대해 like / dislike 피드백을 저장합니다. 동일 대화에 재제출하면 덮어씁니다.")
async def submit_feedback(req_body: FeedbackRequest, db: Session = Depends(get_db)):
    if req_body.feedback_type not in ("like", "dislike"):
        raise HTTPException(status_code=400, detail="feedback_type은 'like' 또는 'dislike'여야 합니다.")

    existing = db.query(Feedback).filter(Feedback.conversation_id == req_body.conversation_id).first()
    if existing:
        existing.feedback_type = req_body.feedback_type
        db.commit()
        return {"message": "피드백이 수정되었습니다."}

    fb = Feedback(conversation_id=req_body.conversation_id, feedback_type=req_body.feedback_type)
    db.add(fb)
    db.commit()
    return {"message": "피드백이 저장되었습니다."}
