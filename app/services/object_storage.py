"""S3-compatible private upload signing, checking what arrived, and key separation.

A signed upload binds both the content type and the exact declared size: the
signature covers the ``Content-Type`` and ``Content-Length`` headers, so the storage
refuses a PUT with a different type or size. After the upload, :meth:`verify_upload`
looks at what is actually stored (size, stored type, and the file's first bytes) and
deletes anything too large or of the wrong type.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.infrastructure.config import settings

#: How long a signed upload link works.
UPLOAD_LINK_SECONDS = 900

#: The first bytes of each accepted type. MP4 has "ftyp" at offset 4.
_SIGNATURES: dict[str, tuple[int, bytes]] = {
    "image/jpeg": (0, b"\xff\xd8\xff"),
    "image/png": (0, b"\x89PNG\r\n\x1a\n"),
    "video/mp4": (4, b"ftyp"),
}


@dataclass(frozen=True)
class UploadCheck:
    """What :meth:`ObjectStorageService.verify_upload` found."""

    #: UPLOADED (all good), NOT_UPLOADED (nothing there yet) or REJECTED (deleted).
    state: str
    reason: str | None = None
    stored_bytes: int | None = None

    @property
    def ok(self) -> bool:
        return self.state == "UPLOADED"


def sniff_type(head: bytes) -> str | None:
    """The accepted type whose signature ``head`` starts with, or None."""
    for mime, (offset, signature) in _SIGNATURES.items():
        if head[offset : offset + len(signature)] == signature:
            return mime
    return None


class ObjectStorageService:
    def __init__(self, client_factory: Callable[[], Any] | None = None) -> None:
        self._factory = client_factory

    def _client(self) -> Any:
        if self._factory is not None:
            return self._factory()
        import boto3
        from botocore.config import Config  # type: ignore[import-untyped]

        return boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name="us-east-1",
            # Signature v4 signs the Content-Type and Content-Length headers of the PUT.
            config=Config(signature_version="s3v4"),
        )

    def sign_private_upload(self, *, key: str, mime_type: str, size_bytes: int) -> str:
        """A PUT link that only accepts exactly ``size_bytes`` bytes of ``mime_type``."""
        if size_bytes <= 0 or size_bytes > settings.max_upload_bytes:
            raise ValueError("Upload size is outside the allowed range")
        if mime_type not in settings.allowed_upload_mime_types:
            raise ValueError("Upload type is not allowed")
        return str(
            self._client().generate_presigned_url(
                "put_object",
                Params={
                    "Bucket": settings.s3_bucket_private,
                    "Key": key,
                    "ContentType": mime_type,
                    "ContentLength": size_bytes,
                },
                ExpiresIn=UPLOAD_LINK_SECONDS,
            )
        )

    def verify_upload(self, *, key: str, mime_type: str, size_bytes: int) -> UploadCheck:
        """Check the stored object against what was declared; delete it if it is wrong.

        Rejected when it is larger than ``max_upload_bytes``, a different size from the
        declared one, stored with another content type, or its first bytes are not of
        the declared type.
        """
        client = self._client()
        bucket = settings.s3_bucket_private
        try:
            head = client.head_object(Bucket=bucket, Key=key)
        except Exception as exc:  # botocore ClientError 404 / NoSuchKey
            if _not_found(exc):
                return UploadCheck("NOT_UPLOADED", "Nothing has been uploaded yet")
            raise
        stored = int(head.get("ContentLength", 0))
        reason = None
        if stored > settings.max_upload_bytes:
            reason = "TOO_LARGE"
        elif stored != size_bytes:
            reason = "SIZE_MISMATCH"
        elif (head.get("ContentType") or "").split(";")[0].strip() != mime_type:
            reason = "TYPE_MISMATCH"
        else:
            body = client.get_object(Bucket=bucket, Key=key, Range="bytes=0-31")["Body"].read()
            if sniff_type(bytes(body)) != mime_type:
                reason = "CONTENT_NOT_" + mime_type.split("/")[1].upper()
        if reason is not None:
            client.delete_object(Bucket=bucket, Key=key)
            return UploadCheck("REJECTED", reason, stored)
        return UploadCheck("UPLOADED", None, stored)

    def sign_private_download(self, *, key: str) -> str:
        return str(
            self._client().generate_presigned_url(
                "get_object",
                Params={"Bucket": settings.s3_bucket_private, "Key": key},
                ExpiresIn=300,
            )
        )


def _not_found(exc: Exception) -> bool:
    response = getattr(exc, "response", None) or {}
    code = str(response.get("Error", {}).get("Code", ""))
    return code in {"404", "NoSuchKey", "NotFound"} or type(exc).__name__ == "NoSuchKey"


__all__ = ["ObjectStorageService", "UploadCheck", "sniff_type"]
