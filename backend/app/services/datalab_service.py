"""
네이버 DataLab 검색 트렌드 API 클라이언트.
NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 미설정 시 None 반환 (graceful skip).
API 키 발급: https://developers.naver.com/apps/#/register
"""
import logging
from datetime import datetime, timedelta
import httpx

logger = logging.getLogger(__name__)

_DATALAB_URL = "https://openapi.naver.com/v1/datalab/search"


def get_search_trend(keywords: list[str], group_name: str, client_id: str, client_secret: str) -> dict | None:
    """
    네이버 DataLab 검색 트렌드 조회 (최근 12주).
    반환: {"results": [{"title": ..., "data": [{"period": "YYYY-MM-DD", "ratio": float}]}]}
    실패 시 None 반환.
    """
    if not client_id or not client_secret:
        return None

    kw_list = [k for k in keywords if k][:5]
    if not kw_list:
        return None

    end_date = datetime.now()
    start_date = end_date - timedelta(weeks=12)

    body = {
        "startDate": start_date.strftime("%Y-%m-%d"),
        "endDate": end_date.strftime("%Y-%m-%d"),
        "timeUnit": "week",
        "keywordGroups": [{"groupName": group_name, "keywords": kw_list}],
    }

    headers = {
        "X-Naver-Client-Id": client_id,
        "X-Naver-Client-Secret": client_secret,
        "Content-Type": "application/json",
    }

    try:
        with httpx.Client(timeout=10) as client:
            resp = client.post(_DATALAB_URL, headers=headers, json=body)
            if resp.status_code == 200:
                return resp.json()
            logger.warning(f"DataLab API {resp.status_code}: {resp.text[:200]}")
    except Exception as e:
        logger.warning(f"DataLab API 오류: {e}")

    return None


def build_trend_keywords(category: str | None) -> list[str]:
    """업종에서 DataLab 검색 키워드 생성."""
    base = []
    if category:
        base.append(category)
    return base[:5]
