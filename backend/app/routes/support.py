import time
import asyncio
import logging
from fastapi import APIRouter, BackgroundTasks, Depends, Request, HTTPException
from sqlalchemy import or_
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.config import settings
from app.database import get_db, SessionLocal
from app.schemas import SupportRequest, ExternalNoticeRequest, ExternalNoticeDeleteRequest
from app.services import gemini_service, faq_service
from app.services.sbiz24_scraper import scrape_program_url
from app.services.generic_scraper import scrape_page
from app.models import SupportProgram, AdminUser
from app.services import auth_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/support", tags=["support"])

_bearer = HTTPBearer(auto_error=True)

def _get_admin(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: Session = Depends(get_db),
):
    payload = auth_service.verify_token(credentials.credentials)
    if not payload:
        raise HTTPException(status_code=401, detail="유효하지 않은 토큰입니다.")
    user = db.query(AdminUser).filter(AdminUser.username == payload.get("sub")).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="계정이 비활성화되었습니다.")
    return user


def _require_support_write(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: Session = Depends(get_db),
):
    """관리자 로그인 토큰 또는 /api/admin/support-tokens로 발급한 support_write 스코프
    토큰 중 하나면 통과. Classic ASP 등 서버 간 자동 호출은 장기 유효한 스코프 토큰을 사용한다."""
    payload = auth_service.verify_token(credentials.credentials)
    if not payload:
        raise HTTPException(status_code=401, detail="유효하지 않은 토큰입니다.")
    if payload.get("scope") == "support_write":
        return {"client": payload.get("client")}
    user = db.query(AdminUser).filter(AdminUser.username == payload.get("sub")).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="계정이 비활성화되었습니다.")
    return {"user_id": user.id, "username": user.username}


class ScrapeUrlRequest(BaseModel):
    url: str

class SupportProgramUpdate(BaseModel):
    title: str | None = None
    organization: str | None = None
    category: str | None = None
    industry_type: str | None = None
    target_type: str | None = None
    description: str | None = None
    support_amount: str | None = None
    application_period: str | None = None
    application_method: str | None = None
    apply_url: str | None = None
    attach_url: str | None = None
    contact_info: str | None = None
    project_executor: str | None = None
    is_active: bool | None = None


@router.post("/recommend", summary="지원사업 AI 추천",
             description="업종·업태·소재지·필요사항을 입력하면 DB에 등록된 지원사업 중 적합한 것을 Gemini가 추천합니다.")
async def recommend_support(req_body: SupportRequest, request: Request, db: Session = Depends(get_db)):
    start = time.time()
    ip = request.client.host if request.client else "unknown"

    programs = db.query(SupportProgram).filter(SupportProgram.is_active == True).all()
    programs_text = "\n".join([
        f"- {p.title} ({p.organization}, {p.category}): {p.description or ''}"
        f" | 지원금액: {p.support_amount or '미정'} | 신청기간: {p.application_period or '상시'}"
        f" | URL: {p.apply_url or '-'}"
        for p in programs[:30]
    ])

    business_info = {
        "business_type": req_body.business_type,
        "business_category": req_body.business_category,
        "location": req_body.location,
        "needs": req_body.needs,
        "programs": programs_text or "현재 등록된 지원사업이 없습니다.",
    }

    answer, tokens = gemini_service.recommend_support(business_info)
    elapsed = int((time.time() - start) * 1000)

    question_summary = (
        f"업종: {req_body.business_type}, 업태: {req_body.business_category}, "
        f"소재지: {req_body.location}, 필요사항: {req_body.needs}"
    )
    conv = faq_service.log_conversation(
        db, req_body.session_id, question_summary, answer,
        "support", False, None, elapsed, ip,
    )

    if tokens > 0:
        faq_service.log_api_usage(db, "support", tokens, settings.GEMINI_MODEL)

    return {"answer": answer, "conversation_id": conv.id, "response_time_ms": elapsed}

