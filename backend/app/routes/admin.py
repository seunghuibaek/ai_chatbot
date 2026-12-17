from datetime import datetime, timedelta, UTC
from typing import Optional
from fastapi import APIRouter, Depends, Request, HTTPException, Header
from sqlalchemy.orm import Session
from sqlalchemy import func, text, desc
from app.database import get_db
from app.schemas import (
    AdminLoginRequest, FAQCreate, FAQUpdate, FAQSaveFromConv,
    AdminUserCreate, AdminPasswordChange, IPCreate,
    EducationContentCreate, EducationContentUpdate, SearchTokenRequest,
    SupportWriteTokenRequest,
)
from app.services import auth_service, faq_service
from app.models import (
    AdminUser, AllowedIP, FAQ, Conversation, Feedback,
    SupportProgram, EducationContent, APIUsageLog,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])


# ── Auth dependency ───────────────────────────────────────────────────────────
def get_current_admin(
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="인증이 필요합니다.")
    payload = auth_service.verify_token(authorization.split(" ")[1])
    if not payload:
        raise HTTPException(status_code=401, detail="유효하지 않은 토큰입니다.")
    user = db.query(AdminUser).filter(AdminUser.username == payload.get("sub")).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="계정이 비활성화되었습니다.")
    return {"user_id": user.id, "username": user.username, "name": user.name}


# ── Login / Logout ────────────────────────────────────────────────────────────
@router.post("/login", summary="관리자 로그인",
             description="아이디·비밀번호로 인증합니다. 5회 실패 시 30분 잠금. 성공 시 Bearer 토큰을 반환합니다.")
