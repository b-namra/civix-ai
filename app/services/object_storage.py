"""S3-compatible private upload signing and public/private key separation."""

from __future__ import annotations

from typing import Any

from app.infrastructure.config import settings


class ObjectStorageService:
    def _client(self) -> Any:
        import boto3

        return boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name="us-east-1",
        )

    def sign_private_upload(self, *, key: str, mime_type: str) -> str:
        return str(
            self._client().generate_presigned_url(
                "put_object",
                Params={
                    "Bucket": settings.s3_bucket_private,
                    "Key": key,
                    "ContentType": mime_type,
                },
                ExpiresIn=900,
            )
        )

    def sign_private_download(self, *, key: str) -> str:
        return str(
            self._client().generate_presigned_url(
                "get_object",
                Params={"Bucket": settings.s3_bucket_private, "Key": key},
                ExpiresIn=300,
            )
        )


__all__ = ["ObjectStorageService"]
