from uuid import UUID

from flask import Blueprint, jsonify
from sqlalchemy import select, true
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import BadRequest, Conflict, Forbidden, HTTPException, NotFound

from auth_utils import current_user_claims, role_required
from extensions import db
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, Session, SessionEvent, as_utc
from routes.fleet_common import json_error, parse_time, quantity, read_body
from services.session_service import reconcile_event

session_bp = Blueprint("sessions", __name__, url_prefix="/api/sessions")
session_bp.register_error_handler(HTTPException, json_error)

REQUIRED = {"session_id", "event_id", "event_type", "vehicle_id", "meter_kwh", "occurred_at"}


def station_scope():
    claims = current_user_claims()
    if claims["role"] == ROLE_STATION:
        if not claims["station_id"]:
            raise Forbidden("Station identity is missing")
        return claims["station_id"]
    return None


def event_fields():
    data = read_body(REQUIRED | {"plan_version", "station_id"}, REQUIRED)
    station_id = station_scope()
    if data.get("station_id", station_id) != station_id:
        raise Forbidden("Station identity does not match token")
    data["station_id"] = station_id
    for key in ("session_id", "event_id"):
        try:
            data[key] = UUID(str(data[key]))
        except ValueError:
            raise BadRequest(f"{key} must be a UUID") from None
    if data["event_type"] not in ("START", "STOP"):
        raise BadRequest("event_type must be START or STOP")
    for key in ("vehicle_id", "plan_version"):
        value = data.get(key)
        if key == "plan_version" and value is None:
            continue
        if type(value) is not int or not 1 <= value <= 2_147_483_647:
            raise BadRequest(f"{key} must be a positive integer")
    data["meter_kwh"] = quantity(data["meter_kwh"], "meter_kwh", allow_zero=True, integer_digits=12)
    data["occurred_at"] = parse_time(data["occurred_at"], "occurred_at")
    return data


def session_data(session):
    # Tüketim sayaç farkından türetilir. Tekrarlar toplamı artıramaz.
    energy = None
    if session.status == "CLOSED":
        energy = float(session.stop_meter_kwh - session.start_meter_kwh)
    return {
        "id": str(session.id),
        "station_id": session.station_id,
        "vehicle_id": session.vehicle_id,
        "plan_version": session.plan_version,
        "status": session.status,
        "started_at": as_utc(session.started_at).isoformat() if session.started_at else None,
        "stopped_at": as_utc(session.stopped_at).isoformat() if session.stopped_at else None,
        "start_meter_kwh": float(session.start_meter_kwh) if session.start_meter_kwh is not None else None,
        "stop_meter_kwh": float(session.stop_meter_kwh) if session.stop_meter_kwh is not None else None,
        "energy_kwh": energy,
    }


def event_data(event):
    return {
        "event_id": str(event.event_id),
        "event_type": event.event_type,
        "meter_kwh": float(event.meter_kwh),
        "occurred_at": as_utc(event.occurred_at).isoformat(),
        "received_at": as_utc(event.received_at).isoformat(),
        "retry_count": event.retry_count,
    }


@session_bp.post("/events")
@role_required(ROLE_STATION)
def record_event():
    try:
        session, event, duplicate = reconcile_event(**event_fields())
        db.session.flush()
        result = {
            "session": session_data(session),
            "event_id": str(event.event_id),
            "retry_count": event.retry_count,
            "duplicate": duplicate,
        }
        db.session.commit()
    except IntegrityError as exc:
        # Blueprint hata işleyicisi, olaya ait oturum değişikliğini de geri alır.
        raise Conflict("Event or session conflicts with a stored record") from exc
    return jsonify(result), 200 if duplicate else 201


def session_access_filter():
    station_id = station_scope()
    return true() if station_id is None else Session.station_id == station_id


@session_bp.get("")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION)
def list_sessions():
    query = select(Session).where(session_access_filter()).order_by(
        db.func.coalesce(Session.started_at, Session.stopped_at).desc(), Session.id
    )
    return jsonify([session_data(row) for row in db.session.scalars(query)])


@session_bp.get("/<uuid:session_id>")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION)
def get_session(session_id):
    # Durum ve en fazla iki olay aynı sorgunun tutarlı görüntüsünden gelir.
    query = (
        select(Session, SessionEvent)
        .outerjoin(SessionEvent, SessionEvent.session_id == Session.id)
        .where(session_access_filter(), Session.id == session_id)
        .order_by(SessionEvent.occurred_at, SessionEvent.event_type)
    )
    rows = db.session.execute(query).all()
    if not rows:
        raise NotFound("Session not found")
    result = session_data(rows[0][0])
    result["events"] = [event_data(event) for _, event in rows if event is not None]
    return jsonify(result)
