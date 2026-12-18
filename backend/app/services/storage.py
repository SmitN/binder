"""Object storage for uploads, page images and page text.

Keys are always namespaced ``{firm_id}/{engagement_id}/...`` (CLAUDE.md), built only
via :func:`object_key` so a key can never point outside its firm's prefix.

Two implementations share the :class:`Storage` protocol:
  * :class:`S3Storage` for MinIO locally and real S3 in prod (``S3_ENDPOINT_URL``
    is optional for exactly that reason; SSE-KMS when ``S3_KMS_KEY_ID`` is set).
  * :class:`InMemoryStorage` for tests.

Never log object contents or keys' payloads; keys contain only UUIDs.
"""

import uuid
from functools import lru_cache
from typing import Any, Protocol

import boto3

from app.config import get_settings


class StorageError(Exception):
    pass


class ObjectNotFound(StorageError):
    pass


def object_key(firm_id: uuid.UUID, engagement_id: uuid.UUID, *parts: str) -> str:
    """Build ``{firm_id}/{engagement_id}/{part}/...``. Parts must be plain path
    segments (no slashes, no '..'), which keeps every key inside its firm prefix."""
    for part in parts:
        if not part or "/" in part or part in {".", ".."}:
            raise ValueError(f"invalid key segment: {part!r}")
    return "/".join([str(firm_id), str(engagement_id), *parts])


class Storage(Protocol):
    def put_bytes(self, key: str, data: bytes, content_type: str) -> None: ...

    def get_bytes(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...

    def exists(self, key: str) -> bool: ...


class S3Storage:
    def __init__(
        self,
        bucket: str,
        *,
        endpoint_url: str | None,
        region: str,
        access_key_id: str | None,
        secret_access_key: str | None,
        kms_key_id: str | None,
    ) -> None:
        self._bucket = bucket
        self._kms_key_id = kms_key_id
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            region_name=region,
            aws_access_key_id=access_key_id or None,
            aws_secret_access_key=secret_access_key or None,
        )

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        extra: dict[str, Any] = {}
        if self._kms_key_id:
            extra = {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": self._kms_key_id}
        self._client.put_object(
            Bucket=self._bucket, Key=key, Body=data, ContentType=content_type, **extra
        )

    def get_bytes(self, key: str) -> bytes:
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
        except self._client.exceptions.NoSuchKey as exc:
            raise ObjectNotFound(key) from exc
        body: bytes = response["Body"].read()
        return body

    def delete(self, key: str) -> None:
        self._client.delete_object(Bucket=self._bucket, Key=key)

    def exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self._bucket, Key=key)
        except self._client.exceptions.ClientError:
            return False
        return True


class InMemoryStorage:
    """Test double. Not thread-safe; one instance per test."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = (data, content_type)

    def get_bytes(self, key: str) -> bytes:
        try:
            return self.objects[key][0]
        except KeyError as exc:
            raise ObjectNotFound(key) from exc

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)

    def exists(self, key: str) -> bool:
        return key in self.objects


@lru_cache
def get_storage() -> Storage:
    """FastAPI dependency and job helper. Tests override it with InMemoryStorage
    (app.dependency_overrides[get_storage] for routes; pass storage= to job impls)."""
    settings = get_settings()
    return S3Storage(
        settings.s3_bucket,
        endpoint_url=settings.s3_endpoint_url,
        region=settings.aws_region,
        access_key_id=settings.aws_access_key_id,
        secret_access_key=settings.aws_secret_access_key,
        kms_key_id=settings.s3_kms_key_id,
    )
