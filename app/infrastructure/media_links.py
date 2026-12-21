"""Time-limited signed links to private media, for the app to show a photo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.infrastructure.config import settings


def _client() -> Any:
    import boto3
    from botocore.config import Config  # type: ignore[import-untyped]

    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name="us-east-1",
        # Signature v4: the link states its own lifetime (X-Amz-Expires), as MinIO expects.
        config=Config(signature_version="s3v4"),
    )


def signed_download(key: str, seconds: int | None = None) -> tuple[str, datetime]:
    """A GET link to ``key`` in the private bucket and the time it stops working."""
    ttl = max(30, min(seconds or settings.after_photo_url_seconds, 3600))
    url = _client().generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.s3_bucket_private, "Key": key},
        ExpiresIn=ttl,
    )
    return str(url), datetime.now(UTC) + timedelta(seconds=ttl)
