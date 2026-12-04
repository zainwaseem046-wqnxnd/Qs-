"""S3-compatible storage: correct requests for AWS S3 and for Google Cloud Storage (no network: botocore Stubber)."""

from __future__ import annotations

import io

import pytest
from botocore.stub import ANY, Stubber

from app.domains.documents.storage import S3Storage


@pytest.fixture(autouse=True)
def fake_credentials(monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-key-id")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret")


def _put(storage: S3Storage, expected: dict) -> None:  # type: ignore[type-arg]
    with Stubber(storage.client) as stub:
        stub.add_response("put_object", {}, {"Bucket": "docs", "Key": "tenant-1/doc-1/v1", "Body": ANY, **expected})
        storage.put("tenant-1/doc-1/v1", io.BytesIO(b"%PDF-1.7 test"), "application/pdf")
        stub.assert_no_pending_responses()


def test_aws_uploads_request_server_side_encryption() -> None:
    s = S3Storage("docs", None, "us-east-1")
    assert s.is_aws
    _put(s, {"ContentType": "application/pdf", "ServerSideEncryption": "AES256"})


def test_google_cloud_storage_uploads_omit_aws_only_headers() -> None:
    s = S3Storage("docs", "https://storage.googleapis.com", "auto")
    assert not s.is_aws
    assert s.client.meta.endpoint_url == "https://storage.googleapis.com"
    assert s.client.meta.config.request_checksum_calculation == "when_required"
    _put(s, {"ContentType": "application/pdf"})  # Stubber fails on any unexpected parameter such as SSE
