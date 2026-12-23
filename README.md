# Customer Support Supervisor Agent

A customer-support agent built with **LangGraph** and **FastAPI** that demonstrates two core agent patterns:

- **Memory**: long-term, per-customer interaction history that the agent uses to handle follow-ups.
- **Human-in-the-loop (HITL)**: risky refunds and replacements pause the graph until a manager approves or rejects them.
- **Enterprise SSO**: staff sign in with the company identity provider over OpenID Connect. The API accepts only valid access tokens and checks app roles, and approvals are recorded under the signed-in identity.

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
- Every route except `/health`, `/auth/config` and the signed Stripe webhook requires a valid SSO access token (see [Enterprise SSO](#enterprise-sso-oidc)).

## Enterprise SSO (OIDC)

Staff sign in with the client's identity provider (IdP). The app never sees a password. Any standards-compliant OIDC provider works: Microsoft Entra ID, Okta, Keycloak, Auth0, Google Workspace. For local development and tests, `backend/devidp/` is a small OIDC provider with test users.

```
 Browser (SPA, public client)             Identity provider                        API (resource server)
 1. "Sign in with SSO"
    make verifier, state, nonce
    ── /authorize?code_challenge=S256(verifier)&state&nonce ──▶
                                          2. user signs in (password, MFA…)
    ◀── 302 /auth/callback?code&state ──
 3. check state (CSRF)
    ── POST /token  code + verifier ──▶   4. check PKCE, issue tokens
    ◀── access_token (aud=support-api), id_token (aud=support-web, nonce)
 5. check id_token iss/aud/nonce
    ── Authorization: Bearer <access_token> ─────────────────────────────────▶ 6. verify signature (JWKS),
                                                                                  iss, aud, exp; read roles
                                                                               7. 401 / 403 / 200
```

### Authentication vs authorization

| | Question | Where | Failure |
|---|---|---|---|
| **Authentication** | Who are you? | The IdP proves it and signs a JWT. The API checks the signature against the IdP's JWKS and checks `iss`, `aud`, `exp`, `iat` and `sub`. | `401` with `WWW-Authenticate: Bearer` |
| **Authorization** | What may you do? | The API maps the token's `roles` claim to permissions (`app/auth.py`). | `403` naming the missing role |

| Role (assigned in the IdP) | Grants |
|---|---|
| `support.agent` | Customer support chat, customers, memory, request status |
| `support.manager` | The approval queue and decisions |
| *(none)* | Can sign in and call `/me`, nothing else. The UI explains how to get access. |

The manager who decides an approval is taken from the token (`preferred_username`), not from the request body. The audit trail (`decided_by`, `approved_by = manager:<user>`) therefore can't be spoofed by typing a different name.

### Design choices

- **Authorization code + PKCE, no client secret.** A browser app can't keep a secret. PKCE binds the code to the browser that started the sign-in, so an intercepted code is useless. Implicit flow and password grant are not supported (both are deprecated in OAuth 2.1).
- **`state` and `nonce`.** `state` stops login CSRF (a callback the app didn't start is rejected before the code is redeemed). `nonce` stops id_token replay.
- **The API validates, the SPA doesn't decide.** The SPA reads the id_token only to check it was minted for its own sign-in. Who you are and what you can do comes from `GET /me`, which the API answers from the verified access token.
- **Algorithm allowlist.** Only RS256 and ES256 are accepted. `alg: none` and HS256 key-confusion tokens are rejected before any key is used.
- **Audience check.** The id_token (`aud=support-web`) can't be used as an access token (`aud=support-api`).
- **Key rotation.** Keys are cached by `kid`. An unknown `kid` refetches the JWKS, at most once a minute, so random `kid`s can't be used to flood the IdP.
- **IdP outage is `503`, not `401`.** If the keys can't be fetched, the token may be fine, so users aren't told to sign in again.
- **Token storage.** The access token is kept in memory and `sessionStorage` (cleared when the tab closes) and expires after 1 hour. The UI returns to sign-in on expiry or on any `401`. A backend-for-frontend with an `HttpOnly` cookie is the stricter option if the threat model needs it.

### Test identity provider (`python -m devidp`)

| User | Password | Roles |
|---|---|---|
| `sam` | `devpass` | `support.agent` |
| `dana` | `devpass` | `support.agent`, `support.manager` |
| `riley` | `devpass` | none |

It implements discovery, JWKS, `/authorize` (login page), `/token` and `/userinfo`. Codes are single-use, expire after 60 s and are bound to the client, the redirect URI and the PKCE challenge. Redirect URIs must match exactly. The signing key is generated at startup, so restarting it signs everyone out. **It is for development only**: one shared password, no MFA, no rate limiting.

`python -m devidp token dana` runs the full code + PKCE flow headlessly and prints an access token, which is handy for curl.

### Connecting the client's IdP

Register two things in the IdP, then set the `OIDC_*` variables. No code changes are needed.

1. **An API / resource** with identifier = `OIDC_AUDIENCE`, and app roles `support.agent` and `support.manager` assigned to staff or groups.
2. **A single-page app (public client)** with redirect URI `https://<app-host>/auth/callback`, the authorization code grant and PKCE. Its client id is `OIDC_CLIENT_ID`.

| IdP | `OIDC_ISSUER` | Notes |
|---|---|---|
| Microsoft Entra ID | `https://login.microsoftonline.com/<tenant-id>/v2.0` | Expose an API (`api://<id>`), set `OIDC_AUDIENCE` to its client id, add the API scope to `OIDC_SCOPES`. App roles arrive in `roles`. |
| Okta | `https://<org>.okta.com/oauth2/default` | Add a `roles` claim from groups to the access token. |
| Keycloak | `https://<host>/realms/<realm>` | `OIDC_ROLES_CLAIM=realm_access.roles`. Add an audience mapper for the API. |
| Auth0 | `https://<tenant>.auth0.com/` (keep the trailing slash) | The SPA sends `audience`. Add roles with an Action under a claim and set `OIDC_ROLES_CLAIM`. |

SAML-only IdPs can be used through a broker that speaks OIDC to the app (Keycloak, Entra, Okta and Auth0 all can).

The MCP server keeps its own bearer tokens (`MCP_TOKENS`). `app/auth.py`'s `OIDCVerifier` is the piece to reuse if MCP callers should also come through the IdP.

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

## MCP server (Model Context Protocol)

The support tools are also available to **any MCP-capable agent**, such as Claude Code, Claude Desktop or your own agent, through an MCP server in `backend/app/mcp_server/`.

```
 HOST (Claude Code / Desktop / your agent)
   └─ MCP CLIENT ──stdio or Streamable HTTP──▶ MCP SERVER (app.mcp_server)
                                                ├─ auth: bearer token → principal + scopes   (HTTP)
                                                ├─ validate input (Pydantic schemas, regex ids, bounds)
                                                ├─ audit every call → mcp_calls table
                                                └─ app.tools / app.service  (same policy code the chat agent uses)
                                                      └─ adapters: SQLite | Supabase | GitHub Issues | Stripe
```

### Tools

| Tool | Kind | Scope | What it does |
|---|---|---|---|
| `get_order_status(customer_id, order_id)` | read | `orders:read` | Status, tracking, refund and refund-request state. Only the customer's own orders. |
| `get_customer_history(customer_id, limit≤20)` | read | `history:read` | Tier, refunds in the last 90 days and recent cases. Email is never returned. |
| `request_refund(customer_id, order_id, reason)` | **approved write** | `refunds:request` | Runs the refund policy. If the request is eligible, it waits for a **manager decision**. It never moves money itself. |

### Tool access boundaries

- **Reasoning is separate from authority.** The write tool can only *request*. MCP requests run through the graph on a dedicated `channel="mcp"` path, which skips the LLM classifier and forces `needs_approval` with the flag `agent_request`, even below `AUTO_REFUND_LIMIT`. The refund is paid only when a manager approves in the Approvals UI or API, via the same idempotent `issue_refund`.
- **Least privilege.** Read tools carry the annotation `read_only_hint=True`. The write tool is hidden unless `MCP_ALLOW_WRITE=true`. `MCP_ENABLED_TOOLS` is an allowlist. Each tool checks the caller's scope.
- **Data boundaries.** Asking for another customer's order returns the same "not found" message as a missing order, so callers can't enumerate orders. Contact details are not exposed.
- **Abuse limits.** Write calls are rate-limited per caller (`MCP_WRITE_RATE_PER_MIN`). A repeat request for an order that is already pending returns the existing request (`duplicate: true`).
- **Auditing.** Every call is written to `mcp_calls`: the principal, transport, tool, a SHA-256 of the arguments (raw arguments are not stored), the outcome and the latency.
- **Safe errors.** Expected failures come back as MCP tool errors (`isError`) with a clear message. Vendor and internal errors are replaced with a generic message, and details stay in the server log on stderr.

### Transports and auth

| Transport | Start | Who can call |
|---|---|---|
| stdio | `python -m app.mcp_server` (the client launches it) | A local process you started. Its scopes come from `MCP_STDIO_SCOPES`, read-only by default. |
| Streamable HTTP | `python -m app.mcp_server --transport http --port 8001` (or the `mcp` service in `docker compose`) | Bearer tokens from `MCP_TOKENS` (`name:token:scope+scope;…`), compared in constant time. The server refuses to start without tokens. Host/Origin allowlists protect against DNS rebinding. Stateless mode lets it scale horizontally. `GET /healthz` is the probe. |

To move to OAuth, replace `StaticTokenVerifier` with a JWT verifier. It implements the same `TokenVerifier` protocol, so no tool code changes.

### Connect a client

**Claude Code**: the repo's `.mcp.json` registers the server over stdio. It is Windows-style: on macOS/Linux, use `backend/.venv/bin/python`. Open Claude Code in the repo root, approve the server, then run `/mcp`.

**Claude Desktop**: add this to `claude_desktop_config.json`:

```json
{ "mcpServers": { "support-agent": {
    "command": "C:/path/to/Memory-and-HITL/backend/.venv/Scripts/python.exe",
    "args": ["-m", "app.mcp_server"],
    "env": { "PYTHONPATH": "C:/path/to/Memory-and-HITL/backend",
             "DB_PATH": "C:/path/to/Memory-and-HITL/backend/data/support.db",
             "CHECKPOINT_DB_PATH": "C:/path/to/Memory-and-HITL/backend/data/checkpoints.db",
             "MCP_ALLOW_WRITE": "true", "MCP_STDIO_SCOPES": "orders:read history:read refunds:request" } } } }
```

**Python client / Inspector**:

```bash
cd backend
python mcp_client_demo.py                                                    # stdio: lists tools and calls each one
python mcp_client_demo.py --url http://127.0.0.1:8001/mcp --token <token>   # HTTP
npx @modelcontextprotocol/inspector                                          # interactive UI on :6274
```

A refund requested over MCP shows up on the web app's **Approvals** page with the badge *Requested by an AI agent (MCP)*. Approve it there, and `get_order_status` then reports the refund.

### External data sources (free tiers)

Each tool's data comes through a port (`app/adapters/`). SQLite is the default, so everything runs offline. Real services are switched on with environment variables:

| Port | Free service | Turn on | Setup |
|---|---|---|---|
| Orders | Supabase Postgres (free tier) | `ORDERS_BACKEND=supabase`, `SUPABASE_URL`, `SUPABASE_KEY` (anon) | Run `backend/integrations/supabase_schema.sql` in the SQL editor. Row-level security makes the key read-only. |
| Case history | GitHub Issues (private repo) | `HISTORY_BACKEND=github`, `GITHUB_TOKEN` (Issues: read), `GITHUB_REPO` | Labels `customer:<id>`, `intent:<x>`, `order:<id>`. Optional: `python -m integrations.github_seed`. |
| Payments | Stripe **test mode** | `PAYMENTS_BACKEND=stripe`, `STRIPE_SECRET_KEY=sk_test_…`, `STRIPE_WEBHOOK_SECRET` | `python -m integrations.stripe_seed` creates a test payment per order. `stripe listen --forward-to localhost:8000/webhooks/stripe` forwards webhooks. |

How external calls are hardened (`app/adapters/http.py`):
- a 5 s timeout,
- retries only on 408/425/429/5xx and network errors, honouring `Retry-After`,
- a per-service circuit breaker,
- vendor errors mapped to clean messages that contain no payloads or secrets.

**Read** ports fall back to SQLite when a vendor is down, and the tool output's `source` says which backend answered. **Payments never fall back.** Refunds send `Idempotency-Key: refund:<order_id>`, so a retry can't pay out twice. The server refuses live keys (`sk_live_`) unless `ALLOW_LIVE_PAYMENTS=true`. The Stripe webhook verifies the HMAC signature and its timestamp before it updates a refund's status.

Tests (`tests/test_mcp.py`, `tests/test_adapters.py`) need no accounts and no network:
- the in-process MCP client,
- a real HTTP server on a random port, used for the auth and scope tests,
- mocked vendor responses.

## Project layout

```
.
├── backend/                 FastAPI + LangGraph service
│   ├── app/
│   │   ├── main.py          Routes, CORS, role checks per route
│   │   ├── auth.py          OIDC access-token verification (JWKS, iss/aud/exp) and roles
│   │   ├── service.py       Runs graph threads; registers and decides approvals
│   │   ├── graph.py         LangGraph workflow (nodes, routing, interrupt)
│   │   ├── tools.py         Deterministic business logic: policy, refunds, memory
│   │   ├── llm.py           Domo AI Services client with offline fallback
│   │   ├── db.py            SQLite schema, helpers, seed data, MCP audit table
│   │   ├── config.py        Environment-based settings
│   │   ├── adapters/        Ports + adapters: SQLite (default), Supabase, GitHub Issues, Stripe
│   │   └── mcp_server/      MCP server: tools, auth/scopes/audit, stdio + HTTP entry point
│   ├── devidp/              Dev/test OIDC identity provider (python -m devidp). Not for production
│   ├── integrations/        Free-tier setup: Supabase schema, Stripe/GitHub seed scripts
│   ├── mcp_client_demo.py   Example MCP client that calls every tool
│   ├── tests/               pytest suite
│   ├── pyproject.toml       ruff + pytest config
│   └── requirements*.txt
├── frontend/                React + TypeScript (Vite) web app
│   └── src/
│       ├── api/             Typed fetch client and endpoint wrappers
│       ├── features/
│       │   ├── chat/        Customer conversation + memory panel
│       │   └── approvals/   Manager queue and decision form
│       ├── auth/            OIDC sign-in (PKCE), AuthProvider, sign-in page
│       ├── components/      Shared UI (badges, banners, error boundary)
│       ├── hooks/           usePolling, useSessionState
│       └── lib/             Formatting helpers
├── scripts/                 precheck.mjs (quality gate), setup-hooks.mjs
├── .githooks/               pre-commit, commit-msg, pre-push
├── .mcp.json                Registers the MCP server with Claude Code
└── docker-compose.yml
```

## Frontend

A single-page app with two views that map to the two actors in the use case:

- **Customer support**: pick a customer, chat with the agent, and watch the **memory panel** (orders, refunds in the last 90 days, past interactions). Requests held for approval show an "Awaiting manager approval" state and update automatically once a manager decides.
- **Manager approvals**: review the queue with amount, risk flags, the customer's reason and history, then approve or reject. Rejections require a note. The decision is recorded under the signed-in manager. The nav badge shows the pending count, and the queue refreshes automatically.

Everyone signs in first with **Sign in with SSO**. The views shown depend on the user's roles: agents see support, managers also see approvals, and users without a role see a "No access yet" page.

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
| `OIDC_ISSUER` | `http://localhost:9000` | The IdP. Tokens must carry exactly this `iss` |
| `OIDC_AUDIENCE` | `support-api` | The `aud` access tokens must carry |
| `OIDC_CLIENT_ID` | `support-web` | The SPA's public client id (sent to the browser by `/auth/config`) |
| `OIDC_SCOPES` | `openid profile email` | Scopes the SPA requests |
| `OIDC_JWKS_URI` | *(blank = discovery)* | Fetch keys from here instead, e.g. over an internal network |
| `OIDC_ROLES_CLAIM` | `roles` | Claim path holding roles, e.g. `realm_access.roles` |
| `ROLE_AGENT` / `ROLE_MANAGER` | `support.agent` / `support.manager` | Role names that grant access |
| `AUTO_REFUND_LIMIT` | `50` | Amounts above this need approval |
| `REFUND_WINDOW_DAYS` | `30` | Days after delivery that refunds are allowed |
| `DB_PATH` | `data/support.db` | Business data and memory |
| `CHECKPOINT_DB_PATH` | `data/checkpoints.db` | LangGraph checkpoints |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Browser origins allowed to call the API |

If `DOMO_INSTANCE` and `DOMO_DEVELOPER_TOKEN` are both set, classification and reply drafting use `POST https://<instance>.domo.com/api/ai/v1/text/generation`. Any LLM error falls back to the offline heuristics and templates. Never commit your real `.env`.

## Run

```powershell
# Terminal 1: dev identity provider (http://localhost:9000)
cd backend; python -m devidp

# Terminal 2: API (http://127.0.0.1:8000, docs at /docs)
cd backend; uvicorn app.main:app --reload

# Terminal 3: web app (http://localhost:5173), sign in as dana / devpass
cd frontend; npm run dev
```

The database is created and seeded on first start. Or run everything with Docker (`docker compose up --build`, app at http://localhost:8080, IdP at http://localhost:9000; copy `backend/.env.example` to `backend/.env` first).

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
| `GET` | `/auth/config` | none | Public SSO settings for the SPA (issuer, client id, scopes) |
| `GET` | `/me` | signed in | The verified identity, roles and permissions |
| `POST` | `/support/requests` | agent | Submit a customer message |
| `GET` | `/support/requests/{thread_id}` | agent | Check a request's status |
| `GET` | `/approvals?status=pending` | manager | List approvals |
| `POST` | `/approvals/{thread_id}/decision` | manager | Approve or reject (`{"approved": true, "note": "..."}`) |
| `GET` | `/customers` | agent | List customers (id, name, tier) |
| `GET` | `/customers/{customer_id}/memory` | agent | Customer profile, orders, history |

Authenticated routes need `Authorization: Bearer <access token>`. No or invalid token: `401`. Valid token without the role: `403`.

### Example walkthrough

```bash
# 0. Sign in (the dev IdP must be running) and keep the access token
TOKEN=$(cd backend && python -m devidp token dana)
curl localhost:8000/customers                       # -> 401 Sign in required

# 1. A refund above the auto limit pauses for approval
curl -X POST localhost:8000/support/requests -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"customer_id":"C-001","message":"I want a refund for ORD-1001, the left earcup crackles"}'
# -> {"thread_id":"req-...","status":"awaiting_approval", ...}

# 2. A manager reviews the queue
curl localhost:8000/approvals -H "Authorization: Bearer $TOKEN"

# 3. The manager decides; the graph resumes
curl -X POST localhost:8000/approvals/<thread_id>/decision \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"approved":true,"note":"verified defect"}'          # recorded as decided_by=dana, from the token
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

The backend tests cover order status, cross-customer access, auto-approval, policy denial, the approve and reject paths, double-decision protection, memory follow-ups, CORS and the Domo AI request format. `tests/test_auth.py` signs in through the full code + PKCE flow against an in-process dev IdP and covers: 401 on every protected route, tampered, expired, wrong-issuer, wrong-audience, `alg: none` and HS256 key-confusion tokens, IdP outage (503), role checks (403), the decider taken from the token, and the IdP's own rules (PKCE, single-use codes, exact redirect URIs, escaping). The frontend tests cover the OIDC callback (state, nonce, audience, PKCE body, StrictMode double-run), sign-in and sign-out, role-based views, the chat flow, the held-for-approval state, and approve/reject/409 handling.

## Notes and limitations

- This is a learning project. Staff sign in with SSO. End customers don't use this app directly; a customer-facing channel would need its own customer auth.
- `devidp` is a test IdP only. Production must point `OIDC_ISSUER` at the client's real IdP.
- There are no refresh tokens: users sign in again when the 1-hour access token expires. Sign-out clears the app session but does not end the IdP session (RP-initiated logout is not implemented).
- SQLite is used for simplicity; use a server database and a Postgres checkpointer for multi-instance deployments.
