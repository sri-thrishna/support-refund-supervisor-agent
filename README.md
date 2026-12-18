# Customer Support Supervisor Agent

A customer-support agent built with **LangGraph** and **FastAPI** that demonstrates two core agent patterns:

- **Memory**: long-term, per-customer interaction history that the agent uses to handle follow-ups.
- **Human-in-the-loop (HITL)**: risky refunds and replacements pause the graph until a manager approves or rejects them.

The LLM only classifies intent and phrases replies. All business decisions (eligibility, refunds, replacements) are made by deterministic code, so the model never moves money. The app also runs **fully offline** with keyword heuristics when no LLM credentials are set.

## Use Case

### Business problem

E-commerce support teams handle a high volume of repetitive requests (order tracking, complaints, refunds, replacements). Full automation is risky: an LLM that can issue refunds directly is exposed to misclassification, prompt injection, and fraud. Fully manual handling is slow and expensive. Support agents also lack continuity: a customer who writes back about an earlier complaint is often treated as a new case.

### Solution

A supervisor agent triages each inbound message and resolves the routine cases on its own. It escalates only the high-risk financial actions to a human manager. The design rests on three principles:

1. **Separation of reasoning and authority.** The LLM interprets language (intent, order ID, reply wording). Deterministic code in `app/tools.py` enforces policy and executes refunds and replacements. The model has no direct path to move money.
2. **Risk-based human oversight.** Low-risk actions complete automatically. Requests that are eligible but flagged (high value, or a customer with frequent recent refunds) suspend the workflow through a LangGraph `interrupt` and wait for a manager decision.
3. **Persistent customer memory.** Every interaction is recorded. The agent uses that history to resolve follow-ups such as "any update on my earlier complaint?" without asking the customer to repeat details.

### Example scenarios

| Scenario | Agent behavior |
|---|---|
| "Where is ORD-1003?" | Looks up the order, verifies it belongs to the customer, and replies with status and tracking. |
| Refund of a $19.99 delivered order | Passes policy checks, below the auto limit, so the refund is issued automatically. |
| Refund of a $129.99 order | Eligible but above the auto limit, so the workflow pauses and a manager approves or rejects. The customer is then notified. |
| Refund request from a customer with 3 recent refunds | Flagged `frequent_refunds`, so it is routed to a manager regardless of amount. |
| Refund outside the 30-day window | Denied by policy with an explanation. No human time is spent. |
| "Following up on my earlier complaint" | Retrieves the prior case from memory and offers a refund or replacement. |

### Why this architecture

- **Durable human-in-the-loop.** Checkpointing in SQLite means a paused request survives restarts and can be resumed hours or days later, when the manager responds.
- **Auditability.** Each refund records who approved it (`auto` or `manager:<name>`), and each approval records the decider, note, and timestamps.
- **Safe failure modes.** Any LLM error or missing credentials falls back to keyword heuristics and templated replies, so the system degrades gracefully instead of failing.
- **Duplicate protection.** Approvals are claimed atomically and refund/replacement operations are idempotent per order, so retries and double-clicks cannot cause double payouts.

### Intended audience

This project is a reference implementation for engineers learning production patterns for agent memory and human-in-the-loop approval workflows. It is applicable to any domain where an AI agent proposes actions that need a controlled approval step (refunds, credits, account changes, procurement).

## How it works

```
START -> load_context -> classify -> route by intent
                                      |- order_status -> reply
                                      |- complaint    -> log + offer options
                                      |- followup     -> recall earlier case
                                      |- other        -> ask for details
                                      '- refund / replacement -> evaluate (policy check)
                                             |- not eligible        -> deny
                                             |- eligible, low risk  -> execute (auto)
                                             '- eligible, flagged   -> human_approval (interrupt)
                                                    |- approved -> execute
                                                    '- rejected -> rejected
                          every path ends in: remember -> END
```

**Approval is required** when a refund or replacement is eligible but flagged:

| Flag | Trigger |
|---|---|
| `above_auto_limit` | Order amount is greater than `AUTO_REFUND_LIMIT` (default $50) |
| `frequent_refunds` | Customer has 3 or more refunds in the last 90 days |

**Policy denials** include: order not found, order belongs to another customer, order not yet delivered, outside the `REFUND_WINDOW_DAYS` window (default 30), already refunded, or replacement already issued.

**Memory**: every request is stored in the `interactions` table. Later messages such as "following up on my earlier complaint" resolve the order and case from that history.

