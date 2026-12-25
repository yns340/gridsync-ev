from flask import Blueprint, jsonify, request
from werkzeug.exceptions import BadRequest, Conflict, HTTPException, NotFound

from auth_utils import role_required
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER
from routes.fleet_common import clean_text, json_error
from services.report_service import carbon_report, session_statistics

report_bp = Blueprint("reports", __name__, url_prefix="/api")
report_bp.register_error_handler(HTTPException, json_error)


def optional_parameter(name: str) -> str | None:
    if set(request.args) - {name} or len(request.args.getlist(name)) > 1:
        raise BadRequest(f"Only one optional {name} is supported")
    return request.args.get(name)


@report_bp.get("/statistics")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def statistics():
    station_id = optional_parameter("station_id")
    if station_id is not None:
        station_id = clean_text(station_id, "station_id", 50)
    return jsonify(session_statistics(station_id))


@report_bp.get("/reports/carbon")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def report_carbon():
    raw = optional_parameter("plan_version")
    version = None
    if raw is not None:
        if not (raw.isascii() and raw.isdecimal() and len(raw) <= 10 and 1 <= int(raw) <= 2_147_483_647):
            raise BadRequest("plan_version must be a positive integer")
        version = int(raw)
    try:
        result = carbon_report(version)
    except ValueError as exc:
        raise Conflict("Stored plan data is inconsistent") from exc
    if result is None:
        raise NotFound("No published charging plan is available for this report")
    return jsonify(result)
