from __future__ import annotations

import io
import logging
from datetime import timedelta

from minio import Minio
from minio.error import S3Error

from app.core.config import get_settings

logger = logging.getLogger("geozone.storage")

# 预签名只做本地签名，固定 region 避免 minio-py 为查 bucket location 访问 S3_PUBLIC_ENDPOINT
# （S3_PUBLIC_ENDPOINT 面向客户端，容器内通常不可达；RustFS/S3 默认区域 us-east-1）
_S3_REGION = "us-east-1"


def get_storage_client() -> Minio:
    """S3 兼容对象存储客户端（RustFS；SDK 使用 minio-py，仅走 S3 协议）。"""
    settings = get_settings()
    endpoint = settings.s3_endpoint.removeprefix("https://").removeprefix("http://")
    return Minio(
        endpoint,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        secure=settings.s3_endpoint.startswith("https://"),
        region=_S3_REGION,
    )


def _public_storage_client() -> Minio:
    settings = get_settings()
    public_endpoint = settings.s3_public_endpoint.removeprefix("https://").removeprefix("http://")
    return Minio(
        public_endpoint,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        secure=settings.s3_public_endpoint.startswith("https://"),
        region=_S3_REGION,
    )


def presigned_get_url(object_key: str, expires_seconds: int = 600) -> str:
    """生成下载预签名 URL（客户端经 S3_PUBLIC_ENDPOINT 直连，详细设计 5.7/10.4）。"""
    settings = get_settings()
    return _public_storage_client().presigned_get_object(
        settings.s3_bucket,
        object_key,
        expires=timedelta(seconds=expires_seconds),
    )


def presigned_put_url(object_key: str, expires_seconds: int = 900) -> str:
    """生成上传预签名 URL（客户端 PUT 直传对象存储，接口 14.1；默认 15 分钟）。"""
    settings = get_settings()
    return _public_storage_client().presigned_put_object(
        settings.s3_bucket,
        object_key,
        expires=timedelta(seconds=expires_seconds),
    )


def stat_object_size(object_key: str) -> int | None:
    """HEAD 对象存储返回对象大小（字节）；对象不存在返回 None，其他存储错误向上抛出。"""
    settings = get_settings()
    try:
        stat = get_storage_client().stat_object(settings.s3_bucket, object_key)
    except S3Error as exc:
        if exc.code in ("NoSuchKey", "NoSuchObject", "NoSuchUpload") or (
            exc.response is not None and exc.response.status == 404
        ):
            return None
        raise
    size = getattr(stat, "size", None)
    return int(size) if size is not None else None


def put_bytes(
    object_key: str, data: bytes, content_type: str = "application/octet-stream"
) -> None:
    """服务端写入对象（导入导出产物等，接口 15.x）。"""
    settings = get_settings()
    get_storage_client().put_object(
        settings.s3_bucket,
        object_key,
        io.BytesIO(data),
        len(data),
        content_type=content_type,
    )


def get_object_bytes(object_key: str) -> bytes:
    """服务端读取对象内容（导入文件解析等，接口 15.x）；对象不存在抛 S3Error。"""
    settings = get_settings()
    response = get_storage_client().get_object(settings.s3_bucket, object_key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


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
