import html
import re
from datetime import date
from sqlalchemy.orm import Session
from app.models import SupportProgram
from app.services.gemini_service import _PROGRAM_CONTEXT_RE

# DB 최소 확보 건수 — 이 이상이면 AI 웹검색 없이 DB 결과만 출력한다.
MIN_DB_RESULTS = 7

_DATE_RE = r"(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})"
_PERIOD_RE = re.compile(rf"{_DATE_RE}\s*~\s*{_DATE_RE}")


def is_program_query(query: str) -> bool:
    """지원사업·공고 관련 질문인지 판별한다 (gemini_service의 검증된 패턴 재사용)."""
    return bool(_PROGRAM_CONTEXT_RE.search(query or ""))


def _parse_period(period: str | None) -> tuple[date, date] | None:
    """'YYYY-MM-DD ~ YYYY-MM-DD' 형식(구분자 -/./ 혼용 허용)만 파싱한다.
    '상시모집'처럼 날짜가 없거나 형식이 다른 경우 None을 반환해 필터링에서 제외한다."""
    if not period:
        return None
    m = _PERIOD_RE.search(period)
    if not m:
        return None
    try:
        y1, mo1, d1, y2, mo2, d2 = (int(g) for g in m.groups())
        return date(y1, mo1, d1), date(y2, mo2, d2)
    except ValueError:
        return None


def find_active_programs(db: Session, today: date | None = None) -> list[SupportProgram]:
    """오늘 날짜가 신청 기간(시작일~종료일) 내에 있는 활성 지원사업 공고만 마감 임박순으로 반환한다."""
    today = today or date.today()
    programs = db.query(SupportProgram).filter(SupportProgram.is_active == True).all()

    active = []
    for p in programs:
        parsed = _parse_period(p.application_period)
        if not parsed:
            continue
        start, end = parsed
        if start <= today <= end:
            active.append((end, p))

    active.sort(key=lambda t: t[0])
    return [p for _, p in active]


# 주제어가 아닌 일반어(지원사업 공고 질문에 흔히 쓰이는 표현·지역·대상). 제거하고 남은 단어만 주제어로 본다.
_GENERIC_RE = re.compile(
    r"지원\s*사업|지원\s*금|지원\s*대상|지원|사업(?!자|장|체|비|화)|공고|모집|신청|마감|접수|"
    r"가능\s*한|가능|수\s*있는|받을|받는|해당\s*되는|해당|되는|"
    r"알려\s*줘|알려\s*주세요|알려|보여\s*줘|찾아\s*줘|있어요?|있나요?|있는지|뭐가|뭐|어떤|"
    r"현재|지금|요즘|최근|올해|진행\s*중|진행|중인|목록|리스트|정보|관련|대한|대해|전체|모두|좀|"
    r"소상공인|전통시장|골목형\s*상점가|상점가|"
    r"\d{4}\s*년?|\d{1,2}\s*월"
)
_PREDICATE_END_RE = re.compile(r"(한|는|할|된|될|던|을\s*수)$")
_PARTICLE_RE =re.compile(r"(에서|으로|에게|에|로|은|는|이|가|을|를|의|도|만|과|와)$")


def extract_topic_keywords(query: str | None) -> list[str]:
    """질문에서 일반어를 제거하고 남은 주제어(예: '간판 지원사업 알려줘' → ['간판'])를 반환한다."""
    rest = _GENERIC_RE.sub(" ", query or "")
    tokens = re.findall(r"[0-9A-Za-z가-힣]+", rest)
    # '~한/~는/~할/~된' 등 서술어 형태(예: 필요한, 받을)는 주제어가 아니므로 제외한다.
    return [t.lower() for t in tokens if len(t) >= 2 and not (len(t) >= 3 and _PREDICATE_END_RE.search(t))]


def _program_haystack(p: SupportProgram) -> str:
    parts = [p.title, p.target_type, p.support_amount, p.application_method, " ".join(_html_to_lines(p.description))]
    return " ".join(x for x in parts if x).lower()


def filter_by_keywords(programs: list[SupportProgram], keywords: list[str]) -> list[SupportProgram]:
    """제목·대상·금액·신청방법·본문에 모든 주제어가 포함된 공고만 남긴다(조사가 붙은 경우 조사 제거형도 허용)."""
    def _hit(hay: str, kw: str) -> bool:
        return kw in hay or (len(kw) > 2 and _PARTICLE_RE.sub("", kw) in hay)

    out = []
    for p in programs:
        hay = _program_haystack(p)
        if all(_hit(hay, kw) for kw in keywords):
            out.append(p)
    return out


