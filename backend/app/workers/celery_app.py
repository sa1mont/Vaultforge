from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "vaultforge",
    broker=settings.celery_broker_url,
    include=["app.workers.tasks", "app.workers.events_tasks"],
)

celery_app.conf.update(
    timezone="UTC",
    enable_utc=True,
    accept_content=["json"],
    task_serializer="json",
    result_serializer="json",
    task_ignore_result=True,
    task_default_queue="crafting",
    task_routes={
        "vaultforge.crafting.scan_due": {"queue": "crafting-scan"},
        "vaultforge.crafting.complete": {"queue": "crafting"},
        "vaultforge.events.relay": {"queue": "events"},
    },
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    worker_cancel_long_running_tasks_on_connection_loss=True,
    task_soft_time_limit=50,
    task_time_limit=60,
    broker_connection_retry_on_startup=True,
    broker_connection_timeout=5,
    broker_transport_options={
        "visibility_timeout": 600,
        "socket_connect_timeout": 5,
        "socket_timeout": 5,
    },
    task_publish_retry=True,
    task_publish_retry_policy={
        "max_retries": 2,
        "interval_start": 0,
        "interval_step": 0.2,
        "interval_max": 1,
    },
    beat_schedule={
        "relay-domain-events": {
            "task": "vaultforge.events.relay",
            "schedule": float(settings.events_relay_interval_seconds),
            "options": {"queue": "events", "expires": settings.events_relay_interval_seconds * 2},
        },
        "scan-due-crafting": {
            "task": "vaultforge.crafting.scan_due",
            "schedule": float(settings.crafting_scan_interval_seconds),
            "options": {
                "queue": "crafting-scan",
                "expires": settings.crafting_scan_interval_seconds * 2,
            },
        },
    },
)