@router.get("/programs", summary="지원사업 목록 조회 (공개)",
            description="활성화(is_active=true)된 지원사업 목록을 반환합니다. 인증 불필요, 사용자 페이지에서 사용합니다.")
async def get_programs(db: Session = Depends(get_db)):
    programs = db.query(SupportProgram).filter(SupportProgram.is_active == True).all()
    return {"programs": [
        {
            "id": p.id,
            "pbanc_sn": p.pbanc_sn,
            "title": p.title,
            "organization": p.organization,
            "category": p.category,
            "description": p.description,
            "support_amount": p.support_amount,
            "application_period": p.application_period,
            "apply_url": p.apply_url,
            "attach_url": p.attach_url,
            "contact_info": p.contact_info,
            "project_executor": p.project_executor,
            "source_url": p.source_url,
        }
        for p in programs
    ]}

@router.post("/scrape-url", summary="sbiz24 URL 스크래핑 등록 [관리자]",
             description="sbiz24.kr 공고 URL(PBLN_... 포함)을 입력하면 Playwright로 API 인터셉트 후 상세 정보를 DB에 저장합니다. "
                         "동일 pbanc_sn이 존재하면 업데이트, 없으면 신규 생성합니다. 첨부파일은 '파일명|URL' 형식으로 저장됩니다.")
async def scrape_url(body: ScrapeUrlRequest, admin=Depends(_get_admin), db: Session = Depends(get_db)):
    try:
        data = await asyncio.to_thread(scrape_program_url, body.url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"스크래핑 실패: {e}")

    existing = db.query(SupportProgram).filter(SupportProgram.pbanc_sn == data["pbanc_sn"]).first()
    if existing:
        for k, v in data.items():
            setattr(existing, k, v)
        db.commit()
        db.refresh(existing)
        return {"status": "updated", "program": _program_dict(existing)}

    program = SupportProgram(**data, is_active=True)
    db.add(program)
    db.commit()
    db.refresh(program)
    return {"status": "created", "program": _program_dict(program)}


@router.post("/scrape-page", summary="임의 URL 스크래핑 등록 [관리자]",
             description="사이트 제한 없이 임의의 공고 상세 페이지 URL을 입력하면 "
                         "Gemini가 제목·신청 기간을 추출하여 DB에 저장합니다. "
                         "동일 apply_url이 이미 존재하면 제목·기간을 업데이트합니다.")
async def scrape_page_url(body: ScrapeUrlRequest, admin=Depends(_get_admin), db: Session = Depends(get_db)):
    is_sbiz24 = "sbiz24.kr" in body.url
    try:
        if is_sbiz24:
            data = await asyncio.to_thread(scrape_program_url, body.url)
        else:
            data = await asyncio.to_thread(scrape_page, body.url)
    except ValueError as e:
        partial = _save_partial(db, body.url, str(e))
        if partial:
            return {"status": "partial", "program": _program_dict(partial), "detail": str(e)}
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        partial = _save_partial(db, body.url, str(e))
        if partial:
            return {"status": "partial", "program": _program_dict(partial), "detail": str(e)}
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"스크래핑 실패: {e}")

    # apply_url은 항상 ASP/호출자가 보낸 body.url 그대로 유지한다. sbiz24 스크래퍼는
    # data["apply_url"]에 페이지에서 추출한 "실제 신청 사이트" URL(예: bizAplySiteUrlAddr)을
    # 담아 반환할 수 있는데, 이를 그대로 쓰면 매칭 키와 응답값이 원래 보낸 URL과 달라져
    # ASP가 이후 동일 URL로 업데이트/삭제를 호출해도 매칭되지 않는 문제가 생긴다.
    existing = db.query(SupportProgram).filter(
        or_(SupportProgram.apply_url == body.url,
            SupportProgram.source_url == body.url)
    ).first()

    _UPDATABLE = ("title", "application_period", "application_method", "description",
                  "organization", "category", "industry_type", "target_type",
                  "support_amount", "attach_url", "contact_info", "project_executor")
    if existing:
        for field in _UPDATABLE:
            val = data.get(field)
            if val:
                setattr(existing, field, val)
        db.commit()
        db.refresh(existing)
        return {"status": "updated", "program": _program_dict(existing)}

    program = SupportProgram(
        **{f: data.get(f) or None for f in _UPDATABLE},
        apply_url=body.url,
        source_url=body.url,
        pbanc_sn=data.get("pbanc_sn") or None,
        is_active=True,
    )
    db.add(program)
    db.commit()
    db.refresh(program)
    return {"status": "created", "program": _program_dict(program)}


