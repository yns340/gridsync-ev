"""PostgreSQL iş kuyruğu. Plan ve işin sonucu aynı işlemde kalıcı olur."""

from datetime import timedelta
from threading import Event
from uuid import UUID, uuid4

from flask import Flask, current_app
from sqlalchemy import and_, or_, select
from sqlalchemy.dialects import postgresql, sqlite
from werkzeug.exceptions import Conflict, HTTPException

from extensions import db
from models import utc_now
from operation_models import ScheduleJob
from services.scheduler_service import generate_plan

# İşçi satırı almadan veya işlem sırasında durduysa işi geri al. İş üzerinde
# çalışan bir bağlantı satır kilidini tuttuğu sürece SKIP LOCKED satırı atlar.
RECOVERY_DELAY = timedelta(minutes=5)


def enqueue_job(user_id: int, minutes: int, key: UUID) -> ScheduleJob:
    """Aynı kullanıcı ve anahtar eşzamanlı gelse bile tek yayın isteği oluştur."""
    insert = sqlite.insert if db.session.get_bind().dialect.name == "sqlite" else postgresql.insert
    stmt = insert(ScheduleJob).values(
        id=uuid4(), requested_by=user_id, request_key=key, validity_minutes=minutes, status="QUEUED"
    ).on_conflict_do_nothing(index_elements=[ScheduleJob.requested_by, ScheduleJob.request_key])
    db.session.execute(stmt)
    job = db.session.execute(select(ScheduleJob).filter_by(
        requested_by=user_id, request_key=key
    )).scalar_one()
    if job.validity_minutes != minutes:
        raise Conflict("Idempotency-Key already used with different validity_minutes")
    return job


def claim_job() -> UUID | None:
    now = utc_now()
    job = db.session.scalar(
        select(ScheduleJob).where(or_(
            ScheduleJob.status == "QUEUED",
            and_(ScheduleJob.status == "RUNNING", ScheduleJob.started_at < now - RECOVERY_DELAY),
        )).order_by(ScheduleJob.created_at, ScheduleJob.id)
        .limit(1).with_for_update(skip_locked=True)
    )
    if job is None:
        db.session.rollback()
        return None
    job_id = job.id
    job.status = "RUNNING"
    job.started_at = now
    db.session.commit()  # Durum, planlama sürerken diğer bağlantılardan okunabilir.
    return job_id


def run_one_job() -> bool:
    job_id = claim_job()
    if job_id is None:
        return False
    job = db.session.get(ScheduleJob, job_id, with_for_update=True)
    if job is None or job.status != "RUNNING":
        db.session.rollback()
        return False
    try:
        # Hata halinde yalnızca planı ve raporu geri al, iş kilidi bizde kalsın.
        with db.session.begin_nested():
            plan, _ = generate_plan(validity_minutes=job.validity_minutes)
            version = plan.plan_version
    except HTTPException as exc:
        job.status = "FAILED"
        job.error = (exc.description or "Scheduling failed")[:300]
    except Exception as exc:
        current_app.logger.error("Schedule job %s failed (%s)", job_id, type(exc).__name__)
        job.status = "FAILED"
        job.error = "Scheduling failed"
    else:
        job.plan_version = version
        job.status = "SUCCEEDED"
    job.finished_at = utc_now()
    db.session.commit()
    return True


def serve_jobs(app: Flask, stop: Event) -> None:
    """Her işte ayrı Flask oturumu kullan. Boş kuyrukta bağlantı tutma."""
    while not stop.is_set():
        with app.app_context():
            if run_one_job():
                continue
        stop.wait(0.25)
