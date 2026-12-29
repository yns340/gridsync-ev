"""Yönetici düzeltmesini ve etkin ölçümü aynı işlemde kaydeder."""

from sqlalchemy import select
from werkzeug.exceptions import Conflict, NotFound

from extensions import db
from models import Session, Vehicle, as_utc
from operation_models import SessionResolution
from services.session_service import _check_plan


def resolve_measurement(*, session_id, resolution_id, admin_user_id,
                        event_type, occurred_at, meter_kwh, reason):
    # #14 ile aynı araç satırında sıraya gir. Beklerken değişebilen oturum
    # değerlerini ancak kilidi aldıktan sonra oku.
    vehicle = db.session.scalar(
        select(Vehicle.id).join(Session, Session.vehicle_id == Vehicle.id)
        .where(Session.id == session_id).with_for_update(of=Vehicle)
    )
    if vehicle is None:
        raise NotFound("Session not found")
    session = db.session.get_one(Session, session_id, populate_existing=True)
    previous = db.session.get(SessionResolution, resolution_id)
    if previous is not None:
        if (previous.session_id != session_id or previous.admin_user_id != admin_user_id
                or previous.event_type != event_type or as_utc(previous.occurred_at) != occurred_at
                or previous.meter_kwh != meter_kwh or previous.reason != reason):
            raise Conflict("Resolution ID already used with different data")
        return session, previous, True

    if session.plan_version is not None:
        _check_plan(session.station_id, vehicle, session.plan_version, event_type, occurred_at)

    if event_type == "START":
        old_time, old_meter = session.started_at, session.start_meter_kwh
        session.started_at, session.start_meter_kwh = occurred_at, meter_kwh
    else:
        old_time, old_meter = session.stopped_at, session.stop_meter_kwh
        session.stopped_at, session.stop_meter_kwh = occurred_at, meter_kwh

    if old_time is not None and as_utc(old_time) == occurred_at and old_meter == meter_kwh:
        raise Conflict("The measurement is already identical")
    if session.started_at is not None and session.stopped_at is not None:
        if as_utc(session.stopped_at) < as_utc(session.started_at):
            raise Conflict("STOP time precedes START time")
        if session.stop_meter_kwh < session.start_meter_kwh:
            raise Conflict("STOP meter is below START meter")

    resolution = SessionResolution(
        resolution_id=resolution_id, session_id=session_id, admin_user_id=admin_user_id,
        event_type=event_type, reason=reason, previous_occurred_at=old_time,
        previous_meter_kwh=old_meter, occurred_at=occurred_at, meter_kwh=meter_kwh,
    )
    db.session.add(resolution)
    db.session.flush()
    return session, resolution, False
