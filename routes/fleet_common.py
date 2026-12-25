"""İstasyon ve araç uçlarının ortak girdi ve işlem kuralları."""

from datetime import datetime
from decimal import Decimal

from flask import jsonify, request
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import BadRequest, Conflict

from extensions import db
from models import as_utc


def json_error(error):
    db.session.rollback()
    return jsonify(error=error.description), error.code


def read_body(allowed, required=()):
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        raise BadRequest("A non-empty JSON object is required")
    if data.keys() - allowed:
        raise BadRequest("Unknown or read-only field")
    missing = set(required) - data.keys()
    if missing:
        raise BadRequest("Missing fields: " + ", ".join(sorted(missing)))
    return data.copy()


def clean_text(value, field, limit):
    if not isinstance(value, str):
        raise BadRequest(f"{field} must be a string")
    value = value.strip()
    if not value or len(value) > limit or not value.isprintable():
        raise BadRequest(f"Invalid {field}")
    return value


def quantity(value, field, *, allow_zero=False, integer_digits=7):
    # Güç, enerji ve sayaç değerlerinde sessiz yuvarlamayı önle.
    if type(value) not in (float, int):
        raise BadRequest(f"{field} must be a number")
    number = Decimal(str(value))
    if (
        not number.is_finite()
        or not 0 <= number < 10 ** integer_digits
        or (not allow_zero and number == 0)
        or number != round(number, 3)
    ):
        raise BadRequest(f"Invalid {field} (up to 3 decimal places)")
    return number


def parse_time(value, field):
    try:
        if isinstance(value, str):
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                return as_utc(parsed)
    except (ValueError, OverflowError):
        pass
    raise BadRequest(f"{field} must be an ISO 8601 timestamp with a timezone")


def save_record(record, serialize, *, created=False):
    try:
        if created:
            db.session.add(record)
        db.session.flush()
        # Yanıtı aynı işlemde hazırla. Commit sonrası ikinci bir SELECT gerekmez.
        result = serialize(record)
        db.session.commit()
    except IntegrityError as exc:
        raise Conflict("Record conflicts with an existing ID, plate or reference") from exc
    return jsonify(result), 201 if created else 200
