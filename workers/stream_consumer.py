"""
Redis Streams consumer group helper.

Each worker type calls `consume_forever(stream, group, consumer_name, handler)`
which loops, calling `xreadgroup` with blocking and dispatching messages to
the handler. The handler must return True on success (triggers xack) or
raise/return False on failure (message stays in PEL for retry).
"""
import logging
import signal
import time
from collections.abc import Callable
from typing import Any

import redis

from api.config import settings

logger = logging.getLogger(__name__)

StreamMessage = dict[str, str]
MessageHandler = Callable[[str, StreamMessage], bool]


def _get_client() -> redis.Redis:
    return redis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_db,
        decode_responses=True,
        socket_keepalive=True,
    )


def ensure_consumer_group(r: redis.Redis, stream: str, group: str) -> None:
    """Create the consumer group if it does not exist. Uses $ to start from new messages."""
    try:
        r.xgroup_create(stream, group, id="0", mkstream=True)
        logger.info("Created consumer group '%s' on stream '%s'", group, stream)
    except redis.exceptions.ResponseError as exc:
        if "BUSYGROUP" in str(exc):
            logger.debug("Consumer group '%s' already exists on '%s'", group, stream)
        else:
            raise


def ack(r: redis.Redis, stream: str, group: str, msg_id: str) -> None:
    r.xack(stream, group, msg_id)
    logger.debug("xack stream=%s group=%s msg_id=%s", stream, group, msg_id)


def consume_forever(
    stream: str,
    group: str,
    consumer_name: str,
    handler: MessageHandler,
    *,
    block_ms: int | None = None,
) -> None:
    """
    Block-read from `stream` as `consumer_name` in `group`.

    Calls `handler(msg_id, fields)` for each message. xack is sent only when
    the handler returns True. On handler failure the message remains in the
    PEL and will be visible to XPENDING.

    Gracefully handles SIGTERM / SIGINT.
    """
    if block_ms is None:
        block_ms = settings.stream_block_ms

    r = _get_client()
    ensure_consumer_group(r, stream, group)

    shutdown = False

    def _handle_signal(signum: int, frame: Any) -> None:
        nonlocal shutdown
        logger.info("Signal %s received — draining and shutting down", signum)
        shutdown = True

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info(
        "Consumer starting: stream=%s group=%s consumer=%s block_ms=%d",
        stream, group, consumer_name, block_ms,
    )

    # On startup, first claim any messages left in our PEL from a previous crash
    _recover_pending(r, stream, group, consumer_name, handler)

    while not shutdown:
        try:
            results: list[Any] = r.xreadgroup(
                groupname=group,
                consumername=consumer_name,
                streams={stream: ">"},
                count=1,
                block=block_ms,
            )
        except redis.exceptions.ConnectionError:
            logger.warning("Redis connection lost — retrying in 2s")
            time.sleep(2)
            r = _get_client()
            continue

        if not results:
            # Timeout — no new messages; loop again
            continue

        for _stream_name, messages in results:
            for msg_id, fields in messages:
                logger.info("Received msg_id=%s fields=%s", msg_id, fields)
                try:
                    success = handler(msg_id, fields)
                except Exception:
                    logger.exception("Handler raised for msg_id=%s — leaving in PEL", msg_id)
                    success = False

                if success:
                    ack(r, stream, group, msg_id)

    logger.info("Consumer loop exited cleanly")


def _recover_pending(
    r: redis.Redis,
    stream: str,
    group: str,
    consumer_name: str,
    handler: MessageHandler,
) -> None:
    """Re-process any messages that were delivered to us but never ack'd."""
    pending = r.xpending_range(stream, group, min="-", max="+", count=100, consumername=consumer_name)
    if not pending:
        return

    logger.info("Recovering %d pending messages for consumer=%s", len(pending), consumer_name)
    msg_ids = [entry["message_id"] for entry in pending]
    claimed = r.xclaim(stream, group, consumer_name, min_idle_time=0, message_ids=msg_ids)

    for msg_id, fields in claimed:
        logger.info("Re-processing pending msg_id=%s", msg_id)
        try:
            success = handler(msg_id, fields)
        except Exception:
            logger.exception("Handler raised on pending msg_id=%s", msg_id)
            success = False

        if success:
            ack(r, stream, group, msg_id)


def stream_lag(stream: str, group: str) -> dict[str, int]:
    """Return lag metrics for the dashboard."""
    r = _get_client()
    try:
        info = r.xinfo_groups(stream)
        for g in info:
            if g["name"] == group:
                return {
                    "pending": g.get("pending", 0),
                    "lag": g.get("lag", 0),
                }
    except Exception:
        pass
    return {"pending": 0, "lag": 0}
