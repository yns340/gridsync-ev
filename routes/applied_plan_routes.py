from flask import Blueprint, jsonify
from werkzeug.exceptions import BadRequest, Forbidden, HTTPException

from auth_utils import current_user_claims, role_required
from extensions import db
from models import ROLE_STATION, as_utc
from routes.fleet_common import json_error, read_body
from services.applied_plan_service import record_applied_plan

applied_plan_bp = Blueprint("applied_plans", __name__, url_prefix="/api/stations")
applied_plan_bp.register_error_handler(HTTPException, json_error)


@applied_plan_bp.put("/<station_id>/applied-plan")
@role_required(ROLE_STATION)
def report_applied_plan(station_id):
    if current_user_claims()["station_id"] != station_id:
        raise Forbidden("Stations can only report their own applied plan")
    version = read_body({"plan_version"}, ("plan_version",))["plan_version"]
    if type(version) is not int or not 1 <= version <= 2_147_483_647:
        raise BadRequest("plan_version must be a positive integer")

    applied = record_applied_plan(station_id, version)
    result = {
        "station_id": applied.station_id,
        "plan_version": applied.plan_version,
        "applied_at": as_utc(applied.applied_at).isoformat(),
    }
    db.session.commit()
    return jsonify(result), 200
