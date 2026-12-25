"""Oturum özetlerinde istasyon kapsamı, enerji ve tekrar sayıları."""

import unittest
from datetime import datetime, timezone
from uuid import uuid4

from flask import Flask
from flask_jwt_extended import create_access_token
from sqlalchemy import event

from extensions import db, jwt
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, Station, Vehicle
from routes.report_routes import report_bp
from routes.session_routes import session_bp


EMPTY = dict(total_kwh=0, active_sessions=0, pending_sessions=0, closed_sessions=0, retries=0)


class StatisticsTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
                          JWT_SECRET_KEY="statistics-test-secret-for-local-jwt-only")
        db.init_app(app)
        jwt.init_app(app)
        app.register_blueprint(report_bp)
        app.register_blueprint(session_bp)
        self.client = app.test_client()
        context = app.app_context()
        context.push()
        engine = db.engine
        self.addCleanup(engine.dispose)
        self.addCleanup(context.pop)

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        db.create_all()
        self.headers = {}
        for uid, actor in enumerate((ROLE_ADMIN, ROLE_FLEET_MANAGER, "S1", "S2"), 1):
            claims = {"role": actor} if actor in (ROLE_ADMIN, ROLE_FLEET_MANAGER) else {
                "role": ROLE_STATION, "station_id": actor}
            token = create_access_token(identity=str(uid), additional_claims=claims)
            self.headers[actor] = {"Authorization": "Bearer " + token}

    def summary(self, query="", actor=ROLE_ADMIN):
        response = self.client.get("/api/statistics" + query, headers=self.headers[actor])
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        if body is None:
            self.fail("GET /api/statistics returned no JSON")
        self.assertTrue(all(type(body[key]) in (int, float) for key in EMPTY))
        return body

    def test_empty_and_access(self):
        self.assertEqual(self.summary(), EMPTY)
        self.assertEqual(self.summary(actor=ROLE_FLEET_MANAGER), EMPTY)
        self.assertEqual(self.client.get("/api/statistics").status_code, 401)
        self.assertEqual(self.client.get("/api/statistics", headers=self.headers["S1"]).status_code, 403)
        invalid = self.client.get("/api/statistics?station_id=", headers=self.headers[ROLE_ADMIN])
        self.assertEqual(invalid.status_code, 400)

    def send_events(self, vehicle_id: int, *types: str):
        session_id = str(uuid4())
        event_ids: dict[str, str] = {}
        headers = self.headers[f"S{vehicle_id}"]
        for kind in types:
            expected = 200 if kind in event_ids else 201
            payload = dict(session_id=session_id, vehicle_id=vehicle_id, event_type=kind,
                           event_id=event_ids.setdefault(kind, str(uuid4())),
                           meter_kwh=100 if kind == "START" else 118.125,
                           occurred_at=f"2026-12-25T{15 if kind == 'START' else 17}:00:00Z")
            response = self.client.post("/api/sessions/events", json=payload, headers=headers)
            self.assertEqual(response.status_code, expected, response.get_data(as_text=True))
            db.session.remove()

    def test_equal_energy_retries_and_archive_by_station(self):
        for i in (1, 2):
            db.session.add(Station(id=f"S{i}", name=f"Depot {i}", rated_power_kw=22))
            db.session.flush()
            db.session.add(Vehicle(id=i, plate_number=f"06EV00{i}", station_id=f"S{i}", required_energy_kwh=20,
                                   available_from=datetime(2026, 12, 25, 14, tzinfo=timezone.utc),
                                   departure_time=datetime(2026, 12, 25, 20, tzinfo=timezone.utc)))
        db.session.commit()
        self.send_events(1, "STOP", "STOP", "STOP", "START", "START")
        self.send_events(1, "STOP")
        self.send_events(2, "START", "STOP")
        self.send_events(2, "START")
        vehicle = db.session.get_one(Vehicle, 1)
        vehicle.archived_at = datetime(2026, 12, 25, 19, tzinfo=timezone.utc)
        vehicle.station_id = None
        db.session.commit()
        closed = dict(EMPTY, total_kwh=18.125, closed_sessions=1)
        self.assertEqual(self.summary("?station_id=S1"), dict(closed, pending_sessions=1, retries=3))
        self.assertEqual(self.summary("?station_id=S2", ROLE_FLEET_MANAGER), dict(closed, active_sessions=1))
        self.assertEqual(self.summary("?station_id=missing"), EMPTY)
        self.assertEqual(self.summary(), dict(total_kwh=36.25, active_sessions=1, pending_sessions=1,
                                             closed_sessions=2, retries=3))
