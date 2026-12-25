"""İstasyon ve araç API'lerini gerçek JWT ve geçici SQLite ile sınar."""

import unittest
from datetime import datetime, timezone
from uuid import uuid4

from flask import Flask
from flask_jwt_extended import create_access_token
from sqlalchemy import event

from extensions import db, jwt
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, Session
from routes.station_routes import station_bp
from routes.vehicle_routes import vehicle_bp


class Stage2Tests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="stage2-test-secret-for-local-jwt-only",
        )
        db.init_app(app)
        jwt.init_app(app)
        app.register_blueprint(station_bp)
        app.register_blueprint(vehicle_bp)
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
        for identity, role in enumerate((ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION), 1):
            claims = {"role": role}
            if role == ROLE_STATION:
                claims["station_id"] = "ST-01"
            token = create_access_token(identity=str(identity), additional_claims=claims)
            self.headers[role] = {"Authorization": "Bearer " + token}
        self.station = {"id": "ST-01", "name": "Depo", "rated_power_kw": 22}
        self.vehicle = {
            "plate_number": "06EV001",
            "required_energy_kwh": 18,
            "available_from": "2026-12-25T18:00:00+03:00",
            "departure_time": "2026-12-25T20:00:00+03:00",
        }

    def request_api(self, method, path, status=200, data=None, role: str | None = ROLE_ADMIN):
        response = self.client.open(
            "/api/" + path, method=method, headers=self.headers[role] if role else None, json=data
        )
        self.assertEqual(response.status_code, status, (method, path, response.get_data(as_text=True)))
        body = response.get_json()
        if body is None:
            self.fail(f"{method} {path} returned no JSON")
        return body

    def assert_archived(self, path, role):
        response = self.client.delete("/api/" + path, headers=self.headers[role])
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.data, b"")

    def test_access_limits(self):
        for method, path in (
            ("GET", "stations"), ("POST", "stations"), ("PUT", "stations/ST-01"),
            ("GET", "vehicles"), ("POST", "vehicles"), ("PUT", "vehicles/1"),
            ("DELETE", "vehicles/1"),
        ):
            with self.subTest(method=method, path=path):
                self.request_api(method, path, 401, role=None)
                self.request_api(method, path, 403, role=ROLE_STATION)
                if method != "GET" and path.startswith("stations"):
                    self.request_api(method, path, 403, role=ROLE_FLEET_MANAGER)

    def test_stations(self):
        created = self.request_api("POST", "stations", 201, self.station)
        self.assertEqual(created["id"], "ST-01")
        self.assertEqual(created["status"], "ONLINE")
        self.request_api("POST", "stations", 409, self.station)
        for status in ("OFFLINE", "MAINTENANCE"):
            result = self.request_api("PUT", "stations/ST-01", 200, {"status": status})
            self.assertEqual(result["status"], status)
            self.assertEqual(result["name"], "Depo")
        self.assertEqual(self.request_api("GET", "stations", role=ROLE_FLEET_MANAGER), [result])
        self.request_api("PUT", "stations/missing", 404, {"name": "Başka"})

    def test_invalid_stations(self):
        for changes in ({"rated_power_kw": 0}, {"rated_power_kw": True}, {"name": " "},
                        {"status": "UNKNOWN"}, {"unexpected": 1}, {"id": "history"},
                        {"id": "not/a/segment"}, {"rated_power_kw": 10000000},
                        {"rated_power_kw": 1.0001}, {"rated_power_kw": float("inf")}):
            with self.subTest(changes=changes):
                self.request_api("POST", "stations", 400, {**self.station, **changes})
        self.request_api("POST", "stations", 400, {"name": "Depo"})
        self.assertEqual(self.request_api("GET", "stations"), [])

    def test_vehicle_assignment_and_partial_updates(self):
        self.request_api("POST", "stations", 201, self.station)
        vehicle = self.request_api("POST", "vehicles", 201, self.vehicle, ROLE_FLEET_MANAGER)
        path = f"vehicles/{vehicle['id']}"
        self.request_api("POST", "vehicles", 409, self.vehicle)
        self.request_api("PUT", path, 404, {"station_id": "missing"})
        assigned = self.request_api("PUT", path, 200, {"station_id": "ST-01"}, ROLE_FLEET_MANAGER)
        self.assertEqual(assigned["station_id"], "ST-01")
        self.assertEqual(assigned["plate_number"], self.vehicle["plate_number"])
        self.assertIsNone(self.request_api("PUT", path, 200, {"station_id": None})["station_id"])
        # 15:00 UTC mevcut başlangıca eşittir. Tek alanın güncellenmesi de pencereyi bozabilir.
        self.request_api("PUT", path, 400, {"departure_time": "2026-12-25T15:00:00Z"})
        self.request_api("PUT", path, 400, {"available_from": "2026-12-25T18:00:00Z"})
        self.request_api("PUT", "vehicles/999", 404, {"required_energy_kwh": 3})
        self.request_api("DELETE", "vehicles/999", 404)
        self.request_api("DELETE", "vehicles/18446744073709551616", 404)

    def test_partial_updates_keep_other_fields_and_reject_read_only_fields(self):
        self.request_api("POST", "stations", 201, self.station)
        self.request_api("PUT", "stations/ST-01", 400, {"id": "ST-02"})
        updated = self.request_api("PUT", "stations/ST-01", data={"rated_power_kw": 11.125})
        self.assertEqual(updated["rated_power_kw"], 11.125)
        vehicle = self.request_api("POST", "vehicles", 201, self.vehicle)
        path = f"vehicles/{vehicle['id']}"
        self.request_api("PUT", path, 400, {"archived_at": self.vehicle["departure_time"]})
        self.request_api("PUT", path, 400, {"required_energy_kwh": 1.0001})
        self.request_api("PUT", path, 400, {})
        self.request_api("GET", "vehicles?include_archived=invalid", 400)
        changed = self.request_api("PUT", path, data={"required_energy_kwh": 8.875})
        self.assertEqual(changed["required_energy_kwh"], 8.875)
        self.assertEqual(changed["available_from"], "2026-12-25T15:00:00+00:00")
        self.assertEqual(changed["departure_time"], vehicle["departure_time"])

    def test_plate_conflict_rolls_back_whole_update(self):
        self.request_api("POST", "vehicles", 201, self.vehicle)
        duplicate = {**self.vehicle, "plate_number": "06 ev 001"}
        self.request_api("POST", "vehicles", 409, duplicate)
        second = self.request_api("POST", "vehicles", 201, {**self.vehicle, "plate_number": "06 ev 002"})
        self.request_api("PUT", f"vehicles/{second['id']}", 409,
                         {"plate_number": "06EV001", "required_energy_kwh": 9})
        self.assertEqual(self.request_api("GET", "vehicles")[1], second)

    def test_invalid_vehicles(self):
        for changes in (
            {"required_energy_kwh": -1}, {"available_from": "2026-12-25T18:00:00"},
            {"departure_time": "invalid"}, {"departure_time": self.vehicle["available_from"]},
            {"plate_number": ""}, {"extra": "ignored?"},
        ):
            with self.subTest(changes=changes):
                self.request_api("POST", "vehicles", 400, {**self.vehicle, **changes})
        self.request_api("POST", "vehicles", 400, {"plate_number": "06EV001"})
        self.request_api("POST", "vehicles", 404, {**self.vehicle, "station_id": "missing"})
        self.assertEqual(self.request_api("GET", "vehicles"), [])

    def test_archive_keeps_session_and_is_repeatable(self):
        self.request_api("POST", "stations", 201, self.station)
        vehicle = self.request_api("POST", "vehicles", 201, {**self.vehicle, "station_id": "ST-01"})
        vehicle_id = vehicle["id"]
        path = f"vehicles/{vehicle_id}"
        session_id = uuid4()
        db.session.add(Session(
            id=session_id, station_id="ST-01", vehicle_id=vehicle_id,
            started_at=datetime(2026, 12, 25, 15, tzinfo=timezone.utc), start_meter_kwh=100,
            stopped_at=datetime(2026, 12, 25, 17, tzinfo=timezone.utc), stop_meter_kwh=118,
        ))
        db.session.commit()
        self.assertEqual([v["id"] for v in self.request_api("GET", "vehicles")], [vehicle_id])
        self.assert_archived(path, ROLE_FLEET_MANAGER)
        original = self.request_api("GET", "vehicles?include_archived=true")
        self.assert_archived(path, ROLE_ADMIN)
        self.request_api("POST", "vehicles", 409, self.vehicle)
        self.request_api("PUT", path, 404, {"required_energy_kwh": 10})
        self.assertEqual(self.request_api("GET", "vehicles", role=ROLE_FLEET_MANAGER), [])
        archived = self.request_api("GET", "vehicles?include_archived=true")
        self.assertEqual(archived, original)
        self.assertEqual([v["id"] for v in archived], [vehicle_id])
        self.assertIsNotNone(archived[0]["archived_at"])
        db.session.remove()
        history = db.session.get_one(Session, session_id)
        self.assertEqual(history.vehicle_id, vehicle_id)
        self.assertEqual(history.station_id, "ST-01")
        self.assertEqual(history.status, "CLOSED")
