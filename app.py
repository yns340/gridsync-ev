import os

from flask import Flask, jsonify
from werkzeug.security import generate_password_hash

from config import Config
from extensions import db, jwt
from models import ROLE_ADMIN, User
from operations import create_project_tables, register_operations
from routes.auth_routes import auth_bp
from routes.carbon_routes import carbon_bp
from routes.depot_routes import depot_bp
from routes.docs_routes import docs_bp
from routes.report_routes import report_bp
from routes.schedule_routes import schedule_bp
from routes.session_routes import session_bp
from routes.station_routes import station_bp
from routes.user_routes import user_bp
from routes.vehicle_routes import vehicle_bp

DEFAULT_ADMIN_EMAIL = "admin@gridsync.local"
DEFAULT_ADMIN_PASSWORD = "Admin123!"


def seed_admin():
    """Veritabanında admin yoksa varsayılan admin hesabını oluşturur."""
    if User.query.filter_by(role=ROLE_ADMIN).first():
        return
    admin = User(
        email=DEFAULT_ADMIN_EMAIL,
        password_hash=generate_password_hash(DEFAULT_ADMIN_PASSWORD),
        full_name="System Admin",
        role=ROLE_ADMIN,
    )
    db.session.add(admin)
    db.session.commit()
    print(f"[seed] Default admin created: {DEFAULT_ADMIN_EMAIL}")


def register_jwt_error_handlers():
    @jwt.unauthorized_loader
    def missing_token(reason):
        return jsonify({"error": "Missing or invalid Authorization header", "detail": reason}), 401

    @jwt.invalid_token_loader
    def invalid_token(reason):
        return jsonify({"error": "Invalid token", "detail": reason}), 401

    @jwt.expired_token_loader
    def expired_token(jwt_header, jwt_payload):
        return jsonify({"error": "Token has expired"}), 401


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)
    jwt.init_app(app)
    register_jwt_error_handlers()

    app.register_blueprint(auth_bp)
    app.register_blueprint(station_bp)
    app.register_blueprint(vehicle_bp)
    app.register_blueprint(session_bp)
    app.register_blueprint(report_bp)
    app.register_blueprint(user_bp)
    app.register_blueprint(depot_bp)
    app.register_blueprint(carbon_bp)
    app.register_blueprint(schedule_bp)
    app.register_blueprint(docs_bp)
    register_operations(app)

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok"}), 200

    with app.app_context():
        owns_users = create_project_tables()
        if owns_users:
            seed_admin()

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=os.getenv("FLASK_DEBUG", "0") == "1")