import re
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.models import FAQ, Conversation, APIUsageLog
from app.config import settings


_STOP_WORDS = {
    "이", "가", "을", "를", "은", "는", "의", "에", "에서", "로", "으로",
    "와", "과", "도", "만", "들", "이다", "입니다", "합니다", "해주세요",
    "어떻게", "무엇", "어떤", "있는", "없는", "있나요", "없나요", "하나요",
    "알려주세요", "궁금합니다", "궁금해요", "알고싶어요", "방법", "방법이",
    "뭔가요", "뭐예요", "인가요", "인지", "할", "수", "있", "없", "더",
}


def extract_keywords(text_str: str) -> list[str]:
    text_str = re.sub(r"[^\w\s가-힣]", " ", text_str)
    words = text_str.split()
    return [w for w in words if len(w) >= 2 and w not in _STOP_WORDS][:20]


def _jaccard_similarity(q1: str, q2: str) -> float:
    kw1 = set(extract_keywords(q1.lower()))
    kw2 = set(extract_keywords(q2.lower()))
    if not kw1 or not kw2:
        return 0.0
    return len(kw1 & kw2) / len(kw1 | kw2)


def _normalize(s: str) -> str:
    """공백·특수문자를 모두 제거하고 소문자화 (띄어쓰기 차이 무시용)."""
    return re.sub(r"[^\w가-힣]", "", s or "").lower()


def _faq_score(question: str, faq_question: str, faq_keywords: str | None) -> float:
    """FAQ 질문과의 단어 유사도, 그리고 질문/키워드 항목과 공백 무시 완전일치(1.0) 중 최댓값."""
    norm_q = _normalize(question)
    if norm_q:
        candidates = [faq_question] + re.split(r"[,\n]", faq_keywords or "")
        if any(norm_q == _normalize(c) for c in candidates if c.strip()):
            return 1.0
    # 질문에 FAQ에 없는 단어(예: "광교 상권 분석해줘"의 "광교")가 있으면 FAQ 답변이 그 질문을
    # 다루지 못하므로 매칭하지 않는다. 짧은 FAQ("상권 분석해줘")와의 Jaccard가 임계값(0.65)을
    # 넘어 지역명이 붙은 질문까지 고정 답변으로 가로채던 문제 방지.
    q_kw = set(extract_keywords(question.lower()))
    faq_kw = set(extract_keywords(f"{faq_question} {faq_keywords or ''}".lower()))
    if q_kw - faq_kw:
        return 0.0
    return _jaccard_similarity(question, faq_question)


def find_matching_faq(db: Session, question: str, service_type: str = "general") -> FAQ | None:
    keywords = extract_keywords(question)
    if not keywords:
        return None

    search_query = " ".join(keywords[:5])

    try:
        rows = db.execute(
            text("""
                SELECT id, question, keywords,
                       ts_rank(
                           to_tsvector('simple', question || ' ' || COALESCE(keywords, '')),
                           plainto_tsquery('simple', :q)
                       ) AS rank
                FROM faqs
                WHERE is_active = TRUE
                  AND to_tsvector('simple', question || ' ' || COALESCE(keywords, '')) @@ plainto_tsquery('simple', :q)
                ORDER BY rank DESC
                LIMIT 10
            """),
            {"q": search_query},
        ).fetchall()
    except Exception:
        db.rollback()
        rows = []

    if not rows:
        # Fallback: LIKE search (질문/키워드, 공백 무시 비교 포함)
        try:
            kw = keywords[0] if keywords else ""
            rows = db.execute(
                text("""
                    SELECT id, question, keywords FROM faqs
                    WHERE is_active = TRUE
                      AND (question ILIKE :kw
                           OR COALESCE(keywords, '') ILIKE :kw
                           OR REPLACE(COALESCE(keywords, ''), ' ', '') ILIKE :norm)
                    LIMIT 10
                """),
                {"kw": f"%{kw}%", "norm": f"%{_normalize(question)}%"},
            ).fetchall()
        except Exception:
            db.rollback()
            return None

    best_id, best_score = None, 0.0
    for row in rows:
        score = _faq_score(question, row.question, row.keywords)
        if score > best_score:
            best_score = score
            best_id = row.id

    if best_score < settings.FAQ_SIMILARITY_THRESHOLD:
        return None

    faq = db.query(FAQ).filter(FAQ.id == best_id).first()
    if faq:
        faq.hit_count = (faq.hit_count or 0) + 1
        db.commit()
    return faq


def save_as_faq(
    db: Session,
    question: str,
    answer: str,
    category: str | None = None,
    service_type: str = "general",
) -> FAQ:
    keywords = ", ".join(extract_keywords(question))
    faq = FAQ(
        question=question,
        answer=answer,
        keywords=keywords,
        category=category,
        service_type=service_type,
    )
    db.add(faq)
    db.commit()
    db.refresh(faq)
    return faq


def log_conversation(
    db: Session,
    session_id: str,
    question: str,
    answer: str,
    service_type: str,
    used_faq: bool,
    faq_id: int | None = None,
    response_time_ms: int = 0,
    ip_address: str | None = None,
    ai_model: str | None = None,
) -> Conversation:
    conv = Conversation(
        session_id=session_id,
        question=question,
        answer=answer,
        service_type=service_type,
        used_faq=used_faq,
        faq_id=faq_id,
        response_time_ms=response_time_ms,
        ip_address=ip_address,
        ai_model=ai_model,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def log_api_usage(
    db: Session,
    service_type: str,
    total_tokens: int,
    model_used: str,
    used_faq: bool = False,
) -> None:
    log = APIUsageLog(
        service_type=service_type,
        total_tokens=total_tokens,
        model_used=model_used,
        used_faq=used_faq,
    )
    db.add(log)
    db.commit()
