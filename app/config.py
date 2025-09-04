# app/config.py
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    # --- App (opcionales; no rompen si no están) ---
    app_name: str | None = Field(default=None)
    app_host: str | None = Field(default=None)
    app_port: int | None = Field(default=None)
    app_env: str | None = Field(default=None)  # <-- para que APP_ENV no dispare ValidationError

    # --- Base de datos ---
    database_url: str = Field(default="sqlite:///./dev.db")

    # --- Veeam B&R API (valores legacy/global para compat; en prod usas /servers) ---
    veeam_base_url: str = Field(default="https://localhost:9419")
    veeam_api_version: str = Field(default="1.2-rev1")
    veeam_username: str = Field(default="")
    veeam_password: str = Field(default="")
    veeam_verify_tls: bool = Field(default=False)
    veeam_access_token: str = Field(default="")
    veeam_auth_mode: str = Field(default="auto")  # auto | token | password

    # --- VSPC ---
    vspc_base_url: str = Field(default="")
    vspc_username: str = Field(default="")
    vspc_password: str = Field(default="")

    # --- Email / SMTP ---
    mail_from: str = Field(default="")
    mail_to: str = Field(default="")
    smtp_host: str = Field(default="")
    smtp_port: int = Field(default=587)
    smtp_user: str = Field(default="")
    smtp_pass: str = Field(default="")
    smtp_security: str = Field(default="none")

    # --- Scheduler ---
    enable_scheduler: bool = Field(default=True)
    schedule_hour: int = Field(default=8)
    schedule_minute: int = Field(default=0)
    schedule_tz: str = Field(default="")
    schedule_cron: str = Field(default="")

    # --- JWT ---
    jwt_secret: str = Field(default="change-me-in-.env")
    jwt_algorithm: str = Field(default="HS256")
    jwt_expire_minutes: int = Field(default=60)

    # --- Semilla usuarios ---
    enable_auth_seed: bool = Field(default=True)

    # --- Cooldown opcional ---
    cooldown_minutes: int = Field(default=0)

    # --- Cifrado de secretos (requerido) ---
    crypto_key: str = Field(
        ...,
        description="Fernet base64-url key for secrets encryption",
    )

    # --- CORS/TLS (opcionales; para producción) ---
    frontend_origin: str | None = Field(default=None)
    extra_allowed_origins: str | None = Field(default=None)  # lista separada por comas
    vbr_verify_tls_default: bool | None = Field(default=None)
    requests_ca_bundle: str | None = Field(default=None)  # ruta a bundle CA si usas custom

    model_config = SettingsConfigDict(
        env_file=".env",              # si tu .env está en backend/.env
        # env_file="app/.env",        # usa esta línea si tu .env estuviera dentro de app/
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",               # <-- ignora variables no definidas (evita el error)
    )


settings = Settings()
