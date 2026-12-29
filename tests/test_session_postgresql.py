"""Geçici PostgreSQL üzerinde plan, oturum, rapor ve eşzamanlı teslim testleri."""

import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier
from uuid import uuid4

from flask import Flask
from flask_jwt_extended import create_access_token
from sqlalchemy import text

from extensions import db, jwt
from models import ROLE_FLEET_MANAGER, ROLE_STATION, CarbonIntensity, DepotConfig, Station, Vehicle
from routes.report_routes import report_bp
from routes.session_routes import session_bp
from services.report_service import session_statistics
from services.scheduler_service import collect_station_plan, generate_plan
from temporary_postgres import temporary_postgres


class PostgresSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Paylaşılan .env kullanılmaz. Her istemci aynı veriye ayrı bağlantıdan erişir.
        uri = cls.enterClassContext(temporary_postgres())
        cls.app = Flask(__name__)
        cls.app.config.update(
            TESTING=True, SQLALCHEMY_DATABASE_URI=uri, JWT_SECRET_KEY=secrets.token_urlsafe(48),
            SQLALCHEMY_ENGINE_OPTIONS={"pool_size": 20, "max_overflow": 0, "pool_timeout": 15},
        )
        db.init_app(cls.app)
        jwt.init_app(cls.app)
        cls.app.register_blueprint(session_bp)
        cls.app.register_blueprint(report_bp)
        with cls.app.app_context():
            cls.addClassCleanup(db.engine.dispose)
            db.create_all()

    def setUp(self):
        station = str(uuid4())
        with self.app.app_context():
            db.session.add(Station(id=station, name="Paralel istasyon", rated_power_kw=22))
            db.session.flush()
            vehicle = Vehicle(plate_number=station[:12], station_id=station, required_energy_kwh=18,
                              available_from=datetime(2026, 12, 25, 14, tzinfo=timezone.utc),
                              departure_time=datetime(2026, 12, 25, 20, tzinfo=timezone.utc))
            db.session.add(vehicle)
            db.session.flush()
            self.vehicle_id = vehicle.id
            db.session.commit()
            token = create_access_token(identity="1", additional_claims={
                "role": ROLE_STATION, "station_id": station,
            })
        self.headers = {"Authorization": "Bearer " + token}
        self.station = station
        self.session_id = str(uuid4())
        self.start = dict(session_id=self.session_id, event_id=str(uuid4()), event_type="START",
                          vehicle_id=self.vehicle_id, occurred_at="2026-12-25T15:00:00Z", meter_kwh=100)
        self.stop = dict(self.start, event_id=str(uuid4()), event_type="STOP",
                         occurred_at="2026-12-25T17:00:00Z", meter_kwh=118)

    def tearDown(self):
        # Sonraki testin planına önceki aracın talebi girmesin.
        with self.app.app_context():
            vehicle = db.session.get_one(Vehicle, self.vehicle_id)
            vehicle.archived_at = datetime.now(timezone.utc)
            db.session.commit()

    def test_published_plan_session_and_report_share_a_version(self):
        with self.app.app_context():
            now = datetime(2026, 12, 25, 14, tzinfo=timezone.utc)
            db.session.add(DepotConfig(id=1, max_power_kw=22))
            db.session.add(CarbonIntensity(start_time=now, end_time=now.replace(hour=20),
                                           carbon_g_per_kwh=300))
            db.session.commit()
            plan, _ = generate_plan(validity_minutes=360, now=now)
            version = plan.plan_version
            db.session.commit()
            assigned = collect_station_plan(self.station, now=now)
            assert assigned is not None
            self.assertEqual(assigned.plan_version, version)
            self.assertIsNotNone(assigned.acknowledged_at)
            token = create_access_token(identity="2", additional_claims={"role": ROLE_FLEET_MANAGER})

        client = self.app.test_client()
        for event in (self.start, self.stop):
            response = client.post("/api/sessions/events", headers=self.headers,
                                   json=dict(event, plan_version=version))
            self.assertEqual(response.status_code, 201)
        detail = self.detail()
        self.assertEqual((detail["plan_version"], detail["energy_kwh"]), (version, 18))
        response = client.get("/api/reports/carbon", query_string={"plan_version": version},
                              headers={"Authorization": "Bearer " + token})
        self.assertEqual(response.status_code, 200)
        report = response.get_json()
        self.assertEqual(report["plan_version"], version)
        self.assertTrue(report["comparable"])
        self.assertEqual(report["smart"]["energy_kwh"], 18)
        self.assertEqual(report["smart"]["emissions_kg_co2e"], 5.4)

    def race(self, events: list[dict]):
        gate = Barrier(len(events), timeout=20)

        def deliver(payload):
            with self.app.app_context():
                db.session.execute(text("SET LOCAL statement_timeout = '15s'"))
                pid = db.session.scalar(text("SELECT pg_backend_pid()"))
                # Tüm istemcilerin kendi bağlantısını açmasını bekle.
                gate.wait()
                response = self.app.test_client().post(
                    "/api/sessions/events", headers=self.headers, json=payload
                )
                return pid, response.status_code

        with ThreadPoolExecutor(max_workers=len(events)) as pool:
            results = list(pool.map(deliver, events))
        self.assertEqual(len({pid for pid, _ in results}), len(events))
        return [code for _, code in results]

    def detail(self):
        response = self.app.test_client().get("/api/sessions/" + self.session_id, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        return response.get_json()

    def test_twenty_deliveries_account_for_one_session(self):
        statuses = self.race([self.stop, self.start] * 10)
        self.assertCountEqual(statuses, [201] * 2 + [200] * 18)
        detail = self.detail()
        self.assertEqual(detail["status"], "CLOSED")
        self.assertEqual([(e["event_id"], e["retry_count"]) for e in detail["events"]],
                         [(self.start["event_id"], 9), (self.stop["event_id"], 9)])
        with self.app.app_context():
            self.assertEqual(session_statistics(self.station), {
                "active_sessions": 0, "pending_sessions": 0, "closed_sessions": 1,
                "total_kwh": 18, "retries": 18,
            })

    def test_concurrent_different_contents_never_overwrite_the_winner(self):
        events = [self.start, dict(self.start, meter_kwh=105)]
        codes = self.race(events)
        self.assertCountEqual(codes, [201, 409])
        detail = self.detail()
        self.assertEqual(detail["start_meter_kwh"], events[codes.index(201)]["meter_kwh"])
        self.assertEqual(len(detail["events"]), 1)
        self.assertEqual(detail["events"][0]["retry_count"], 0)
