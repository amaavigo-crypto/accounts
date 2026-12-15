import os

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Settings:
    JWT_SECRET: str = os.getenv("JWT_SECRET", "")
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_MINUTES: int = int(os.getenv("ACCESS_TOKEN_MINUTES", "480"))
    # When false, legacy routes accept tenant_id/company_id without a login.
    # Never disable in production.
    AUTH_REQUIRED: bool = _bool("AUTH_REQUIRED", True)
    CORS_ORIGINS: list[str] = [
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
        if origin.strip()
    ]
    # Seconds after which a claimed-but-unreported Tally job becomes UNCERTAIN.
    TALLY_CLAIM_TIMEOUT_SECONDS: int = int(os.getenv("TALLY_CLAIM_TIMEOUT_SECONDS", "600"))


settings = Settings()

if settings.AUTH_REQUIRED and not settings.JWT_SECRET:
    raise ValueError("JWT_SECRET is missing from .env (required when AUTH_REQUIRED=true)")
