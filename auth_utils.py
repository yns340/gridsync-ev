from functools import wraps

from flask import jsonify
from flask_jwt_extended import get_jwt, verify_jwt_in_request


def role_required(*allowed_roles):
    """Endpoint'i JWT ile korur ve token'daki rolün izinli olmasını şart koşar.

    Token yok/geçersiz -> 401 (Flask-JWT-Extended hata handler'ları)
    Rol izinli değil  -> 403
    """

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            verify_jwt_in_request()
            role = get_jwt().get("role")
            if role not in allowed_roles:
                return jsonify({"error": "Forbidden: insufficient role"}), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def current_user_claims():
    """Doğrulanmış token'dan kullanıcı bilgisini döndürür."""
    claims = get_jwt()
    return {
        "user_id": int(claims["sub"]),
        "role": claims.get("role"),
        "station_id": claims.get("station_id"),
    }