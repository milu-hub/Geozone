from __future__ import annotations

import logging
from datetime import timedelta

from minio import Minio

from app.core.config import get_settings

logger = logging.getLogger("geozone.storage")


def get_storage_client() -> Minio:
    """S3 兼容对象存储客户端（RustFS；SDK 使用 minio-py，仅走 S3 协议）。"""
    settings = get_settings()
    endpoint = settings.s3_endpoint.removeprefix("https://").removeprefix("http://")
    return Minio(
        endpoint,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        secure=settings.s3_endpoint.startswith("https://"),
    )


def presigned_get_url(object_key: str, expires_seconds: int = 600) -> str:
    """生成下载预签名 URL（客户端经 S3_PUBLIC_ENDPOINT 直连，详细设计 5.7/10.4）。"""
    settings = get_settings()
    public_endpoint = settings.s3_public_endpoint.removeprefix("https://").removeprefix("http://")
    client = Minio(
        public_endpoint,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        secure=settings.s3_public_endpoint.startswith("https://"),
    )
    return client.presigned_get_object(
        settings.s3_bucket,
        object_key,
        expires=timedelta(seconds=expires_seconds),
    )


def ensure_bucket() -> bool:
    """启动时幂等确保 S3_BUCKET 存在（详细设计 5.7 Bucket 初始化）；失败仅告警不阻塞启动。"""
    settings = get_settings()
    try:
        client = get_storage_client()
        if not client.bucket_exists(settings.s3_bucket):
            client.make_bucket(settings.s3_bucket)
            logger.info("bucket created: %s", settings.s3_bucket)
        else:
            logger.info("bucket ready: %s", settings.s3_bucket)
        return True
    except Exception as exc:  # noqa: BLE001 - 启动阶段依赖不可用不应阻塞进程
        logger.warning("ensure_bucket skipped: %s", exc)
        return False
