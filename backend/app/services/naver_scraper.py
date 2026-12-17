"""
네이버 플레이스 스크래퍼
- 기본 정보(업종·주소·전화·리뷰수): httpx 직접 요청 (Playwright 봇 감지 우회)
- 리뷰 텍스트·키워드 선택 횟수: Playwright + 더보기 클릭
- scrape_naver_reviews(): async_playwright 기반 리뷰 텍스트 전용 수집 (진단 파이프라인용)
※ 네이버 플레이스는 별점을 제공하지 않음 — 키워드 비율로 대체 분석
"""
import asyncio
import json
import re
import sys
import math
import random
import logging
import httpx
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright, Response as PwResponse

logger = logging.getLogger(__name__)

_CHROMIUM_ARGS = ["--disable-dev-shm-usage"]
if sys.platform.startswith("linux"):
    _CHROMIUM_ARGS.append("--no-sandbox")

# 실제 Chrome 브라우저처럼 보이는 헤더
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Referer": "https://map.naver.com/",
}
_UA = _HEADERS["User-Agent"]


# ─────────────────────────────────────────────────────────────────────────────
# URL → place_id
# ─────────────────────────────────────────────────────────────────────────────

def get_place_id(url: str) -> str:
    """naver.me 단축 URL 또는 map/place URL에서 place ID 추출."""
    m = re.search(r"/(?:entry/)?place/(\d+)", url)
    if m:
        return m.group(1)
    with httpx.Client(follow_redirects=True, timeout=10, headers=_HEADERS) as client:
        resp = client.get(url)
        final_url = str(resp.url)
    m = re.search(r"/(?:entry/)?place/(\d+)", final_url)
    if not m:
        raise ValueError(f"URL에서 네이버 플레이스 ID를 찾을 수 없습니다. 최종 URL: {final_url}")
    return m.group(1)


# ─────────────────────────────────────────────────────────────────────────────
# [핵심] httpx로 기본 정보 수집 (Playwright 봇 감지 우회)
# ─────────────────────────────────────────────────────────────────────────────

