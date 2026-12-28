from flask import Blueprint, jsonify
from werkzeug.exceptions import BadRequest, Forbidden, HTTPException, NotFound
from werkzeug.security import generate_password_hash

from auth_utils import current_user_claims, role_required
from extensions import db
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, User
from routes.fleet_common import clean_text, json_error, read_body, save_record

user_bp = Blueprint("users", __name__, url_prefix="/api/users")
user_bp.register_error_handler(HTTPException, json_error)

MIN_PASSWORD_LENGTH = 6


def authorized_user(user_id, *, for_update=False):
    # Önce yetkiyi denetle. 404 yanıtı başka hesapların varlığını sızdırmasın.
    claims = current_user_claims()
    if claims["role"] != ROLE_ADMIN and claims["user_id"] != user_id:
        raise Forbidden("You can only access your own profile")
    # PostgreSQL int4 sınırını aşan kimlik sorguda hata üretir.
    user = None
    if 1 <= user_id <= 2_147_483_647:
        user = db.session.get(User, user_id, with_for_update=for_update)
    if user is None:
        raise NotFound("User not found")
    return user


@user_bp.get("")
@role_required(ROLE_ADMIN)
def list_users():
    users = db.session.scalars(db.select(User).order_by(User.id))
    return jsonify([user.to_dict() for user in users])


@user_bp.get("/<int:user_id>")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION)
def get_user(user_id):
    return jsonify(authorized_user(user_id).to_dict())


@user_bp.put("/<int:user_id>")
@role_required(ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION)
def update_user(user_id):
    user = authorized_user(user_id, for_update=True)
    # role, email ve station_id bilinçli olarak dışarıda: rol yükseltmeye izin yok.
    data = read_body({"full_name", "password"})
    if "full_name" in data:
        user.full_name = clean_text(data["full_name"], "full_name", 120)
    if "password" in data:
        password = data["password"]
        if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
            raise BadRequest(
                f"password must be a string of at least {MIN_PASSWORD_LENGTH} characters"
            )
        user.password_hash = generate_password_hash(password)
    return save_record(user, User.to_dict)
