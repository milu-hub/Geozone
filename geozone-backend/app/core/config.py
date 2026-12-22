from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用配置：一律从环境变量读取（详细设计 2.3 / 10.4）。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # 应用
    app_env: Literal["dev", "prod"] = "dev"
    app_name: str = "GEOZONE API"
    app_version: str = "1.0.0"
    git_commit: str = ""
    log_level: str = "INFO"

    # 数据与缓存
    database_url: str = "postgresql+psycopg://gz:gz_dev_password@db:5432/geozone"
    redis_url: str = "redis://redis:6379/0"

    # 对象存储（S3 兼容：RustFS；客户端仍用 minio-py SDK，仅走 S3 协议）
    s3_endpoint: str = "http://storage:9000"
    s3_public_endpoint: str = "http://localhost:9000"
    s3_access_key: str = "gzminio"
    s3_secret_key: str = "gzminio_dev_password"
    s3_bucket: str = "geozone"

    # 认证
    jwt_secret: str = "change-me-in-production-32-bytes-min"
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 30

    # 网关 / CORS / 限流
    cors_origins: str = ""  # 逗号分隔；APP_ENV=prod 时生效
    rate_limit_login_per_minute: int = 5
    rate_limit_global_per_minute: int = 120
    rate_limit_write_per_minute: int = 30

    # 公共贡献审核员（逗号分隔的 username；课设阶段由平台管理员账号兼任）
    reviewer_usernames: str = ""

    @field_validator("jwt_secret")
    @classmethod
    def _jwt_secret_min_length(cls, v: str) -> str:
        if len(v.encode("utf-8")) < 32:
            raise ValueError("JWT_SECRET must be at least 32 bytes")
        return v

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def reviewer_usernames_set(self) -> set[str]:
        return {name.strip() for name in self.reviewer_usernames.split(",") if name.strip()}

    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
