import asyncio
import json as _json
import threading
import time
from datetime import date
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session
import anthropic
import httpx
from google.genai import errors as genai_errors
from app.database import get_db
from app.schemas import SearchRequest, FeedbackRequest
from app.models import Feedback
from app.services import gemini_service, claude_service, perplexity_service, faq_service, auth_service, support_program_service, sbiz_store_service
from app.config import settings

router = APIRouter(prefix="/api/search", tags=["search"])

_ALLOWED_ORIGINS = {
    o.strip().rstrip("/") for o in settings.SEARCH_ALLOWED_ORIGINS.split(",") if o.strip()
}


def _has_allowed_origin(request: Request) -> bool:
    value = request.headers.get("origin") or request.headers.get("referer") or ""
    if not value:
        return False
    parsed = urlparse(value)
    if not (parsed.scheme and parsed.netloc):
        return False
    return f"{parsed.scheme}://{parsed.netloc}" in _ALLOWED_ORIGINS


def _has_valid_api_token(request: Request) -> bool:
    """Authorization: Bearer <JWT> — /api/admin/search-tokens로 발급한 토큰만 통과.
    서버 간(server-to-server) 호출처럼 Origin/Referer가 안 붙는 경우를 위한 인증 수단."""
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        return False
    payload = auth_service.verify_token(auth[len("Bearer "):])
    return bool(payload and payload.get("scope") == "search")


def _require_search_access(request: Request) -> None:
    """Origin/Referer가 허용 도메인이거나, 유효한 search 스코프 Bearer 토큰이 있으면 통과.
    둘 다 없으면 403 — 브라우저 호출은 Origin으로, 서버 간(예: Classic ASP) 호출은 토큰으로 인증한다."""
    if _has_allowed_origin(request) or _has_valid_api_token(request):
        return
    raise HTTPException(status_code=403, detail="인증되지 않은 요청입니다. Bearer 토큰 또는 허용된 도메인이 필요합니다.")


def _require_allowed_origin(request: Request) -> None:
    """Origin/Referer가 SEARCH_ALLOWED_ORIGINS에 등록된 도메인일 때만 통과 (Bearer 토큰 불허).
    브라우저에서 직접 호출하는 피드백(좋아요/싫어요)처럼 서버 간 토큰 인증이 필요 없는 엔드포인트용."""
    if _has_allowed_origin(request):
        return
    raise HTTPException(status_code=403, detail="허용되지 않은 도메인입니다.")


def _db_only_fallback(db_prefix: str):
    """AI 검색 실패 시 사용할 (answer, tokens, used_faq, faq_id, model_name) — DB 결과만 응답한다."""
    answer = db_prefix.removesuffix(support_program_service.AI_SUPPLEMENT_SEPARATOR)
    return answer, 0, False, None, "db"


_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",   # Nginx 버퍼링 비활성화
    "Connection": "keep-alive",
}


@router.post("/stream", summary="AI 자연어 검색 (SSE 스트리밍)", dependencies=[Depends(_require_search_access)],
             description="검색 결과를 Server-Sent Events 스트림으로 전달합니다. "
                         "클라이언트는 text/event-stream 응답을 받으며 "
                         "{'type':'chunk','text':'...'} / {'type':'done',...} / {'type':'error',...} 이벤트를 처리합니다.")
