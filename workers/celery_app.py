"""Celery application instance shared by all worker modules."""
from celery import Celery

from api.config import settings

celery_app = Celery(
    "papyrus",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "workers.parser",
        "workers.summarizer",
        "workers.vectorizer",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # Prevent tasks from being silently lost on broker restart
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
)
