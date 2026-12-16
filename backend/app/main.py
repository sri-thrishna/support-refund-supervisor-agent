import hmac
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import db, llm, service
from .config import settings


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
    return {"status": "ok", "llm": "domo-ai" if llm.enabled() else "offline-heuristics", "model": settings.domo_ai_model or "domo-default"}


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
