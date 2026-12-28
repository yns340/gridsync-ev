"""Kullanıcı, depo ve karbon yoğunluğu API'lerini gerçek JWT ve geçici SQLite ile sınar."""

import unittest

from flask import Flask
from flask_jwt_extended import create_access_token
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from extensions import db, jwt
from models import (
    ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, CarbonIntensity, DepotConfig, User,
)
from routes.auth_routes import auth_bp
from routes.carbon_routes import carbon_bp
from routes.depot_routes import depot_bp
from routes.user_routes import user_bp

OLD_PASSWORD = "old-test-password"


def period(start, end, carbon: object = 120.5, **extra):
    return {
        "start_time": f"2026-12-25T{start}:00Z",
        "end_time": f"2026-12-25T{end}:00Z",
        "carbon_g_per_kwh": carbon,
        **extra,
    }


class YunusStage2Tests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="yunus-stage2-test-secret-for-local-jwt",
        )
        db.init_app(app)
        jwt.init_app(app)
        for blueprint in (auth_bp, user_bp, depot_bp, carbon_bp):
            app.register_blueprint(blueprint)
        self.client = app.test_client()
        context = app.app_context()
        context.push()
        self.addCleanup(db.engine.dispose)
        self.addCleanup(context.pop)
        db.create_all()

        self.headers = {}
        self.ids = {}
        password_hash = generate_password_hash(OLD_PASSWORD)
        for role in (ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION):
            station_id = "ST-01" if role == ROLE_STATION else None
            user = User(email=f"{role}@example.test", password_hash=password_hash,
                        full_name=role, role=role, station_id=station_id)
            db.session.add(user)
            db.session.commit()
            claims = {"role": role}
            if station_id:
                claims["station_id"] = station_id
            token = create_access_token(identity=str(user.id), additional_claims=claims)
            self.ids[role] = user.id
            self.headers[role] = {"Authorization": "Bearer " + token}

    def request_api(self, method, path, status=200, data=None, role: str | None = ROLE_ADMIN):
        # Her istek, gerçek sunucudaki gibi veritabanını yeniden okusun.
        db.session.remove()
        response = self.client.open(
            "/api/" + path, method=method, headers=self.headers[role] if role else None, json=data
        )
        self.assertEqual(response.status_code, status, (method, path, response.get_data(as_text=True)))
        body = response.get_json()
        if body is None:
            self.fail(f"{method} {path} returned no JSON")
        return body

    def login(self, role, password, status):
        return self.request_api("POST", "auth/login", status,
                                {"email": f"{role}@example.test", "password": password}, None)

    def carbon_count(self):
        return db.session.scalar(db.select(db.func.count()).select_from(CarbonIntensity))

    def test_missing_token_is_rejected(self):
        for method, path in (("GET", "users"), ("GET", "users/1"), ("PUT", "users/1"),
                             ("GET", "depot"), ("PUT", "depot"), ("POST", "carbon-intensity")):
            with self.subTest(method=method, path=path):
                self.request_api(method, path, 401, role=None)

    # --- Kullanıcılar ---

    def test_only_admin_lists_users(self):
        users = self.request_api("GET", "users")
        self.assertEqual([user["id"] for user in users], sorted(self.ids.values()))
        for user in users:
            self.assertNotIn("password_hash", user)
            self.assertTrue(user["created_at"].endswith("+00:00"))
        for role in (ROLE_FLEET_MANAGER, ROLE_STATION):
            self.request_api("GET", "users", 403, role=role)

    def test_profile_access(self):
        for role, user_id in self.ids.items():
            self.assertEqual(self.request_api("GET", f"users/{user_id}", role=role)["role"], role)
            self.assertEqual(self.request_api("GET", f"users/{user_id}")["id"], user_id)
        for role, other in ((ROLE_FLEET_MANAGER, ROLE_STATION), (ROLE_STATION, ROLE_ADMIN)):
            path = f"users/{self.ids[other]}"
            self.request_api("GET", path, 403, role=role)
            self.request_api("PUT", path, 403, {"full_name": "Changed"}, role)
            self.assertEqual(self.request_api("GET", path)["full_name"], other)
            # Var olmayan hesap da aynı yanıtı verir.
            self.request_api("GET", "users/999", 403, role=role)

    def test_missing_and_out_of_range_users(self):
        for user_id in (0, 999, 2_147_483_648, 18446744073709551616):
            with self.subTest(user_id=user_id):
                self.request_api("GET", f"users/{user_id}", 404)
                self.request_api("PUT", f"users/{user_id}", 404, {"full_name": "Changed"})

    def test_update_full_name(self):
        for role, editor in ((ROLE_STATION, ROLE_STATION), (ROLE_FLEET_MANAGER, ROLE_ADMIN)):
            path = f"users/{self.ids[role]}"
            before = self.request_api("GET", path)
            changed = self.request_api("PUT", path, 200, {"full_name": "  Yeni Ad  "}, editor)
            self.assertEqual(changed, {**before, "full_name": "Yeni Ad"})
            self.assertEqual(self.request_api("GET", path), changed)
        self.login(ROLE_STATION, OLD_PASSWORD, 200)

    def test_protected_and_invalid_fields_change_nothing(self):
        path = f"users/{self.ids[ROLE_FLEET_MANAGER]}"
        before = self.request_api("GET", path)
        for changes in (
            {"role": ROLE_ADMIN}, {"email": "new@example.test"}, {"station_id": "ST-02"},
            {"id": 99}, {"password_hash": "x"}, {"full_name": "Changed", "role": ROLE_ADMIN},
            {"full_name": " "}, {"full_name": "a" * 121}, {"full_name": 5},
            {"password": "12345"}, {"password": 1234567}, {"password": None},
            {"full_name": "Changed", "password": "12345"}, {}, [],
        ):
            for role in (ROLE_FLEET_MANAGER, ROLE_ADMIN):
                with self.subTest(changes=changes, role=role):
                    self.request_api("PUT", path, 400, changes, role)
        self.assertEqual(self.request_api("GET", path), before)
        self.login(ROLE_FLEET_MANAGER, OLD_PASSWORD, 200)

    def test_password_update_changes_login(self):
        path = f"users/{self.ids[ROLE_FLEET_MANAGER]}"
        body = self.request_api("PUT", path, 200, {"password": "123456"}, ROLE_FLEET_MANAGER)
        self.assertNotIn("password", " ".join(body))
        self.login(ROLE_FLEET_MANAGER, OLD_PASSWORD, 401)
        self.assertIn("access_token", self.login(ROLE_FLEET_MANAGER, "123456", 200))
        user = db.session.get_one(User, self.ids[ROLE_FLEET_MANAGER])
        self.assertNotIn("123456", user.password_hash)

    # --- Depo ---

    def test_depot_limit_is_created_and_updated(self):
        self.request_api("GET", "depot", 404)
        created = self.request_api("PUT", "depot", 200, {"max_power_kw": 50})
        self.assertEqual(created.keys(), {"max_power_kw", "updated_at"})
        self.assertEqual(created["max_power_kw"], 50)
        self.assertTrue(created["updated_at"].endswith("+00:00"))
        updated = self.request_api("PUT", "depot", 200, {"max_power_kw": 75.125})
        self.assertEqual(updated["max_power_kw"], 75.125)
        self.assertGreater(updated["updated_at"], created["updated_at"])
        for role in (ROLE_ADMIN, ROLE_FLEET_MANAGER):
            self.assertEqual(self.request_api("GET", "depot", role=role), updated)
        self.assertEqual(db.session.query(DepotConfig).count(), 1)

    def test_depot_roles(self):
        self.request_api("PUT", "depot", 200, {"max_power_kw": 50})
        for role in (ROLE_FLEET_MANAGER, ROLE_STATION):
            self.request_api("PUT", "depot", 403, {"max_power_kw": 99}, role)
        self.request_api("GET", "depot", 403, role=ROLE_STATION)
        self.assertEqual(self.request_api("GET", "depot")["max_power_kw"], 50)

    def test_invalid_depot_limits(self):
        for data in ({"max_power_kw": 0}, {"max_power_kw": -1}, {"max_power_kw": 1.0001},
                     {"max_power_kw": "50"}, {"max_power_kw": True}, {"max_power_kw": None},
                     {"max_power_kw": 10_000_000}, {"max_power_kw": 50, "id": 2}, {}, []):
            with self.subTest(data=data):
                self.request_api("PUT", "depot", 400, data)
        self.request_api("GET", "depot", 404)

    def test_database_rejects_second_depot(self):
        db.session.add(DepotConfig(id=2, max_power_kw=10))
        with self.assertRaises(IntegrityError):
            db.session.flush()
        db.session.rollback()

    # --- Karbon yoğunluğu ---

    def test_single_import_is_stored_in_utc(self):
        body = self.request_api("POST", "carbon-intensity", 201, {
            "start_time": "2026-12-25T18:00:00+03:00", "end_time": "2026-12-25T19:00:00+03:00",
            "carbon_g_per_kwh": 120.5, "source": "operator",
        }, ROLE_FLEET_MANAGER)
        self.assertEqual(body["imported"], 1)
        row = body["periods"][0]
        self.assertEqual(row["start_time"], "2026-12-25T15:00:00+00:00")
        self.assertEqual(row["end_time"], "2026-12-25T16:00:00+00:00")
        self.assertEqual((row["carbon_g_per_kwh"], row["source"]), (120.5, "operator"))
        stored = db.session.get_one(CarbonIntensity, row["id"])
        self.assertEqual(stored.start_time.hour, 15)

    def test_bulk_imports_keep_order_and_allow_adjacent_periods(self):
        rows = [period("11:00", "12:00", 0), period("10:00", "11:00", 300)]
        body = self.request_api("POST", "carbon-intensity", 201, {"periods": rows})
        self.assertEqual(body["imported"], 2)
        self.assertEqual([row["carbon_g_per_kwh"] for row in body["periods"]], [0, 300])
        self.assertIsNone(body["periods"][0]["source"])
        # Mevcut dönemlerin iki yanına bitişik kayıtlar çakışma sayılmaz.
        rows = [period("09:00", "10:00"), period("12:00", "13:00", source=None)]
        self.assertEqual(self.request_api("POST", "carbon-intensity", 201, rows)["imported"], 2)
        self.assertEqual(self.carbon_count(), 4)

    def test_invalid_carbon_data(self):
        good = period("10:00", "11:00")
        for data in (
            period("11:00", "11:00"), period("12:00", "11:00"),
            {**good, "start_time": "2026-12-25T10:00:00"}, {**good, "end_time": "invalid"},
            {**good, "carbon_g_per_kwh": -1}, {**good, "carbon_g_per_kwh": 1.0001},
            {**good, "carbon_g_per_kwh": "120"}, {**good, "source": " "},
            {**good, "source": "a" * 101}, {**good, "unexpected": 1}, {**good, "id": 1},
            {"start_time": good["start_time"]}, {}, [], None, "text", ["text"],
            {"periods": []}, {"periods": good}, {"periods": [good], "source": "x"},
            [good, period("12:00", "11:00")],
        ):
            with self.subTest(data=data):
                self.request_api("POST", "carbon-intensity", 400, data)
        self.assertEqual(self.carbon_count(), 0)

    def test_overlap_inside_request(self):
        for rows in (
            [period("10:00", "11:00"), period("10:30", "11:30")],
            [period("10:00", "11:00"), period("10:00", "11:00")],
            # Komşu olmayan sırada verilen, diğerlerini kapsayan dönem.
            [period("12:00", "13:00"), period("08:00", "09:00"), period("07:00", "14:00")],
        ):
            with self.subTest(rows=rows):
                self.request_api("POST", "carbon-intensity", 409, rows)
                self.assertEqual(self.carbon_count(), 0)

    def test_overlap_with_existing_rolls_back_whole_import(self):
        self.request_api("POST", "carbon-intensity", 201, period("10:00", "12:00"))
        for start, end in (("10:00", "12:00"), ("09:00", "10:30"), ("11:30", "13:00"),
                           ("10:30", "11:00"), ("09:00", "13:00")):
            with self.subTest(start=start, end=end):
                rows = [period("06:00", "07:00"), period(start, end), period("20:00", "21:00")]
                self.request_api("POST", "carbon-intensity", 409, rows)
                self.assertEqual(self.carbon_count(), 1)
        # Reddedilen istekteki geçerli dönem sonradan sorunsuz eklenebilir.
        self.request_api("POST", "carbon-intensity", 201, period("06:00", "07:00"))

    def test_station_cannot_import(self):
        self.request_api("POST", "carbon-intensity", 403, period("10:00", "11:00"), ROLE_STATION)
        self.assertEqual(self.carbon_count(), 0)


if __name__ == "__main__":
    unittest.main()