async def natural_language_search_stream(req_body: SearchRequest, request: Request, db: Session = Depends(get_db)):
    start = time.time()
    ip = req_body.client_ip or (request.client.host if request.client else "unknown")
    today = date.today().strftime("%Y년 %m월 %d일")
    ai_model = req_body.ai_model
    model_name = (
        settings.CLAUDE_MODEL if ai_model == "claude" else
        settings.PERPLEXITY_MODEL if ai_model == "perplexity" else
        settings.GEMINI_MODEL
    )

    # FAQ 캐시 우선 확인 (빠른 경로)
    faq = faq_service.find_matching_faq(db, req_body.query, "search")
    if faq:
        async def _faq_gen():
            elapsed = int((time.time() - start) * 1000)
            conv = faq_service.log_conversation(
                db, req_body.session_id, req_body.query, faq.answer,
                "search", True, faq.id, elapsed, ip,
            )
            yield f"data: {_json.dumps({'type': 'chunk', 'text': faq.answer}, ensure_ascii=False)}\n\n"
            yield f"data: {_json.dumps({'type': 'done', 'conversation_id': conv.id, 'used_faq': True, 'response_time_ms': elapsed}, ensure_ascii=False)}\n\n"
        return StreamingResponse(_faq_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)

    # 지원공고 관련 질문이면 DB(신청 가능 기간 내 공고)를 우선 조회한다.
    # 주제어가 없고 MIN_DB_RESULTS건 이상이면 AI 웹검색 없이 DB 결과만 출력한다.
    # 주제어(예: 간판)가 있고 일치 공고가 있으면 DB 결과를 먼저 출력한 뒤 AI 검색 결과를 이어 붙인다(db_prefix).
    db_prefix = ""
    ai_query = req_body.query
    if support_program_service.is_program_query(req_body.query):
        db_programs, db_keywords, with_ai = support_program_service.select_programs_for_query(db, req_body.query)
        if db_programs and with_ai:
            db_prefix = support_program_service.build_db_prefix(db_programs, db_keywords)
        elif db_programs:
            answer = support_program_service.format_programs_answer(db_programs, db_keywords)

            async def _db_gen():
                elapsed = int((time.time() - start) * 1000)
                conv = faq_service.log_conversation(
                    db, req_body.session_id, req_body.query, answer,
                    "search", False, None, elapsed, ip, ai_model="db",
                )
                yield f"data: {_json.dumps({'type': 'chunk', 'text': answer}, ensure_ascii=False)}\n\n"
                yield f"data: {_json.dumps({'type': 'done', 'conversation_id': conv.id, 'used_faq': False, 'response_time_ms': elapsed}, ensure_ascii=False)}\n\n"

            return StreamingResponse(_db_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)

    # 질문이면 상가(상권)정보 API 집계 결과를 AI 질의에 붙인다.
    if not db_prefix:
        ai_query += await asyncio.to_thread(sbiz_store_service.build_trade_area_context, req_body.query)

    # AI 스트리밍 경로
    async def _ai_gen():
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=500)

        def _run():
            try:
                if ai_model == "claude":
                    it = claude_service.search_stream_iter(ai_query, today=today)
                elif ai_model == "perplexity":
                    it = perplexity_service.search_stream_iter(ai_query, today=today)
                else:
                    it = gemini_service.search_stream_iter(ai_query, today=today)
                for item in it:
                    loop.call_soon_threadsafe(q.put_nowait, item)
            except Exception as e:
                loop.call_soon_threadsafe(q.put_nowait, ("error", str(e)))
            finally:
                loop.call_soon_threadsafe(q.put_nowait, None)

        threading.Thread(target=_run, daemon=True).start()

        full_text = ""
        final_text = None
        tokens = 0
        deadline = time.time() + 90.0  # 전체 최대 대기 90초
        if db_prefix:
            # DB 결과를 먼저 내보내고 AI 결과를 이어 붙인다.
            full_text = db_prefix
            yield f"data: {_json.dumps({'type': 'chunk', 'text': db_prefix}, ensure_ascii=False)}\n\n"
        try:
            while True:
                try:
                    item = await asyncio.wait_for(q.get(), timeout=5.0)
                except asyncio.TimeoutError:
                    # 5초마다 keepalive 주석 전송 → 프록시 504 방지
                    yield ": keepalive\n\n"
                    if time.time() > deadline:
                        if db_prefix:
                            break  # AI 지연 시 이미 출력한 DB 결과만으로 마무리
                        yield f"data: {_json.dumps({'type': 'error', 'message': '응답 시간이 초과되었습니다. 잠시 후 다시 시도해주세요.'}, ensure_ascii=False)}\n\n"
                        return
                    continue

                if item is None:
                    break
                chunk_type, data = item
                if chunk_type == "chunk":
                    full_text += data
                    yield f"data: {_json.dumps({'type': 'chunk', 'text': data}, ensure_ascii=False)}\n\n"
                elif chunk_type == "final_text":
                    # Gemini 전용: 스트리밍 종료 후 그라운딩 메타데이터로 상세 URL을 복원한 최종본.
                    # 화면에 실시간으로 찍힌 'chunk' 누적본 대신 이 값을 최종 표시/저장에 사용한다.
                    final_text = db_prefix + data
                elif chunk_type == "tokens":
                    tokens = data
                elif chunk_type == "error":
                    if db_prefix:
                        break  # AI 오류 시 이미 출력한 DB 결과만으로 마무리
                    yield f"data: {_json.dumps({'type': 'error', 'message': data}, ensure_ascii=False)}\n\n"
                    return
        except asyncio.CancelledError:
            return  # 클라이언트 이탈

        if full_text:
            text_to_save = final_text or full_text
            elapsed = int((time.time() - start) * 1000)
            try:
                conv = faq_service.log_conversation(
                    db, req_body.session_id, req_body.query, text_to_save,
                    "search", False, None, elapsed, ip,
                    ai_model=model_name,
                )
                if tokens > 0:
                    faq_service.log_api_usage(db, "search", tokens, model_name)
                done_payload = {'type': 'done', 'conversation_id': conv.id, 'used_faq': False, 'response_time_ms': elapsed}
                if final_text and final_text != full_text:
                    done_payload['final_text'] = final_text
                yield f"data: {_json.dumps(done_payload, ensure_ascii=False)}\n\n"
            except Exception:
                yield f"data: {_json.dumps({'type': 'done', 'conversation_id': None, 'used_faq': False}, ensure_ascii=False)}\n\n"

    return StreamingResponse(_ai_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)


