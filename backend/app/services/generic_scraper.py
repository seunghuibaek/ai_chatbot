import json
import re
import ssl
import httpx
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from google.genai import errors as genai_errors
from app.services import gemini_service

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9",
}

def _lenient_ssl_ctx() -> ssl.SSLContext:
    """TLS 1.0/취약 cipher를 허용하는 관대한 SSL 컨텍스트 (구형 한국 정부 사이트 대응)"""
    ctx = ssl.create_default_context()
    ctx.set_ciphers("DEFAULT:@SECLEVEL=1")
    try:
        ctx.minimum_version = ssl.TLSVersion.TLSv1
    except AttributeError:
        pass
    return ctx


def _fetch(url: str) -> httpx.Response:
    """HTTP GET. SSL 핸드셰이크 실패 시 관대한 SSL 컨텍스트로 1회 재시도한다."""
    try:
        with httpx.Client(timeout=15, follow_redirects=True, headers=_HEADERS) as client:
            r = client.get(url)
            r.raise_for_status()
            return r
    except httpx.RequestError as e:
        if "ssl" in str(e).lower():
            with httpx.Client(timeout=15, follow_redirects=True, headers=_HEADERS,
                              verify=_lenient_ssl_ctx()) as client:
                r = client.get(url)
                r.raise_for_status()
                return r
        raise

def _parse_html(html: str) -> BeautifulSoup:
    """lxml로 우선 파싱하되, 손상된 HTML(예: bizinfo.go.kr)에서 lxml이 본문 전체를
    누락시키는 경우 더 관대한 html.parser로 재시도한다."""
    soup = BeautifulSoup(html, "lxml")
    if len(soup.get_text(strip=True)) < 600:
        soup = BeautifulSoup(html, "html.parser")
    return soup


_CONTENT_SELECTORS = [
    # 게시판 본문 셀 — 좁고 구체적이라 최우선 시도 (한국 공공기관 게시판 템플릿에서
    # 제목/조회수/등록자 등 메타 정보 행과 별도로 본문만 담는 td에 흔히 쓰이는 클래스)
    "td.cont", "td.content",
    # id 기반 (view_content·boardContent는 이름 자체가 본문 전용이라 비교적 안전)
    "#view_content", "#boardContent",
    # class 기반 — 한국 공공기관 사이트 패턴
    ".board-content", ".board_content", ".board-view", ".board_view",
    ".view-content", ".view_content", ".view-wrap", ".view_wrap",
    ".post-content", ".entry-content", ".article-content",
    ".cont_wrap", ".content_wrap", ".inner_content",
    ".detail-content", ".detail_content",
    # 속성 와일드카드
    "[class*='view_cont']", "[class*='board_cont']",
    "[id*='view_cont']", "[id*='board_cont']",
    # 넓은 범위 폴백 — 사이드바 메뉴·브레드크럼 등 본문 외 요소까지 함께 잡힐 위험이 있어
    # 위 선택자들이 모두 매칭 실패했을 때만 사용 (예: #content가 페이지 전체 래퍼인 사이트)
    "article",
    "main",
    "[role='main']",
    "#content", "#contents",
]

# "내용" 섹션 시작 마커 (한국 게시판 공통 패턴)
_CONTENT_SECTION = re.compile(r'(?:^|\n)내\s*용\s*\n+', re.MULTILINE)
# "첨부파일" 섹션 이후 제거
_ATTACH_SECTION = re.compile(r'\n첨\s*부\s*파\s*일.*', re.DOTALL)
# 하단 반복 노이즈
_FOOTER_NOISE = re.compile(
    r'(이전글|다음글|목록|만족도\s*조사|관련사이트|하단메뉴|페이지\s*맨\s*위로|'
    r'개인정보처리방침|이메일무단수집거부|오시는길|사이트맵|'
    r'COPYRIGHT|ALL RIGHTS RESERVED|대표전화|팩스|이메일|주\s*소).*',
    re.IGNORECASE | re.DOTALL,
)


def _collect_img_urls(el, base_url: str) -> list[str]:
    """content 요소 내 img src를 절대 URL로 수집한다."""
    urls = []
    for img in el.find_all("img"):
        src = img.get("src", "").strip()
        if not src or src.startswith("data:"):
            continue
        urls.append(urljoin(base_url, src))
    return urls

def _extract_main_content(soup: BeautifulSoup, base_url: str = "") -> str:
    """공고 본문 텍스트 + 이미지 URL을 반환한다. 실패 시 빈 문자열."""
    for sel in _CONTENT_SELECTORS:
        el = soup.select_one(sel)
        if not el:
            continue

        img_urls = _collect_img_urls(el, base_url)
        text = el.get_text(separator="\n", strip=True)
        if len(text) < 100:
            continue

        # "내용" 섹션 이후만 추출 (분류/공고일정/작성자 등 메타데이터 제거)
        m = _CONTENT_SECTION.search(text)
        if m:
            text = text[m.end():]

        # "첨부파일" 섹션 이후 제거
        text = _ATTACH_SECTION.sub("", text).strip()

        # 하단 노이즈 제거
        text = _FOOTER_NOISE.sub("", text).strip()

        # 이미지 URL 목록 추가
        if img_urls:
            text += "\n\n[이미지]\n" + "\n".join(img_urls)

        if len(text) > 30:
            return text

    return ""

def scrape_page(url: str) -> dict:
    """임의의 URL에서 제목·기간·글 내용·사이트명을 추출하여 반환합니다.

    Returns:
        {"title": str, "application_period": str, "description": str,
         "organization": str, "apply_url": str, "source_url": str}
    Raises:
        RuntimeError: 페이지 fetch 실패
        ValueError: 제목 추출 실패
    """
    try:
        response = _fetch(url)
    except httpx.HTTPStatusError as e:
        raise RuntimeError(f"페이지 로드 실패 (HTTP {e.response.status_code}): {url}")
    except httpx.RequestError as e:
        raise RuntimeError(f"페이지 요청 오류: {e}")

    soup = _parse_html(response.text)

    for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
        tag.decompose()

    full_text = soup.get_text(separator="\n", strip=True)
    full_text = re.sub(r"\n{3,}", "\n\n", full_text)
    ai_text = full_text[:4000]
    description = _extract_main_content(soup, base_url=url) or full_text
    description = re.sub(r"\n{3,}", "\n\n", description)[:8000]

    try:
        title, period, site_name = gemini_service.extract_page_info(url, ai_text)
    except genai_errors.ServerError as e:
        status = getattr(e, "status_code", 503)
        raise RuntimeError(f"Gemini API 오류 ({status}): {e}")
    except Exception as e:
        raise RuntimeError(f"AI 분석 중 오류 발생: {e}")

    if not title:
        raise ValueError("페이지에서 제목을 추출할 수 없습니다.")

    return {
        "title": title,
        "application_period": period or "",
        "description": description,
        "organization": site_name or "",
        "apply_url": url,
        "source_url": url,
    }
