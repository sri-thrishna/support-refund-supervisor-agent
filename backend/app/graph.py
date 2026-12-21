"""LangGraph supervisor: classify -> route -> policy check -> human approval (interrupt) -> execute -> reply -> remember."""
import os
import sqlite3
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from . import llm, tools
from .config import settings
from .resilience import or_error, safe_node


class SupportState(TypedDict, total=False):
    thread_id: str
    customer_id: str
    message: str
    channel: str  # "chat" (default) or "mcp": an external agent asked for a structured action
    customer: dict
    history: list[dict]
    intent: str
    order_id: str | None
    reason: str
    order: dict | None
    eligibility: dict
    approval: dict
    outcome: str
    response: str
    error: str | None  # set by safe_node when a node fails for good; routes the run to `remember`
    attempts: int  # classify attempts so far (self-correction loop)
    seen: list[str]  # "intent|order_id" signatures already tried (loop detection)
    correction: str  # hint fed back to the classifier on a retry


def load_context(state: SupportState) -> dict:
    customer = tools.get_customer(state["customer_id"])
    if not customer:
        return {"customer": {}, "history": [], "intent": "unknown_customer",
                "outcome": "rejected", "response": "We couldn't find that customer account."}
    out = {"customer": customer, "history": tools.customer_history(state["customer_id"])}
    if state.get("channel") == "mcp":  # intent and order id arrive structured; no LLM classification
        out["order"] = tools.get_order(state.get("order_id"))
    return out


def classify(state: SupportState) -> dict:
    res = llm.classify(state["message"], state.get("history", []), state.get("correction", ""))
    order_id = res.order_id
    if not order_id:  # fall back to the customer's most recent order mentioned in memory
        order_id = next((h["order_id"] for h in state.get("history", []) if h["order_id"]), None) \
            if res.intent in ("followup", "refund", "replacement") else None
    return {"intent": res.intent, "order_id": order_id, "reason": res.reason or state["message"][:200],
            "order": tools.get_order(order_id), "attempts": state.get("attempts", 0) + 1,
            "seen": [*state.get("seen", []), f"{res.intent}|{order_id}"]}


def validate_classification(state: SupportState) -> dict:
    """Self-correction: an order id that doesn't exist is likely a misread, so ask the classifier again.

    The loop is bounded twice: by MAX_CLASSIFY_ATTEMPTS, and by loop detection (the same answer
    twice means retrying again cannot help).
    """
    if not state.get("order_id") or state.get("order"):
        return {"correction": ""}
    sig = state["seen"][-1]
    if state["attempts"] >= settings.max_classify_attempts or sig in state["seen"][:-1]:
        return {"correction": ""}  # give up retrying; downstream asks the customer for the order number
    owned = ", ".join(o["id"] for o in tools.customer_orders(state["customer_id"])) or "none"
    return {"correction": f"Order '{state['order_id']}' does not exist. This customer's orders: {owned}. "
                          "Use one of them only if the message clearly refers to it, otherwise use null."}


def route_validation(state: SupportState) -> str:
    return "classify" if state.get("correction") else route_intent(state)


def route_intent(state: SupportState) -> str:
    return {"order_status": "order_status", "complaint": "complaint", "followup": "followup",
            "refund": "evaluate", "replacement": "evaluate"}.get(state["intent"], "other")


def order_status(state: SupportState) -> dict:
    o = state.get("order")
    if not o or o["customer_id"] != state["customer_id"]:
        return {"outcome": "needs_info", "response": "Could you share your order number (e.g. ORD-1001) so I can check it?"}
    fb = f"Order {o['id']} ({o['item']}) is currently '{o['status']}'. Tracking number: {o['tracking']}."
    return {"outcome": "answered", "response": llm.draft_reply(fb, fb)}


def complaint(state: SupportState) -> dict:
    past = [h for h in state.get("history", []) if h["intent"] == "complaint"]
    note = f" I can see this isn't your first report ({len(past)} earlier)." if past else ""
    fb = (f"I'm sorry about this.{note} I've logged your complaint"
          f"{' for order ' + state['order_id'] if state.get('order_id') else ''}. "
          "If you'd like a refund or a replacement, just let me know.")
    return {"outcome": "logged", "response": llm.draft_reply(
        f"Complaint logged. Prior complaints: {len(past)}. Offer refund or replacement. Issue: {state['reason']}", fb)}


def followup(state: SupportState) -> dict:
    past = [h for h in state.get("history", []) if h["intent"] in ("complaint", "refund", "replacement")]
    if not past:
        return {"outcome": "needs_info", "response": "I don't see an earlier complaint on your account. Could you give me more details?"}
    last = past[0]
    fb = (f"I found your earlier {last['intent']} from {last['created_at'][:10]}"
          f"{' about order ' + last['order_id'] if last['order_id'] else ''}: \"{last['summary']}\" "
          f"(status: {last['outcome']}). Would you like a refund or replacement?")
    return {"outcome": "answered", "response": llm.draft_reply(f"Previous case: {last}", fb)}


