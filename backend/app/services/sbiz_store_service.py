"""상가(상권)정보 API(sdsc2) 연동.

"광교 상권 분석해줘"처럼 지역명이 들어간 상권 질문이 오면, 해당 행정동의 점포 목록을
API에서 받아 업종 구성·점포 수 등을 서버에서 직접 집계하고, 그 결과를 AI 검색 질의에
[상권 데이터] 블록으로 붙인다. 웹 검색만으로는 상권 수치가 거의 잡히지 않아(소상공인365는
동적 페이지라 검색에 노출되지 않음) 답변이 부실해지는 문제를 보완하기 위한 것이다.

API: https://apis.data.go.kr/B553077/api/open/sdsc2 (공공데이터포털, SBIZ_API_KEY)
"""
import logging
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

_BASE_URL = "https://apis.data.go.kr/B553077/api/open/sdsc2/storeListInDong"
_PAGE_SIZE = 1000
_MAX_PAGES = 10            # 행정동당 최대 1만 점포 (대부분 1천~4천 점포)
_TIMEOUT = 20.0
_CACHE_TTL = 24 * 3600     # 데이터는 분기 단위로 갱신되므로 하루 캐시로 충분



def _service_key() -> str:
    key = settings.SBIZ_API_KEY
    return unquote(key) if "%" in key else key  # 포털의 Encoding 키를 넣어도 이중 인코딩되지 않도록


def match_areas(query: str) -> tuple[str, list[str]] | None:
    """질의에서 지역명을 찾아 (표시용 지역명, 행정동 목록)을 반환한다."""
    for alias in _SORTED_ALIASES:
        if alias in query:
            return alias, _AREA_ALIASES[alias]
    return None


def is_trade_area_query(query: str) -> bool:
    return bool(settings.SBIZ_API_KEY) and any(w in query for w in _TRIGGER_WORDS) and match_areas(query) is not None


def _fetch_page(client: httpx.Client, adong_cd: str, page: int) -> dict:
    r = client.get(_BASE_URL, params={
        "serviceKey": _service_key(), "divId": "adongCd", "key": adong_cd,
        "numOfRows": _PAGE_SIZE, "pageNo": page, "type": "json",
    })
    r.raise_for_status()
    return r.json()


def _fetch_dong(adong_cd: str) -> list[dict]:
    with _cache_lock:
        hit = _cache.get(adong_cd)
        if hit and time.time() - hit[0] < _CACHE_TTL:
            return hit[1]

    with httpx.Client(timeout=_TIMEOUT) as client:
        first = _fetch_page(client, adong_cd, 1)
        body = first.get("body") or {}
        items = list(body.get("items") or [])
        total = int(body.get("totalCount") or 0)
        pages = min(_MAX_PAGES, -(-total // _PAGE_SIZE))
        if pages > 1:
            with ThreadPoolExecutor(max_workers=pages - 1) as ex:
                for data in ex.map(lambda p: _fetch_page(client, adong_cd, p), range(2, pages + 1)):
                    items.extend((data.get("body") or {}).get("items") or [])
    stdr = (first.get("header") or {}).get("stdrYm", "")
    for it in items:
        it["_stdrYm"] = stdr

    with _cache_lock:
        _cache[adong_cd] = (time.time(), items)
    return items


def _pct(n: int, total: int) -> str:
    return f"{n / total * 100:.1f}%" if total else "0%"


def _top(counter: Counter, total: int, n: int) -> str:
    return "\n".join(f"  - {name}: {cnt:,}개 ({_pct(cnt, total)})" for name, cnt in counter.most_common(n) if name)


def build_trade_area_context(query: str) -> str:
    """상권 질문이면 [상권 데이터] 블록을, 아니거나 조회 실패 시 빈 문자열을 반환한다."""
    if not is_trade_area_query(query):
        return ""
    area, dongs = match_areas(query)
    try:
        with ThreadPoolExecutor(max_workers=len(dongs)) as ex:
            per_dong = dict(zip(dongs, ex.map(lambda d: _fetch_dong(_ADONG[d]), dongs)))
    except Exception as e:
        logger.warning("상가(상권)정보 API 조회 실패 (%s): %s", area, e)
        return ""

    stores = [s for items in per_dong.values() for s in items]
    total = len(stores)
    if not total:
        return ""

    stdr = next((s.get("_stdrYm") for s in stores if s.get("_stdrYm")), "")
    stdr_label = f"{stdr[:4]}년 {stdr[4:]}월" if len(stdr) == 6 else "최신"
    lcls = Counter(s.get("indsLclsNm", "").strip() for s in stores)
    mcls = Counter(s.get("indsMclsNm", "").strip() for s in stores)
    scls = Counter(s.get("indsSclsNm", "").strip() for s in stores)
    branch = sum(1 for s in stores if (s.get("brchNm") or "").strip())
    floors = Counter((s.get("flrNo") or "").strip() for s in stores)
    first_floor = floors.get("1", 0)
    known_floor = sum(c for f, c in floors.items() if f)

    buildings = Counter((s.get("bldNm") or "").strip() for s in stores)

    food = [s for s in stores if s.get("indsLclsNm", "").strip() == "음식"]
    food_scls = Counter(s.get("indsSclsNm", "").strip() for s in food)

    dong_lines = "\n".join(f"  - {d}: {len(items):,}개" for d, items in per_dong.items())
    building_top = ", ".join(f"{b}({c})" for b, c in buildings.most_common(8) if b and c >= 10)

    lines = [
        "",
        "",
        f"[상권 데이터 — 소상공인시장진흥공단 상가(상권)정보, {stdr_label} 기준, 서버에서 API로 직접 조회·집계]",

        f"- 등록 점포 수: 총 {total:,}개",
        dong_lines,
        "- 업종 대분류 구성:",
        _top(lcls, total, 10),
        "- 업종 중분류 상위 10:",
        _top(mcls, total, 10),
        "- 업종 소분류 상위 15:",
        _top(scls, total, 15),
    ]
    if food:
        lines += [f"- 음식업 세부 구성 (음식업 {len(food):,}개 중 상위 10):", _top(food_scls, len(food), 10)]
    lines += [
        f"- 지점명 등록 점포(프랜차이즈·체인 추정): {branch:,}개 ({_pct(branch, total)})",
    ]
    if known_floor:
        lines.append(f"- 1층 점포 비율: {_pct(first_floor, known_floor)} (층 정보가 있는 {known_floor:,}개 기준)")
    lines += ["- 점포가 많은 도로 상위 5:", _top(roads, total, 5)]
    if building_top:
        lines.append(f"- 점포 밀집 건물: {building_top}")
    lines.append("※ 위 수치는 등록 상가업소 기준이며 매출·유동인구 데이터는 포함되지 않습니다.")
    return "\n".join(lines)
