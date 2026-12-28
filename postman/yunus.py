"""Yunus'un Postman koleksiyonu için yerel Flask sunucusu. python3 -m postman.yunus"""

import json
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask
from sqlalchemy import text
from sqlalchemy.pool import StaticPool
from werkzeug.serving import make_server

from config import Config
from extensions import db, jwt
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
from simulator.outage_simulator import ADMIN_EMAIL, ADMIN_PASSWORD, seed_default_admin

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / "instance" / "yunus.postman_environment.json"
# Kerem'in sunucusu 5055 kullanır. İkisi aynı anda çalışabilir.
HOST, PORT = "127.0.0.1", 5056


def create_test_app() -> Flask:
    app = Flask(__name__, static_folder=None)
    # Tek bağlantı ve tek iş parçacığı. PostgreSQL geçici tabloları oturuma özeldir.
    app.config.update(
        SQLALCHEMY_DATABASE_URI=Config.SQLALCHEMY_DATABASE_URI,
        SQLALCHEMY_ENGINE_OPTIONS={
            "poolclass": StaticPool,
            "execution_options": {"schema_translate_map": {None: "pg_temp"}},
        },
        JWT_SECRET_KEY=secrets.token_urlsafe(48),
        JWT_ACCESS_TOKEN_EXPIRES=timedelta(minutes=60),
    )
    db.init_app(app)
    jwt.init_app(app)
    for blueprint in (auth_bp, user_bp, depot_bp, carbon_bp, schedule_bp, station_bp,
                      vehicle_bp, session_bp, report_bp, docs_bp):
        app.register_blueprint(blueprint)
    return app


def prepare_data() -> None:
    tables = db.metadata.sorted_tables
    with db.engine.begin() as conn:
        if conn.dialect.name != "postgresql" or any(
            conn.schema_for_object(table) != "pg_temp" for table in tables
        ):
            raise RuntimeError("PostgreSQL geçici şeması gerekli.")
        db.metadata.create_all(bind=conn, tables=tables, checkfirst=False)
        temporary = conn.scalars(text(
            "SELECT relname FROM pg_class WHERE relnamespace = pg_my_temp_schema() "
            "AND relkind = 'r' AND relpersistence = 't'"
        ))
        if not {table.name for table in tables}.issubset(temporary):
            raise RuntimeError("Test tabloları geçici şemada doğrulanamadı.")
    seed_default_admin()


def write_environment() -> None:
    values = [
        {"key": "baseUrl", "value": f"http://{HOST}:{PORT}", "enabled": True},
        {"key": "adminEmail", "value": ADMIN_EMAIL, "enabled": True},
        {"key": "adminPassword", "value": ADMIN_PASSWORD, "type": "secret", "enabled": True},
    ]
    data = {"name": "GridSync EV - Yunus (local)", "_postman_variable_scope": "environment",
            "values": values}
    ENV_FILE.parent.mkdir(exist_ok=True)
    ENV_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def main() -> None:
    app = create_test_app()
    with make_server(HOST, PORT, app, threaded=False) as server:
        try:
            with app.app_context():
                prepare_data()
                write_environment()
            print(f"Postman hazır. http://{HOST}:{PORT} | {ENV_FILE.name} | "
                  f"Swagger: http://{HOST}:{PORT}/api/docs", flush=True)
            server.serve_forever()
        finally:
            ENV_FILE.unlink(missing_ok=True)
            with app.app_context():
                db.engine.dispose()


if __name__ == "__main__":
    main()
