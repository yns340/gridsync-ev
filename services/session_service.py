"""Şarj olaylarını istasyonun gönderdiği kimliklerle tek işlemde eşleştirir."""

from werkzeug.exceptions import Conflict, Forbidden, NotFound

from extensions import db
from models import Session, SessionEvent, Vehicle, as_utc


def reconcile_event(*, station_id, vehicle_id, session_id, event_id,
                    event_type, occurred_at, meter_kwh, plan_version=None):
    # İlk olay geldiğinde kilitlenecek bir oturum satırı olmayabilir.
    # Aynı araçtaki olaylar ve arşivleme ortak araç satırında sıralanır.
    vehicle = db.session.get(Vehicle, vehicle_id, with_for_update=True)
    if vehicle is None:
        raise NotFound("Vehicle not found")

    session = db.session.get(Session, session_id)
    if session is None:
        if vehicle.station_id != station_id:
            raise Forbidden("Vehicle is not assigned to this station")
        if vehicle.archived_at and occurred_at > as_utc(vehicle.archived_at):
            raise Conflict("Cannot start a new session after archival")
        session = Session(
            id=session_id, station_id=station_id, vehicle_id=vehicle_id,
            plan_version=plan_version,
        )
        db.session.add(session)
    else:
        # Daha sonra yapılan araç ataması eski oturumu başka istasyona taşımaz.
        if session.station_id != station_id:
            raise Forbidden("Session belongs to another station")
        if session.vehicle_id != vehicle_id or session.plan_version != plan_version:
            raise Conflict("Vehicle or plan version differs from the original session")

        previous = db.session.scalar(db.select(SessionEvent).filter_by(
            session_id=session_id, event_type=event_type,
        ))
        if previous is not None:
            if (previous.event_id != event_id or previous.meter_kwh != meter_kwh
                    or as_utc(previous.occurred_at) != occurred_at):
                raise Conflict("Different event already stored for this session and type")
            previous.retry_count += 1
            return session, previous, True

    if event_type == "START":
        session.started_at = occurred_at
        session.start_meter_kwh = meter_kwh
    else:
        session.stopped_at = occurred_at
        session.stop_meter_kwh = meter_kwh

    if session.started_at is not None and session.stopped_at is not None:
        if as_utc(session.stopped_at) < as_utc(session.started_at):
            raise Conflict("STOP time precedes START time")
        if session.stop_meter_kwh < session.start_meter_kwh:
            raise Conflict("STOP meter is below START meter")

    # FK için oturumu önce yaz. İki kayıt aynı transaction içinde kalır.
    db.session.flush()
    event = SessionEvent(
        event_id=event_id, session_id=session_id, event_type=event_type,
        meter_kwh=meter_kwh, occurred_at=occurred_at,
    )
    db.session.add(event)
    return session, event, False
