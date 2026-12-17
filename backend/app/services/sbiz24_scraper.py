import re
import sys
import html as _html
import logging
from playwright.sync_api import sync_playwright, Page, Response

logger = logging.getLogger(__name__)

# Linux 환경(특히 Docker/VPS root 실행)에서 Chromium 샌드박스 오류 방지
_CHROMIUM_ARGS = ["--disable-dev-shm-usage"]
if sys.platform.startswith("linux"):
    _CHROMIUM_ARGS.append("--no-sandbox")

SBIZ24_BASE = "https://www.sbiz24.kr"


def _extract_pbanc_id(url: str) -> str | None:
    """유관기관 공고조회 URL (.../extldPbanc/PBLN_...)에서 공고 ID 추출"""
    m = re.search(r"(PBLN_\w+)", url)
    return m.group(1) if m else None


def _extract_sojingong_id(url: str) -> str | None:
    """소진공 공고조회 URL (.../#/pbanc/숫자)에서 공고 ID 추출"""
    m = re.search(r"#/pbanc/(\d+)", url)
    return m.group(1) if m else None


def _unwrap(data) -> dict:
    """{"data": {"default": {...}}} 형태의 응답 래퍼를 최대 2단계까지 풀어 실제 필드 dict 반환.
    dict가 아닌 값(int, list 등)이 들어오면 빈 dict를 반환한다."""
    if not isinstance(data, dict):
        return {}
    for _ in range(2):
        for key in ("data", "result", "default"):
            if key in data and isinstance(data[key], dict):
                data = data[key]
                break
        else:
            break
    return data


_FIELD_LABELS = {
    "공고명", "사업명", "신청기간", "접수기간", "소관기관", "주관기관",
    "지원대상", "지원금액", "지원규모", "지원내용", "지원분야", "사업내용",
    "신청방법", "문의처", "첨부파일", "수행기관", "사업수행기관",
}


def _scrape_html_fields(page: Page) -> dict:
    """dl/dt/dd → table th/td → 렌더링 텍스트 순으로 라벨-값 쌍 추출"""
    result = {}

    # 1차: dl/dt/dd 구조
    try:
        dts = page.locator("dt").all()
        dds = page.locator("dd").all()
        for dt, dd in zip(dts, dds):
            k = dt.text_content().strip()
            v = dd.inner_text().strip()
            if k:
                result[k] = v
    except Exception:
        pass

    # 2차: table th/td 구조 (라벨:값 2열 표만 대상 — 회차/일정 목록 같은 다열 데이터
    # 테이블은 라벨:값 쌍이 아니므로 건너뛴다)
    if not result:
        try:
            rows = page.locator("tr").all()
            for row in rows:
                cells = row.locator("th, td").all()
                if len(cells) > 4:
                    continue
                for i in range(0, len(cells) - 1, 2):
                    k = cells[i].text_content().strip()
                    v = cells[i + 1].inner_text().strip()
                    if k:
                        result[k] = v
        except Exception:
            pass

    # 3차: Vue/SPA 렌더링 텍스트에서 "라벨\n값" 패턴 파싱
    if not result or "공고명" not in result:
        try:
            text = page.inner_text("body")
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            for i, line in enumerate(lines):
                label = line.rstrip(":：").strip()
                if label in _FIELD_LABELS and i + 1 < len(lines):
                    result[label] = lines[i + 1]
        except Exception:
            pass

    return result

def _pick(*keys, src: dict) -> str:
    for k in keys:
        if src.get(k):
            return str(src[k]).strip()
    return ""

def _plain(text: str) -> str:
    """HTML 태그 제거 + 엔티티 디코딩 → 순수 텍스트로 정규화"""
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = _html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()

