"""Kerem'in Postman koleksiyonu için yerel Flask sunucusu. python -m postman.kerem"""

import json
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask
from flask_jwt_extended import create_access_token
from sqlalchemy import text
from sqlalchemy.pool import StaticPool
from werkzeug.serving import make_server

from config import Config
from extensions import db, jwt
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, Station
from routes.report_routes import report_bp
from routes.session_routes import session_bp
from routes.station_routes import station_bp
from routes.vehicle_routes import vehicle_bp
from services.report_service import record_report_input

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / "instance" / "kerem.postman_environment.json"
HOST, PORT = "127.0.0.1", 5055
METER = "PM-METER"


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
    for blueprint in (station_bp, vehicle_bp, session_bp, report_bp):
        app.register_blueprint(blueprint)
    return app


def prepare_data() -> None:
    names = {"stations", "vehicles", "sessions", "session_events", "carbon_report_inputs"}
    tables = [db.metadata.tables[name] for name in names]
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
        if not names.issubset(temporary):
            raise RuntimeError("Test tabloları geçici şemada doğrulanamadı.")

    db.session.add(Station(id=METER, name="Postman sayaç istasyonu", rated_power_kw=22))
    snapshot = json.loads((ROOT / "examples/carbon_plan.json").read_text(encoding="utf-8"))
    record_report_input(1, snapshot)
    snapshot["periods"][1]["smart_kwh"]["1"] = 7.5
    record_report_input(2, snapshot)
    db.session.commit()


def write_environment() -> None:
    values = [{"key": "baseUrl", "value": f"http://{HOST}:{PORT}", "enabled": True}]
    for i, role in enumerate((ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION), 1):
        claims = {"role": role}
        if role == ROLE_STATION:
            claims["station_id"] = METER
        token = create_access_token(identity=str(i), additional_claims=claims)
        values.append({"key": role + "Token", "value": token, "type": "secret", "enabled": True})
    data = {"name": "GridSync EV - Kerem (local)", "_postman_variable_scope": "environment",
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
            print(f"Postman hazır. http://{HOST}:{PORT} | {ENV_FILE.name} | 60 dakika", flush=True)
            server.serve_forever()
        finally:
            ENV_FILE.unlink(missing_ok=True)
            with app.app_context():
                db.engine.dispose()


if __name__ == "__main__":
    main()