_ENRICH_FIELDS = (
    "description", "support_amount", "application_method",
    "category", "industry_type", "target_type",
    "attach_url", "contact_info", "project_executor",
)


def _scrape_enrichment(url: str) -> dict:
    """newsLink를 스크래핑해 보강 가능한 정보를 best-effort로 반환한다.
    실패해도 ASP가 보낸 기본 데이터 저장에는 영향을 주지 않도록 예외를 삼킨다."""
    try:
        if "sbiz24.kr" in url:
            return scrape_program_url(url)
        return scrape_page(url)
    except Exception as e:
        logger.warning(f"register 보강 스크래핑 실패 ({url}): {e}")
        return {}


def _enrich_program_background(program_id: int, url: str) -> None:
    """백그라운드에서 newsLink를 스크래핑하여 비어 있는 필드만 채운다.
    ASP 요청에 대한 응답이 이미 나간 뒤 실행되므로 별도 DB 세션을 새로 연다."""
    scraped = _scrape_enrichment(url)
    if not scraped:
        return

    db = SessionLocal()
    try:
        program = db.query(SupportProgram).filter(SupportProgram.id == program_id).first()
        if not program:
            return
        if not program.application_period and scraped.get("application_period"):
            program.application_period = scraped["application_period"]
        if not program.organization and scraped.get("organization"):
            program.organization = scraped["organization"]
        if not program.pbanc_sn and scraped.get("pbanc_sn"):
            program.pbanc_sn = scraped["pbanc_sn"]
        for field in _ENRICH_FIELDS:
            val = scraped.get(field)
            if val and not getattr(program, field):
                setattr(program, field, val)
        db.commit()
    finally:
        db.close()


@router.post("/register", summary="ASP 공고 데이터 등록/수정 [토큰]",
             description="Classic ASP 등에서 공고 상세 데이터(subject·sDate·eDate·newsName·newsLink)를 "
                         "전달하면 즉시 저장 후 응답합니다. 응답을 보낸 뒤 백그라운드에서 newsLink를 "
                         "스크래핑하여 본문 설명 등 추가로 확보 가능한 정보가 있으면 채워 넣습니다 "
                         "(ASP가 보낸 값 및 이미 저장된 값이 항상 우선, 빈 필드만 채움). "
                         "동일 newsLink(URL)가 이미 존재하면 업데이트, 없으면 신규 등록합니다. "
                         "ASP는 응답 본문을 파싱할 필요 없이 데이터만 전송하면 됩니다.")
async def register_external_notice(
    body: ExternalNoticeRequest,
    background_tasks: BackgroundTasks,
    caller=Depends(_require_support_write),
    db: Session = Depends(get_db),
):
    if body.sDate and body.eDate:
        period = f"{body.sDate} ~ {body.eDate}"
    else:
        period = body.sDate or body.eDate or None

    existing = db.query(SupportProgram).filter(SupportProgram.apply_url == body.newsLink).first()
    if existing:
        existing.title = body.subject
        if period:
            existing.application_period = period
        if body.newsName:
            existing.organization = body.newsName
        db.commit()
        db.refresh(existing)
        background_tasks.add_task(_enrich_program_background, existing.id, body.newsLink)
        return {"status": "updated", "program": _program_dict(existing)}

    program = SupportProgram(
        title=body.subject,
        organization=body.newsName or None,
        application_period=period,
        apply_url=body.newsLink,
        source_url=body.newsLink,
        is_active=True,
    )
    db.add(program)
    db.commit()
    db.refresh(program)
    background_tasks.add_task(_enrich_program_background, program.id, body.newsLink)
    return {"status": "created", "program": _program_dict(program)}


