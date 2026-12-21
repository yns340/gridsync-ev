from flask import Blueprint, jsonify, request
from flask_jwt_extended import create_access_token, jwt_required
from werkzeug.security import check_password_hash, generate_password_hash

from auth_utils import current_user_claims
from extensions import db
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, User

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")

REGISTERABLE_ROLES = (ROLE_FLEET_MANAGER, ROLE_STATION)


def _clean(value):
    return value.strip() if isinstance(value, str) else ""


@auth_bp.post("/register")
def register():
    data = request.get_json(silent=True) or {}
    email = _clean(data.get("email")).lower()
    password = data.get("password") or ""
    full_name = _clean(data.get("full_name"))
    role = _clean(data.get("role"))
    station_id = _clean(data.get("station_id")) or None

    if not email or not password or not full_name or not role:
        return jsonify({"error": "email, password, full_name and role are required"}), 400

    if role == ROLE_ADMIN:
        return jsonify({"error": "Admin accounts cannot be created via registration"}), 403

    if role not in REGISTERABLE_ROLES:
        return jsonify({"error": f"role must be one of: {', '.join(REGISTERABLE_ROLES)}"}), 400

    if role == ROLE_STATION and not station_id:
        return jsonify({"error": "station_id is required for role 'station'"}), 400
    if role != ROLE_STATION:
        station_id = None

    if User.query.filter_by(email=email).first():
        return jsonify({"error": "Email already registered"}), 409

    user = User(
        email=email,
        password_hash=generate_password_hash(password),
        full_name=full_name,
        role=role,
        station_id=station_id,
    )
    db.session.add(user)
    db.session.commit()

    return jsonify(user.to_dict()), 201


@auth_bp.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    email = _clean(data.get("email")).lower()
    password = data.get("password") or ""

    user = User.query.filter_by(email=email).first() if email else None
    if user is None or not check_password_hash(user.password_hash, password):
        return jsonify({"error": "Invalid email or password"}), 401

    claims = {"role": user.role}
    if user.station_id:
        claims["station_id"] = user.station_id

    access_token = create_access_token(identity=str(user.id), additional_claims=claims)
    return jsonify({"access_token": access_token, "token_type": "Bearer"}), 200


@auth_bp.get("/me")
@jwt_required()
def me():
    return jsonify(current_user_claims()), 200