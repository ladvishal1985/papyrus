"""Thin wrapper around Redis Streams for publishing messages from the API."""
import logging
import uuid

import redis

from api.config import settings

logger = logging.getLogger(__name__)

_redis_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            decode_responses=True,
        )
    return _redis_client


def publish_parse_event(document_id: uuid.UUID, raw_key: str, filename: str) -> str:
    """Publish a message to the docs:parse stream. Returns the Redis stream message ID."""
    r = get_redis()
    msg_id: str = r.xadd(
        settings.stream_parse,
        {
            "document_id": str(document_id),
            "raw_key": raw_key,
            "filename": filename,
        },
    )
    logger.info("Published parse event for doc=%s msg_id=%s", document_id, msg_id)
    return msg_id


def publish_to_stream(stream: str, fields: dict) -> str:
    r = get_redis()
    msg_id: str = r.xadd(stream, fields)
    logger.debug("xadd %s fields=%s msg_id=%s", stream, fields, msg_id)
    return msg_id


def check_connection() -> bool:
    try:
        get_redis().ping()
        return True
    except Exception:
        return False
