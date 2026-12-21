"""Signed uploads bind size and type; the check after upload rejects and deletes."""

from __future__ import annotations

import urllib.parse
from typing import Any

import pytest

from app.infrastructure.config import settings
from app.services.object_storage import ObjectStorageService, sniff_type

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 60
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 60
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 50


class NotFound(Exception):
    response = {"Error": {"Code": "404"}}


class Body:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def read(self) -> bytes:
        return self.data


class FakeS3:
    """Holds objects as (content type, bytes, reported length)."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[str, bytes, int]] = {}
        self.deleted: list[str] = []

    def put(self, key: str, mime: str, data: bytes, length: int | None = None) -> None:
        self.objects[key] = (mime, data, len(data) if length is None else length)

    def head_object(self, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        if Key not in self.objects:
            raise NotFound()
        mime, _, length = self.objects[Key]
        return {"ContentLength": length, "ContentType": mime}

    def get_object(self, Bucket: str, Key: str, Range: str) -> dict[str, Any]:  # noqa: N803
        return {"Body": Body(self.objects[Key][1][:32])}

    def generate_presigned_url(self, method: str, Params: dict[str, Any], ExpiresIn: int) -> str:  # noqa: N803
        return f"https://storage.test/{Params['Key']}?signed=1"

    def delete_object(self, Bucket: str, Key: str) -> None:  # noqa: N803
        self.deleted.append(Key)
        self.objects.pop(Key, None)


def test_the_signed_upload_covers_the_exact_size_and_type() -> None:
    url = ObjectStorageService().sign_private_upload(
        key="original/x/a.jpg", mime_type="image/jpeg", size_bytes=1234
    )
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    assert query["X-Amz-SignedHeaders"].split(";") == ["content-length", "content-type", "host"]
    assert query["X-Amz-Expires"] == "900"
    service = ObjectStorageService()
    with pytest.raises(ValueError):
        service.sign_private_upload(
            key="k", mime_type="image/jpeg", size_bytes=settings.max_upload_bytes + 1
        )
    with pytest.raises(ValueError):
        service.sign_private_upload(key="k", mime_type="text/html", size_bytes=10)


def test_file_signatures() -> None:
    assert (sniff_type(JPEG), sniff_type(PNG), sniff_type(MP4)) == (
        "image/jpeg",
        "image/png",
        "video/mp4",
    )
    assert sniff_type(b"<html><script>") is None


@pytest.mark.parametrize(
    ("stored_type", "data", "declared", "length", "reason"),
    [
        ("image/jpeg", JPEG, len(JPEG), None, None),
        ("image/jpeg", JPEG, len(JPEG), settings.max_upload_bytes + 1, "TOO_LARGE"),
        ("image/jpeg", JPEG, 10, None, "SIZE_MISMATCH"),
        ("text/html", JPEG, len(JPEG), None, "TYPE_MISMATCH"),
        ("image/jpeg", b"<html>" + b"x" * 58, 64, None, "CONTENT_NOT_JPEG"),
    ],
)
def test_the_check_after_upload_rejects_and_deletes(
    stored_type: str, data: bytes, declared: int, length: int | None, reason: str | None
) -> None:
    s3 = FakeS3()
    s3.put("original/x/a.jpg", stored_type, data, length)
    check = ObjectStorageService(lambda: s3).verify_upload(
        key="original/x/a.jpg", mime_type="image/jpeg", size_bytes=declared
    )
    assert check.reason == reason
    if reason is None:
        assert check.ok and not s3.deleted
    else:
        assert check.state == "REJECTED" and s3.deleted == ["original/x/a.jpg"]


def test_nothing_uploaded_yet_is_not_a_rejection() -> None:
    s3 = FakeS3()
    check = ObjectStorageService(lambda: s3).verify_upload(
        key="missing.jpg", mime_type="image/jpeg", size_bytes=10
    )
    assert check.state == "NOT_UPLOADED" and not s3.deleted
