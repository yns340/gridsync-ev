from flask import Blueprint, jsonify
from werkzeug.exceptions import HTTPException, NotFound

from auth_utils import role_required
from extensions import db
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, DepotConfig, as_utc, utc_now
from routes.fleet_common import json_error, quantity, read_body, save_record

depot_bp = Blueprint("depot", __name__, url_prefix="/api/depot")
depot_bp.register_error_handler(HTTPException, json_error)

DEPOT_ID = 1


def depot_data(depot):
    return {
        "max_power_kw": float(depot.max_power_kw),
        "updated_at": as_utc(depot.updated_at).isoformat(),
    }


@depot_bp.get("")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def get_depot():
    depot = db.session.get(DepotConfig, DEPOT_ID)
    if depot is None:
        raise NotFound("Depot power limit is not configured")
    return jsonify(depot_data(depot))


@depot_bp.put("")
@role_required(ROLE_ADMIN)
def set_depot():
    data = read_body({"max_power_kw"}, ("max_power_kw",))
    max_power_kw = quantity(data["max_power_kw"], "max_power_kw")
    depot = db.session.get(DepotConfig, DEPOT_ID, with_for_update=True)
    if depot is None:
        depot = DepotConfig(id=DEPOT_ID)
        db.session.add(depot)
    depot.max_power_kw = max_power_kw
    depot.updated_at = utc_now()
    # PUT ilk kayıtta da 200 döner.
    return save_record(depot, depot_data)
