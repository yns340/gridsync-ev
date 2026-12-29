from uuid import UUID

from flask import Blueprint, jsonify
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import BadRequest, Conflict, HTTPException

from auth_utils import current_user_claims, role_required
from extensions import db
from models import ROLE_ADMIN, as_utc
from routes.fleet_common import clean_text, json_error, parse_time, quantity, read_body
from routes.session_routes import session_data
from services.resolution_service import resolve_measurement

resolution_bp = Blueprint("resolutions", __name__, url_prefix="/api/sessions")
resolution_bp.register_error_handler(HTTPException, json_error)
FIELDS = {"resolution_id", "event_type", "occurred_at", "meter_kwh", "reason"}


def resolution_fields():
    data = read_body(FIELDS, FIELDS)
    try:
        data["resolution_id"] = UUID(str(data["resolution_id"]))
    except ValueError:
        raise BadRequest("resolution_id must be a UUID") from None
    if data["event_type"] not in ("START", "STOP"):
        raise BadRequest("event_type must be START or STOP")
    data["occurred_at"] = parse_time(data["occurred_at"], "occurred_at")
    data["meter_kwh"] = quantity(data["meter_kwh"], "meter_kwh", allow_zero=True, integer_digits=12)
    data["reason"] = clean_text(data["reason"], "reason", 500)
    return data


def reading(occurred_at, meter_kwh):
    return {
        "occurred_at": as_utc(occurred_at).isoformat() if occurred_at else None,
        "meter_kwh": float(meter_kwh) if meter_kwh is not None else None,
    }


@resolution_bp.post("/<uuid:session_id>/resolutions")
@role_required(ROLE_ADMIN)
def resolve_session(session_id):
    try:
        session, resolution, duplicate = resolve_measurement(
            session_id=session_id, admin_user_id=current_user_claims()["user_id"], **resolution_fields()
        )
        result = {
            "resolution_id": str(resolution.resolution_id),
            "event_type": resolution.event_type,
            "admin_user_id": resolution.admin_user_id,
            "reason": resolution.reason,
            "resolved_at": as_utc(resolution.resolved_at).isoformat(),
            "before": reading(resolution.previous_occurred_at, resolution.previous_meter_kwh),
            "after": reading(resolution.occurred_at, resolution.meter_kwh),
            "duplicate": duplicate,
            "session": session_data(session),
        }
        db.session.commit()
    except IntegrityError as exc:
        raise Conflict("Resolution conflicts with a stored record") from exc
    return jsonify(result), 200 if duplicate else 201
