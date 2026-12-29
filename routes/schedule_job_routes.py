"""#26 ve #12 için isteğe bağlı asenkron yanıt."""

from uuid import UUID, uuid4

from flask import Blueprint, jsonify, request, url_for
from werkzeug.exceptions import BadRequest, HTTPException, NotFound

from auth_utils import current_user_claims, role_required
from extensions import db
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, as_utc
from operation_models import ScheduleJob
from routes.fleet_common import json_error
from routes.schedule_routes import requested_validity
from services.schedule_jobs import enqueue_job

job_bp = Blueprint("schedule_jobs", __name__, url_prefix="/api/schedule-jobs")
job_bp.register_error_handler(HTTPException, json_error)


def serialize(job: ScheduleJob) -> dict:
    return {
        "id": str(job.id),
        "status": job.status,
        "created_at": as_utc(job.created_at).isoformat(),
        "started_at": as_utc(job.started_at).isoformat() if job.started_at else None,
        "finished_at": as_utc(job.finished_at).isoformat() if job.finished_at else None,
        "plan_version": job.plan_version,
        "error": job.error,
    }


@job_bp.before_app_request
def async_schedule_preference():
    # Yalnızca açıkça asenkron çalıştırma isteyen #12 isteklerini kuyruğa al.
    # Diğer istekler özgün planlama endpoint'ine aynı şekilde ulaşır.
    if request.endpoint == "schedules.generate_schedule" and request.method == "POST":
        choices = request.headers.get("Prefer", "").lower().split(",")
        if any(choice.strip() == "respond-async" for choice in choices):
            return submit_job()


@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def submit_job():
    raw_key = request.headers.get("Idempotency-Key")
    try:
        key = uuid4() if raw_key is None else UUID(raw_key)
    except ValueError:
        raise BadRequest("Idempotency-Key must be a UUID") from None
    job = enqueue_job(current_user_claims()["user_id"], requested_validity(), key)
    response = jsonify(serialize(job))
    response.headers["Location"] = url_for("schedule_jobs.get_job", job_id=job.id)
    response.headers["Preference-Applied"] = "respond-async"
    db.session.commit()
    return response, 202


@job_bp.get("/<uuid:job_id>")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def get_job(job_id):
    claims = current_user_claims()
    job = db.session.get(ScheduleJob, job_id)
    if job is None or (claims["role"] != ROLE_ADMIN and claims["user_id"] != job.requested_by):
        raise NotFound("Schedule job not found")
    response = jsonify(serialize(job))
    response.headers["Cache-Control"] = "no-store"
    if job.status in ("QUEUED", "RUNNING"):
        response.headers["Retry-After"] = "1"
    return response
