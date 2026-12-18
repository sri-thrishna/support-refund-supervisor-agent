"""Domo AI Services integration with deterministic offline fallbacks (works without an API key)."""
import json
import re
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from .config import settings

Intent = Literal["order_status", "complaint", "refund", "replacement", "followup", "other"]


class IntentResult(BaseModel):
    intent: Intent = Field(description="Primary intent of the customer message")
    order_id: str | None = Field(default=None, description="Order id like ORD-1001 if mentioned")
    reason: str = Field(default="", description="Short summary of the customer's issue")


_ORDER = re.compile(r"ORD-\d+", re.I)


def _heuristic(message: str) -> IntentResult:
    m = message.lower()
    oid = _ORDER.search(message)
    if re.search(r"refund|money back|reimburse", m):
        intent = "refund"
    elif re.search(r"replace|replacement|swap|exchange", m):
        intent = "replacement"
    elif re.search(r"\b(follow(ing)? up|any update|earlier complaint|previous complaint|last time|still waiting)\b", m):
        intent = "followup"
    elif re.search(r"where is|status|track|when will|arrive|delivery", m):
        intent = "order_status"
    elif re.search(r"broken|damaged|defect|not working|crackl|faulty|complain|terrible|poor", m):
        intent = "complaint"
    else:
        intent = "other"
    return IntentResult(intent=intent, order_id=oid.group(0).upper() if oid else None, reason=message[:200])


def enabled() -> bool:
    return bool(settings.domo_developer_token and settings.domo_instance)


def _generate(prompt: str) -> str:
    """POST /api/ai/v1/text/generation on the Domo instance, authenticated with the developer token."""
    body: dict = {"input": prompt}
    if settings.domo_ai_model:
        body["model"] = settings.domo_ai_model
    r = httpx.post(f"https://{settings.domo_instance}.domo.com/api/ai/v1/text/generation",
                   headers={"X-DOMO-Developer-Token": settings.domo_developer_token}, json=body, timeout=60)
    r.raise_for_status()
    data = r.json()
    text = (data.get("choices") or [{}])[0].get("output") or data.get("output") or ""
    return text.strip()


def classify(message: str, history: list[dict], hint: str = "") -> IntentResult:
    if not enabled():
        return _heuristic(message)
    try:
        hist = "\n".join(f"- {h['created_at'][:10]} {h['intent']} {h['order_id'] or ''}: {h['summary']}"
                         for h in history[:5]) or "none"
        out = _generate(
            "You triage e-commerce support messages. Classify the customer's primary intent as one of: "
            "order_status, complaint, refund, replacement, followup, other. Use 'followup' when they refer to a "
            "previous complaint. Extract the order id (like ORD-1001) if present, else use the order from history "
            "when the message clearly refers to it.\n"
            'Reply with ONLY a JSON object: {"intent": "...", "order_id": "..." or null, "reason": "short summary"}\n\n'
            f"Customer history:\n{hist}\n\nMessage: {message}"
            + (f"\n\nCORRECTION: your previous answer was rejected. {hint}" if hint else ""))
        m = re.search(r"\{.*\}", out, re.S)
        return IntentResult(**json.loads(m.group(0)))
    except Exception:
        return _heuristic(message)


def draft_reply(facts: str, fallback: str) -> str:
    """Let the model phrase the reply from verified facts only; fall back to a template."""
    if not enabled():
        return fallback
    try:
        return _generate(
            "You are a friendly customer support agent. Write a short (2-4 sentences) reply using ONLY the "
            "verified facts below. Do not invent policies, amounts, dates or promises.\n\nFacts:\n" + facts) or fallback
    except Exception:
        return fallback