def _fetch_basic_info(place_id: str) -> dict:
    """
    httpx로 Naver Place 페이지 HTML을 직접 요청해 기본 정보 추출.
    SSR 페이지이므로 Playwright 없이 og:description·JSON-LD·__NEXT_DATA__ 파싱 가능.
    """
    result: dict = {
        "name": None, "category": None, "address": None,
        "phone": None, "review_count": None,
        "blog_review_count": None, "keywords": [],
    }

    urls_to_try = [
        f"https://m.place.naver.com/place/{place_id}/home",
        f"https://pcmap.place.naver.com/place/{place_id}/home",
    ]

    html = ""
    for url in urls_to_try:
        try:
            with httpx.Client(follow_redirects=True, timeout=15, headers=_HEADERS) as client:
                resp = client.get(url)
                if resp.status_code == 200 and len(resp.content) > 1000:
                    # Content-Type 무시하고 UTF-8 강제 디코딩
                    html = resp.content.decode("utf-8", errors="replace")
                    logger.info(f"httpx 성공: {url} ({len(html):,}자)")
                    break
        except Exception as e:
            logger.warning(f"httpx 요청 실패 ({url}): {e}")

    if not html:
        logger.warning("httpx로 페이지 로드 실패")
        return result

    soup = BeautifulSoup(html, "lxml")

    # 1) og:title → name
    og_title = soup.find("meta", property="og:title")
    if og_title and og_title.get("content"):
        title = og_title["content"]
        for sep in (" : 네이버", " - 네이버", " | 네이버"):
            if sep in title:
                result["name"] = title.split(sep)[0].strip()
                break
        if not result["name"]:
            result["name"] = title.strip()

    # 2) og:description → 업종·주소·전화·리뷰수
    og_desc = soup.find("meta", property="og:description")
    if og_desc and og_desc.get("content"):
        desc = og_desc["content"]
        logger.info(f"og:description = [{desc}]")
        parsed = _parse_og_description(desc)
        for k, v in parsed.items():
            if v:
                result[k] = v

    # 3) JSON-LD → 구조화 데이터
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            obj = json.loads(script.string or "")
            if not isinstance(obj, dict):
                continue
            logger.debug(f"JSON-LD @type={obj.get('@type')}, keys={list(obj.keys())[:8]}")
            if not result["name"] and obj.get("name"):
                result["name"] = str(obj["name"]).strip()
            if not result["address"]:
                addr = obj.get("address", {})
                if isinstance(addr, dict):
                    result["address"] = addr.get("streetAddress") or addr.get("addressLocality")
            if not result["phone"]:
                result["phone"] = obj.get("telephone")
            if not result["category"]:
                result["category"] = obj.get("servesCuisine") or obj.get("priceRange")
            agg = obj.get("aggregateRating", {})
            if isinstance(agg, dict) and not result["review_count"]:
                try:
                    result["review_count"] = int(str(agg.get("reviewCount") or "").replace(",", "")) or None
                except (TypeError, ValueError):
                    pass
        except Exception:
            pass

    # 4) __NEXT_DATA__ (Next.js SSR 페이지 내장 데이터)
    next_data_tag = soup.find("script", id="__NEXT_DATA__")
    if next_data_tag and next_data_tag.string:
        try:
            next_data = json.loads(next_data_tag.string)
            _extract_from_next_data(next_data, result)
        except Exception:
            pass

    # 5) HTML 본문 정규식 직접 파싱 (og:description에 없는 필드 보완)
    if not result["address"]:
        m = re.search(r'"roadAddress"\s*:\s*"([^"]{5,80})"', html)
        if m:
            result["address"] = m.group(1)

    if not result["category"]:
        # "category":["곱창,막창,양"] 또는 "category":"한식" 형태
        m = re.search(r'"category"\s*:\s*[\["]+([^"\]]{2,30})[\]"]+', html)
        if m:
            cats = m.group(1).split(",")
            result["category"] = cats[0].strip() if cats else m.group(1).strip()

    if not result["phone"]:
        # 0507 가상번호 또는 일반 지역번호
        m = re.search(r'0507-\d{4}-\d{4}', html)
        if not m:
            m = re.search(r'0\d{1,2}-\d{3,4}-\d{4}', html)
        if m:
            result["phone"] = m.group(0)

    # 저장(즐겨찾기) 수
    if not result.get("save_count"):
        for pat in [r"저장\s*([\d,]+)", r"([\d,]+)\s*명이\s*저장", r"([\d,]+)\s*저장"]:
            m = re.search(pat, html)
            if m:
                try:
                    result["save_count"] = int(m.group(1).replace(",", ""))
                    break
                except ValueError:
                    pass

    # 리뷰 수·블로그 리뷰 수 (og:description에 없으면 본문에서)
    if not result["review_count"]:
        m = re.search(r"방문자\s*리뷰\s*([\d,]+)", html)
        if m:
            try:
                result["review_count"] = int(m.group(1).replace(",", ""))
            except ValueError:
                pass
    if not result["blog_review_count"]:
        m = re.search(r"블로그\s*리뷰\s*([\d,]+)", html)
        if m:
            try:
                result["blog_review_count"] = int(m.group(1).replace(",", ""))
            except ValueError:
                pass

    logger.info(
        f"httpx 기본정보 결과: name={result['name']}, category={result['category']}, "
        f"address={result['address']}, phone={result['phone']}, "
        f"review_count={result['review_count']}, "
        f"blog={result['blog_review_count']}"
    )
    return result


