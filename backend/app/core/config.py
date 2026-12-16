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
    APP_ENV: str = os.getenv("APP_ENV", "development")
    # E-invoice (IRP) link: OFF (paste IRN by hand) / MOCK (development only) / LIVE (through your GSP).
    IRP_MODE: str = os.getenv("IRP_MODE", "OFF").upper()
    IRP_BASE_URL: str = os.getenv("IRP_BASE_URL", "")
    IRP_AUTH_PATH: str = os.getenv("IRP_AUTH_PATH", "/auth")
    IRP_GENERATE_PATH: str = os.getenv("IRP_GENERATE_PATH", "/invoice")
    IRP_CANCEL_PATH: str = os.getenv("IRP_CANCEL_PATH", "/invoice/cancel")
    IRP_GETBYDOC_PATH: str = os.getenv("IRP_GETBYDOC_PATH", "/invoice/irnbydocdetails")
    IRP_CLIENT_ID: str = os.getenv("IRP_CLIENT_ID", "")
    IRP_CLIENT_SECRET: str = os.getenv("IRP_CLIENT_SECRET", "")
    IRP_USERNAME: str = os.getenv("IRP_USERNAME", "")
    IRP_PASSWORD: str = os.getenv("IRP_PASSWORD", "")
    IRP_TIMEOUT_SECONDS: int = int(os.getenv("IRP_TIMEOUT_SECONDS", "30"))


settings = Settings()

if settings.AUTH_REQUIRED and not settings.JWT_SECRET:
    raise ValueError("JWT_SECRET is missing from .env (required when AUTH_REQUIRED=true)")
