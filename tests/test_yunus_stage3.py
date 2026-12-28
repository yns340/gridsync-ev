"""Zamanlayıcıyı, plan sürümlerini ve rapor bağlantısını geçici SQLite ile sınar."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from flask import Flask
from flask_jwt_extended import create_access_token
from sqlalchemy import event

from extensions import db, jwt
from models import (
    ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, CarbonIntensity, CarbonReportInput,
    ChargingPlan, DepotConfig, Station, StationPlan, Vehicle,
)
from routes.report_routes import report_bp
from routes.schedule_routes import schedule_bp

OTHER_STATION = "station-2"


def at(hour, minute=0):
    return datetime(2026, 12, 25, hour, minute, tzinfo=timezone.utc)


class YunusStage3Tests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="yunus-stage3-test-secret-for-local-jwt",
        )
        db.init_app(app)
        jwt.init_app(app)
        app.register_blueprint(schedule_bp)
        app.register_blueprint(report_bp)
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
        for number, (name, role, station_id) in enumerate((
            (ROLE_ADMIN, ROLE_ADMIN, None), (ROLE_FLEET_MANAGER, ROLE_FLEET_MANAGER, None),
            (ROLE_STATION, ROLE_STATION, "ST-01"), (OTHER_STATION, ROLE_STATION, "ST-02"),
        ), 1):
            claims = {"role": role, **({"station_id": station_id} if station_id else {})}
            token = create_access_token(identity=str(number), additional_claims=claims)
            self.headers[name] = {"Authorization": "Bearer " + token}

        # Saat sabit: rezervasyon ve süre dolumu beklemeden sınanabilsin.
        self.now = at(14)
        for module in ("services.scheduler_service", "routes.schedule_routes"):
            patcher = patch(f"{module}.utc_now", side_effect=lambda: self.now)
            patcher.start()
            self.addCleanup(patcher.stop)

    def request_api(self, method, path, status=200, data=None, role: str | None = ROLE_ADMIN):
        db.session.remove()
        response = self.client.open(
            "/api/" + path, method=method, headers=self.headers[role] if role else None, json=data
        )
        self.assertEqual(response.status_code, status, (method, path, response.get_data(as_text=True)))
        body = response.get_json()
        if body is None:
            self.fail(f"{method} {path} returned no JSON")
        return body

    def seed(self, depot=10, stations=(("ST-01", 10),), carbon=()):
        if depot:
            db.session.add(DepotConfig(id=1, max_power_kw=depot))
        for station_id, kw in stations:
            db.session.add(Station(id=station_id, name=station_id, rated_power_kw=kw))
        for start, end, grams in carbon:
            db.session.add(CarbonIntensity(start_time=start, end_time=end, carbon_g_per_kwh=grams))
        db.session.commit()

    def vehicle(self, kwh, start, end, station_id: str | None = "ST-01"):
        number = db.session.query(Vehicle).count() + 1
        vehicle = Vehicle(plate_number=f"06EV{number:03}", station_id=station_id,
                          required_energy_kwh=kwh, available_from=start, departure_time=end)
        db.session.add(vehicle)
        db.session.commit()
        return vehicle.id

    def change(self, model, key, **changes):
        record = db.session.get_one(model, key)
        for name, value in changes.items():
            setattr(record, name, value)
        db.session.commit()

    def generate(self, minutes=1440):
        return self.request_api("POST", "schedules/generate", 201, {"validity_minutes": minutes})

    @staticmethod
    def slots(plan):
        """[(istasyon, araç, başlangıç saati, kWh)]"""
        return [
            (station["station_id"], slot["vehicle_id"], slot["start"][11:16], slot["energy_kwh"])
            for station in plan["stations"] for slot in station["allocations"]
        ]

    def assert_power_limits(self, plan, depot, stations):
        used = {}
        for station in plan["stations"]:
            for slot in station["allocations"]:
                key = slot["start"], slot["end"]
                used.setdefault(key, {}).setdefault(station["station_id"], 0)
                used[key][station["station_id"]] += slot["power_kw"]
        for per_station in used.values():
            self.assertLessEqual(sum(per_station.values()), depot)
            for station_id, power in per_station.items():
                self.assertLessEqual(power, stations[station_id])

    def assert_nothing_published(self):
        for model in (ChargingPlan, StationPlan, CarbonReportInput):
            self.assertEqual(db.session.query(model).count(), 0)

    # --- Ön koşullar ve istek gövdesi ---

    def test_depot_limit_is_required(self):
        self.seed(depot=None)
        self.vehicle(5, at(15), at(17))
        error = self.request_api("POST", "schedules/generate", 409)["error"]
        self.assertIn("Depot power limit must be configured", error)
        self.assert_nothing_published()

    def test_eligible_vehicle_is_required(self):
        self.seed()
        self.request_api("POST", "schedules/generate", 400)
        self.vehicle(5, at(15), at(17), station_id=None)
        self.vehicle(5, at(12), at(14))  # Kalkmış araç.
        archived = self.vehicle(5, at(15), at(17))
        self.change(Vehicle, archived, archived_at=at(13))
        self.request_api("POST", "schedules/generate", 400)
        self.assert_nothing_published()

    def test_optional_body_and_validity(self):
        self.seed()
        self.vehicle(5, at(15), at(17))
        for data in (None, {}):
            response = self.client.post("/api/schedules/generate", json=data,
                                        headers=self.headers[ROLE_FLEET_MANAGER])
            # json=None gövdesiz istek gönderir.
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.get_json()["expires_at"], at(15).isoformat())
        self.assertEqual(self.generate(1440)["expires_at"], (at(14) + timedelta(days=1)).isoformat())
        for data in ({"validity_minutes": 0}, {"validity_minutes": 1441}, {"validity_minutes": 1.5},
                     {"validity_minutes": True}, {"validity_minutes": "60"}, {"now": "x"}, [], [1]):
            with self.subTest(data=data):
                self.request_api("POST", "schedules/generate", 400, data)
        self.assertEqual(db.session.query(ChargingPlan).count(), 3)

    # --- Tahsis ---

    def test_energy_moves_to_cleaner_period_and_report_shows_savings(self):
        self.seed(carbon=((at(15), at(16), 500), (at(16), at(17), 100)))
        vehicle = self.vehicle(10, at(15), at(17))
        plan = self.generate()
        self.assertEqual(plan["plan_version"], 1)
        self.assertEqual(plan["stations"], [{
            "station_id": "ST-01", "scheduled_kwh": 10, "shortfall_kwh": 0,
            "allocations": [{
                "start": at(16).isoformat(), "end": at(17).isoformat(), "vehicle_id": vehicle,
                "energy_kwh": 10, "power_kw": 10, "carbon_g_per_kwh": 100,
            }],
        }])
        report = self.request_api("GET", "reports/carbon")
        self.assertEqual(report["plan_version"], 1)
        self.assertTrue(report["comparable"])
        self.assertEqual(report["immediate"]["emissions_kg_co2e"], 5)
        self.assertEqual(report["smart"]["emissions_kg_co2e"], 1)
        self.assertEqual(report["savings_kg_co2e"], 4)

    def test_unknown_carbon_is_used_last(self):
        self.seed(carbon=((at(16), at(17), 900),))
        vehicle = self.vehicle(15, at(15), at(17))
        plan = self.generate()
        self.assertEqual(self.slots(plan), [("ST-01", vehicle, "15:00", 5),
                                            ("ST-01", vehicle, "16:00", 10)])
        self.assertIsNone(plan["stations"][0]["allocations"][0]["carbon_g_per_kwh"])
        self.assertEqual(self.request_api("GET", "reports/carbon")["issues"],
                         ["missing_carbon_intensity"])

    def test_earliest_departure_has_priority(self):
        self.seed(carbon=((at(15), at(16), 100), (at(16), at(17), 500)))
        late = self.vehicle(10, at(15), at(17))
        early = self.vehicle(10, at(15), at(16))
        plan = self.generate()
        self.assertEqual(self.slots(plan), [("ST-01", early, "15:00", 10),
                                            ("ST-01", late, "16:00", 10)])
        self.assertEqual(plan["shortfall_details"], {})

    def test_station_and_depot_limits_produce_shortfall(self):
        limits = {"ST-01": 6, "ST-02": 8}
        self.seed(depot=10, stations=limits.items(), carbon=((at(15), at(16), 100),))
        first = self.vehicle(9, at(15), at(16))
        second = self.vehicle(8, at(15), at(16), "ST-02")
        plan = self.generate()
        self.assert_power_limits(plan, 10, limits)
        self.assertEqual(self.slots(plan), [("ST-01", first, "15:00", 6), ("ST-02", second, "15:00", 4)])
        self.assertEqual(plan["shortfall_details"], {str(first): 3, str(second): 4})
        self.assertEqual((plan["total_scheduled_kwh"], plan["total_shortfall_kwh"]), (10, 7))
        self.assertEqual([s["shortfall_kwh"] for s in plan["stations"]], [3, 4])
        report = self.request_api("GET", "reports/carbon")
        self.assertFalse(report["comparable"])
        self.assertIsNone(report["savings_kg_co2e"])
        self.assertEqual(report["smart"]["shortfall_kwh"], 7)

    def test_repeating_fractions_do_not_create_false_shortfall(self):
        # 20 dakikada 10/3 kWh. Üç dilim talebi tam karşılar.
        self.seed(carbon=((at(15), at(15, 20), 300), (at(15, 20), at(15, 40), 200),
                          (at(15, 40), at(16), 100)))
        self.vehicle(10, at(15), at(16))
        plan = self.generate()
        self.assertEqual((plan["total_scheduled_kwh"], plan["total_shortfall_kwh"]), (10, 0))
        self.assert_power_limits(plan, 10, {"ST-01": 10})
        report = self.request_api("GET", "reports/carbon")
        self.assertTrue(report["comparable"])
        self.assertAlmostEqual(report["smart"]["energy_kwh"], 10, places=5)

    def test_past_part_of_window_is_not_used(self):
        self.seed(carbon=((at(12), at(15), 100), (at(15), at(17), 500)))
        self.vehicle(20, at(12), at(17))
        self.now = datetime(2026, 12, 25, 14, 30, 0, 123457, tzinfo=timezone.utc)
        plan = self.generate()
        self.assertEqual(plan["total_shortfall_kwh"], 0)
        starts = [slot["start"] for slot in plan["stations"][0]["allocations"]]
        self.assertEqual(starts, [self.now.isoformat(), at(15).isoformat()])
        self.assertTrue(self.request_api("GET", "reports/carbon")["comparable"])

    # --- Sürümler, onay ve rezervasyon ---

    def test_offline_station_keeps_reserved_power_until_it_confirms_replacement(self):
        self.seed(stations=(("ST-01", 10), ("ST-02", 10)),
                  carbon=((at(15), at(16), 100), (at(16), at(17), 500), (at(17), at(18), 900)))
        moved = self.vehicle(10, at(15), at(18))
        first = self.generate()
        self.assertEqual(first["reserved_from_versions"], [])
        self.assertEqual(self.slots(first), [("ST-01", moved, "15:00", 10)])
        confirmed = self.request_api("GET", "schedules/ST-01", role=ROLE_STATION)
        self.assertEqual(confirmed["acknowledged_at"], at(14).isoformat())

        # İstasyon çevrimdışıyken kalkış öne alınır ve başka istasyona araç gelir.
        self.change(Station, "ST-01", status="OFFLINE")
        self.change(Vehicle, moved, departure_time=at(17))
        other = self.vehicle(10, at(15), at(18), "ST-02")
        second = self.generate()
        self.assertEqual((second["plan_version"], second["reserved_from_versions"]), (2, [1]))
        # 15:00 dilimi v1'e ayrıldığı için hiçbir araca yeniden verilmez.
        self.assertEqual(self.slots(second), [("ST-01", moved, "16:00", 10),
                                              ("ST-02", other, "17:00", 10)])
        self.assertTrue(self.request_api("GET", "reports/carbon")["comparable"])

        # Yeniden bağlanan istasyon güncel sürümü alır, eski sürümü değil.
        self.change(Station, "ST-01", status="ONLINE")
        self.now = at(14, 10)
        current = self.request_api("GET", "schedules/ST-01", role=ROLE_STATION)
        self.assertEqual((current["plan_version"], current["acknowledged_at"]),
                         (2, at(14, 10).isoformat()))
        third = self.generate()
        self.assertEqual(third["reserved_from_versions"], [2])
        self.assertIn(("ST-01", moved, "15:00", 10), self.slots(third))

    def test_reservation_ends_when_plan_expires(self):
        self.seed(carbon=((at(15), at(16), 100), (at(16), at(17), 500)))
        self.vehicle(10, at(15), at(17))
        self.generate(90)  # 15:30'a kadar geçerli.
        self.request_api("GET", "schedules/ST-01", role=ROLE_STATION)
        second = self.generate(1)
        self.assertEqual(second["reserved_from_versions"], [1])
        # Yalnızca 15:00-15:30 ayrılır. Sonrasında eski talimat geçersizdir.
        self.assertEqual([row[2:] for row in self.slots(second)], [("15:30", 5), ("16:00", 5)])
        self.now = at(15, 30)
        self.assertEqual(self.generate()["reserved_from_versions"], [])

    def test_unconfirmed_plan_reserves_nothing(self):
        self.seed()
        self.vehicle(10, at(15), at(16))
        self.generate()
        for role in (ROLE_ADMIN, ROLE_FLEET_MANAGER):
            self.assertIsNone(
                self.request_api("GET", "schedules/ST-01", role=role)["acknowledged_at"])
        second = self.generate()
        self.assertEqual((second["reserved_from_versions"], second["total_shortfall_kwh"]), ([], 0))

    def test_station_without_vehicles_receives_empty_replacement(self):
        self.seed(stations=(("ST-01", 10), ("ST-02", 10)))
        vehicle = self.vehicle(10, at(15), at(16))
        self.generate()
        self.change(Vehicle, vehicle, station_id="ST-02")
        self.generate()
        current = self.request_api("GET", "schedules/ST-01", role=ROLE_STATION)
        self.assertEqual((current["plan_version"], current["allocations"]), (2, []))

    def test_expired_plan_is_not_acknowledged_and_ack_time_is_stable(self):
        self.seed()
        self.vehicle(5, at(15), at(17))
        self.generate(60)
        self.now = at(15)
        expired = self.request_api("GET", "schedules/ST-01", role=ROLE_STATION)
        self.assertTrue(expired["is_expired"])
        self.assertIsNone(expired["acknowledged_at"])
        self.generate(60)
        first = self.request_api("GET", "schedules/ST-01", role=ROLE_STATION)
        self.now = at(15, 5)
        self.assertEqual(self.request_api("GET", "schedules/ST-01", role=ROLE_STATION), first)

    def test_failed_report_input_rolls_back_plan(self):
        self.seed()
        self.vehicle(5, at(15), at(17))
        with patch("services.scheduler_service.record_report_input", side_effect=ValueError):
            with self.assertRaises(ValueError):
                self.request_api("POST", "schedules/generate")
        db.session.remove()
        self.assert_nothing_published()

    # --- Erişim ve geçmiş ---

    def test_station_isolation(self):
        self.seed(depot=20, stations=(("ST-01", 10), ("ST-02", 10)))
        self.vehicle(5, at(15), at(17))
        self.vehicle(5, at(15), at(17), "ST-02")
        self.generate()
        self.request_api("POST", "schedules/generate", 403, role=ROLE_STATION)
        self.request_api("GET", "schedules/ST-02", 403, role=ROLE_STATION)
        self.request_api("GET", "schedules/history?station_id=ST-02", 403, role=ROLE_STATION)
        self.assertIsNone(self.request_api("GET", "schedules/ST-02")["acknowledged_at"])
        for query in ("", "?station_id=ST-01"):
            rows = self.request_api("GET", "schedules/history" + query, role=ROLE_STATION)
            self.assertEqual([row["station_id"] for row in rows], ["ST-01"])
        self.request_api("GET", "schedules/ST-02", role=OTHER_STATION)
        for method, path in (("POST", "generate"), ("GET", "ST-01"), ("GET", "history")):
            self.request_api(method, "schedules/" + path, 401, role=None)

    def test_history_order_and_filters(self):
        self.assertEqual(self.request_api("GET", "schedules/history"), [])
        self.request_api("GET", "schedules/ST-01", 404)
        self.seed(depot=20, stations=(("ST-02", 10), ("ST-01", 10)))
        self.vehicle(5, at(15), at(17), "ST-02")
        self.vehicle(5, at(15), at(17))
        self.generate(30)
        self.now = at(14, 30)
        self.generate(30)

        def keys(query=""):
            rows = self.request_api("GET", "schedules/history" + query, role=ROLE_FLEET_MANAGER)
            return [(row["plan_version"], row["station_id"], row["is_expired"]) for row in rows]

        self.assertEqual(keys(), [(2, "ST-01", False), (2, "ST-02", False),
                                  (1, "ST-01", True), (1, "ST-02", True)])
        self.assertEqual(keys("?plan_version=1"), [(1, "ST-01", True), (1, "ST-02", True)])
        self.assertEqual(keys("?station_id=ST-02&plan_version=2"), [(2, "ST-02", False)])
        self.assertEqual(keys("?station_id=missing"), [])
        for query in ("plan_version=0", "plan_version=-1", "plan_version=x", "station_id=",
                      "plan_version=2147483648", "plan_version=1&plan_version=2", "other=1"):
            with self.subTest(query=query):
                self.request_api("GET", "schedules/history?" + query, 400)


if __name__ == "__main__":
    unittest.main()