def _extract_from_next_data(data: dict, result: dict, depth: int = 0):
    """Next.js __NEXT_DATA__에서 재귀적으로 점포 정보 추출."""
    if depth > 5 or not isinstance(data, dict):
        return
    field_map = {
        "name": ("name", "title", "storeName"),
        "category": ("category", "categories", "businessCategory"),
        "address": ("roadAddress", "address", "jibunAddress"),
        "phone": ("phone", "tel", "telephone"),
        "review_count": ("visitorReviewCount", "reviewCount", "totalCount"),
        "blog_review_count": ("blogReviewCount", "blogCount"),
    }
    for result_key, source_keys in field_map.items():
        if not result.get(result_key):
            for sk in source_keys:
                v = data.get(sk)
                if v is not None:
                    try:
                        if result_key in ("review_count", "blog_review_count"):
                            result[result_key] = int(str(v).replace(",", ""))
                        else:
                            result[result_key] = str(v).strip()
                        break
                    except (TypeError, ValueError):
                        pass

    # 키워드 추출
    for kw_key in ("visitorKeyword", "keywords", "reviewKeyword", "tags"):
        kw_list = data.get(kw_key)
        if isinstance(kw_list, list):
            for kw in kw_list[:20]:
                t = (kw.get("text") or kw.get("keyword") or kw.get("name")
                     if isinstance(kw, dict) else str(kw) if kw else None)
                if t and t not in result.get("keywords", []):
                    result.setdefault("keywords", []).append(t)

    for v in data.values():
        if isinstance(v, dict):
            _extract_from_next_data(v, result, depth + 1)
        elif isinstance(v, list):
            for item in v[:5]:
                if isinstance(item, dict):
                    _extract_from_next_data(item, result, depth + 1)


# ─────────────────────────────────────────────────────────────────────────────
# og:description 파싱
# ─────────────────────────────────────────────────────────────────────────────

def _parse_og_description(og_desc: str) -> dict:
    """
    예) "한식 · 경기 · 031-123-4567 · 방문자리뷰 1,521 · 블로그리뷰 172"
    """
    result = {}
    tokens = [t.strip() for t in re.split(r"[·|]", og_desc) if t.strip()]
    logger.info(f"og:description 토큰 = {tokens}")

    for tok in tokens:
        if not result.get("phone"):
            ph = re.search(r"\d{2,3}[-\s]\d{3,4}[-\s]\d{4}", tok)
            if ph:
                result["phone"] = ph.group().strip()
                continue

        if not result.get("review_count"):
            m = re.search(r"(?:방문자\s*)?리뷰\s*([\d,]+)", tok)
            if m:
                try:
                    result["review_count"] = int(m.group(1).replace(",", ""))
                except ValueError:
                    pass
                continue

        if not result.get("blog_review_count"):
            m = re.search(r"블로그\s*리뷰\s*([\d,]+)", tok)
            if m:
                try:
                    result["blog_review_count"] = int(m.group(1).replace(",", ""))
                except ValueError:
                    pass
                continue

        if not result.get("address") and re.search(r"[시구군동읍면로길]", tok) and len(tok) > 5:
            result["address"] = tok
            continue

        if (not result.get("category")
                and re.match(r"^[가-힣a-zA-Z\s/·]+$", tok)
                and 2 <= len(tok) <= 20):
            result["category"] = tok

    return result


# ─────────────────────────────────────────────────────────────────────────────
# Playwright — 리뷰·키워드 수집 (더보기 클릭)
# ─────────────────────────────────────────────────────────────────────────────

def _capture_response(resp: PwResponse, store: list):
    ct = resp.headers.get("content-type", "")
    if resp.status == 200 and "json" in ct:
        try:
            store.append({"url": resp.url, "data": resp.json()})
        except Exception:
            pass


