from datetime import datetime, timezone

from extensions import db

ROLE_ADMIN = "admin"
ROLE_FLEET_MANAGER = "fleet_manager"
ROLE_STATION = "station"
ALLOWED_ROLES = (ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION)


def utc_now():
    return datetime.now(timezone.utc)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    station_id = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "email": self.email,
            "full_name": self.full_name,
            "role": self.role,
            "station_id": self.station_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
