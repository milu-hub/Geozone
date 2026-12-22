"""将 RustFS/S3 桶内全部对象流式打包为 tar.gz 写到 stdout（每日备份专用）。

用法（在 api 容器内，由 docker/daily_backup.sh 调用）：
    python - < docker/backup_rustfs.py > rustfs_<TS>.tar.gz

只向 stdout 输出归档字节；日志与错误统一走 stderr，避免污染归档。
"""

from __future__ import annotations

import io
import logging
import sys
import tarfile


def main() -> int:
    logging.basicConfig(stream=sys.stderr, level="WARNING", format="%(levelname)s %(message)s")
    from app.core.config import get_settings
    from app.core.storage import get_storage_client

    settings = get_settings()
    client = get_storage_client()
    out = sys.stdout.buffer
    with tarfile.open(fileobj=out, mode="w|gz") as tar:
        for obj in client.list_objects(settings.s3_bucket, recursive=True):
            name = str(obj.object_name)
            response = client.get_object(settings.s3_bucket, name)
            try:
                data = response.read()
            finally:
                response.close()
                response.release_conn()
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mode = 0o644
            if obj.last_modified is not None:
                info.mtime = int(obj.last_modified.timestamp())
            tar.addfile(info, io.BytesIO(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