@router.post("/feedback", summary="검색 결과 피드백",
             dependencies=[Depends(_require_allowed_origin)],
             description="검색 결과에 대한 like / dislike 피드백을 저장합니다. "
                         "SEARCH_ALLOWED_ORIGINS에 등록된 도메인의 Origin/Referer 헤더가 있어야 하며, "
                         "Bearer 토큰으로는 호출할 수 없습니다 (브라우저 직접 호출 전용).")
async def search_feedback(req_body: FeedbackRequest, db: Session = Depends(get_db)):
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


@router.post("/", summary="AI 자연어 검색", dependencies=[Depends(_require_search_access)],
             description="Gemini 또는 Claude API로 검색 답변을 생성합니다. "
                         "ai_model 파라미터로 'gemini'(기본값) 또는 'claude'를 선택할 수 있습니다. "
                         "swsijanghub.kr 전용 공개 API — 허용된 Origin/Referer 또는 search 스코프 Bearer 토큰이 없으면 403을 반환합니다.")
async def natural_language_search(req_body: SearchRequest, request: Request, db: Session = Depends(get_db)):
    start = time.time()
    ip = req_body.client_ip or (request.client.host if request.client else "unknown")
    full_query = req_body.query
    ai_model = req_body.ai_model
    if ai_model == "claude":
        model_name = settings.CLAUDE_MODEL
    elif ai_model == "perplexity":
        model_name = settings.PERPLEXITY_MODEL
    else:
        model_name = settings.GEMINI_MODEL

    faq = faq_service.find_matching_faq(db, req_body.query, "search")
    db_programs, db_keywords, with_ai = (
        support_program_service.select_programs_for_query(db, req_body.query)
        if not faq and support_program_service.is_program_query(req_body.query)
        else ([], [], True)
    )
    # 주제어 질문이거나 접수 중 공고가 MIN_DB_RESULTS건 미만이면 DB 결과 뒤에 AI 검색 결과를 이어 붙인다.
    db_prefix = (
        support_program_service.build_db_prefix(db_programs, db_keywords) if db_programs and with_ai else ""
    )
    ai_query = full_query
    if not faq and not db_programs:
        # 질문이면 상가(상권)정보 API 집계 결과를 AI 질의에 붙인다.
        ai_query += await asyncio.to_thread(sbiz_store_service.build_trade_area_context, full_query)

    if faq:
        answer = faq.answer
        used_faq = True
        faq_id = faq.id
        tokens = 0
    elif db_programs and not with_ai:
        answer = support_program_service.format_programs_answer(db_programs, db_keywords)
        used_faq = False
        faq_id = None
        tokens = 0
        model_name = "db"
    else:
        today = date.today().strftime("%Y년 %m월 %d일")
        try:
            if ai_model == "claude":
                answer, tokens = claude_service.search(ai_query, today=today)
            elif ai_model == "perplexity":
                answer, tokens = perplexity_service.search(ai_query, today=today)
            else:
                answer, tokens = gemini_service.search(ai_query, today=today)
            answer = db_prefix + answer
            used_faq = False
            faq_id = None
        except (genai_errors.ServerError, anthropic.APIStatusError, httpx.HTTPStatusError) as e:
            if not db_prefix:
                elapsed = int((time.time() - start) * 1000)
                status_code = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", 503)
                return JSONResponse(
                    status_code=503,
                    content={
                        "query": req_body.query,
                        "answer": None,
                        "error": True,
                        "error_code": status_code,
                        "error_message": str(e),
                        "response_time_ms": elapsed,
                        "model": model_name,
                    },
                )
            # DB 결과가 있으면 AI 오류 시 DB 결과만으로 응답한다.
            answer, tokens, used_faq, faq_id, model_name = _db_only_fallback(db_prefix)
        except Exception as e:
            if not db_prefix:
                elapsed = int((time.time() - start) * 1000)
                return JSONResponse(
                    status_code=500,
                    content={
                        "query": req_body.query,
                        "answer": None,
                        "error": True,
                        "error_code": 500,
                        "error_message": str(e),
                        "response_time_ms": elapsed,
                        "model": model_name,
                    },
                )
            answer, tokens, used_faq, faq_id, model_name = _db_only_fallback(db_prefix)

    elapsed = int((time.time() - start) * 1000)

    conv = faq_service.log_conversation(
        db, req_body.session_id, req_body.query, answer,
        "search", used_faq, faq_id, elapsed, ip,
        ai_model=model_name,
    )

    if not used_faq and tokens > 0:
        faq_service.log_api_usage(db, "search", tokens, model_name)

    return {
        "query": req_body.query,
        "full_query": full_query,
        "answer": answer,
        "conversation_id": conv.id,
        "used_faq": used_faq,
        "response_time_ms": elapsed,
        "model": model_name,
    }