def _map_api_response(data: dict, pbanc_id: str, source_url: str) -> dict:
    """API JSON → DB 저장용 dict (유관기관 공고조회 / exltdPbanc 응답 구조 기준)"""
    data = _unwrap(data)

    logger.info(f"언래핑 후 keys={list(data.keys())[:20]}")

    title = _pick("linkPbancNm", "pbancNm", "pbancTitle", src=data)
    if not title:
        raise ValueError(f"공고명을 찾을 수 없습니다. 응답 키: {list(data.keys())}")

    # 신청기간: aplyPdEndKornNm = "2026-05-19 ~ 2026-06-15" 형식
    period = _pick("aplyPdEndKornNm", "applyPd", src=data)

    # 첨부파일: "파일명|URL" 형식으로 줄마다 저장
    attach_parts = []
    for url_key, name_key in (
        ("linkAtchFilePathNm", "linkAtchFileNm"),
        ("txtFilePathNm",      "txtOtptFileNm"),
    ):
        u = (data.get(url_key) or "").strip()
        n = (data.get(name_key) or "").strip()
        if u:
            attach_parts.append(f"{n}|{u}" if n else u)

    return {
        "pbanc_sn": pbanc_id,
        "source_url": source_url,
        "title": title[:500],
        "organization": _pick("jrsdInstNm", "departNm", "instNm", src=data)[:200],
        "category": _pick("sprtFldLclsfNm", "sportFieldNmL", src=data)[:100],
        "industry_type": _pick("sprtFldMclsfNm", "sportFieldNmM", src=data)[:500],
        "target_type": _pick("sprtTrgtNm", "rcrtTypeCdNm", src=data)[:500],
        "description": _pick("bizOutlCn", "pbancCn", "pbancContent", src=data),
        "support_amount": _pick("totAmt", "spprtLmttAmt", src=data)[:200],
        "application_period": period[:200] if period else "",
        "application_method": _pick("bizAplyMthdExpln", src=data),
        "apply_url": (_pick("bizAplySiteUrlAddr", "pbancUrlAddr", "pbancUrl", src=data) or source_url)[:500],
        "attach_url": "\n".join(attach_parts),
        "contact_info": _pick("enqrNm", "mgr", "mgrTelno", src=data)[:300],
        "project_executor": _pick("linkFlfmtInstNm", "bzentyNm", src=data)[:300],
    }

def _map_html_fields(fields: dict, pbanc_id: str, source_url: str) -> dict:
    """HTML 스크래핑 결과 → DB 저장용 dict"""
    def pick(*labels) -> str:
        for lbl in labels:
            for k, v in fields.items():
                if lbl in k:
                    return v
        return ""

    title = pick("공고명", "사업명")
    if not title:
        raise ValueError("공고명을 찾을 수 없습니다 — 페이지 구조 확인 필요")

    return {
        "pbanc_sn": pbanc_id,
        "source_url": source_url,
        "title": title[:500],
        "organization": pick("소관기관", "주관기관", "기관")[:200],
        "category": pick("지원분야(대)", "지원분야대", "분야(대)")[:100],
        "industry_type": pick("지원분야(중)", "지원분야중", "분야(중)")[:500],
        "target_type": pick("지원대상", "대상")[:500],
        "description": pick("공고내용", "사업내용", "내용"),
        "support_amount": pick("지원금액", "지원규모", "금액")[:200],
        "application_period": pick("신청기간", "접수기간", "기간")[:200],
        "apply_url": (pick("신청링크", "신청URL", "링크") or source_url)[:500],
        "attach_url": pick("첨부파일", "파일"),
        "contact_info": pick("문의처", "문의", "연락처")[:300],
        "project_executor": pick("사업수행기관", "수행기관")[:300],
    }


