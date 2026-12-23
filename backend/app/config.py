import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    domo_instance: str = os.getenv("DOMO_INSTANCE", "")  # the "acme" in acme.domo.com
    domo_developer_token: str = os.getenv("DOMO_DEVELOPER_TOKEN", "")
    domo_ai_model: str = os.getenv("DOMO_AI_MODEL", "")  # optional; blank = Domo's default model
    # --- Enterprise SSO (OIDC). The API is a resource server: it validates bearer access tokens. ---
    oidc_issuer: str = os.getenv("OIDC_ISSUER", "http://localhost:9000").rstrip("/")
    oidc_audience: str = os.getenv("OIDC_AUDIENCE", "support-api")  # `aud` the access token must carry
    oidc_client_id: str = os.getenv("OIDC_CLIENT_ID", "support-web")  # the SPA's public client id
    oidc_scopes: str = os.getenv("OIDC_SCOPES", "openid profile email")
    oidc_jwks_uri: str = os.getenv("OIDC_JWKS_URI", "")  # blank = read from discovery
    oidc_roles_claim: str = os.getenv("OIDC_ROLES_CLAIM", "roles")  # dotted path, e.g. realm_access.roles (Keycloak)
    oidc_leeway_s: int = int(os.getenv("OIDC_LEEWAY_S", "30"))  # clock skew allowed on exp/nbf/iat
    role_agent: str = os.getenv("ROLE_AGENT", "support.agent")
    role_manager: str = os.getenv("ROLE_MANAGER", "support.manager")
    auto_refund_limit: float = float(os.getenv("AUTO_REFUND_LIMIT", "50"))
    refund_window_days: int = int(os.getenv("REFUND_WINDOW_DAYS", "30"))
    max_steps: int = int(os.getenv("MAX_STEPS", "25"))  # hard cap on graph steps per run
    max_classify_attempts: int = int(os.getenv("MAX_CLASSIFY_ATTEMPTS", "3"))  # self-correction loop bound
    node_retries: int = int(os.getenv("NODE_RETRIES", "2"))  # retries on transient node errors
    retry_backoff_s: float = float(os.getenv("RETRY_BACKOFF_S", "0.2"))
    fault_inject: str = os.getenv("FAULT_INJECT", "")  # testing only, e.g. "execute=1,classify=always"
    db_path: str = os.getenv("DB_PATH", "data/support.db")
    checkpoint_db_path: str = os.getenv("CHECKPOINT_DB_PATH", "data/checkpoints.db")
    cors_origins: tuple[str, ...] = tuple(
        o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip())

    # --- Data source backends (ports & adapters). "sqlite" is the offline default. ---
    orders_backend: str = os.getenv("ORDERS_BACKEND", "sqlite")  # sqlite | supabase
    history_backend: str = os.getenv("HISTORY_BACKEND", "sqlite")  # sqlite | github
    payments_backend: str = os.getenv("PAYMENTS_BACKEND", "sqlite")  # sqlite | stripe
    http_timeout_s: float = float(os.getenv("HTTP_TIMEOUT_S", "5"))
    http_retries: int = int(os.getenv("HTTP_RETRIES", "2"))
    breaker_threshold: int = int(os.getenv("BREAKER_THRESHOLD", "3"))  # consecutive failures before opening
    breaker_cooldown_s: float = float(os.getenv("BREAKER_COOLDOWN_S", "30"))
    supabase_url: str = os.getenv("SUPABASE_URL", "")  # https://<project>.supabase.co
    supabase_key: str = os.getenv("SUPABASE_KEY", "")  # anon key + a read-only RLS policy on `orders`
    github_token: str = os.getenv("GITHUB_TOKEN", "")  # fine-grained, Issues: read on one repo
    github_repo: str = os.getenv("GITHUB_REPO", "")  # owner/name
    stripe_secret_key: str = os.getenv("STRIPE_SECRET_KEY", "")  # sk_test_...
    stripe_webhook_secret: str = os.getenv("STRIPE_WEBHOOK_SECRET", "")  # whsec_...
    allow_live_payments: bool = os.getenv("ALLOW_LIVE_PAYMENTS", "false").lower() == "true"

    # --- MCP server ---
    mcp_allow_write: bool = os.getenv("MCP_ALLOW_WRITE", "false").lower() == "true"
    mcp_enabled_tools: tuple[str, ...] = tuple(t.strip() for t in os.getenv("MCP_ENABLED_TOOLS", "").split(",") if t.strip())
    # HTTP callers: "name:token:scope1+scope2;name2:token2:scope". Scopes: orders:read, history:read, refunds:request
    mcp_tokens: str = os.getenv("MCP_TOKENS", "")
    # stdio runs as a local, trusted process; it gets these scopes
    mcp_stdio_scopes: tuple[str, ...] = tuple(
        s for s in os.getenv("MCP_STDIO_SCOPES", "orders:read history:read").replace("+", " ").split() if s)
    mcp_public_url: str = os.getenv("MCP_PUBLIC_URL", "http://127.0.0.1:8001")
    mcp_allowed_origins: tuple[str, ...] = tuple(
        o.strip() for o in os.getenv("MCP_ALLOWED_ORIGINS", "http://localhost:6274,http://127.0.0.1:6274").split(",") if o.strip())
    mcp_allowed_hosts: tuple[str, ...] = tuple(
        h.strip() for h in os.getenv("MCP_ALLOWED_HOSTS", "127.0.0.1:8001,localhost:8001").split(",") if h.strip())
    mcp_write_rate_per_min: int = int(os.getenv("MCP_WRITE_RATE_PER_MIN", "5"))


settings = Settings()