@router.post("/delete", summary="ASP 공고 삭제 [토큰]",
             description="Classic ASP 등에서 공고를 삭제할 때 newsLink(URL)를 전달하면 동일 apply_url을 "
                         "가진 지원사업을 DB에서 삭제합니다. 존재하지 않아도 오류 없이 처리됩니다("
                         "이미 삭제된 경우와 동일하게 취급). ASP는 응답 본문을 파싱할 필요 없이 "
                         "newsLink만 전송하면 됩니다.")
async def delete_external_notice(
    body: ExternalNoticeDeleteRequest,
    caller=Depends(_require_support_write),
    db: Session = Depends(get_db),
):
    program = db.query(SupportProgram).filter(SupportProgram.apply_url == body.newsLink).first()
    if not program:
        return {"status": "not_found"}
    db.delete(program)
    db.commit()
    return {"status": "deleted"}


@router.put("/programs/{program_id}", summary="지원사업 수정 [관리자]",
            description="지원사업 필드를 부분 수정합니다. 전달된 필드만 업데이트되며 누락된 필드는 유지됩니다.")
async def update_program(program_id: int, body: SupportProgramUpdate, admin=Depends(_get_admin), db: Session = Depends(get_db)):
    program = db.query(SupportProgram).filter(SupportProgram.id == program_id).first()
    if not program:
        raise HTTPException(status_code=404, detail="지원사업을 찾을 수 없습니다.")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(program, k, v)
    db.commit()
    db.refresh(program)
    return {"status": "updated", "program": _program_dict(program)}


@router.delete("/programs/{program_id}", summary="지원사업 삭제 [관리자]",
               description="지원사업을 DB에서 완전히 삭제합니다. 비활성화만 하려면 PUT으로 is_active=false를 전달하세요.")
async def delete_program(program_id: int, admin=Depends(_get_admin), db: Session = Depends(get_db)):
    program = db.query(SupportProgram).filter(SupportProgram.id == program_id).first()
    if not program:
        raise HTTPException(status_code=404, detail="지원사업을 찾을 수 없습니다.")
    db.delete(program)
    db.commit()
    return {"status": "deleted"}


def _program_dict(p: SupportProgram) -> dict:
    return {
        "id": p.id,
        "pbanc_sn": p.pbanc_sn,
        "title": p.title,
        "organization": p.organization,
        "category": p.category,
        "industry_type": p.industry_type,
        "target_type": p.target_type,
        "description": p.description,
        "support_amount": p.support_amount,
        "application_period": p.application_period,
        "application_method": p.application_method,
        "apply_url": p.apply_url,
        "attach_url": p.attach_url,
        "contact_info": p.contact_info,
        "project_executor": p.project_executor,
        "source_url": p.source_url,
        "is_active": p.is_active,
    }


def _save_partial(db: Session, url: str, error: str) -> SupportProgram | None:
    """스크래핑 실패 시 URL만 저장. 같은 URL이 이미 DB에 있으면 None 반환."""
    existing = db.query(SupportProgram).filter(
        or_(SupportProgram.apply_url == url, SupportProgram.source_url == url)
    ).first()
    if existing:
        return None
    program = SupportProgram(
        title="[수동 입력 필요]",
        source_url=url,
        apply_url=url,
        description=f"자동 추출 실패: {error}",
        is_active=False,
    )
    db.add(program)
    db.commit()
    db.refresh(program)
    return program