def _map_sojingong_response(data: dict, pbanc_id: str, source_url: str, captured: list[dict]) -> dict:
    """API JSON → DB 저장용 dict (소진공 공고조회 / api/pbanc/{id} 응답 구조 기준)"""
    data = _unwrap(data)

    title = _pick("pbancNm", src=data)
    if not title:
        raise ValueError(f"공고명을 찾을 수 없습니다. 응답 키: {list(data.keys())}")

    # 신청기간: rcptPd = {"from": "2026-01-09 00:00", "to": "2026-11-30 00:00"}
    rcpt_pd = data.get("rcptPd") or {}
    start = (rcpt_pd.get("from") or "").split(" ")[0]
    end = (rcpt_pd.get("to") or "").split(" ")[0]
    period = f"{start} ~ {end}" if start and end else (start or end)

    # 첨부파일: groupId="pbancdoc-{id}" 파일목록 응답에서 fileId/fileNm 추출,
    # 다운로드 URL은 /api/cmmn/file/{fileId}
    group_id = f"pbancdoc-{pbanc_id}"
    attach_parts = []
    for r in captured:
        d = _unwrap(r["data"]) if isinstance(r.get("data"), dict) else {}
        file_list = d.get("list")
        if not isinstance(file_list, list):
            continue
        for item in file_list:
            if isinstance(item, dict) and item.get("groupId") == group_id and item.get("fileId"):
                name = (item.get("fileNm") or "").strip()
                furl = f"{SBIZ24_BASE}/api/cmmn/file/{item['fileId']}"
                attach_parts.append(f"{name}|{furl}" if name else furl)

    return {
        "pbanc_sn": f"SOJINGONG_{pbanc_id}",
        "source_url": source_url,
        "title": title[:500],
        "organization": _pick("bizMngSeCdNm", src=data)[:200] or "소상공인시장진흥공단",
        "category": "소진공",
        "industry_type": _pick("sprtBizTypeNm", src=data)[:500],
        "target_type": _pick("rcrtTypeCdNm", src=data)[:500],
        "description": _plain(_pick("pbancDtlCn", "pbancCn", "pbancContent", src=data)),
        "support_amount": "",
        "application_period": period[:200],
        "application_method": "",
        "apply_url": source_url,
        "attach_url": "\n".join(attach_parts),
        "contact_info": "",
        "project_executor": "",
    }


def _fmt_date(yyyymmdd: str) -> str:
    if not yyyymmdd:
        return ""
    s = str(yyyymmdd).replace("-", "").replace(".", "")
    if len(s) == 8:
        return f"{s[:4]}.{s[4:6]}.{s[6:]}"
    return yyyymmdd


def scrape_program_url(url: str) -> dict:
    """
    sbiz24 공고 URL에서 상세 정보를 스크래핑하여 DB 저장용 dict 반환.
    상세 API가 비로그인 상태로도 동일한 데이터를 응답하므로 로그인 없이 진행한다.

    두 가지 URL 형식을 지원:
      - 유관기관 공고조회: .../#/extldPbanc/PBLN_...
      - 소진공 공고조회:   .../#/pbanc/숫자
    """
    pbanc_id = _extract_pbanc_id(url)
    sojingong_id = None if pbanc_id else _extract_sojingong_id(url)
    if not pbanc_id and not sojingong_id:
        raise ValueError(
            f"URL에서 공고 ID를 찾을 수 없습니다 "
            f"(유관기관: PBLN_..., 소진공: #/pbanc/숫자 형식만 지원): {url}"
        )

    captured: list[dict] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=_CHROMIUM_ARGS)
        ctx = browser.new_context(locale="ko-KR")
        page = ctx.new_page()

        def on_response(resp: Response):
            ct = resp.headers.get("content-type", "")
            if resp.status == 200 and "json" in ct:
                try:
                    body = resp.json()
                    captured.append({"url": resp.url, "data": body})
                except Exception:
                    pass

        page.on("response", on_response)

        logger.info(f"sbiz24 상세 페이지 이동: {url}")
        page.goto(url, wait_until="networkidle", timeout=30000)

        if pbanc_id:
            _wait_for_response(
                page, captured,
                lambda r: pbanc_id in r["url"]
                and not any(pat in r["url"].lower() for pat in _SKIP_URL_PATTERNS),
            )
            program = _scrape_extld_pbanc(page, captured, pbanc_id, url)
        else:
            _wait_for_response(
                page, captured,
                lambda r: r["url"].rstrip("/").endswith(f"/api/pbanc/{sojingong_id}"),
            )
            program = _scrape_sojingong_pbanc(page, captured, sojingong_id, url)

        browser.close()

    return program


