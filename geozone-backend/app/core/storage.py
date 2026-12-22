from __future__ import annotations

import logging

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