def other(state: SupportState) -> dict:
    return {"outcome": "needs_info", "response": "I can help with order status, complaints, refunds and replacements. What do you need?"}


def evaluate(state: SupportState) -> dict:
    action = state["intent"]
    order = state.get("order")
    if not order:
        return {"outcome": "needs_info", "eligibility": {"eligible": False, "problems": ["no order"], "flags": [], "needs_approval": False},
                "response": f"Which order is this {action} for? Please share the order number."}
    e = tools.check_eligibility(order, state["customer_id"], action)
    if state.get("channel") == "mcp" and e["eligible"]:
        # Tool-access boundary: an external agent may only *request* money movement. Every MCP
        # request goes to a human, whatever the amount, so the auto-approval limit never applies.
        e = {**e, "flags": [*e["flags"], "agent_request"], "needs_approval": True}
    return {"eligibility": e}


def route_eligibility(state: SupportState) -> str:
    e = state["eligibility"]
    if state.get("outcome") == "needs_info":
        return "remember"
    if not e["eligible"]:
        return "deny"
    return "human_approval" if e["needs_approval"] else "execute"


def deny(state: SupportState) -> dict:
    problems = " ".join(state["eligibility"]["problems"])
    fb = f"I'm sorry, I can't process this {state['intent']}: {problems}"
    return {"outcome": "denied", "response": llm.draft_reply(f"Request denied by policy. Reasons: {problems}", fb)}


def human_approval(state: SupportState) -> dict:
    """Pauses the graph. Nothing before `interrupt` has side effects, so re-execution on resume is safe."""
    o = state["order"]
    decision = interrupt({
        "action": state["intent"], "customer_id": state["customer_id"], "order_id": o["id"],
        "item": o["item"], "amount": o["amount"], "reason": state["reason"],
        "flags": state["eligibility"]["flags"],
        "customer_history": state.get("history", [])[:5],
    })
    return {"approval": decision}


def route_approval(state: SupportState) -> str:
    return "execute" if state["approval"].get("approved") else "rejected"


def rejected(state: SupportState) -> dict:
    note = state["approval"].get("note") or "it didn't meet our approval criteria"
    fb = f"Thank you for your patience. After review, we're unable to approve your {state['intent']} because {note}."
    return {"outcome": "rejected_by_manager", "response": llm.draft_reply(f"Manager rejected request. Reason: {note}", fb)}


def execute(state: SupportState) -> dict:
    o = state["order"]
    approver = f"manager:{state['approval']['manager']}" if state.get("approval") else "auto"
    if state["intent"] == "refund":
        r = tools.issue_refund(o, approver)
        fb = f"Your refund of ${r['amount']:.2f} for order {o['id']} has been approved and issued."
    else:
        tools.issue_replacement(o, approver)
        fb = f"A replacement for order {o['id']} ({o['item']}) has been approved and will ship shortly."
    return {"outcome": f"{state['intent']}_issued", "response": llm.draft_reply(fb, fb)}


def remember(state: SupportState) -> dict:
    if state.get("customer"):
        tools.remember(state["customer_id"], state["thread_id"], state.get("intent", "unknown"), state.get("order_id"),
                       state.get("reason", ""), state.get("outcome", ""))
    return {}


def route_context(state: SupportState) -> str:
    if state.get("intent") == "unknown_customer":
        return "remember"
    return "evaluate" if state.get("channel") == "mcp" else "classify"


def build_graph(checkpointer=None):
    g = StateGraph(SupportState)
    for fn in (load_context, classify, validate_classification, order_status, complaint, followup, other,
               evaluate, deny, human_approval, rejected, execute):
        g.add_node(fn.__name__, safe_node(fn))
    g.add_node("remember", remember)  # not wrapped: it must still run after a failure
    g.add_edge(START, "load_context")
    g.add_conditional_edges("load_context", or_error(route_context), ["classify", "evaluate", "remember"])
    g.add_edge("classify", "validate_classification")
    g.add_conditional_edges("validate_classification", or_error(route_validation),
                            ["classify", "order_status", "complaint", "followup", "evaluate", "other", "remember"])
    g.add_conditional_edges("evaluate", or_error(route_eligibility), ["deny", "human_approval", "execute", "remember"])
    g.add_conditional_edges("human_approval", or_error(route_approval), ["execute", "rejected", "remember"])
    for n in ("order_status", "complaint", "followup", "other", "deny", "rejected", "execute"):
        g.add_edge(n, "remember")
    g.add_edge("remember", END)
    return g.compile(checkpointer=checkpointer)


def make_checkpointer() -> SqliteSaver:
    os.makedirs(os.path.dirname(settings.checkpoint_db_path) or ".", exist_ok=True)
    return SqliteSaver(sqlite3.connect(settings.checkpoint_db_path, check_same_thread=False))