def _wait_for_response(page: Page, captured: list[dict], predicate, timeout_ms: int = 15000, poll_ms: int = 300) -> None:
    """captured 리스트에 predicate를 만족하는 응답이 도착할 때까지 최대 timeout_ms 대기.
    느린 네트워크 환경(예: 클라우드 서버)에서 상세 API 응답이 networkidle 이후에도
    지연 도착하는 경우, 고정 대기 대신 실제 응답을 능동적으로 기다려 폴백(HTML 스크래핑)
    오탐을 줄인다."""
    waited = 0
    while waited < timeout_ms:
        if any(predicate(r) for r in captured):
            return
        page.wait_for_timeout(poll_ms)
        waited += poll_ms


_SKIP_URL_PATTERNS = ("/like", "/cnt", "/count", "/stat", "/log", "/view")


def _scrape_extld_pbanc(page: Page, captured: list[dict], pbanc_id: str, url: str) -> dict:
    """유관기관 공고조회 (extldPbanc/PBLN_...) 상세 정보 추출"""
    detail_resp = None

    # 1차: pbanc_id가 URL에 포함되고, like/count 등 부수 API가 아니며, dict 응답인 것
    for r in captured:
        rurl = r["url"]
        if pbanc_id not in rurl:
            continue
        if any(pat in rurl.lower() for pat in _SKIP_URL_PATTERNS):
            continue
        if not isinstance(r["data"], dict):
            continue
        detail_resp = r["data"]
        logger.info(f"API 응답 캡처: {rurl}")
        break

    # 2차: 응답 중 pbancNm 필드가 있는 것
    if not detail_resp:
        for r in captured:
            d = _unwrap(r.get("data"))
            if d.get("pbancNm") or d.get("linkPbancNm"):
                detail_resp = r["data"]
                logger.info(f"API 응답 캡처 (pbancNm): {r['url']}")
                break

    if detail_resp:
        return _map_api_response(detail_resp, pbanc_id, url)

    logger.warning("API 응답 캡처 실패 — HTML 스크래핑으로 폴백")
    fields = _scrape_html_fields(page)
    logger.info(f"HTML 필드: {list(fields.keys())}")
    return _map_html_fields(fields, pbanc_id, url)


def _scrape_sojingong_pbanc(page: Page, captured: list[dict], pbanc_id: str, url: str) -> dict:
    """소진공 공고조회 (#/pbanc/숫자) 상세 정보 추출"""
    detail_resp = None

    # 1차: URL이 /api/pbanc/{id}로 끝나는 응답
    for r in captured:
        if r["url"].rstrip("/").endswith(f"/api/pbanc/{pbanc_id}"):
            detail_resp = r["data"]
            logger.info(f"API 응답 캡처 (URL 일치): {r['url']}")
            break

    # 2차: 응답 데이터에 pbancSn == pbanc_id인 항목
    if not detail_resp:
        for r in captured:
            d = _unwrap(r["data"]) if isinstance(r.get("data"), dict) else {}
            if isinstance(d, dict) and str(d.get("pbancSn")) == pbanc_id:
                detail_resp = r["data"]
                logger.info(f"API 응답 캡처 (pbancSn): {r['url']}")
                break

    # 3차: URL에 pbanc_id가 포함되고 pbancNm 필드가 있는 응답
    if not detail_resp:
        for r in captured:
            if pbanc_id in r["url"]:
                d = _unwrap(r["data"]) if isinstance(r.get("data"), dict) else {}
                if isinstance(d, dict) and d.get("pbancNm"):
                    detail_resp = r["data"]
                    logger.info(f"API 응답 캡처 (URL+pbancNm): {r['url']}")
                    break

    if detail_resp:
        return _map_sojingong_response(detail_resp, pbanc_id, url, captured)

    logger.warning("API 응답 캡처 실패 — HTML 스크래핑으로 폴백")
    fields = _scrape_html_fields(page)
    logger.info(f"HTML 필드: {list(fields.keys())}")
    return _map_html_fields(fields, f"SOJINGONG_{pbanc_id}", url)