def _crawl_reviews(place_id: str, max_more: int = 5) -> dict:
    """
    Playwright로 방문자 리뷰 탭 로드 + 더보기 N회 클릭 → 최대 50개 리뷰·키워드 수집.
    """
    result: dict = {
        "reviews": [], "review_dates": [],
        "keywords": [], "keyword_counts": [],
        "review_count": None,
    }
    captured: list[dict] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=_CHROMIUM_ARGS)
        ctx = browser.new_context(
            locale="ko-KR",
            user_agent=_UA,
            extra_http_headers={"Accept-Language": "ko-KR,ko;q=0.9"},
        )
        page = ctx.new_page()
        page.on("response", lambda r: _capture_response(r, captured))

        review_url = f"https://m.place.naver.com/place/{place_id}/review/visitor"
        logger.info(f"리뷰 페이지 로드: {review_url}")
        try:
            page.goto(review_url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(3500)
        except Exception as e:
            logger.warning(f"리뷰 페이지 로드 경고: {e}")
            browser.close()
            return result

        # 더보기 버튼 반복 클릭
        MORE_SELS = [
            "a.fvw7a", "button.fvw7a",
            "a[class*='more']", "button[class*='more']",
            "a[class*='More']", "button[class*='More']",
        ]
        for i in range(max_more):
            clicked = False
            for sel in MORE_SELS:
                try:
                    btn = page.locator(sel).first
                    if btn.is_visible(timeout=1500):
                        btn.click()
                        page.wait_for_timeout(random.randint(1500, 2500))
                        clicked = True
                        logger.info(f"더보기 클릭 {i+1}회 ({sel})")
                        break
                except Exception:
                    continue

            if not clicked:
                try:
                    btns = page.locator("a, button").filter(
                        has_text=re.compile(r"^더보기$")
                    )
                    if btns.count() > 0 and btns.first.is_visible(timeout=1000):
                        btns.first.click()
                        page.wait_for_timeout(random.randint(1500, 2500))
                        clicked = True
                except Exception:
                    pass

            if not clicked:
                logger.info(f"더보기 버튼 없음 — {i}회 클릭 후 중단")
                break

        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(2000)

        # DOM에서 리뷰·키워드·날짜 추출
        try:
            dom = page.evaluate(r"""() => {
                const out = {
                    reviews: [], review_dates: [],
                    keywords: [], keyword_counts: [],
                    review_count: null
                };
                const full = document.body.innerText || '';

                // 리뷰 수
                const rcM = full.match(/방문자\s*리뷰\s*([\d,]+)/);
                if (rcM) out.review_count = parseInt(rcM[1].replace(/,/g, ''));

                // ── 키워드 + 카운트 ──────────────────────────────
                // 키워드와 카운트가 분리된 경우(예: <span>음식이 맛있어요</span><em>320</em>)
                // 또는 한 텍스트에 합쳐진 경우(예: "음식이 맛있어요 320")
                const KW_PARENT_SELS = [
                    '[class*="keyword_"] [class*="item"]',
                    '[class*="Keyword"] [class*="item"]',
                    '[class*="KeywordList"] li',
                    '[class*="keyword-list"] li',
                    '.pui__vn15t2', '.tO8Q6',
                ];
                const kwSeen = new Set();

                for (const sel of KW_PARENT_SELS) {
                    const els = document.querySelectorAll(sel);
                    if (els.length >= 2) {
                        for (const el of els) {
                            const txt = el.innerText?.trim().replace(/\n/g, ' ');
                            if (!txt || kwSeen.has(txt)) continue;
                            // "텍스트 숫자" 패턴
                            const cm = txt.match(/^(.+?)\s+(\d[\d,]*)$/);
                            if (cm && cm[1].length <= 20) {
                                kwSeen.add(txt);
                                out.keyword_counts.push({
                                    keyword: cm[1].trim(),
                                    count: parseInt(cm[2].replace(/,/g, ''))
                                });
                            } else if (txt.length >= 2 && txt.length <= 25) {
                                kwSeen.add(txt);
                                out.keywords.push(txt);
                            }
                            if (out.keyword_counts.length + out.keywords.length >= 20) break;
                        }
                        if (out.keyword_counts.length + out.keywords.length > 0) break;
                    }
                }

                // fallback: 단순 텍스트 키워드
                if (out.keyword_counts.length + out.keywords.length === 0) {
                    const KW_SELS = ['span.P97gW', '[class*="keyword_"]', '[class*="Keyword"]',
                                     '[class*="pui__"] em', '[class*="chip"]', '[class*="tag_"]'];
                    for (const sel of KW_SELS) {
                        const els = document.querySelectorAll(sel);
                        if (els.length >= 2) {
                            for (const el of els) {
                                const t = el.innerText?.trim().replace(/\n/g, ' ');
                                if (t && t.length >= 2 && t.length <= 20 && !kwSeen.has(t)) {
                                    kwSeen.add(t);
                                    out.keywords.push(t);
                                    if (out.keywords.length >= 20) break;
                                }
                            }
                            if (out.keywords.length > 0) break;
                        }
                    }
                }

                // ── 리뷰 텍스트 + 날짜 ──────────────────────────
                const REVIEW_PARENT_SELS = [
                    'li.p6nnf', 'li[class*="pui__"]', '[class*="ReviewItem"]',
                    '[class*="review_item"]', '[class*="reviewItem"]',
                ];
                const rvSeen = new Set();

                for (const sel of REVIEW_PARENT_SELS) {
                    const items = document.querySelectorAll(sel);
                    if (items.length === 0) continue;
                    for (const item of items) {
                        // 텍스트
                        const textEl = item.querySelector('span.z6DVd, [class*="body"], [class*="text_"], [class*="zPfVt"]');
                        const t = (textEl?.innerText || item.innerText)?.trim();
                        if (!t || t.length < 10 || rvSeen.has(t)) continue;

                        // 날짜
                        const dateEl = item.querySelector('[class*="date"], [class*="time"], time');
                        const d = dateEl?.innerText?.trim() || '';

                        rvSeen.add(t);
                        out.reviews.push(t.substring(0, 300));
                        out.review_dates.push(d);
                        if (out.reviews.length >= 50) break;
                    }
                    if (out.reviews.length > 0) break;
                }

                // li fallback
                if (out.reviews.length === 0) {
                    for (const li of document.querySelectorAll('li')) {
                        if (li.querySelector('li')) continue;
                        const t = li.innerText?.trim();
                        if (t && t.length >= 20 && /[가-힣]{8,}/.test(t) && !rvSeen.has(t)) {
                            rvSeen.add(t);
                            out.reviews.push(t.substring(0, 300));
                            out.review_dates.push('');
                            if (out.reviews.length >= 30) break;
                        }
                    }
                }

                return out;
            }""")
            if dom:
                result.update(dom)
        except Exception as e:
            logger.warning(f"DOM 리뷰 추출 오류: {e}")

        # API 응답에서도 리뷰 보완
        _merge_reviews_from_captured(captured, result)

        browser.close()

    logger.info(
        f"리뷰 수집 완료: reviews={len(result['reviews'])}, "
        f"keywords={len(result['keywords'])}, keyword_counts={len(result['keyword_counts'])}, "
        f"review_count={result['review_count']}"
    )
    return result


def _merge_reviews_from_captured(captured: list, result: dict):
    """캡처된 API 응답에서 리뷰·키워드를 추가 병합."""
    for item in captured:
        _extract_reviews_from_api(item["data"], result)


def _extract_reviews_from_api(data, result: dict, depth: int = 0):
    if depth > 5 or not isinstance(data, dict):
        return
    for key in ("visitorReviews", "getReviews", "reviews", "visitReviews"):
        node = data.get(key)
        if isinstance(node, dict):
            items = node.get("items") or node.get("list") or []
            for item in items[:50]:
                if isinstance(item, dict):
                    body = (item.get("body") or item.get("content")
                            or item.get("text") or item.get("reviewContent"))
                    if body and str(body) not in result["reviews"]:
                        result["reviews"].append(str(body)[:300])
            if not result.get("review_count") and node.get("total"):
                try:
                    result["review_count"] = int(node["total"])
                except (TypeError, ValueError):
                    pass
            for kw in (node.get("keywords") or node.get("reviewKeyword") or []):
                if isinstance(kw, dict):
                    t = kw.get("keyword") or kw.get("text") or kw.get("name")
                    if t and t not in result["keywords"]:
                        result["keywords"].append(t)
    for v in data.values():
        if isinstance(v, dict):
            _extract_reviews_from_api(v, result, depth + 1)


# ─────────────────────────────────────────────────────────────────────────────
# 점수 계산
# ─────────────────────────────────────────────────────────────────────────────

def calc_score(data: dict) -> dict:
    """
    디지털 경쟁력 점수 (100점 만점) — 별점 없이 키워드 기반으로 계산.
    - 리뷰수      (40pt): 방문자 리뷰 수 log 스케일
    - 키워드건강도 (30pt): 키워드 수 + 선택 총횟수 기반
    - 정보완성도   (20pt): 상호명/업종/주소/전화 각 5pt
    - 바이럴건강도 (10pt): 방문자 리뷰 비율 (vs 블로그)
    """
    try:
        review_count = int(str(data.get("review_count") or 0).replace(",", ""))
    except (TypeError, ValueError):
        review_count = 0
    try:
        blog_count = int(str(data.get("blog_review_count") or 0).replace(",", ""))
    except (TypeError, ValueError):
        blog_count = 0

    kw_counts: list = data.get("keyword_counts") or []
    keywords: list  = data.get("keywords") or []

    # 리뷰수 (40pt): log10 스케일, 1000개 = 만점
    s_reviews = (round(min(math.log10(review_count) / math.log10(1000), 1.0) * 40, 1)
                 if review_count > 0 else 0)

    # 키워드건강도 (30pt): 키워드 종류 수(최대 15개) + 총 선택횟수(log 스케일)
    kw_variety = len(kw_counts) or len(keywords)
    kw_total_cnt = sum(k.get("count", 0) for k in kw_counts)
    s_kw_variety = round(min(kw_variety, 15) / 15 * 15, 1)
    s_kw_volume  = (round(min(math.log10(kw_total_cnt) / math.log10(500), 1.0) * 15, 1)
                    if kw_total_cnt > 0 else 0)
    s_keywords = s_kw_variety + s_kw_volume

    # 정보완성도 (20pt)
    s_info = sum([
        5 if data.get("name")     else 0,
        5 if data.get("category") else 0,
        5 if data.get("address")  else 0,
        5 if data.get("phone")    else 0,
    ])

    # 바이럴건강도 (10pt): 방문자 리뷰 비율
    total_rv = review_count + blog_count
    visitor_ratio = (review_count / total_rv) if total_rv > 0 else 0
    s_viral = round(visitor_ratio * 10, 1)

    total = s_reviews + s_keywords + s_info + s_viral
    grade = ("S" if total >= 85 else "A" if total >= 70
             else "B" if total >= 55 else "C" if total >= 40 else "D")
    return {
        "total": round(total, 1),
        "grade": grade,
        "breakdown": {
            "리뷰수": s_reviews,
            "키워드건강도": s_keywords,
            "정보완성도": s_info,
            "바이럴건강도": s_viral,
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# 메인 진입점
# ─────────────────────────────────────────────────────────────────────────────

def scrape_naver_place(url: str) -> dict:
    """
    네이버 플레이스 URL → 점포 데이터 수집.
    1단계: httpx 직접 요청으로 기본 정보 (봇 감지 없음)
    2단계: Playwright로 리뷰·키워드 수집 (더보기 클릭)
    """
    place_id = get_place_id(url)
    logger.info(f"place_id = {place_id}")

    # 1) 기본 정보 — httpx (봇 감지 우회)
    store = _fetch_basic_info(place_id)
    store["place_id"] = place_id

    # 2) 리뷰·키워드 — Playwright
    review_data = _crawl_reviews(place_id, max_more=5)

    # 병합
    rev_list: list = review_data.get("reviews") or []
    existing_rv = set(store.get("reviews") or [])
    for rv in rev_list:
        if rv not in existing_rv:
            store.setdefault("reviews", []).append(rv)
            existing_rv.add(rv)

    kw_list: list = review_data.get("keywords") or []
    existing_kw = set(store.get("keywords") or [])
    for kw in kw_list:
        if kw not in existing_kw:
            store.setdefault("keywords", []).append(kw)
            existing_kw.add(kw)

    for field in ("review_count", "blog_review_count"):
        if review_data.get(field) and not store.get(field):
            store[field] = review_data[field]

    # keyword_counts, review_dates 직접 복사
    if review_data.get("keyword_counts"):
        store["keyword_counts"] = review_data["keyword_counts"]
    if review_data.get("review_dates"):
        store["review_dates"] = review_data["review_dates"]

    logger.info(
        f"최종 수집: name={store.get('name')}, category={store.get('category')}, "
        f"address={store.get('address')}, phone={store.get('phone')}, "
        f"review_count={store.get('review_count')}, "
        f"reviews={len(store.get('reviews', []))}, keywords={len(store.get('keywords', []))}"
    )

    if not store.get("name"):
        raise RuntimeError(
            "점포 기본 정보를 수집하지 못했습니다. "
            "네이버 측 차단 또는 잘못된 URL일 수 있습니다."
        )

    store["source_url"] = url
    store["score"] = calc_score(store)
    return store


# ─────────────────────────────────────────────────────────────────────────────
# async 리뷰 수집 (진단 파이프라인용 — async_playwright)
# ─────────────────────────────────────────────────────────────────────────────

async def scrape_naver_reviews(url: str) -> list[str]:
    """
    네이버 플레이스 URL에서 방문자 리뷰 텍스트만 수집.
    async_playwright를 사용하므로 FastAPI BackgroundTasks / asyncio 환경에서 직접 호출 가능.
    """
    from playwright.async_api import async_playwright

    place_id = await asyncio.to_thread(get_place_id, url)
    review_url = f"https://m.place.naver.com/place/{place_id}/review/visitor"
    logger.info(f"리뷰 수집 시작: {review_url}")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=_CHROMIUM_ARGS)
        ctx = await browser.new_context(
            locale="ko-KR",
            user_agent=_UA,
            extra_http_headers={"Accept-Language": "ko-KR,ko;q=0.9"},
        )
        page = await ctx.new_page()

        try:
            await page.goto(review_url, wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(3000)
        except Exception as e:
            logger.warning(f"리뷰 페이지 로드 경고: {e}")
            await browser.close()
            return []

        # 더보기 클릭 (최대 3회)
        MORE_SELS = [
            "a.fvw7a", "button.fvw7a",
            "a[class*='more']", "button[class*='more']",
        ]
        for i in range(3):
            clicked = False
            for sel in MORE_SELS:
                try:
                    btn = page.locator(sel).first
                    if await btn.is_visible(timeout=1500):
                        await btn.click()
                        await page.wait_for_timeout(random.randint(1500, 2500))
                        clicked = True
                        logger.info(f"더보기 클릭 {i + 1}회 ({sel})")
                        break
                except Exception:
                    continue
            if not clicked:
                logger.info(f"더보기 버튼 없음 — {i}회 클릭 후 중단")
                break

        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await page.wait_for_timeout(1500)

        reviews: list[str] = await page.evaluate(r"""() => {
            const out = [];
            const seen = new Set();
            const SELS = [
                'li.p6nnf', 'li[class*="pui__"]',
                '[class*="ReviewItem"]', '[class*="review_item"]',
            ];
            for (const sel of SELS) {
                const items = document.querySelectorAll(sel);
                for (const item of items) {
                    const el = item.querySelector(
                        'span.z6DVd, [class*="body"], [class*="text_"], [class*="zPfVt"]'
                    );
                    const t = (el?.innerText || item.innerText)?.trim();
                    if (t && t.length >= 10 && !seen.has(t)) {
                        seen.add(t);
                        out.push(t.substring(0, 300));
                        if (out.length >= 50) break;
                    }
                }
                if (out.length > 0) break;
            }
            // li fallback
            if (out.length === 0) {
                for (const li of document.querySelectorAll('li')) {
                    if (li.querySelector('li')) continue;
                    const t = li.innerText?.trim();
                    if (t && t.length >= 20 && /[가-힣]{8,}/.test(t) && !seen.has(t)) {
                        seen.add(t);
                        out.push(t.substring(0, 300));
                        if (out.length >= 30) break;
                    }
                }
            }
            return out;
        }""")

        await browser.close()
        logger.info(f"리뷰 수집 완료: {len(reviews)}개 (place_id={place_id})")
        return reviews