def select_programs_for_query(db: Session, query: str) -> tuple[list[SupportProgram], list[str], bool]:
    """질문에 답할 (DB 공고 목록, 주제어, AI 검색 병행 여부)를 반환한다. 공고가 없으면 AI 검색만 하면 된다.
    주제어가 있으면 접수 중 공고를 주제어로 거른 뒤, 남은 공고 수로 판단한다.
    - MIN_DB_RESULTS건 이상: DB만 / 1건 이상 미만: DB + AI 병행 / 0건: AI만"""
    programs = find_active_programs(db)
    keywords = extract_topic_keywords(query)
    if keywords:
        programs = filter_by_keywords(programs, keywords)
    return programs, keywords, len(programs) < MIN_DB_RESULTS


# 주제어 질문: DB 결과 뒤에 AI 검색 결과를 이어 붙일 때 사이에 넣는 구분 문구.
AI_SUPPLEMENT_SEPARATOR = "\n\n## 🔎 AI 검색 결과\n\n"


def build_db_prefix(programs: list[SupportProgram], keywords: list[str]) -> str:
    """AI 검색 결과 앞에 붙일 DB 답변(구분 문구 포함)을 만든다."""
    return format_programs_answer(programs, keywords) + AI_SUPPLEMENT_SEPARATOR


def _html_to_lines(text: str | None) -> list[str]:
    """공고 본문의 HTML 태그·엔티티(&nbsp; 등)를 제거하고, 문단/줄바꿈 단위의 비어있지 않은 줄 목록으로 반환한다."""
    # 원문의 개행은 태그/요소 사이에 끼어든 것일 뿐 문단 구분이 아니므로 먼저 공백으로 합친다.
    text = re.sub(r"\s+", " ", text or "")
    text = re.sub(r"(?i)</p\s*>|<br\s*/?>|</li\s*>|</div\s*>|</h[1-6]\s*>|</tr\s*>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    # 공고문 항목 기호(□ ○ ※ ☞ 등) 앞에서는 문단이 바뀌는 것으로 본다.
    text = re.sub(r"\s*([□■○●◆▶☞※])", r"\n\1", text)
    lines = (re.sub(r"[^\S\n]+", " ", ln).strip() for ln in text.splitlines())
    lines = (re.sub(r"([(\[]) | ([)\],:;])", r"\1\2", ln) for ln in lines)  # 요소 경계에서 생긴 괄호·구두점 주변 공백 정리
    return [ln for ln in lines if ln]


def _truncate_lines(lines: list[str], limit: int) -> list[str]:
    """줄 구조를 유지한 채 전체 글자 수가 limit을 넘지 않도록 자르고, 잘리면 마지막 줄 끝에 '...'을 붙인다."""
    out, used = [], 0
    for ln in lines:
        remain = limit - used
        if len(ln) > remain:
            if remain > 0:
                out.append(ln[:remain].rstrip() + "...")
            else:
                out[-1] += "..."
            return out
        out.append(ln)
        used += len(ln)
    return out


def format_programs_answer(programs: list[SupportProgram], keywords: list[str] | None = None) -> str:
    """DB 조회 결과를 AI 검색 답변과 동일한 형식(제목/대상/기간/내용/금액/방법/링크)으로 렌더링한다."""
    topic = f"'{' '.join(keywords)}' 관련 " if keywords else ""
    lines = [f"현재 접수 중인 {topic}지원사업 공고 {len(programs)}건을 안내드립니다.\n"]
    for i, p in enumerate(programs, 1):
        lines.append(f"**{i}. {p.title}**")
        if p.target_type:
            lines.append(f"- 대상: {p.target_type}")
        if p.application_period:
            lines.append(f"- 기간: {p.application_period}")
        desc_lines = _truncate_lines(_html_to_lines(p.description), 300)
        if len(desc_lines) == 1:
            lines.append(f"- 지원 내용: {desc_lines[0]}")
        elif desc_lines:
            # 문단마다 별도 목록 줄로 내보내야 ASP의 MarkdownToHtml/marked.js 모두에서 줄바꿈이 유지된다.
            lines.append("- 지원 내용:")
            lines.extend(f"- {ln}" for ln in desc_lines)
        if p.support_amount:
            lines.append(f"- 지원 금액: {p.support_amount}")
        if p.application_method:
            lines.append(f"- 신청 방법: {p.application_method}")
        url = p.apply_url or p.source_url
        if url:
            lines.append(f"- 🔗 [공고 상세 보기]({url})")
        lines.append("")

    return "\n".join(lines).rstrip()