async def login(req_body: AdminLoginRequest, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    ok, msg, data = auth_service.authenticate(db, req_body.username, req_body.password, ip)
    if not ok:
        raise HTTPException(status_code=401, detail=msg)
    return {"token": data["token"], "username": data["username"], "name": data.get("name"), "message": msg}


@router.post("/logout", summary="관리자 로그아웃",
             description="현재 세션을 로그아웃합니다. (서버 측 토큰 무효화 없음 — 클라이언트에서 토큰을 삭제해야 합니다.)")
async def logout(admin: dict = Depends(get_current_admin)):
    return {"message": "로그아웃 되었습니다."}


@router.get("/me", summary="현재 로그인 관리자 정보",
            description="토큰에서 user_id·username·name을 반환합니다.")
async def get_me(admin: dict = Depends(get_current_admin)):
    return admin


# ── 외부 사이트 검색 API 토큰 발급 ──────────────────────────────────────────────
@router.post("/search-tokens", summary="외부 사이트용 검색 API 토큰 발급 [관리자]",
             description="/api/search 서버 간(server-to-server) 호출용 Bearer 토큰을 발급합니다. "
                         "Classic ASP 등 Origin/Referer가 자동으로 붙지 않는 환경에서 사용하세요. "
                         "발급된 토큰은 다시 조회할 수 없으니 안전한 곳에 저장하세요.")
async def issue_search_token(body: SearchTokenRequest, admin: dict = Depends(get_current_admin)):
    token = auth_service.create_token(
        {"client": body.client, "scope": "search"},
        timedelta(days=body.expires_days),
    )
    return {"token": token, "client": body.client, "expires_in_days": body.expires_days}


# ── 외부 사이트(ASP) 지원사업 등록용 토큰 발급 ─────────────────────────────────
@router.post("/support-tokens", summary="외부 사이트용 지원사업 등록 API 토큰 발급 [관리자]",
             description="/api/support/register 서버 간(server-to-server) 호출용 Bearer 토큰을 발급합니다. "
                         "Classic ASP에서 공고 등록 시마다 자동 호출하는 용도이므로 만료 없이(장기) 사용하세요. "
                         "발급된 토큰은 다시 조회할 수 없으니 안전한 곳에 저장하세요.")
async def issue_support_write_token(body: SupportWriteTokenRequest, admin: dict = Depends(get_current_admin)):
    token = auth_service.create_token(
        {"client": body.client, "scope": "support_write"},
        timedelta(days=body.expires_days),
    )
    return {"token": token, "client": body.client, "expires_in_days": body.expires_days}


# ── Dashboard ─────────────────────────────────────────────────────────────────
@router.get("/dashboard", summary="대시보드 통계",
            description="오늘 문의수·총 문의수·FAQ 활용률·만족도·주간 추이·서비스 분포·인기 FAQ·최근 대화·오늘 API 사용량을 반환합니다.")
async def dashboard(db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    # DB에는 UTC로 저장되지만(func.now() 서버 기본값) 프런트엔드는 항상 Asia/Seoul(KST)로
    # 날짜를 표시하므로, 날짜 경계를 맞추기 위해 여기서도 KST 기준으로 "오늘"을 계산한다.
    today = (datetime.now(UTC) + timedelta(hours=9)).date()

    today_count = db.execute(text("""
        SELECT COUNT(*) FROM conversations WHERE DATE(created_at + INTERVAL '9 hours') = :d
    """), {"d": today}).scalar() or 0

    total_count = db.query(func.count(Conversation.id)).scalar() or 0

    faq_used = db.query(func.count(Conversation.id)).filter(
        Conversation.used_faq == True
    ).scalar() or 0
    faq_rate = round(faq_used / total_count * 100, 1) if total_count else 0

    total_fb = db.query(func.count(Feedback.id)).scalar() or 0
    likes = db.query(func.count(Feedback.id)).filter(Feedback.feedback_type == "like").scalar() or 0
    satisfaction = round(likes / total_fb * 100, 1) if total_fb else 0

    weekly = db.execute(text("""
        SELECT DATE(created_at + INTERVAL '9 hours') AS day, COUNT(*) AS cnt
        FROM conversations
        WHERE created_at >= NOW() - INTERVAL '7 days'
        GROUP BY day ORDER BY day
    """)).fetchall()

    service_dist = db.execute(text("""
        SELECT service_type, COUNT(*) AS cnt
        FROM conversations GROUP BY service_type ORDER BY cnt DESC
    """)).fetchall()

    popular_faqs = db.query(FAQ).filter(FAQ.is_active == True).order_by(
        desc(FAQ.hit_count)
    ).limit(5).all()

    recent = db.query(Conversation).order_by(desc(Conversation.created_at)).limit(8).all()

    api_today = db.execute(text("""
        SELECT service_type, COUNT(*) AS calls, COALESCE(SUM(total_tokens),0) AS tokens
        FROM api_usage_logs WHERE DATE(created_at + INTERVAL '9 hours')=:d GROUP BY service_type
    """), {"d": today}).fetchall()

    return {
        "today_inquiries": today_count,
        "total_inquiries": total_count,
        "faq_hit_rate": faq_rate,
        "satisfaction_rate": satisfaction,
        "weekly_trend": [{"date": str(r.day), "count": r.cnt} for r in weekly],
        "service_distribution": [{"type": r.service_type, "count": r.cnt} for r in service_dist],
        "popular_faqs": [{"id": f.id, "question": f.question[:60], "hit_count": f.hit_count} for f in popular_faqs],
        "recent_conversations": [
            {
                "id": c.id,
                "question": c.question[:80],
                "service_type": c.service_type,
                "used_faq": c.used_faq,
                "ip_address": c.ip_address,
                "created_at": c.created_at.isoformat(),
            }
            for c in recent
        ],
        "api_today": [{"service": r.service_type, "calls": r.calls, "tokens": r.tokens} for r in api_today],
    }


# ── FAQ CRUD ──────────────────────────────────────────────────────────────────
@router.get("/faqs", summary="FAQ 목록 조회",
            description="페이지네이션·카테고리·키워드 검색을 지원합니다. hit_count 내림차순 정렬.")
async def list_faqs(
    page: int = 1, page_size: int = 20,
    category: str = None, search: str = None,
    db: Session = Depends(get_db), admin: dict = Depends(get_current_admin),
):
    q = db.query(FAQ)
    if category:
        q = q.filter(FAQ.category == category)
    if search:
        q = q.filter(FAQ.question.contains(search))
    total = q.count()
    faqs = q.order_by(desc(FAQ.hit_count)).offset((page - 1) * page_size).limit(page_size).all()
    return {
        "total": total, "page": page, "page_size": page_size,
        "faqs": [
            {
                "id": f.id, "question": f.question, "answer": f.answer,
                "keywords": f.keywords, "category": f.category,
                "service_type": f.service_type, "hit_count": f.hit_count,
                "is_active": f.is_active,
                "created_at": f.created_at.isoformat(),
                "updated_at": f.updated_at.isoformat() if f.updated_at else None,
            }
            for f in faqs
        ],
    }


@router.post("/faqs", summary="FAQ 등록",
             description="새 FAQ를 등록합니다. is_active=true 이면 채팅 질문에 즉시 매칭됩니다.")
async def create_faq(req_body: FAQCreate, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    item = FAQ(
        question=req_body.question, answer=req_body.answer,
        keywords=req_body.keywords or "", category=req_body.category or "",
        service_type=req_body.service_type, is_active=req_body.is_active,
        created_by=admin["user_id"],
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"message": "FAQ가 등록되었습니다.", "id": item.id}


@router.put("/faqs/{faq_id}", summary="FAQ 수정",
            description="FAQ 내용·키워드·카테고리·활성화 여부를 수정합니다.")
async def update_faq(faq_id: int, req_body: FAQUpdate, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    item = db.query(FAQ).filter(FAQ.id == faq_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="FAQ를 찾을 수 없습니다.")
    for k, v in req_body.model_dump(exclude_unset=True).items():
        setattr(item, k, v)
    db.commit()
    return {"message": "FAQ가 수정되었습니다."}


@router.delete("/faqs/{faq_id}", summary="FAQ 삭제",
               description="FAQ를 완전 삭제합니다. 비활성화만 하려면 PUT으로 is_active=false를 전달하세요.")
async def delete_faq(faq_id: int, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    item = db.query(FAQ).filter(FAQ.id == faq_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="FAQ를 찾을 수 없습니다.")
    db.delete(item)
    db.commit()
    return {"message": "FAQ가 삭제되었습니다."}


# ── Save conversation as FAQ ──────────────────────────────────────────────────
@router.post("/conversations/{conv_id}/save-faq", summary="대화를 FAQ로 저장",
             description="선택한 대화의 질문·답변을 FAQ로 등록합니다. 이후 유사 질문 입력 시 API 호출 없이 저장된 답변이 반환됩니다.")
async def save_as_faq(
    conv_id: int, req_body: FAQSaveFromConv,
    db: Session = Depends(get_db), admin: dict = Depends(get_current_admin),
):
    conv = db.query(Conversation).filter(Conversation.id == conv_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="대화를 찾을 수 없습니다.")
    saved = faq_service.save_as_faq(db, conv.question, conv.answer, req_body.category, conv.service_type)
    return {"message": "FAQ로 저장되었습니다.", "faq_id": saved.id}


# ── Conversations ─────────────────────────────────────────────────────────────
@router.get("/conversations", summary="문의 내역 조회",
            description="전체 대화 기록을 페이지네이션으로 반환합니다. service_type·날짜 범위(date_from, date_to)로 필터링 가능합니다.")
async def list_conversations(
    page: int = 1, page_size: int = 20,
    service_type: str = None, date_from: str = None, date_to: str = None,
    db: Session = Depends(get_db), admin: dict = Depends(get_current_admin),
):
    q = db.query(Conversation)
    if service_type:
        q = q.filter(Conversation.service_type == service_type)
    if date_from:
        q = q.filter(Conversation.created_at >= date_from)
    if date_to:
        q = q.filter(Conversation.created_at <= f"{date_to} 23:59:59")
    total = q.count()
    items = q.order_by(desc(Conversation.created_at)).offset((page - 1) * page_size).limit(page_size).all()
    return {
        "total": total, "page": page, "page_size": page_size,
        "conversations": [
            {
                "id": c.id, "session_id": c.session_id[:8] + "...",
                "question": c.question, "answer": c.answer,
                "service_type": c.service_type, "used_faq": c.used_faq,
                "ai_model": c.ai_model,
                "response_time_ms": c.response_time_ms,
                "ip_address": c.ip_address,
                "created_at": c.created_at.isoformat(),
                "feedback": c.feedback.feedback_type if c.feedback else None,
            }
            for c in items
        ],
    }


@router.get("/conversations/export", summary="문의 내역 엑셀 다운로드",
            description="list와 동일한 필터(service_type, date_from, date_to)로 질문·답변 전체를 .xlsx로 내려받습니다.")
async def export_conversations(
    service_type: str = None, date_from: str = None, date_to: str = None,
    db: Session = Depends(get_db), admin: dict = Depends(get_current_admin),
):
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from fastapi.responses import StreamingResponse

    q = db.query(Conversation)
    if service_type:
        q = q.filter(Conversation.service_type == service_type)
    if date_from:
        q = q.filter(Conversation.created_at >= date_from)
    if date_to:
        q = q.filter(Conversation.created_at <= f"{date_to} 23:59:59")
    items = q.order_by(desc(Conversation.created_at)).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "문의 내역"
    headers = ["No", "일시", "서비스", "질문", "답변", "FAQ/AI", "AI 모델", "피드백", "응답시간(ms)", "IP"]
    widths = [6, 18, 12, 50, 80, 8, 20, 10, 12, 16]
    ws.append(headers)
    for col, (cell, w) in enumerate(zip(ws[1], widths), start=1):
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1B5FC5")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[cell.column_letter].width = w
    ws.freeze_panes = "A2"

    fb_label = {"like": "좋아요", "dislike": "아쉬워요"}
    for i, c in enumerate(items, start=1):
        ws.append([
            i,
            (c.created_at + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M:%S") if c.created_at else "",
            c.service_type,
            c.question,
            c.answer,
            "FAQ" if c.used_faq else "AI",
            c.ai_model or "",
            fb_label.get(c.feedback.feedback_type, "") if c.feedback else "",
            c.response_time_ms or "",
            c.ip_address or "",
        ])
    for row in ws.iter_rows(min_row=2):
        for cell in (row[3], row[4]):
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"conversations_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Statistics ────────────────────────────────────────────────────────────────
@router.get("/statistics", summary="통계 조회",
            description="period=week|month|year 로 기간을 선택합니다. 추이·서비스 분포·피드백·인기 FAQ·API 사용량을 반환합니다.")
async def statistics(
    period: str = "week",
    db: Session = Depends(get_db), admin: dict = Depends(get_current_admin),
):
    interval_map = {"week": "7 days", "month": "30 days", "year": "365 days"}
    fmt_map = {"week": "YYYY-MM-DD", "month": "YYYY-MM-DD", "year": "YYYY-MM"}
    interval = interval_map.get(period, "7 days")
    fmt = fmt_map.get(period, "YYYY-MM-DD")

    trend = db.execute(text(f"""
        SELECT TO_CHAR(created_at + INTERVAL '9 hours', '{fmt}') AS period,
               COUNT(*) AS total,
               SUM(CASE WHEN used_faq THEN 1 ELSE 0 END) AS faq_count
        FROM conversations
        WHERE created_at >= NOW() - INTERVAL '{interval}'
        GROUP BY period ORDER BY period
    """)).fetchall()

    service_dist = db.execute(text("""
        SELECT service_type, COUNT(*) AS cnt FROM conversations GROUP BY service_type ORDER BY cnt DESC
    """)).fetchall()

    fb_stats = db.execute(text("""
        SELECT feedback_type, COUNT(*) AS cnt FROM feedback GROUP BY feedback_type
    """)).fetchall()

    top_faqs = db.query(FAQ).filter(FAQ.is_active == True).order_by(desc(FAQ.hit_count)).limit(10).all()

    api_stats = db.execute(text(f"""
        SELECT service_type,
               COUNT(*) AS calls,
               COALESCE(SUM(total_tokens),0) AS total_tokens,
               COALESCE(AVG(total_tokens),0) AS avg_tokens
        FROM api_usage_logs
        WHERE created_at >= NOW() - INTERVAL '{interval}'
        GROUP BY service_type
    """)).fetchall()

    top_ips = db.execute(text(f"""
        SELECT ip_address, COUNT(*) AS cnt
        FROM conversations
        WHERE created_at >= NOW() - INTERVAL '{interval}' AND ip_address IS NOT NULL
        GROUP BY ip_address ORDER BY cnt DESC LIMIT 10
    """)).fetchall()
    unique_ip_count = db.execute(text(f"""
        SELECT COUNT(DISTINCT ip_address) AS cnt
        FROM conversations
        WHERE created_at >= NOW() - INTERVAL '{interval}' AND ip_address IS NOT NULL
    """)).scalar() or 0

    # 일별(30일) / 월별(12개월) / 연별(5년) 토큰·사용자 수 — 기간 선택과 무관
    usage = {}
    for key, ufmt, uinterval in (
        ("daily", "YYYY-MM-DD", "30 days"),
        ("monthly", "YYYY-MM", "12 months"),
        ("yearly", "YYYY", "5 years"),
    ):
        token_rows = db.execute(text(f"""
            SELECT TO_CHAR(created_at + INTERVAL '9 hours', '{ufmt}') AS period,
                   COALESCE(SUM(total_tokens),0) AS tokens, COUNT(*) AS calls
            FROM api_usage_logs
            WHERE created_at >= NOW() - INTERVAL '{uinterval}'
            GROUP BY period
        """)).fetchall()
        user_rows = db.execute(text(f"""
            SELECT TO_CHAR(created_at + INTERVAL '9 hours', '{ufmt}') AS period,
                   COUNT(*) AS users
            FROM conversations
            WHERE created_at >= NOW() - INTERVAL '{uinterval}'
            GROUP BY period
        """)).fetchall()
        merged = {r.period: {"period": r.period, "tokens": int(r.tokens), "calls": r.calls, "users": 0}
                  for r in token_rows}
        for r in user_rows:
            merged.setdefault(r.period, {"period": r.period, "tokens": 0, "calls": 0, "users": 0})["users"] = r.users
        usage[key] = [merged[p] for p in sorted(merged)]

    return {
        "usage": usage,
        "trend": [{"period": r.period, "total": r.total, "faq_count": r.faq_count or 0} for r in trend],
        "service_distribution": [{"type": r.service_type, "count": r.cnt} for r in service_dist],
        "feedback": {r.feedback_type: r.cnt for r in fb_stats},
        "top_faqs": [{"question": f.question[:70], "hit_count": f.hit_count} for f in top_faqs],
        "api_stats": [
            {"service": r.service_type, "calls": r.calls,
             "total_tokens": int(r.total_tokens), "avg_tokens": round(float(r.avg_tokens), 0)}
            for r in api_stats
        ],
        "unique_ip_count": unique_ip_count,
        "top_ips": [{"ip": r.ip_address, "count": r.cnt} for r in top_ips],
    }


@router.get("/statistics/usage", summary="기간 지정 토큰·질문 수 조회",
            description="start_date~end_date(YYYY-MM-DD, KST 기준, 양끝 포함)의 토큰 사용량·호출 수·질문 수를 unit=day|month 단위로 반환합니다.")
async def statistics_usage(
    start_date: str, end_date: str, unit: str = "day",
    db: Session = Depends(get_db), admin: dict = Depends(get_current_admin),
):
    try:
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="날짜 형식은 YYYY-MM-DD 입니다.")
    if start > end:
        raise HTTPException(status_code=400, detail="시작일이 종료일보다 늦을 수 없습니다.")
    if (end - start).days > 366 * 5:
        raise HTTPException(status_code=400, detail="조회 기간은 최대 5년입니다.")
    # DB는 UTC 저장 → KST(+9h) 날짜 경계를 UTC로 환산해 비교
    s = start - timedelta(hours=9)
    e = end + timedelta(days=1) - timedelta(hours=9)
    return _usage_rows(db, "YYYY-MM" if unit == "month" else "YYYY-MM-DD", s, e)


def _usage_rows(db: Session, ufmt: str, start_utc: datetime, end_utc: datetime) -> dict:
    """UTC 구간 [start_utc, end_utc)의 토큰·호출·질문 수를 KST 기준 ufmt 단위로 집계."""
    params = {"s": start_utc, "e": end_utc}
    token_rows = db.execute(text(f"""
        SELECT TO_CHAR(created_at + INTERVAL '9 hours', '{ufmt}') AS period,
               COALESCE(SUM(total_tokens),0) AS tokens, COUNT(*) AS calls
        FROM api_usage_logs
        WHERE created_at >= :s AND created_at < :e
        GROUP BY period
    """), params).fetchall()
    user_rows = db.execute(text(f"""
        SELECT TO_CHAR(created_at + INTERVAL '9 hours', '{ufmt}') AS period, COUNT(*) AS users
        FROM conversations
        WHERE created_at >= :s AND created_at < :e
        GROUP BY period
    """), params).fetchall()

    merged = {r.period: {"period": r.period, "tokens": int(r.tokens), "calls": r.calls, "users": 0}
              for r in token_rows}
    for r in user_rows:
        merged.setdefault(r.period, {"period": r.period, "tokens": 0, "calls": 0, "users": 0})["users"] = r.users
    rows = [merged[p] for p in sorted(merged)]
    return {
        "rows": rows,
        "total": {
            "tokens": sum(r["tokens"] for r in rows),
            "calls": sum(r["calls"] for r in rows),
            "users": sum(r["users"] for r in rows),
        },
    }


@router.get("/statistics/usage/export", summary="토큰·질문 수 엑셀 다운로드",
            description="tab=daily(최근 30일)|monthly(최근 12개월)|yearly(최근 5년)|custom(start_date~end_date, unit=day|month)을 .xlsx로 내려받습니다. 화면 표와 동일한 집계입니다.")
async def export_statistics_usage(
    tab: str = "daily", start_date: str = None, end_date: str = None, unit: str = "day",
    db: Session = Depends(get_db), admin: dict = Depends(get_current_admin),
):
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from fastapi.responses import StreamingResponse

    if tab == "custom":
        result = await statistics_usage(start_date or "", end_date or "", unit, db, admin)
        period_label = "월" if unit == "month" else "일자"
    else:
        cfg = {
            "daily": ("YYYY-MM-DD", "일자", timedelta(days=30)),
            "monthly": ("YYYY-MM", "월", timedelta(days=365)),
            "yearly": ("YYYY", "연도", timedelta(days=365 * 5)),
        }.get(tab)
        if not cfg:
            raise HTTPException(status_code=400, detail="tab은 daily|monthly|yearly|custom 중 하나여야 합니다.")
        ufmt, period_label, delta = cfg
        now = datetime.now(UTC).replace(tzinfo=None)
        result = _usage_rows(db, ufmt, now - delta, now + timedelta(days=1))

    wb = Workbook()
    ws = wb.active
    ws.title = "토큰·질문 수"
    headers = [period_label, "토큰", "호출 수", "질문 수"]
    ws.append(headers)
    for cell, w in zip(ws[1], [14, 16, 12, 12]):
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1B5FC5")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[cell.column_letter].width = w
    ws.freeze_panes = "A2"
    for r in result["rows"]:
        ws.append([r["period"], r["tokens"], r["calls"], r["users"]])
    t = result["total"]
    ws.append(["합계", t["tokens"], t["calls"], t["users"]])
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)
    for row in ws.iter_rows(min_row=2, min_col=2):
        for cell in row:
            cell.number_format = "#,##0"

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"usage_{tab}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Admin Users ───────────────────────────────────────────────────────────────
@router.get("/users", summary="관리자 계정 목록",
            description="전체 관리자 계정의 ID·이름·활성화 여부·잠금 여부·최근 로그인을 반환합니다.")
async def list_users(db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    users = db.query(AdminUser).all()
    return {"users": [
        {
            "id": u.id, "username": u.username, "name": u.name,
            "is_active": u.is_active, "is_locked": u.is_locked,
            "last_login": u.last_login.isoformat() if u.last_login else None,
            "created_at": u.created_at.isoformat(),
        }
        for u in users
    ]}


@router.post("/users", summary="관리자 계정 생성",
             description="새 관리자 계정을 추가합니다. 아이디 중복 시 400 오류를 반환합니다.")
async def create_user(req_body: AdminUserCreate, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    if db.query(AdminUser).filter(AdminUser.username == req_body.username).first():
        raise HTTPException(status_code=400, detail="이미 존재하는 아이디입니다.")
    user = AdminUser(
        username=req_body.username,
        password_hash=auth_service.hash_password(req_body.password),
        name=req_body.name,
    )
    db.add(user)
    db.commit()
    return {"message": "관리자 계정이 생성되었습니다."}


@router.post("/users/{user_id}/unlock", summary="계정 잠금 해제",
             description="로그인 5회 실패로 잠긴 계정의 is_locked를 false로 초기화합니다.")
async def unlock_user(user_id: int, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    user = db.query(AdminUser).filter(AdminUser.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.")
    user.is_locked = False
    user.failed_attempts = 0
    db.commit()
    return {"message": "계정 잠금이 해제되었습니다."}


@router.put("/users/{user_id}/toggle-active", summary="계정 활성화/비활성화 전환",
            description="is_active 상태를 토글합니다. 자기 자신의 계정은 비활성화할 수 없습니다.")
async def toggle_active(user_id: int, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    if user_id == admin["user_id"]:
        raise HTTPException(status_code=400, detail="자기 계정은 비활성화할 수 없습니다.")
    user = db.query(AdminUser).filter(AdminUser.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.")
    user.is_active = not user.is_active
    db.commit()
    return {"message": f"계정이 {'활성화' if user.is_active else '비활성화'}되었습니다.", "is_active": user.is_active}


@router.post("/users/change-password", summary="비밀번호 변경",
             description="현재 비밀번호를 확인 후 새 비밀번호로 변경합니다. 본인 계정만 변경 가능합니다.")
async def change_password(req_body: AdminPasswordChange, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    user = db.query(AdminUser).filter(AdminUser.id == admin["user_id"]).first()
    if not auth_service.verify_password(req_body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="현재 비밀번호가 올바르지 않습니다.")
    user.password_hash = auth_service.hash_password(req_body.new_password)
    db.commit()
    return {"message": "비밀번호가 변경되었습니다."}


# ── IP Management ─────────────────────────────────────────────────────────────
@router.get("/ips", summary="허용 IP 목록",
            description="관리자 접속 허용 IP 화이트리스트를 반환합니다. ADMIN_IP_RESTRICTION=true 일 때 적용됩니다.")
async def list_ips(db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    ips = db.query(AllowedIP).all()
    return {"ips": [
        {"id": ip.id, "ip_address": ip.ip_address, "description": ip.description,
         "is_active": ip.is_active, "created_at": ip.created_at.isoformat()}
        for ip in ips
    ]}


@router.post("/ips", summary="허용 IP 등록",
             description="관리자 접속 허용 IP를 추가합니다. 중복 IP 등록 시 400 오류를 반환합니다.")
async def add_ip(req_body: IPCreate, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    if db.query(AllowedIP).filter(AllowedIP.ip_address == req_body.ip_address).first():
        raise HTTPException(status_code=400, detail="이미 등록된 IP입니다.")
    ip = AllowedIP(ip_address=req_body.ip_address, description=req_body.description)
    db.add(ip)
    db.commit()
    return {"message": "IP가 등록되었습니다."}


@router.delete("/ips/{ip_id}", summary="허용 IP 삭제",
               description="허용 IP를 목록에서 제거합니다.")
async def delete_ip(ip_id: int, db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    ip = db.query(AllowedIP).filter(AllowedIP.id == ip_id).first()
    if not ip:
        raise HTTPException(status_code=404, detail="IP를 찾을 수 없습니다.")
    db.delete(ip)
    db.commit()
    return {"message": "IP가 삭제되었습니다."}


# ── Support Programs (admin CRUD) ─────────────────────────────────────────────
@router.get("/support-programs", summary="지원사업 전체 목록 조회 [관리자]",
            description="비활성화 항목 포함 전체 지원사업을 등록일 내림차순으로 반환합니다. 공개 API(/api/support/programs)와 달리 모든 필드를 포함합니다.")
async def list_support_programs(db: Session = Depends(get_db), admin: dict = Depends(get_current_admin)):
    programs = db.query(SupportProgram).order_by(desc(SupportProgram.created_at)).all()
    return {"programs": [
        {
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
            "application_method": getattr(p, "application_method", None),
            "apply_url": p.apply_url,
            "attach_url": p.attach_url,
            "contact_info": p.contact_info,
            "project_executor": p.project_executor,
            "source_url": p.source_url,
            "is_active": p.is_active,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p in programs
    ]}


# ── Education Contents (admin CRUD) ───────────────────────────────────────────
def _edu_dict(c: EducationContent) -> dict:
    return {
        "id": c.id, "title": c.title, "category": c.category,
        "content_type": c.content_type, "description": c.description,
        "content_url": c.content_url, "thumbnail_url": c.thumbnail_url,
        "duration_minutes": c.duration_minutes, "instructor": c.instructor,
        "is_active": c.is_active, "view_count": c.view_count,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


@router.get("/education", summary="교육 콘텐츠 목록 조회 [관리자]",
            description="비활성화 포함 전체 교육 콘텐츠를 반환합니다. 페이지네이션·카테고리·제목 검색을 지원합니다.")
async def list_education(
    page: int = 1, page_size: int = 20,
    category: str = None, search: str = None,
    db: Session = Depends(get_db), admin: dict = Depends(get_current_admin),
):
    q = db.query(EducationContent)
    if category:
        q = q.filter(EducationContent.category == category)
    if search:
        q = q.filter(EducationContent.title.contains(search))
    total = q.count()
    items = q.order_by(desc(EducationContent.created_at)).offset((page - 1) * page_size).limit(page_size).all()
    return {"total": total, "page": page, "page_size": page_size, "contents": [_edu_dict(c) for c in items]}


@router.post("/education", summary="교육 콘텐츠 등록",
             description="새 교육 콘텐츠를 등록합니다. content_url에 유튜브·외부 링크를 입력합니다.")
async def create_education(
    req_body: EducationContentCreate,
    db: Session = Depends(get_db), admin: dict = Depends(get_current_admin),
):
    item = EducationContent(**req_body.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"message": "콘텐츠가 등록되었습니다.", "id": item.id}


@router.put("/education/{content_id}", summary="교육 콘텐츠 수정",
            description="교육 콘텐츠 필드를 부분 수정합니다. 전달된 필드만 업데이트됩니다.")
async def update_education(
    content_id: int, req_body: EducationContentUpdate,
    db: Session = Depends(get_db), admin: dict = Depends(get_current_admin),
):
    item = db.query(EducationContent).filter(EducationContent.id == content_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="콘텐츠를 찾을 수 없습니다.")
    for k, v in req_body.model_dump(exclude_unset=True).items():
        setattr(item, k, v)
    db.commit()
    return {"message": "콘텐츠가 수정되었습니다."}


@router.delete("/education/{content_id}", summary="교육 콘텐츠 삭제",
               description="교육 콘텐츠를 완전 삭제합니다. 비활성화만 하려면 PUT으로 is_active=false를 전달하세요.")
async def delete_education(
    content_id: int,
    db: Session = Depends(get_db), admin: dict = Depends(get_current_admin),
):
    item = db.query(EducationContent).filter(EducationContent.id == content_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="콘텐츠를 찾을 수 없습니다.")
    db.delete(item)
    db.commit()
    return {"message": "콘텐츠가 삭제되었습니다."}