**Safety details**
- Graph state is checkpointed in SQLite, so a paused request survives restarts.
- Approval decisions are claimed atomically, so a double-click cannot resume the graph twice (the second call returns `409`).
- `issue_refund` and `issue_replacement` are idempotent per order.
- Customers can only look up their own orders.
- The manager token is compared in constant time.

## Error handling and step limits

The agent stops or recovers on failure instead of hanging, looping, or crashing (`backend/app/resilience.py`).

| Mechanism | Behavior |
|---|---|
| **Step limit** | `MAX_STEPS` (default 25) is passed to LangGraph as `recursion_limit`. Exceeding it ends the thread with outcome `step_limit` and a safe reply. |
| **Retries** | Every node except `remember` retries transient errors (`NODE_RETRIES`, default 2, with backoff). Retrying is safe because nodes are idempotent. |
| **Graceful failure** | A persistent or unexpected error sets `state.error`, skips to `remember`, and replies "passed to our team". The failure is stored in customer memory. |
| **Self-correction** | If the classifier returns an order id that does not exist, it is re-asked with a corrective hint (`MAX_CLASSIFY_ATTEMPTS`, default 3). |
| **Loop detection** | The same `intent|order_id` answer twice stops the correction loop early. |
| **Failure injection** | `FAULT_INJECT="execute=1,classify=always"` makes a node fail N times (or forever). Used in `tests/test_resilience.py`. |

## Project layout

```
.
├── backend/                 FastAPI + LangGraph service
│   ├── app/
│   │   ├── main.py          Routes, CORS, manager-token auth
│   │   ├── service.py       Runs graph threads; registers and decides approvals
│   │   ├── graph.py         LangGraph workflow (nodes, routing, interrupt)
│   │   ├── tools.py         Deterministic business logic: policy, refunds, memory
│   │   ├── llm.py           Domo AI Services client with offline fallback
│   │   ├── db.py            SQLite schema, helpers, seed data
│   │   └── config.py        Environment-based settings
│   ├── tests/               pytest suite
│   ├── pyproject.toml       ruff + pytest config
│   └── requirements*.txt
├── frontend/                React + TypeScript (Vite) web app
│   └── src/
│       ├── api/             Typed fetch client and endpoint wrappers
│       ├── features/
│       │   ├── chat/        Customer conversation + memory panel
│       │   └── approvals/   Manager queue, decision form, token gate
│       ├── components/      Shared UI (badges, banners, error boundary)
│       ├── hooks/           usePolling, useSessionState
│       └── lib/             Formatting helpers
├── scripts/                 precheck.mjs (quality gate), setup-hooks.mjs
├── .githooks/               pre-commit, commit-msg, pre-push
└── docker-compose.yml
```

## Frontend

A single-page app with two views that map to the two actors in the use case:

- **Customer support**: pick a customer, chat with the agent, and watch the **memory panel** (orders, refunds in the last 90 days, past interactions). Requests held for approval show an "Awaiting manager approval" state and update automatically once a manager decides.
- **Manager approvals**: sign in with the manager token (kept in `sessionStorage` for the tab only), review the queue with amount, risk flags, the customer's reason and history, then approve or reject. Rejections require a note. The nav badge shows the pending count, and the queue refreshes automatically.

Stack: React 19, TypeScript (strict), Vite, Vitest + Testing Library, oxlint. There are no UI framework dependencies. Errors, loading, empty states and keyboard/ARIA behavior are handled in each view.

## Setup

Requirements: Python 3 (developed on 3.14) and Node.js 22+.

```powershell
# Backend
python -m venv .venv
.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements-dev.txt
copy backend\.env.example backend\.env   # macOS/Linux: cp backend/.env.example backend/.env

# Frontend
cd frontend; npm ci; cd ..

# Git hooks (one time per clone)
node scripts/setup-hooks.mjs
```

> **Windows note:** `npm run ...` goes through `cmd.exe`, which breaks if the checkout path contains `&` (for example `Memory & HITL`). Rename the folder, or use `node scripts/precheck.mjs`, which avoids the shell.

### Configuration

Backend settings are environment variables, loaded from `backend/.env`. The frontend reads `VITE_API_BASE_URL` (default `/api`, proxied to the backend in dev).

