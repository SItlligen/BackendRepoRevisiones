# app/config.py
from __future__ import annotations

import os
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, model_validator


class Settings(BaseSettings):
    # --- App (opcionales) ---
    app_name: Optional[str] = Field(default=None)
    app_host: Optional[str] = Field(default=None)
    app_port: Optional[int] = Field(default=None)
    app_env: Optional[str] = Field(default=None)  # evita ValidationError si pones APP_ENV

    # --- Base de datos ---
    database_url: str = Field(default="", alias="DATABASE_URL")
    allow_sqlite_dev: bool = Field(default=False, alias="ALLOW_SQLITE_DEV")

    # --- Veeam B&R API (valores globales/legacy; en prod usas /servers) ---
    veeam_base_url: str = Field(default="https://localhost:9419", alias="VEEAM_BASE_URL")
    veeam_api_version: str = Field(default="1.2-rev1", alias="VEEAM_API_VERSION")
    veeam_username: str = Field(default="", alias="VEEAM_USERNAME")
    veeam_password: str = Field(default="", alias="VEEAM_PASSWORD")
    veeam_verify_tls: bool = Field(default=False, alias="VEEAM_VERIFY_TLS")
    veeam_access_token: str = Field(default="", alias="VEEAM_ACCESS_TOKEN")
    veeam_auth_mode: str = Field(default="auto", alias="VEEAM_AUTH_MODE")  # auto | token | password
    veeam_timeout: int = Field(default=120, alias="VEEAM_TIMEOUT")
    veeam_debug: int | bool = Field(default=0, alias="VEEAM_DEBUG")
    veeam_default_server_id: Optional[int] = Field(default=None, alias="VEEAM_DEFAULT_SERVER_ID")

    # --- VSPC (si lo usas) ---
    vspc_base_url: str = Field(default="", alias="VSPC_BASE_URL")
    vspc_username: str = Field(default="", alias="VSPC_USERNAME")
    vspc_password: str = Field(default="", alias="VSPC_PASSWORD")

    # --- Email / SMTP ---
    mail_from: str = Field(default="", alias="MAIL_FROM")
    mail_to: str = Field(default="", alias="MAIL_TO")
    smtp_host: str = Field(default="", alias="SMTP_HOST")
    smtp_port: int = Field(default=587, alias="SMTP_PORT")
    smtp_user: str = Field(default="", alias="SMTP_USER")
    smtp_pass: str = Field(default="", alias="SMTP_PASS")
    smtp_security: str = Field(default="none", alias="SMTP_SECURITY")

    # --- Scheduler ---
    enable_scheduler: bool = Field(default=True, alias="ENABLE_SCHEDULER")
    schedule_hour: int = Field(default=8, alias="SCHEDULE_HOUR")
    schedule_minute: int = Field(default=0, alias="SCHEDULE_MINUTE")
    schedule_tz: str = Field(default="", alias="SCHEDULE_TZ")
    schedule_cron: str = Field(default="", alias="SCHEDULE_CRON")

    # --- JWT (compat hacia atrás) ---
    jwt_secret: str = Field(default="change-me-in-.env", alias="JWT_SECRET")
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_expire_minutes: int = Field(default=60, alias="JWT_EXPIRE_MINUTES")
    access_token_expire_minutes: int = Field(default=60, alias="ACCESS_TOKEN_EXPIRE_MINUTES")

    @model_validator(mode="after")
    def _sync_token_minutes(self) -> "Settings":
        """
        Si en .env solo viene una de las dos variables, sincronizamos la otra
        para que el resto del código funcione igual (compatibilidad).
        """
        jem_env = "JWT_EXPIRE_MINUTES" in os.environ
        ate_env = "ACCESS_TOKEN_EXPIRE_MINUTES" in os.environ
        if jem_env and not ate_env:
            self.access_token_expire_minutes = self.jwt_expire_minutes
        elif ate_env and not jem_env:
            self.jwt_expire_minutes = self.access_token_expire_minutes
        return self

    # --- Semilla usuarios / seguridad extra ---
    enable_auth_seed: bool = Field(default=True, alias="ENABLE_AUTH_SEED")
    cooldown_minutes: int = Field(default=0, alias="COOLDOWN_MINUTES")

    # --- Cifrado de secretos (requerido) ---
    crypto_key: str = Field(
        ...,
        alias="CRYPTO_KEY",
        description="Fernet base64-url key for secrets encryption",
    )

    # --- CORS/TLS (opcionales; útil en prod) ---
    frontend_origin: Optional[str] = Field(default=None, alias="FRONTEND_ORIGIN")
    extra_allowed_origins: Optional[str] = Field(default=None, alias="EXTRA_ALLOWED_ORIGINS")  # lista separada por comas
    vbr_verify_tls_default: Optional[bool] = Field(default=None, alias="VBR_VERIFY_TLS_DEFAULT")
    requests_ca_bundle: Optional[str] = Field(default=None, alias="REQUESTS_CA_BUNDLE")  # ruta a bundle CA custom

    # --- Carga de .env ---
    model_config = SettingsConfigDict(
        env_file=".env",              # backend/.env
        env_file_encoding="utf-8",
        case_sensitive=False,         # permite MAYUS/minus en nombres
        extra="ignore",               # ignora claves extra en .env
    )


settings = Settings()
