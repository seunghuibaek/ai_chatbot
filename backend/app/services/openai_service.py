import json
import re
import logging
from app.services.gemini_service import _generate

logger = logging.getLogger(__name__)


async def analyze_reviews_with_ai(reviews: list[str]) -> dict:
    """리뷰 텍스트를 Gemini로 분석하여 점포 진단서 JSON 반환."""
    if not reviews:
        return {
            "positive_trends": [],
            "negative_trends": ["분석할 리뷰 데이터가 없습니다."],
            "customer_satisfaction_score": 0,
            "action_items": ["네이버 플레이스에 방문자 리뷰를 쌓은 후 다시 시도하세요."],
        }

    reviews_summary = "\n".join(f"- {r}" for r in reviews[:50])

    prompt = f"""당신은 대한민국 최고의 소상공인 컨설팅 AI입니다.
다음은 어떤 매장의 네이버 플레이스 실제 리뷰들입니다. 이를 바탕으로 점포 진단서를 작성해주세요.

[리뷰 데이터]
{reviews_summary}

[요청 양식]
반드시 아래 JSON 형식으로만 답변하세요. 마크다운 코드블록 없이 순수 JSON만 반환하세요. 항목당 한국어로 작성하세요:
{{
    "positive_trends": ["긍정적인 점 3가지를 각각 한 문장으로"],
    "negative_trends": ["개선이 필요한 점 3가지를 각각 한 문장으로"],
    "customer_satisfaction_score": 85,
    "action_items": ["사장님이 당장 해야 할 행동 지침 3가지를 각각 한 문장으로"]
}}"""

    text, tokens = _generate(prompt)
    logger.info(f"Gemini 분석 완료 - tokens: {tokens}")

    clean = re.sub(r"```(?:json)?\s*", "", text).replace("```", "").strip()
    try:
        return json.loads(clean)
    except Exception:
        m = re.search(r"\{.*\}", clean, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except Exception:
                pass
    return {
        "positive_trends": [],
        "negative_trends": ["AI 분석 결과 파싱에 실패했습니다."],
        "customer_satisfaction_score": 0,
        "action_items": ["잠시 후 다시 시도해주세요."],
    }