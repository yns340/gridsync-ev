from flask import Blueprint, jsonify, request
from werkzeug.exceptions import BadRequest, Forbidden, HTTPException, NotFound

from auth_utils import current_user_claims, role_required
from extensions import db
from models import (
    ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, ChargingPlan, StationPlan, as_utc, utc_now,
)
from routes.fleet_common import clean_text, json_error, read_body
from services.scheduler_service import (
    DEFAULT_VALIDITY_MINUTES, MAX_VALIDITY_MINUTES, collect_station_plan, generate_plan,
    latest_station_plan,
)

schedule_bp = Blueprint("schedules", __name__, url_prefix="/api/schedules")
schedule_bp.register_error_handler(HTTPException, json_error)


def plan_data(plan, station_plans):
    return {
        "plan_version": plan.plan_version,
        "created_at": as_utc(plan.created_at).isoformat(),
        "expires_at": as_utc(plan.expires_at).isoformat(),
        "depot_limit_kw": float(plan.depot_limit_kw),
        "total_scheduled_kwh": float(plan.total_scheduled_kwh),
        "total_shortfall_kwh": float(plan.total_shortfall_kwh),
        "shortfall_details": plan.shortfall_details,
        "reserved_from_versions": plan.reserved_from_versions,
        "stations": [
            {
                "station_id": row.station_id,
                "scheduled_kwh": float(row.scheduled_kwh),
                "shortfall_kwh": float(row.shortfall_kwh),
                "allocations": row.allocations,
            }
            for row in station_plans
        ],
    }


def station_plan_data(row, created_at, now):
    expires_at = as_utc(row.expires_at)
    return {
        "plan_version": row.plan_version,
        "station_id": row.station_id,
        "created_at": as_utc(created_at).isoformat(),
        "expires_at": expires_at.isoformat(),
        "is_expired": expires_at <= now,
        "acknowledged_at": as_utc(row.acknowledged_at).isoformat() if row.acknowledged_at else None,
        "scheduled_kwh": float(row.scheduled_kwh),
        "shortfall_kwh": float(row.shortfall_kwh),
        "allocations": row.allocations,
    }


def requested_validity():
    # Gövde isteğe bağlıdır: hiç gönderilmeyebilir veya {} olabilir.
    if not request.get_data().strip() or request.get_json(silent=True) == {}:
        return DEFAULT_VALIDITY_MINUTES
    minutes = read_body({"validity_minutes"})["validity_minutes"]
    if type(minutes) is not int or not 1 <= minutes <= MAX_VALIDITY_MINUTES:
        raise BadRequest(f"validity_minutes must be an integer from 1 to {MAX_VALIDITY_MINUTES}")
    return minutes


def history_filters():
    if set(request.args) - {"station_id", "plan_version"} or any(
        len(values) > 1 for _, values in request.args.lists()
    ):
        raise BadRequest("Only one station_id and one plan_version are supported")
    station_id = request.args.get("station_id")
    if station_id is not None:
        station_id = clean_text(station_id, "station_id", 50)
    version = request.args.get("plan_version")
    if version is not None:
        if not (version.isascii() and version.isdecimal() and len(version) <= 10
                and 1 <= int(version) <= 2_147_483_647):
            raise BadRequest("plan_version must be a positive integer")
        version = int(version)
    return station_id, version


@schedule_bp.post("/generate")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def generate_schedule():
    result = plan_data(*generate_plan(requested_validity()))
    db.session.commit()
    return jsonify(result), 201


@schedule_bp.get("/history")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION)
def schedule_history():
    station_id, version = history_filters()
    claims = current_user_claims()
    if claims["role"] == ROLE_STATION:
        own = claims["station_id"]
        if not own or station_id not in (None, own):
            raise Forbidden("Stations can only access their own plans")
        station_id = own
    query = db.select(StationPlan, ChargingPlan.created_at).join(
        ChargingPlan, ChargingPlan.plan_version == StationPlan.plan_version
    )
    if station_id is not None:
        query = query.where(StationPlan.station_id == station_id)
    if version is not None:
        query = query.where(StationPlan.plan_version == version)
    rows = db.session.execute(
        query.order_by(StationPlan.plan_version.desc(), StationPlan.station_id)
    )
    now = utc_now()
    return jsonify([station_plan_data(row, created_at, now) for row, created_at in rows])


@schedule_bp.get("/<station_id>")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION)
def get_schedule(station_id):
    claims = current_user_claims()
    is_station = claims["role"] == ROLE_STATION
    if is_station and claims["station_id"] != station_id:
        raise Forbidden("Stations can only access their own plans")
    # Yalnızca istasyonun kendi isteği onay sayılır. Yöneticinin bakması sayılmaz.
    row = collect_station_plan(station_id) if is_station else latest_station_plan(station_id)
    if row is None:
        raise NotFound("No charging plan is available for this station")
    created_at = db.session.get_one(ChargingPlan, row.plan_version).created_at
    return jsonify(station_plan_data(row, created_at, utc_now()))
