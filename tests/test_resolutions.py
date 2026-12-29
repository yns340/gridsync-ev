"""Yönetici düzeltmelerini istasyon olayları ve tüketim toplamıyla birlikte sınar."""

import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier
from uuid import uuid4

from flask import Flask
from flask_jwt_extended import create_access_token
from sqlalchemy import select, text

from extensions import db, jwt
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, DepotConfig, Station, Vehicle
from operation_models import SessionResolution
from routes.report_routes import report_bp
from routes.resolution_routes import resolution_bp
from routes.session_routes import session_bp
from services.scheduler_service import generate_plan
from temporary_postgres import temporary_postgres


def make_app(uri):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=uri, JWT_SECRET_KEY=secrets.token_urlsafe(48))
    db.init_app(app)
    jwt.init_app(app)
    for bp in (resolution_bp, session_bp, report_bp):
        app.register_blueprint(bp)
    return app


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app("sqlite:///:memory:")
        self.seed()

    def seed(self):
        self.client = self.app.test_client()
        self.headers = {}
        with self.app.app_context():
            self.addCleanup(db.engine.dispose)
            db.create_all()
            db.session.add(Station(id="S1", name="Test", rated_power_kw=22))
            db.session.flush()
            self.now = datetime(2026, 12, 25, 14, tzinfo=timezone.utc)
            db.session.add(Vehicle(
                id=1, station_id="S1", plate_number="TEST123", required_energy_kwh=18,
                available_from=self.now, departure_time=self.now.replace(hour=20),
            ))
            db.session.commit()
            for user_id, role in enumerate((ROLE_ADMIN, ROLE_STATION, ROLE_FLEET_MANAGER, ROLE_ADMIN), 1):
                token = create_access_token(identity=str(user_id), additional_claims={
                    "role": role, "station_id": "S1" if role == ROLE_STATION else None,
                })
                self.headers[user_id] = {"Authorization": "Bearer " + token}
        self.sid = str(uuid4())
        self.detail = "/api/sessions/" + self.sid
        self.path = self.detail + "/resolutions"
        self.start = dict(session_id=self.sid, vehicle_id=1, event_id=str(uuid4()), event_type="START",
                          occurred_at="2026-12-25T15:00:00Z", meter_kwh=100)
        self.stop = dict(self.start, event_id=str(uuid4()), event_type="STOP",
                         occurred_at="2026-12-25T17:00:00Z", meter_kwh=118)
        self.payload = dict(resolution_id=str(uuid4()), event_type="STOP", meter_kwh=120,
                            occurred_at=self.stop["occurred_at"], reason="Doğrulanmış sayaç okuması")

    def event(self, data, status=201):
        response = self.client.post("/api/sessions/events", headers=self.headers[2], json=data)
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()

    def resolve(self, status=201, user=1, /, **fields):
        response = self.client.post(self.path, json={**self.payload, **fields},
                                    headers=self.headers.get(user, {}))
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()

    def get(self, path):
        response = self.client.get(path, headers=self.headers[1])
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def test_admin_only_and_required_fields(self):
        self.resolve(401, 0)
        for user in (2, 3):
            self.resolve(403, user)
        self.resolve(404)
        self.event(self.start)
        for field in self.payload:
            body = self.payload.copy()
            body.pop(field)
            response = self.client.post(self.path, json=body, headers=self.headers[1])
            self.assertEqual(response.status_code, 400)
        for invalid in ({"resolution_id": "bad"}, {"event_type": "END"}, {"meter_kwh": True},
                        {"meter_kwh": -1}, {"meter_kwh": 123.0001}, {"reason": " "},
                        {"reason": "x" * 501}, {"occurred_at": "2026-12-25T18:00:00"},
                        {"admin_user_id": 7}):
            with self.subTest(invalid=invalid):
                self.resolve(400, **invalid)
        self.assertEqual(self.get(self.detail)["status"], "ACTIVE")

    def test_wrong_reading_is_audited_and_original_is_retryable(self):
        self.event(self.start)
        self.event(self.stop)
        self.assertEqual(self.get("/api/statistics")["total_kwh"], 18)
        raw = self.get(self.detail)["events"]
        result = self.resolve()
        self.assertFalse(result["duplicate"])
        self.assertEqual(result["resolution_id"], self.payload["resolution_id"])
        self.assertEqual(result["admin_user_id"], 1)
        self.assertEqual(result["before"]["meter_kwh"], 118)
        self.assertEqual(result["after"]["meter_kwh"], 120)
        self.assertEqual(result["session"]["energy_kwh"], 20)
        self.assertEqual(self.get(self.detail)["events"], raw)
        self.assertTrue(self.event(self.stop, 200)["duplicate"])
        self.assertEqual(self.get("/api/statistics")["total_kwh"], 20)
        with self.app.app_context():
            entry = db.session.scalars(select(SessionResolution)).one()
            self.assertEqual((entry.admin_user_id, entry.reason), (1, self.payload["reason"]))
            self.assertEqual((entry.previous_meter_kwh, entry.meter_kwh), (118, 120))

    def test_retries_and_reused_resolution_id(self):
        self.event(self.start)
        first = self.resolve()
        self.assertEqual(first["session"]["status"], "CLOSED")
        self.assertEqual(first["before"], {"occurred_at": None, "meter_kwh": None})
        self.event(self.stop, 409)
        replay = self.resolve(200, occurred_at="2026-12-25T20:00:00+03:00")
        self.assertTrue(replay["duplicate"])
        self.assertEqual(replay["resolved_at"], first["resolved_at"])
        self.resolve(409, 4)
        self.resolve(409, meter_kwh=122)
        self.resolve(409, reason="Başka gerekçe")
        newer = self.resolve(resolution_id=str(uuid4()), meter_kwh=121)
        self.assertEqual(newer["before"]["meter_kwh"], 120)
        self.assertTrue(self.resolve(200)["duplicate"])
        self.assertEqual(self.get(self.detail)["energy_kwh"], 21)
        with self.app.app_context():
            self.assertEqual(len(db.session.scalars(select(SessionResolution)).all()), 2)

    def test_pending_stop_and_plan_window(self):
        with self.app.app_context():
            db.session.add(DepotConfig(id=1, max_power_kw=22))
            plan, _ = generate_plan(validity_minutes=120, now=self.now)
            version = plan.plan_version
            db.session.commit()
        self.event(dict(self.stop, plan_version=version))
        self.resolve(409, event_type="START", meter_kwh=100, occurred_at="2026-12-25T16:00:00Z")
        self.resolve(409, event_type="START", meter_kwh=100, occurred_at="2026-12-25T13:00:00Z")
        result = self.resolve(event_type="START", meter_kwh=100, occurred_at=self.start["occurred_at"])
        self.assertEqual(result["session"]["energy_kwh"], 18)
        self.event(dict(self.start, plan_version=version), 409)
        self.assertEqual(len(self.get(self.detail)["events"]), 1)

    def test_conflicts_do_not_change_session_or_leave_audit_rows(self):
        self.event(self.start)
        self.resolve(409, meter_kwh=99)
        self.resolve(409, occurred_at="2026-12-25T13:00:00Z")
        self.assertEqual(self.get(self.detail)["status"], "ACTIVE")
        with self.app.app_context():
            self.assertIsNone(db.session.scalar(select(SessionResolution)))
        self.resolve()
        second_id = str(uuid4())
        self.event(dict(self.start, session_id=second_id, event_id=str(uuid4())))
        response = self.client.post(f"/api/sessions/{second_id}/resolutions",
                                    headers=self.headers[1], json=self.payload)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.get(f"/api/sessions/{second_id}")["status"], "ACTIVE")

    def test_concurrent_resolutions_and_delayed_event(self):
        self.app = make_app(self.enterContext(temporary_postgres()))
        self.seed()
        self.event(self.start)
        gate = Barrier(3, timeout=15)

        def submit(admin: bool):
            with self.app.app_context():
                db.session.execute(text("SET LOCAL statement_timeout = '15s'"))
                pid = db.session.scalar(text("SELECT pg_backend_pid()"))
                gate.wait()
                response = self.app.test_client().post(
                    self.path if admin else "/api/sessions/events",
                    headers=self.headers[1 if admin else 2],
                    json=self.payload if admin else self.stop,
                )
                return pid, response.status_code

        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(submit, [True, True, False]))
        self.assertEqual(len({pid for pid, _ in results}), 3)
        self.assertCountEqual([results[0][1], results[1][1]], [200, 201])
        self.assertIn(results[2][1], (201, 409))
        self.assertEqual(self.get("/api/statistics")["total_kwh"], 20)
        with self.app.app_context():
            entry = db.session.scalars(select(SessionResolution)).one()
            self.assertEqual(entry.previous_meter_kwh, 118 if results[2][1] == 201 else None)
