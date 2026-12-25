from flask import Blueprint, jsonify
from werkzeug.exceptions import BadRequest, HTTPException, NotFound

from auth_utils import role_required
from extensions import db
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, Station
from routes.fleet_common import as_utc, clean_text, json_error, quantity, read_body, save_record

station_bp = Blueprint("stations", __name__, url_prefix="/api/stations")
station_bp.register_error_handler(HTTPException, json_error)


def station_data(station):
    return {
        "id": station.id,
        "name": station.name,
        "rated_power_kw": float(station.rated_power_kw),
        "status": station.status,
        "created_at": as_utc(station.created_at).isoformat(),
    }


def station_fields(*, creating=False):
    allowed = {"name", "rated_power_kw", "status"}
    if creating:
        allowed.add("id")
    data = read_body(allowed, ("id", "name", "rated_power_kw") if creating else ())
    if "id" in data:
        identifier = clean_text(data["id"], "id", 50)
        if "/" in identifier or identifier in (".", ".."):
            raise BadRequest("Station ID must be a single URL segment")
        # GET /api/schedules/<station_id> ile /api/schedules/history çakışmasın.
        if identifier == "history":
            raise BadRequest("Station ID is reserved for schedule history")
        data["id"] = identifier
    if "name" in data:
        data["name"] = clean_text(data["name"], "name", 120)
    if "rated_power_kw" in data:
        data["rated_power_kw"] = quantity(data["rated_power_kw"], "rated_power_kw")
    if "status" in data and data["status"] not in ("ONLINE", "OFFLINE", "MAINTENANCE"):
        raise BadRequest("Invalid station status")
    return data


@station_bp.post("")
@role_required(ROLE_ADMIN)
def create_station():
    station = Station(**station_fields(creating=True))
    return save_record(station, station_data, created=True)


@station_bp.get("")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def list_stations():
    stations = db.session.scalars(db.select(Station).order_by(Station.id))
    return jsonify([station_data(station) for station in stations])


@station_bp.put("/<station_id>")
@role_required(ROLE_ADMIN)
def update_station(station_id):
    changes = station_fields()
    station = db.session.get(Station, station_id, with_for_update=True)
    if station is None:
        raise NotFound("Station not found")
    for field, value in changes.items():
        setattr(station, field, value)
    return save_record(station, station_data)
