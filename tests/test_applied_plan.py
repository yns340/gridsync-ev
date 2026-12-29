"""#25 uygulama bildirimi ile #13 tesliminin birlikte davranışı."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from flask import Flask
from flask_jwt_extended import create_access_token

from extensions import db, jwt
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, DepotConfig, Station, Vehicle
from routes.applied_plan_routes import applied_plan_bp
from routes.schedule_routes import schedule_bp
from operation_models import AppliedPlan
from services.scheduler_service import generate_plan


class AppliedPlanTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(
            TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-only-secret-for-applied-plan",
        )
        db.init_app(app)
        jwt.init_app(app)
        app.register_blueprint(schedule_bp)
        app.register_blueprint(applied_plan_bp)
        self.client = app.test_client()
        context = app.app_context()
        context.push()
        self.addCleanup(db.engine.dispose)
        self.addCleanup(context.pop)
        db.create_all()

        self.now = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)
        for module in ("services.scheduler_service", "routes.schedule_routes",
                       "services.applied_plan_service"):
            clock = patch(f"{module}.utc_now", side_effect=lambda: self.now)
            clock.start()
            self.addCleanup(clock.stop)
        db.session.add(DepotConfig(id=1, max_power_kw=22))
        db.session.add(Station(id="ST-01", name="İstasyon 1", rated_power_kw=22))
        db.session.flush()
        db.session.add(Vehicle(plate_number="06EV001", station_id="ST-01",
                               required_energy_kwh=10, available_from=self.now,
                               departure_time=self.now + timedelta(hours=2)))
        db.session.commit()

    @staticmethod
    def publish():
        generate_plan(validity_minutes=60)
        db.session.commit()

    @staticmethod
    def headers(role=ROLE_STATION, station_id="ST-01"):
        claims = {"role": role, "station_id": station_id}
        token = create_access_token(identity="1", additional_claims=claims)
        return {"Authorization": "Bearer " + token}

    def collect(self, role=ROLE_STATION):
        response = self.client.get("/api/schedules/ST-01", headers=self.headers(role))
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def report(self, data, status=200, **claims):
        db.session.remove()
        response = self.client.put(
            "/api/stations/ST-01/applied-plan", json=data,
            headers=self.headers(**claims) if claims.get("role", ROLE_STATION) else {},
        )
        self.assertEqual(response.status_code, status, response.get_data(as_text=True))
        return response.get_json()

    def test_only_the_assigned_station_can_report(self):
        self.publish()
        self.collect()
        data = {"plan_version": 1}
        self.report(data, 401, role=None)
        self.report(data, 403, role=ROLE_ADMIN)
        self.report(data, 403, role=ROLE_FLEET_MANAGER)
        self.report(data, 403, station_id="ST-02")
        self.report(data, 403, station_id=None)
        self.assertIsNone(db.session.get(AppliedPlan, "ST-01"))

    def test_body_requires_only_a_positive_integer_version(self):
        for value in (None, True, "1", 1.0, 0, -1, 2_147_483_648):
            with self.subTest(value=value):
                self.report({"plan_version": value}, 400)
        for body in (None, [], {}, {"plan_version": 1, "applied_at": self.now.isoformat()}):
            with self.subTest(body=body):
                self.report(body, 400)

    def test_station_must_collect_before_reporting(self):
        data = {"plan_version": 1}
        self.report(data, 404)
        self.publish()
        self.assertIsNone(self.collect(ROLE_ADMIN)["acknowledged_at"])
        self.report(data, 409)
        self.assertIsNone(self.collect(ROLE_ADMIN)["acknowledged_at"])
        self.assertIsNone(db.session.get(AppliedPlan, "ST-01"))

    def test_retry_preserves_first_application_and_collection_times(self):
        self.publish()
        received = self.collect()
        self.assertIsNone(db.session.get(AppliedPlan, "ST-01"))
        self.now += timedelta(minutes=1)
        first = self.report({"plan_version": 1})
        self.assertEqual(first, {
            "station_id": "ST-01", "plan_version": 1, "applied_at": self.now.isoformat(),
        })
        self.now += timedelta(minutes=1)
        self.assertEqual(self.report({"plan_version": 1}), first)
        self.assertEqual(self.collect()["acknowledged_at"], received["acknowledged_at"])
        self.assertEqual(db.session.query(AppliedPlan).count(), 1)

    def test_new_version_replaces_old_only_after_collection(self):
        self.publish()
        self.collect()
        self.report({"plan_version": 2}, 409)
        self.report({"plan_version": 1})
        self.now += timedelta(minutes=5)
        self.publish()
        self.report({"plan_version": 1}, 409)
        self.report({"plan_version": 2}, 409)
        self.assertEqual(db.session.get_one(AppliedPlan, "ST-01").plan_version, 1)
        self.collect()
        current = self.report({"plan_version": 2})
        self.assertEqual(current["applied_at"], self.now.isoformat())
        self.report({"plan_version": 1}, 409)
        self.assertEqual(db.session.get_one(AppliedPlan, "ST-01").plan_version, 2)
        self.assertEqual(db.session.query(AppliedPlan).count(), 1)

    def test_expiry_boundary_rejects_a_collected_plan(self):
        self.publish()
        self.collect()
        self.now += timedelta(hours=1)
        self.report({"plan_version": 1}, 409)
        self.assertIsNone(db.session.get(AppliedPlan, "ST-01"))
