import json
import logging
from io import BytesIO
from typing import Any

import boto3
from botocore.exceptions import ClientError
from tenacity import retry, stop_after_attempt, wait_exponential

from api.config import settings

logger = logging.getLogger(__name__)

BUCKETS = [
    settings.minio_bucket_raw,
    settings.minio_bucket_parsed,
    settings.minio_bucket_summaries,
    settings.minio_bucket_vectors,
]


def _make_client() -> Any:
    return boto3.client(
        "s3",
        endpoint_url=settings.minio_endpoint,
        aws_access_key_id=settings.minio_access_key,
        aws_secret_access_key=settings.minio_secret_key,
        region_name="us-east-1",  # required by boto3 even for MinIO
    )


# Module-level client — workers and API each create their own process-local client
_client = None


def get_client() -> Any:
    global _client
    if _client is None:
        _client = _make_client()
    return _client


def ensure_buckets() -> None:
    """Create all required buckets if they don't exist. Called at startup."""
    client = get_client()
    for bucket in BUCKETS:
        try:
            client.head_bucket(Bucket=bucket)
            logger.debug("Bucket exists: %s", bucket)
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            if code in ("404", "NoSuchBucket"):
                client.create_bucket(Bucket=bucket)
                logger.info("Created bucket: %s", bucket)
            else:
                raise


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=8))
def upload_bytes(bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
    get_client().put_object(
        Bucket=bucket,
        Key=key,
        Body=data,
        ContentType=content_type,
    )
    logger.debug("Uploaded %d bytes to s3://%s/%s", len(data), bucket, key)


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=8))
def download_bytes(bucket: str, key: str) -> bytes:
    response = get_client().get_object(Bucket=bucket, Key=key)
    data: bytes = response["Body"].read()
    logger.debug("Downloaded %d bytes from s3://%s/%s", len(data), bucket, key)
    return data


def upload_json(bucket: str, key: str, obj: Any) -> None:
    payload = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
    upload_bytes(bucket, key, payload, content_type="application/json")


def download_json(bucket: str, key: str) -> Any:
    return json.loads(download_bytes(bucket, key))


def check_connection() -> bool:
    try:
        get_client().list_buckets()
        return True
    except Exception:
        return False
