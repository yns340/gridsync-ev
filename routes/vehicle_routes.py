from datetime import datetime

from flask import Blueprint, jsonify, request
from werkzeug.exceptions import BadRequest, HTTPException, NotFound

from auth_utils import role_required
from extensions import db
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, Station, Vehicle, utc_now
from routes.fleet_common import as_utc, clean_text, json_error, quantity, read_body, save_record

vehicle_bp = Blueprint("vehicles", __name__, url_prefix="/api/vehicles")
vehicle_bp.register_error_handler(HTTPException, json_error)

REQUIRED = {"plate_number", "required_energy_kwh", "available_from", "departure_time"}


def vehicle_data(vehicle):
    return {
        "id": vehicle.id,
        "plate_number": vehicle.plate_number,
        "station_id": vehicle.station_id,
        "required_energy_kwh": float(vehicle.required_energy_kwh),
        "available_from": as_utc(vehicle.available_from).isoformat(),
        "departure_time": as_utc(vehicle.departure_time).isoformat(),
        "archived_at": as_utc(vehicle.archived_at).isoformat() if vehicle.archived_at else None,
    }


def parse_time(value, field):
    try:
        if isinstance(value, str):
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                return as_utc(parsed)
    except (ValueError, OverflowError):
        pass
    raise BadRequest(f"{field} must be an ISO 8601 timestamp with a timezone")


def vehicle_fields(*, creating=False):
    data = read_body(REQUIRED | {"station_id"}, REQUIRED if creating else ())
    if "plate_number" in data:
        plate = data["plate_number"]
        if isinstance(plate, str):
            plate = "".join(plate.split()).upper()
        data["plate_number"] = clean_text(plate, "plate_number", 20)
    if "required_energy_kwh" in data:
        data["required_energy_kwh"] = quantity(
            data["required_energy_kwh"], "required_energy_kwh", allow_zero=True
        )
    for field in ("available_from", "departure_time"):
        if field in data:
            data[field] = parse_time(data[field], field)
    if data.get("station_id") is not None:
        data["station_id"] = clean_text(data["station_id"], "station_id", 50)
        if db.session.get(Station, data["station_id"]) is None:
            raise NotFound("Station not found")
    return data


def save_vehicle(vehicle, *, created=False):
    if as_utc(vehicle.departure_time) <= as_utc(vehicle.available_from):
        raise BadRequest("departure_time must be later than available_from")
    return save_record(vehicle, vehicle_data, created=created)


def lock_vehicle(vehicle_id):
    # Güncelleme ve arşivleme aynı satır kilidini alır.
    if not 1 <= vehicle_id <= 2_147_483_647:
        raise NotFound("Vehicle not found")
    vehicle = db.session.get(Vehicle, vehicle_id, with_for_update=True)
    if vehicle is None:
        raise NotFound("Vehicle not found")
    return vehicle


@vehicle_bp.post("")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def create_vehicle():
    vehicle = Vehicle(**vehicle_fields(creating=True))
    return save_vehicle(vehicle, created=True)


@vehicle_bp.get("")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def list_vehicles():
    include_archived = request.args.get("include_archived", "false").lower()
    if include_archived not in ("true", "false"):
        raise BadRequest("include_archived must be true or false")
    query = db.select(Vehicle).order_by(Vehicle.id)
    if include_archived == "false":
        query = query.where(Vehicle.archived_at.is_(None))
    return jsonify([vehicle_data(vehicle) for vehicle in db.session.scalars(query)])


@vehicle_bp.put("/<int:vehicle_id>")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def update_vehicle(vehicle_id):
    changes = vehicle_fields()
    vehicle = lock_vehicle(vehicle_id)
    if vehicle.archived_at is not None:
        raise NotFound("Vehicle is archived")
    for field, value in changes.items():
        setattr(vehicle, field, value)
    return save_vehicle(vehicle)


@vehicle_bp.delete("/<int:vehicle_id>")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def archive_vehicle(vehicle_id):
    vehicle = lock_vehicle(vehicle_id)
    if vehicle.archived_at is None:
        vehicle.archived_at = utc_now()
    db.session.commit()
    return "", 204
