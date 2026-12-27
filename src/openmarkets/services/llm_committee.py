"""Optional OpenAI-compatible specialist analysis client."""
from __future__ import annotations

import json
import logging
from typing import Any
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)


def analyze_specialist(runtime: Any, report: dict[str, Any], market_data: dict[str, Any], challenges: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """Ask one specialist to assess supplied data; never accept unsupported evidence."""
    base_url = getattr(runtime, "llm_base_url", "").strip().rstrip("/")
    model = getattr(runtime, "llm_model", "").strip()
    if not base_url or not model:
        return None

    evidence = report.get("evidence", [])
    evidence_ids = [str(item.get("independence_key")) for item in evidence if isinstance(item, dict) and item.get("independence_key")]
    system = (
        "You are an independent market-analysis specialist. Analyze only the supplied market data and your assigned specialty. "
        "Do not invent prices, events, indicators, news, on-chain activity, or evidence. If data is insufficient, choose WAIT. "
        "Return only a JSON object with direction (BUY, SELL, HOLD, or WAIT), confidence (0 to 1), reason (brief string), "
        "and evidence_ids (array containing only IDs supplied to you). A directional opinion without cited supplied evidence is not actionable."
    )
    user = {
        "specialist": report.get("analyst"),
        "specialty": report.get("role"),
        "existing_assessment": {key: report.get(key) for key in ("direction", "confidence", "reason")},
        "market_data": market_data,
        "available_evidence_ids": evidence_ids,
        "opposing_arguments": challenges or [],
        "reassessment_instruction": "Reconsider your opening vote against the opposing arguments. Change direction only if your own supplied evidence supports the change; otherwise defend or qualify your original view.",
    }
    url = base_url if base_url.endswith("/chat/completions") else base_url + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    api_key = getattr(runtime, "llm_api_key", "")
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    payload = {"model": model, "temperature": 0.1, "messages": [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(user, ensure_ascii=False, default=str)}]}
    request = Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        configured_timeout = float(getattr(runtime, "llm_timeout", 30.0))
        pool_timeout = getattr(getattr(runtime, "execution", None), "timeout", configured_timeout)
        request_timeout = min(configured_timeout, float(pool_timeout) * 0.8)
        with urlopen(request, timeout=request_timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        result = json.loads(str(content).strip().removeprefix("```json").removesuffix("```").strip())
        direction = str(result.get("direction", "WAIT")).upper()
        if direction not in {"BUY", "SELL", "HOLD", "WAIT"}:
            return None
        confidence = float(result.get("confidence", 0.0))
        if not 0.0 <= confidence <= 1.0:
            return None
        cited = result.get("evidence_ids", [])
        if not isinstance(cited, list) or any(str(value) not in evidence_ids for value in cited):
            return None
        selected = [item for item in evidence if isinstance(item, dict) and str(item.get("independence_key")) in {str(value) for value in cited}]
        if direction in {"BUY", "SELL"} and not selected:
            direction = "WAIT"
            confidence = min(confidence, 0.2)
        return {"direction": direction, "confidence": confidence, "reason": str(result.get("reason", "LLM specialist assessment"))[:1000], "evidence": selected}
    except Exception as exc:
        logger.warning("LLM specialist assessment failed (%s)", type(exc).__name__)
        return None
