"""Ek operasyonların kalıcı kayıtları. Plan sürümleri planlayıcının tablolarından doğrulanır."""

from extensions import db
from models import utc_now


class SessionResolution(db.Model):
    __tablename__ = "session_resolutions"
    __table_args__ = (
        db.CheckConstraint("event_type IN ('START', 'STOP')", name="ck_resolution_type"),
        db.CheckConstraint("meter_kwh >= 0", name="ck_resolution_meter"),
        db.CheckConstraint("(previous_occurred_at IS NULL) = (previous_meter_kwh IS NULL)",
                           name="ck_resolution_previous"),
    )

    resolution_id = db.Column(db.Uuid, primary_key=True)
    session_id = db.Column(db.ForeignKey("sessions.id"), nullable=False, index=True)
    admin_user_id = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.String(500), nullable=False)
    event_type = db.Column(db.String(5), nullable=False)
    previous_occurred_at = db.Column(db.DateTime(timezone=True))
    previous_meter_kwh = db.Column(db.Numeric(15, 3))
    occurred_at = db.Column(db.DateTime(timezone=True), nullable=False)
    meter_kwh = db.Column(db.Numeric(15, 3), nullable=False)
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)


class AppliedPlan(db.Model):
    __tablename__ = "applied_plans"
    __table_args__ = (db.CheckConstraint("plan_version > 0", name="ck_applied_plan_version"),)

    station_id = db.Column(db.ForeignKey("stations.id"), primary_key=True)
    plan_version = db.Column(db.Integer, nullable=False)
    applied_at = db.Column(db.DateTime(timezone=True), nullable=False)


class ScheduleJob(db.Model):
    __tablename__ = "schedule_jobs"
    __table_args__ = (
        db.UniqueConstraint("requested_by", "request_key", name="uq_schedule_job_request"),
        db.CheckConstraint("status IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED')"),
        db.CheckConstraint("(status = 'SUCCEEDED') = (plan_version IS NOT NULL)"),
        db.Index("ix_schedule_jobs_pending", "status", "created_at"),
    )

    id = db.Column(db.Uuid, primary_key=True)
    requested_by = db.Column(db.Integer, nullable=False)
    request_key = db.Column(db.Uuid, nullable=False)
    validity_minutes = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(10), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    started_at = db.Column(db.DateTime(timezone=True))
    finished_at = db.Column(db.DateTime(timezone=True))
    plan_version = db.Column(db.Integer)
    error = db.Column(db.String(300))
