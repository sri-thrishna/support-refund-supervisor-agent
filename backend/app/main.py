import hmac
import json
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import adapters, db, llm, service
from .adapters.stripe import verify_webhook
from .config import settings

log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    service.graph()
    yield


app = FastAPI(title="Customer Support Supervisor Agent", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Manager-Token"])


class SupportRequest(BaseModel):
    customer_id: str = Field(examples=["C-001"])
    message: str = Field(min_length=1, max_length=4000, examples=["I want a refund for ORD-1001, the left earcup crackles"])


class Decision(BaseModel):
    approved: bool
    manager: str = Field(min_length=1)
    note: str = ""


def require_manager(x_manager_token: str = Header(default="")):
    if not hmac.compare_digest(x_manager_token, settings.manager_token):
        raise HTTPException(401, "Invalid manager token")


@app.get("/health")
def health():
    return {"status": "ok", "llm": "domo-ai" if llm.enabled() else "offline-heuristics",
            "model": settings.domo_ai_model or "domo-default", "backends": adapters.describe()}


@app.post("/webhooks/stripe", include_in_schema=False)
async def stripe_webhook(request: Request, stripe_signature: str = Header(default="")):
    """Stripe tells us the final state of a refund (e.g. pending -> succeeded/failed)."""
    if not settings.stripe_webhook_secret:
        raise HTTPException(404)
    payload = await request.body()
    if not verify_webhook(payload, stripe_signature, settings.stripe_webhook_secret):
        raise HTTPException(400, "Invalid signature")
    event = json.loads(payload)
    if event.get("type", "").startswith("refund."):
        obj = event["data"]["object"]
        db.execute("UPDATE refunds SET provider_status=? WHERE provider_ref=?", obj.get("status"), obj.get("id"))
        log.info("stripe %s %s -> %s", event["type"], obj.get("id"), obj.get("status"))
    return {"received": True}


@app.post("/support/requests")
def create_request(req: SupportRequest):
    return service.submit(req.customer_id, req.message)


@app.get("/support/requests/{thread_id}")
def get_request(thread_id: str):
    try:
        return service.get_request(thread_id)
    except KeyError:
        raise HTTPException(404, "Request not found") from None


@app.get("/approvals", dependencies=[Depends(require_manager)])
def list_approvals(status: str = "pending"):
    return service.pending_approvals(status)


@app.post("/approvals/{thread_id}/decision", dependencies=[Depends(require_manager)])
def decide(thread_id: str, d: Decision):
    try:
        return service.decide(thread_id, d.approved, d.manager, d.note)
    except KeyError:
        raise HTTPException(404, "Approval not found") from None
    except service.NotPending:
        raise HTTPException(409, "Approval already decided") from None


@app.get("/customers")
def customers():
    return service.list_customers()


@app.get("/customers/{customer_id}/memory")
def memory(customer_id: str):
    m = service.customer_memory(customer_id)
    if not m:
        raise HTTPException(404, "Customer not found")
    return m
