"""Gerçek planlayıcı ve ayrı işçiyle yerel PostgreSQL demosu. python -m postman.operations"""

import json
import secrets
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Event, Thread
from unittest import SkipTest

from flask import Flask
from flask_jwt_extended import create_access_token
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server

from extensions import db, jwt
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, User
from operations import create_project_tables, register_operations
from routes.carbon_routes import carbon_bp
from routes.depot_routes import depot_bp
from routes.report_routes import report_bp
from routes.schedule_routes import schedule_bp
from routes.session_routes import session_bp
from routes.station_routes import station_bp
from routes.vehicle_routes import vehicle_bp
from services.schedule_jobs import serve_jobs
from tests.temporary_postgres import temporary_postgres

ENV_FILE = Path(__file__).resolve().parents[1] / "instance" / "operations.postman_environment.json"
HOST, PORT = "127.0.0.1", 5057


def test_server(uri) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.update(
        SQLALCHEMY_DATABASE_URI=uri, JWT_SECRET_KEY=secrets.token_urlsafe(48),
        JWT_ACCESS_TOKEN_EXPIRES=timedelta(minutes=60),
    )
    db.init_app(app)
    jwt.init_app(app)
    for blueprint in (station_bp, vehicle_bp, depot_bp, carbon_bp, schedule_bp, session_bp, report_bp):
        app.register_blueprint(blueprint)
    register_operations(app)
    return app


def write_environment() -> None:
    # Yalnızca test kullanıcıları hazırlanır. Plan dahil tüm işletme verileri
    # Postman istekleri ve normal planlama servisiyle oluşturulur.
    values = [{"key": "baseUrl", "value": f"http://{HOST}:{PORT}", "enabled": True}]
    for role in (ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION):
        user = User(email=f"{role}@example.test", full_name=role, role=role,
                    station_id="OPS-01" if role == ROLE_STATION else None,
                    password_hash=generate_password_hash(secrets.token_urlsafe(32)))
        db.session.add(user)
        db.session.flush()
        token = create_access_token(identity=str(user.id), additional_claims={
            "role": user.role, "station_id": user.station_id,
        })
        values.append({"key": role + "Token", "value": token, "type": "secret", "enabled": True})
    db.session.commit()
    data = {"name": "GridSync EV - Operations (local)", "_postman_variable_scope": "environment",
            "values": values}
    ENV_FILE.parent.mkdir(exist_ok=True)
    ENV_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


@contextmanager
def demo():
    # pg_temp bağlantıya özeldir. Burada ayrı işçinin de aynı veriyi görmesi
    # için her turda yalnızca bu gösterime ait yerel bir PostgreSQL başlatılır.
    with temporary_postgres() as uri:
        app = test_server(uri)
        stop = Event()
        worker = Thread(target=serve_jobs, args=(app, stop), name="schedule-worker")
        with make_server(HOST, PORT, app) as server:
            try:
                with app.app_context():
                    create_project_tables()
                    write_environment()
                worker.start()
                yield server
            finally:
                stop.set()
                if worker.is_alive():
                    worker.join()
                ENV_FILE.unlink(missing_ok=True)
                with app.app_context():
                    db.engine.dispose()


if __name__ == "__main__":
    try:
        with demo() as server:
            print(f"Postman hazır. http://{HOST}:{PORT} | {ENV_FILE.name} | 60 dakika", flush=True)
            server.serve_forever()
    except SkipTest as exc:
        raise SystemExit(str(exc)) from None
