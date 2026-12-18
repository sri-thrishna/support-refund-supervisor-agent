import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    domo_instance: str = os.getenv("DOMO_INSTANCE", "")  # the "acme" in acme.domo.com
    domo_developer_token: str = os.getenv("DOMO_DEVELOPER_TOKEN", "")
    domo_ai_model: str = os.getenv("DOMO_AI_MODEL", "")  # optional; blank = Domo's default model
    manager_token: str = os.getenv("MANAGER_TOKEN", "dev-manager-token")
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


settings = Settings()
