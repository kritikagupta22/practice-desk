import re
from abc import ABC, abstractmethod
from pathlib import Path
from app.core.config import get_settings


def sanitize_filename(filename: str) -> str:
    base = Path(filename or "document").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return (cleaned or "document")[:180]


def build_storage_key(firm_id: str, workspace_id: str, sha256: str, safe_filename: str) -> str:
    return f"firms/{firm_id}/workspaces/{workspace_id}/{sha256[:16]}_{safe_filename}"


class StorageBackend(ABC):
    @abstractmethod
    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        raise NotImplementedError

    @abstractmethod
    def get_bytes(self, key: str) -> bytes:
        raise NotImplementedError

    @abstractmethod
    def exists(self, key: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def delete(self, key: str) -> None:
        raise NotImplementedError


class LocalStorageBackend(StorageBackend):
    def __init__(self, root_dir: Path):
        self.root_dir = root_dir.resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_safe(self, key: str) -> Path:
        target = (self.root_dir / key).resolve()
        if target != self.root_dir and self.root_dir not in target.parents:
            raise ValueError("Invalid storage key path traversal detected")
        return target

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        target = self._resolve_safe(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return key

    def get_bytes(self, key: str) -> bytes:
        target = self._resolve_safe(key)
        if not target.exists():
            raise FileNotFoundError(f"Object not found for key: {key}")
        return target.read_bytes()

    def exists(self, key: str) -> bool:
        return self._resolve_safe(key).exists()

    def delete(self, key: str) -> None:
        target = self._resolve_safe(key)
        if target.exists():
            target.unlink()


class S3StorageBackend(StorageBackend):
    def __init__(self):
        import boto3
        settings = get_settings()
        self.bucket = settings.S3_BUCKET
        kwargs = {"region_name": settings.S3_REGION}
        if settings.S3_ENDPOINT_URL:
            kwargs["endpoint_url"] = settings.S3_ENDPOINT_URL
        if settings.S3_ACCESS_KEY_ID and settings.S3_SECRET_ACCESS_KEY:
            kwargs["aws_access_key_id"] = settings.S3_ACCESS_KEY_ID
            kwargs["aws_secret_access_key"] = settings.S3_SECRET_ACCESS_KEY
        self.client = boto3.client("s3", **kwargs)

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        return key

    def get_bytes(self, key: str) -> bytes:
        resp = self.client.get_object(Bucket=self.bucket, Key=key)
        return resp["Body"].read()

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False

    def delete(self, key: str) -> None:
        from botocore.exceptions import ClientError
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            err_code = str(exc.response.get("Error", {}).get("Code", ""))
            if err_code in ("NoSuchKey", "404", "NotFound"):
                return
            raise


def get_storage_backend() -> StorageBackend:
    settings = get_settings()
    if settings.STORAGE_BACKEND.lower() == "s3":
        return S3StorageBackend()
    return LocalStorageBackend(settings.storage_root)
