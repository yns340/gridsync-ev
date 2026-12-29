"""Şarj olaylarının tekrar, sıralama ve yetki davranışlarını sınar."""

import unittest
from datetime import datetime, timezone
from uuid import UUID, uuid4

from flask import Flask
from flask_jwt_extended import create_access_token
from sqlalchemy import event

from extensions import db, jwt
from models import (
    ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, ChargingPlan, Session, SessionEvent,
    Station, StationPlan, Vehicle,
)
from routes.session_routes import session_bp


class Stage3Tests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="stage3-test-secret-for-local-jwt-only",
        )
        db.init_app(app)
        jwt.init_app(app)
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
        for key in (ROLE_ADMIN, ROLE_FLEET_MANAGER, "S1", "S2"):
            claims = {"role": key}
            if key in ("S1", "S2"):
                claims = {"role": ROLE_STATION, "station_id": key}
                db.session.add(Station(id=key, name=key, rated_power_kw=22))
            token = create_access_token(identity=str(len(self.headers) + 1), additional_claims=claims)
            self.headers[key] = {"Authorization": "Bearer " + token}
        db.session.flush()
        db.session.add(Vehicle(
            id=1, station_id="S1", plate_number="06EV001", required_energy_kwh=18,
            available_from=datetime(2026, 12, 25, 14, tzinfo=timezone.utc),
            departure_time=datetime(2026, 12, 25, 20, tzinfo=timezone.utc),
        ))
        self.publish(2, "S1", 1)
        db.session.commit()
        self.session_id = str(uuid4())
        self.start = {
            "session_id": self.session_id, "event_id": str(uuid4()), "event_type": "START",
            "vehicle_id": 1, "meter_kwh": 100.125, "occurred_at": "2026-12-25T18:00:00+03:00",
            "plan_version": 2,
        }
        # Yerel saat daha erken görünse de STOP, START'tan iki saat sonradır.
        self.stop = {
            **self.start, "event_id": str(uuid4()), "event_type": "STOP",
            "meter_kwh": 118.125, "occurred_at": "2026-12-25T17:00:00Z",
        }

    def publish(self, version, station_id, vehicle_id):
        created = datetime(2026, 12, 25, 14, tzinfo=timezone.utc)
        expires = datetime(2026, 12, 25, 16, tzinfo=timezone.utc)
        db.session.add(ChargingPlan(
            plan_version=version, depot_limit_kw=22, created_at=created, expires_at=expires,
            total_scheduled_kwh=18, total_shortfall_kwh=0, shortfall_details={},
            reserved_from_versions=[],
        ))
        db.session.flush()
        db.session.add(StationPlan(
            plan_version=version, station_id=station_id, expires_at=expires,
            acknowledged_at=created, allocations=[{"vehicle_id": vehicle_id, "energy_kwh": 18}],
            scheduled_kwh=18, shortfall_kwh=0,
        ))

    def request_api(self, payload=None, status=200, actor: str | None = "S1", suffix=""):
        method = "GET" if payload is None else "POST"
        path = "/api/sessions" + (suffix if payload is None else "/events")
        headers = self.headers[actor] if actor else None
        response = self.client.open(method=method, path=path, json=payload, headers=headers)
        self.assertEqual(response.status_code, status, (actor, path, response.get_data(as_text=True)))
        db.session.remove()
        body = response.get_json()
        if body is None:
            self.fail(f"{method} {path} returned no JSON")
        return body

    def test_stop_retry_then_start(self):
        first = self.request_api(self.stop, 201)
        self.assertFalse(first["duplicate"])
        self.assertEqual(first["retry_count"], 0)
        self.assertEqual(first["session"]["status"], "PENDING")
        retry = self.request_api(self.stop)
        self.assertTrue(retry["duplicate"])
        self.assertEqual(retry["event_id"], self.stop["event_id"])
        self.assertEqual(retry["retry_count"], 1)
        result = self.request_api(self.start, 201)["session"]
        self.assertEqual(result["status"], "CLOSED")
        self.assertEqual(result["station_id"], "S1")
        self.assertEqual(result["plan_version"], 2)
        self.assertEqual(float(result["energy_kwh"]), 18)
        detail = self.request_api(suffix="/" + self.session_id)
        self.assertEqual(len(detail["events"]), 2)
        self.assertEqual({e["event_type"]: e["retry_count"] for e in detail["events"]},
                         {"START": 0, "STOP": 1})

    def test_unknown_version_wrong_station_or_wrong_vehicle(self):
        self.publish(3, "S2", 1)
        self.publish(4, "S1", 2)
        db.session.commit()
        for version in (99, 3, 4):
            for event in (self.start, self.stop):
                with self.subTest(version=version, kind=event["event_type"]):
                    self.request_api(dict(event, plan_version=version), 409)
        self.assertEqual(Session.query.count(), 0)
        self.assertEqual(SessionEvent.query.count(), 0)

    def test_delayed_events_use_historical_version_and_measurement_time(self):
        self.publish(3, "S1", 1)
        db.session.commit()
        early = "2026-12-25T13:59:59Z"
        self.request_api(dict(self.stop, occurred_at=early), 409)
        self.request_api(dict(self.start, occurred_at=early), 409)
        self.assertEqual(Session.query.count(), 0)
        # STOP gerçekleştiğinde v2 süresi dolmuştu. Gerçek başlangıç geçerliydi.
        self.request_api(self.stop, 201)
        self.request_api(dict(self.start, occurred_at="2026-12-25T16:00:00Z"), 409)
        self.assertEqual(Session.query.one().status, "PENDING")
        self.assertEqual(SessionEvent.query.count(), 1)
        self.assertEqual(self.request_api(self.start, 201)["session"]["energy_kwh"], 18)
        self.assertTrue(self.request_api(self.start)["duplicate"])

    def test_start_then_stop_without_plan(self):
        start = self.start.copy()
        del start["plan_version"]
        active = self.request_api(start, 201)["session"]
        self.assertEqual(active["status"], "ACTIVE")
        self.assertIsNone(active["stopped_at"])
        closed = self.request_api({**self.stop, "plan_version": None}, 201)["session"]
        self.assertEqual(closed["status"], "CLOSED")
        self.assertEqual(float(closed["energy_kwh"]), 18)
        self.assertIsNone(closed["plan_version"])

    def test_retries_after_close_and_equivalent_timezones(self):
        self.request_api(self.start, 201)
        self.request_api(self.stop, 201)
        retry = {**self.start, "occurred_at": "2026-12-25T15:00:00Z"}
        for n in range(1, 4):
            result = self.request_api(retry)
            self.assertEqual(result["retry_count"], n)
            self.assertEqual(result["session"]["energy_kwh"], 18)
        self.assertEqual(SessionEvent.query.count(), 2)

    def test_old_session_follows_original_station(self):
        self.request_api(self.start, 403, "S2")
        self.request_api(self.start, 201)
        db.session.get_one(Vehicle, 1).station_id = "S2"
        db.session.commit()
        self.request_api(self.stop, 403, "S2")
        self.assertEqual(self.request_api(self.stop, 201)["session"]["status"], "CLOSED")
        self.request_api({**self.start, "session_id": str(uuid4()), "event_id": str(uuid4())}, 403)

    def test_archive_allows_delayed_reading_and_rejects_new_session(self):
        vehicle = db.session.get_one(Vehicle, 1)
        vehicle.archived_at = datetime(2026, 12, 25, 18, tzinfo=timezone.utc)
        db.session.commit()
        self.request_api({**self.start, "occurred_at": "2026-12-25T19:00:00Z"}, 409)
        self.request_api(self.stop, 201)
        self.assertEqual(self.request_api(self.start, 201)["session"]["status"], "CLOSED")

    def test_conflicts_leave_no_extra_rows_or_retries(self):
        self.request_api(self.start, 201)
        other = uuid4()
        self.request_api({**self.start, "session_id": str(other)}, 409)
        self.assertIsNone(db.session.get(Session, other))
        self.request_api({**self.start, "meter_kwh": 105}, 409)
        self.request_api({**self.start, "occurred_at": "2026-12-25T15:01:00Z"}, 409)
        self.request_api({**self.stop, "plan_version": 3}, 409)
        self.request_api({**self.stop, "event_id": self.start["event_id"]}, 409)
        self.request_api({**self.start, "event_id": str(uuid4())}, 409)
        self.request_api({**self.stop, "occurred_at": "2026-12-25T14:59:59Z"}, 409)
        self.request_api({**self.stop, "meter_kwh": 99}, 409)
        self.assertEqual(SessionEvent.query.one().retry_count, 0)
        self.assertEqual(db.session.get_one(Session, UUID(self.session_id)).status, "ACTIVE")
        self.assertEqual(self.request_api(self.stop, 201)["session"]["status"], "CLOSED")

    def test_invalid_events_do_not_create_sessions(self):
        self.request_api({}, 400)
        for changes in (
            {"session_id": "bad"}, {"event_id": "bad"}, {"event_type": "PAUSE"},
            {"vehicle_id": True}, {"meter_kwh": -1}, {"meter_kwh": True},
            {"occurred_at": "2026-12-25T18:00:00"}, {"occurred_at": "bad"},
            {"plan_version": 0}, {"plan_version": 1.5},
        ):
            with self.subTest(changes=changes):
                self.request_api({**self.start, **changes}, 400)
        self.assertEqual(Session.query.count(), 0)
        self.assertEqual(SessionEvent.query.count(), 0)

    def test_roles_and_station_isolation(self):
        detail = "/" + self.session_id
        self.request_api(self.start, 401, None)
        self.request_api(status=401, actor=None)
        self.request_api(status=401, actor=None, suffix=detail)
        for role in (ROLE_ADMIN, ROLE_FLEET_MANAGER):
            self.request_api(self.start, 403, role)
        self.request_api({**self.start, "station_id": "S2"}, 403)
        self.request_api(self.start, 201)
        for role in (ROLE_ADMIN, ROLE_FLEET_MANAGER, "S1"):
            self.assertEqual([s["id"] for s in self.request_api(actor=role)], [self.session_id])
            self.assertEqual(self.request_api(actor=role, suffix=detail)["id"], self.session_id)
        self.assertEqual(self.request_api(actor="S2"), [])
        self.request_api(status=404, actor="S2", suffix=detail)
