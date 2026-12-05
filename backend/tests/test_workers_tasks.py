"""Celery wiring tests; no running broker or database required."""
from uuid import uuid4

from app.workers import tasks
from app.workers.celery_app import celery_app
from app.workers.domain import DispatchClaim


def test_periodic_task_is_registered_with_expiry():
    schedule = celery_app.conf.beat_schedule["scan-due-crafting"]
    assert schedule["task"] == tasks.scan_due_jobs.name
    assert schedule["options"]["queue"] == "crafting-scan"
    assert schedule["options"]["expires"] > schedule["schedule"]
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.accept_content == ["json"]


def test_scanner_publishes_serializable_claims(monkeypatch):
    claim = DispatchClaim(uuid4(), uuid4(), 1)
    published = []

    async def fake_claim():
        return [claim]

    def fake_publish(**kwargs):
        published.append(kwargs)

    monkeypatch.setattr(tasks, "_claim", fake_claim)
    monkeypatch.setattr(tasks.complete_crafting_job, "apply_async", fake_publish)
    tasks.scan_due_jobs.run()
    assert len(published) == 1
    assert published[0]["args"] == [str(claim.job_id), str(claim.token)]
    assert published[0]["queue"] == "crafting"
    assert published[0]["expires"] > 0


def test_worker_passes_uuid_and_token(monkeypatch):
    job_id, token = uuid4(), uuid4()
    seen = []

    async def fake_process(received_job, received_token):
        seen.append((received_job, received_token))
        return "completed"

    monkeypatch.setattr(tasks, "_process", fake_process)
    tasks.complete_crafting_job.run(str(job_id), str(token))
    assert seen == [(job_id, token)]
