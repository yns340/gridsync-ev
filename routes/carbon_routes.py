from itertools import pairwise

from flask import Blueprint, jsonify, request
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import BadRequest, Conflict, HTTPException

from auth_utils import role_required
from extensions import db
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, CarbonIntensity, as_utc
from routes.fleet_common import clean_text, json_error, parse_time, quantity

carbon_bp = Blueprint("carbon", __name__, url_prefix="/api/carbon-intensity")
carbon_bp.register_error_handler(HTTPException, json_error)

REQUIRED_FIELDS = {"start_time", "end_time", "carbon_g_per_kwh"}
ALLOWED_FIELDS = REQUIRED_FIELDS | {"source"}
# İçe aktarmaları sıraya koyan, uygulamaya özgü sabit kilit anahtarı.
IMPORT_LOCK = 465_011


def period_data(period):
    return {
        "id": period.id,
        "start_time": as_utc(period.start_time).isoformat(),
        "end_time": as_utc(period.end_time).isoformat(),
        "carbon_g_per_kwh": float(period.carbon_g_per_kwh),
        "source": period.source,
        "created_at": as_utc(period.created_at).isoformat(),
    }


def read_rows():
    """Tek dönem, {"periods": [...]} veya doğrudan liste gövdesini listeye çevirir."""
    data = request.get_json(silent=True)
    if isinstance(data, dict) and "periods" in data:
        if len(data) > 1:
            raise BadRequest("Unknown field next to periods")
        data = data["periods"]
    elif isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not data:
        raise BadRequest("A period object or a non-empty list of periods is required")
    return data


def parse_period(row):
    if not isinstance(row, dict):
        raise BadRequest("Each period must be a JSON object")
    if row.keys() - ALLOWED_FIELDS:
        raise BadRequest("Unknown or read-only field")
    missing = REQUIRED_FIELDS - row.keys()
    if missing:
        raise BadRequest("Missing fields: " + ", ".join(sorted(missing)))
    start = parse_time(row["start_time"], "start_time")
    end = parse_time(row["end_time"], "end_time")
    if end <= start:
        raise BadRequest("end_time must be after start_time")
    source = row.get("source")
    return CarbonIntensity(
        start_time=start,
        end_time=end,
        carbon_g_per_kwh=quantity(row["carbon_g_per_kwh"], "carbon_g_per_kwh", allow_zero=True),
        source=None if source is None else clean_text(source, "source", 100),
    )


def has_overlap(windows):
    # Başlangıca göre sıralı listede çakışma varsa en az bir komşu çift çakışır.
    return any(left[1] > right[0] for left, right in pairwise(sorted(windows)))


def reject_overlaps(periods):
    windows = [(period.start_time, period.end_time) for period in periods]
    if has_overlap(windows):
        raise Conflict("Periods in the request overlap each other")
    # Eşzamanlı iki istek birbirinin commit edilmemiş satırlarını göremez.
    # Kilit commit veya rollback ile kendiliğinden bırakılır.
    if db.session.get_bind().dialect.name == "postgresql":
        db.session.execute(db.select(db.func.pg_advisory_xact_lock(IMPORT_LOCK)))
    # Her dönem için ayrı sorgu yerine isteğin kapsadığı aralığı bir kez oku.
    existing = db.session.execute(
        db.select(CarbonIntensity.start_time, CarbonIntensity.end_time).where(
            CarbonIntensity.start_time < max(end for _, end in windows),
            CarbonIntensity.end_time > min(start for start, _ in windows),
        )
    )
    if has_overlap(windows + [(as_utc(start), as_utc(end)) for start, end in existing]):
        raise Conflict("Period overlaps existing carbon intensity data")


@carbon_bp.post("")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER)
def import_carbon_intensity():
    periods = [parse_period(row) for row in read_rows()]
    reject_overlaps(periods)
    try:
        db.session.add_all(periods)
        db.session.flush()
        result = [period_data(period) for period in periods]
        db.session.commit()
    except IntegrityError as exc:
        raise Conflict("Period conflicts with existing carbon intensity data") from exc
    return jsonify(imported=len(result), periods=result), 201