| Variable | Default | Description |
|---|---|---|
| `DOMO_INSTANCE` | *(blank)* | The `acme` in `acme.domo.com`. Blank = offline mode |
| `DOMO_DEVELOPER_TOKEN` | *(blank)* | Domo developer token. Blank = offline mode |
| `DOMO_AI_MODEL` | *(blank)* | Optional model, e.g. `domo.domo_ai.domogpt-chat-small-v1:anthropic`. Blank = Domo default |
| `MANAGER_TOKEN` | `dev-manager-token` | Secret for manager endpoints. **Change this outside local dev** |
| `AUTO_REFUND_LIMIT` | `50` | Amounts above this need approval |
| `REFUND_WINDOW_DAYS` | `30` | Days after delivery that refunds are allowed |
| `DB_PATH` | `data/support.db` | Business data and memory |
| `CHECKPOINT_DB_PATH` | `data/checkpoints.db` | LangGraph checkpoints |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Browser origins allowed to call the API |

If `DOMO_INSTANCE` and `DOMO_DEVELOPER_TOKEN` are both set, classification and reply drafting use `POST https://<instance>.domo.com/api/ai/v1/text/generation`. Any LLM error falls back to the offline heuristics and templates. Never commit your real `.env`.

## Run

```powershell
# Terminal 1: API (http://127.0.0.1:8000, docs at /docs)
cd backend; uvicorn app.main:app --reload

# Terminal 2: web app (http://localhost:5173)
cd frontend; npm run dev
```

The database is created and seeded on first start. Or run both with Docker (`docker compose up --build`, app at http://localhost:8080; copy `backend/.env.example` to `backend/.env` first).

### Seed data

| Customer | Scenario |
|---|---|
| `C-001` Alice | `ORD-1001` ($129.99, recent) needs approval. `ORD-1002` is outside the refund window. Has a prior crackling-earcup complaint |
| `C-002` Bob | `ORD-1003` is still shipped. `ORD-1004` ($19.99) is auto-approved |
| `C-003` Carol | 3 recent refunds, so `ORD-1005` ($89) is flagged `frequent_refunds` |

## API

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/health` | none | Status and active LLM mode |
| `POST` | `/support/requests` | none | Submit a customer message |
| `GET` | `/support/requests/{thread_id}` | none | Check a request's status |
| `GET` | `/approvals?status=pending` | manager | List approvals |
| `POST` | `/approvals/{thread_id}/decision` | manager | Approve or reject |
| `GET` | `/customers` | none | List customers (id, name, tier) |
| `GET` | `/customers/{customer_id}/memory` | none | Customer profile, orders, history |

Manager endpoints need an `X-Manager-Token` header.

### Example walkthrough

```bash
# 1. A refund above the auto limit pauses for approval
curl -X POST localhost:8000/support/requests -H "Content-Type: application/json" \
  -d '{"customer_id":"C-001","message":"I want a refund for ORD-1001, the left earcup crackles"}'
# -> {"thread_id":"req-...","status":"awaiting_approval", ...}

# 2. A manager reviews the queue
curl localhost:8000/approvals -H "X-Manager-Token: dev-manager-token"

# 3. The manager decides; the graph resumes
curl -X POST localhost:8000/approvals/<thread_id>/decision \
  -H "X-Manager-Token: dev-manager-token" -H "Content-Type: application/json" \
  -d '{"approved":true,"manager":"dana","note":"verified defect"}'
# -> {"status":"completed","outcome":"refund_issued", ...}
```

Possible `outcome` values: `answered`, `logged`, `needs_info`, `denied`, `refund_issued`, `replacement_issued`, `rejected_by_manager`, `rejected`.

## Quality gates

`node scripts/precheck.mjs` runs everything the pipeline runs: ruff, pytest, oxlint, `tsc`, Vitest and a production build. Use `--fast` for lint and types only.

| When | What runs |
|---|---|
| `git commit` (pre-commit) | Blocks committing `.env`; ruff, oxlint, `tsc` |
| `git commit` (commit-msg) | Enforces [Conventional Commits](https://www.conventionalcommits.org) (`feat(frontend): ...`) |
| `git push` (pre-push) | Full gate: backend lint + tests, frontend lint + types + tests + build |
| Pull request / push to `main` | Same checks in GitHub Actions (`.github/workflows/ci.yml`) |

Run suites individually:

```powershell
cd backend;  pytest                 # also: ruff check .
cd frontend; npm test               # also: npm run lint, npm run typecheck, npm run build
```

The backend tests cover order status, cross-customer access, auto-approval, policy denial, the approve and reject paths, double-decision protection, token auth, memory follow-ups, CORS and the Domo AI request format. The frontend tests cover the chat flow, the held-for-approval state, the manager sign-in gate, and approve/reject/401 handling.

## Notes and limitations

- This is a learning project. Customer endpoints have no authentication, so add real customer auth before production use.
- `MANAGER_TOKEN` is a single shared secret, not per-manager identity.
- SQLite is used for simplicity; use a server database and a Postgres checkpointer for multi-instance deployments.
