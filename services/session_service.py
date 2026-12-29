"""Şarj olaylarını istasyonun gönderdiği kimliklerle tek işlemde eşleştirir."""

from werkzeug.exceptions import Conflict, Forbidden, NotFound

from extensions import db
from models import ChargingPlan, Session, SessionEvent, StationPlan, Vehicle, as_utc


def _check_plan(station_id, vehicle_id, version, event_type, occurred_at):
    """Sürüm bildiren istasyonun ölçümünü, olayın ait olduğu planla eşleştir."""
    plan = db.session.scalar(db.select(StationPlan).where(
        StationPlan.station_id == station_id,
        StationPlan.plan_version == version,
    ))
    if plan is None or not any(row["vehicle_id"] == vehicle_id for row in plan.allocations):
        raise Conflict("No matching plan allocation for this station and vehicle")

    published = db.session.get(ChargingPlan, version)
    if published is None or occurred_at < as_utc(published.created_at):
        raise Conflict("Event predates the published plan")
    # Geçerlilik, teslim anına değil başlangıç ölçümüne uygulanır. Bir STOP,
    # geçerli bir oturum başladıktan sonra plan süresi dolsa da gelebilir.
    if event_type == "START" and occurred_at >= as_utc(plan.expires_at):
        raise Conflict("Session started after the plan expired")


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

        # Ham olay yokken bu ölçüm doluysa yönetici eksik kaydı tamamlamıştır.
        reading_at = session.started_at if event_type == "START" else session.stopped_at
        if reading_at is not None:
            raise Conflict("Measurement already supplied by an administrator")

    # Kayıtlı bir olay tekrarlanırsa yukarıda yalnızca tekrar sayısı artar.
    # Önce STOP geldiyse geciken START'ın zamanını da ayrıca kontrol et.
    if plan_version is not None:
        _check_plan(station_id, vehicle_id, plan_version, event_type, occurred_at)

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
    db.session.add(session)
    db.session.flush()
    event = SessionEvent(
        event_id=event_id, session_id=session_id, event_type=event_type,
        meter_kwh=meter_kwh, occurred_at=occurred_at,
    )
    db.session.add(event)
    return session, event, False
