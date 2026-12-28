"""İstasyon kesintisi simülatörü. python3 -m simulator.outage_simulator

Bir istasyon çevrimdışıyken planı değiştirir ve yeniden bağlandığında eski ya da
süresi dolmuş talimatları reddettiğini gösterir. Komut satırı bellek içi SQLite
kullanır; app.py ve config.py yüklenmediği için ortak veritabanına bağlanmaz.
"""

import secrets
import sys
from copy import deepcopy
from datetime import datetime, timedelta
from typing import NamedTuple

from flask import Flask
from werkzeug.security import generate_password_hash

from extensions import db, jwt
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, User, as_utc, utc_now
from routes.auth_routes import auth_bp
from routes.carbon_routes import carbon_bp
from routes.depot_routes import depot_bp
from routes.report_routes import report_bp
from routes.schedule_routes import schedule_bp
from routes.station_routes import station_bp
from routes.user_routes import user_bp
from routes.vehicle_routes import vehicle_bp

# app.py'deki varsayılan admin. app.py import edilirse ortak veritabanına bağlanır.
ADMIN_EMAIL = "admin@gridsync.local"
ADMIN_PASSWORD = "Admin123!"

DEPOT_KW = 20
STATION_KW = 11
DIRTY, CLEAN = 450, 120


class PlanDecision(NamedTuple):
    accepted: bool
    reason: str


class ScenarioError(RuntimeError):
    """API beklenen davranışı göstermedi."""


class SimulatedStation:
    """İstasyonun yerel belleği: kabul ettiği plan ve bağlantı durumu."""

    def __init__(self, station_id: str):
        self.station_id = station_id
        self.online = True
        self.active_plan: dict | None = None

    def apply_plan(self, plan_payload: dict, now: datetime) -> PlanDecision:
        """Gelen planı yalnızca geçerli ve yereldekinden yeniyse kabul eder."""
        if as_utc(datetime.fromisoformat(plan_payload["expires_at"])) <= as_utc(now):
            return PlanDecision(False, "expired")
        if self.active_plan is not None:
            current = self.active_plan["plan_version"]
            if plan_payload["plan_version"] < current:
                return PlanDecision(False, "stale_version")
            if plan_payload["plan_version"] == current:
                return PlanDecision(False, "already_current")
        self.active_plan = {
            "plan_version": plan_payload["plan_version"],
            "expires_at": plan_payload["expires_at"],
            "allocations": deepcopy(plan_payload["allocations"]),
        }
        return PlanDecision(True, "accepted")

    def can_follow_plan(self, now: datetime) -> bool:
        """Bağlantı olmasa da kabul edilen plan süresi dolana kadar uygulanabilir."""
        return self.active_plan is not None and (
            as_utc(datetime.fromisoformat(self.active_plan["expires_at"])) > as_utc(now)
        )


def _check(condition, message: str) -> None:
    # assert, python -O ile devre dışı kalır. Demo sessizce başarılı görünmesin.
    if not condition:
        raise ScenarioError(message)


class _Api:
    """Flask test istemcisi ile requests/httpx benzeri istemcilere ortak arayüz."""

    def __init__(self, client):
        self.client = client

    def call(self, method, path, expected, *, token=None, data=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if hasattr(self.client, "open"):
            response = self.client.open(path, method=method, json=data, headers=headers)
            body = response.get_json(silent=True)
        else:
            response = self.client.request(method, path, json=data, headers=headers)
            body = response.json()
        _check(response.status_code == expected,
               f"{method} {path}: beklenen {expected}, gelen {response.status_code} {body}")
        return body

    def login(self, email, password):
        return self.call("POST", "/api/auth/login", 200,
                         data={"email": email, "password": password})["access_token"]

    def register(self, email, role, **extra):
        password = secrets.token_urlsafe(16)
        self.call("POST", "/api/auth/register", 201, data={
            "email": email, "password": password, "full_name": email.split("@")[0],
            "role": role, **extra,
        })
        return self.login(email, password)


def _describe(allocations) -> str:
    return "; ".join(
        f"{slot['start'][11:16]}-{slot['end'][11:16]} UTC {slot['energy_kwh']:g} kWh"
        f" @ {slot['carbon_g_per_kwh']:g} g/kWh" for slot in allocations
    ) or "tahsis yok"


def _allocations(plan, station_id):
    return next(s["allocations"] for s in plan["stations"] if s["station_id"] == station_id)


def run_outage_scenario(client, *, admin_email=ADMIN_EMAIL, admin_password=ADMIN_PASSWORD,
                        on_step=None) -> dict:
    """Senaryoyu gerçek API çağrılarıyla yürütür. Sapma olursa ScenarioError verir.

    Kayıt oluşturur: boş ve izole bir veritabanına bağlı istemci verin.
    """
    api = _Api(client)
    steps = []

    def step(title, *details):
        steps.append({"title": title, "details": list(details)})
        if on_step:
            on_step(len(steps), title, details)

    # 1. Hazırlık
    base = utc_now().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)

    def hour(offset):
        return (base + timedelta(hours=offset)).isoformat()

    admin = api.login(admin_email, admin_password)
    api.call("PUT", "/api/depot", 200, token=admin, data={"max_power_kw": DEPOT_KW})
    for station_id in ("ST-01", "ST-02"):
        api.call("POST", "/api/stations", 201, token=admin, data={
            "id": station_id, "name": f"Demo {station_id}", "rated_power_kw": STATION_KW})
    manager = api.register("manager@demo.test", ROLE_FLEET_MANAGER)
    station_token = api.register("st01@demo.test", ROLE_STATION, station_id="ST-01")
    vehicles = {}
    for plate, station_id, kwh in (("V1", "ST-01", 10), ("V2", "ST-02", 15)):
        vehicles[plate] = api.call("POST", "/api/vehicles", 201, token=manager, data={
            "plate_number": plate, "station_id": station_id, "required_energy_kwh": kwh,
            "available_from": hour(0), "departure_time": hour(4)})["id"]
    api.call("POST", "/api/carbon-intensity", 201, token=manager, data={"periods": [
        {"start_time": hour(0), "end_time": hour(2), "carbon_g_per_kwh": DIRTY, "source": "demo"},
        {"start_time": hour(2), "end_time": hour(4), "carbon_g_per_kwh": CLEAN, "source": "demo"},
    ]})
    step("Hazırlık / Setup",
         f"Depo {DEPOT_KW} kW, ST-01 ve ST-02 {STATION_KW} kW",
         "V1 (ST-01) 10 kWh, V2 (ST-02) 15 kWh",
         f"Kirli dönem {hour(0)[11:16]}-{hour(2)[11:16]} UTC {DIRTY} g/kWh, "
         f"temiz dönem {hour(2)[11:16]}-{hour(4)[11:16]} UTC {CLEAN} g/kWh")

    def generate(version):
        plan = api.call("POST", "/api/schedules/generate", 201, token=manager,
                        data={"validity_minutes": 480})
        _check(plan["plan_version"] == version, f"v{version} beklenirken v{plan['plan_version']}")
        _check(plan["total_shortfall_kwh"] == 0, f"v{version} beklenmeyen enerji açığı")
        return plan

    def fetch():
        _check(station.online, "Çevrimdışı istasyon sunucuya ulaşamaz")
        return api.call("GET", "/api/schedules/ST-01", 200, token=station_token)

    # 2. v1
    v1 = generate(1)
    _check(v1["reserved_from_versions"] == [], "İlk plan rezervasyon içermemeli")
    step("v1 üretildi / v1 published", "ST-01: " + _describe(_allocations(v1, "ST-01")),
         "ST-02: " + _describe(_allocations(v1, "ST-02")))

    # 3. İstasyon v1'i alır
    station = SimulatedStation("ST-01")
    v1_copy = fetch()
    _check(v1_copy["acknowledged_at"], "Sunucu v1 onayını kaydetmedi")
    decision = station.apply_plan(v1_copy, utc_now())
    _check(decision.accepted, f"v1 kabul edilmedi: {decision.reason}")
    step("ST-01 v1'i aldı / v1 accepted", f"acknowledged_at = {v1_copy['acknowledged_at']}")

    # 4. Kesinti
    station.online = False
    api.call("PUT", "/api/stations/ST-01", 200, token=admin, data={"status": "OFFLINE"})
    _check(station.can_follow_plan(utc_now()), "Çevrimdışı istasyon geçerli planını kaybetti")
    step("ST-01 ÇEVRİMDIŞI / OFFLINE", "Kabul ettiği v1'i süresi dolana kadar uygulayabilir")

    # 5. Kesinti sırasında kalkış öne alınır
    api.call("PUT", f"/api/vehicles/{vehicles['V1']}", 200, token=manager,
             data={"departure_time": hour(3)})
    v2 = generate(2)
    _check(1 in v2["reserved_from_versions"], "v2, v1 kapasitesini ayırmadı")
    _check(station.active_plan["plan_version"] == 1, "Çevrimdışı istasyonun planı değişti")
    step("Kalkış öne alındı, v2 üretildi / departure moved, v2 published",
         f"V1 kalkışı {hour(4)[11:16]} -> {hour(3)[11:16]} UTC",
         f"reserved_from_versions = {v2['reserved_from_versions']} (v1 kapasitesi korunuyor)",
         "ST-01: " + _describe(_allocations(v2, "ST-01")),
         "ST-01 yerelde hâlâ v1'i uyguluyor")

    # 6. Yeniden bağlanma
    station.online = True
    api.call("PUT", "/api/stations/ST-01", 200, token=admin, data={"status": "ONLINE"})
    v2_copy = fetch()
    decision = station.apply_plan(v2_copy, utc_now())
    _check(decision.accepted and station.active_plan["plan_version"] == 2,
           f"v2 kabul edilmedi: {decision.reason}")
    step("ST-01 yeniden bağlandı / reconnected", "Güncel v2 alındı ve kabul edildi")

    # 7. Gecikmiş kopya
    stale = station.apply_plan(v1_copy, utc_now())
    _check(stale == PlanDecision(False, "stale_version") and station.active_plan["plan_version"] == 2,
           f"Gecikmiş v1 reddedilmedi: {stale}")
    step("Gecikmiş v1 REDDEDİLDİ / delayed v1 rejected",
         f"reason = {stale.reason}, aktif plan v{station.active_plan['plan_version']}")

    # 8. Süresi dolmuş kopya. Sürümü yeni olsa bile kabul edilmemeli.
    expired_copy = {**v2_copy, "plan_version": 3,
                    "expires_at": (utc_now() - timedelta(minutes=1)).isoformat()}
    expired = station.apply_plan(expired_copy, utc_now())
    _check(expired == PlanDecision(False, "expired") and station.active_plan["plan_version"] == 2,
           f"Süresi dolmuş v3 reddedilmedi: {expired}")
    step("Süresi dolmuş v3 kopyası REDDEDİLDİ / expired v3 rejected",
         f"reason = {expired.reason}, aktif plan v{station.active_plan['plan_version']}")

    # 9. v1 rezervasyonu kalkar
    v3 = generate(3)
    _check(v3["reserved_from_versions"] == [2], "v1 rezervasyonu serbest kalmadı")
    step("v3 üretildi, v1 rezervasyonu kalktı / v1 reservation released",
         f"reserved_from_versions = {v3['reserved_from_versions']} (artık onaylanan v2)")

    # 10. Canlı karbon raporu
    carbon = api.call("GET", "/api/reports/carbon", 200, token=manager)
    _check(carbon["plan_version"] == 3 and carbon["comparable"], f"Rapor geçersiz: {carbon}")
    step("Karbon raporu / carbon report (v3)",
         f"Hemen şarj  : {carbon['immediate']['emissions_kg_co2e']:.3f} kg CO2e",
         f"Akıllı şarj : {carbon['smart']['emissions_kg_co2e']:.3f} kg CO2e",
         f"Tasarruf    : {carbon['savings_kg_co2e']:.3f} kg CO2e")

    return {
        "steps": steps,
        "plans": {1: v1, 2: v2, 3: v3},
        "stale": stale,
        "expired": expired,
        "station": station,
        "carbon": carbon,
    }


def seed_default_admin() -> None:
    db.session.add(User(
        email=ADMIN_EMAIL, password_hash=generate_password_hash(ADMIN_PASSWORD),
        full_name="System Admin", role=ROLE_ADMIN,
    ))
    db.session.commit()


def create_isolated_app() -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.update(SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
                      JWT_SECRET_KEY=secrets.token_urlsafe(48))
    db.init_app(app)
    jwt.init_app(app)
    for blueprint in (auth_bp, user_bp, depot_bp, carbon_bp, station_bp, vehicle_bp,
                      schedule_bp, report_bp):
        app.register_blueprint(blueprint)
    with app.app_context():
        db.create_all()
        seed_default_admin()
    return app


def main() -> int:
    def show(number, title, details):
        print(f"\n[{number:>2}/10] {title}")
        for detail in details:
            print(f"        {detail}")

    print("GridSync EV - İstasyon Kesinti Simülasyonu / Station Outage Simulation")
    print("Bellek içi SQLite: ortak veritabanına bağlanılmaz.")
    app = create_isolated_app()
    try:
        run_outage_scenario(app.test_client(), on_step=show)
    except ScenarioError as error:
        print(f"\nBAŞARISIZ / FAILED: {error}", file=sys.stderr)
        return 1
    finally:
        with app.app_context():
            db.engine.dispose()
    print("\nBAŞARILI / PASSED: İstasyon güncel planı aldı, eski ve süresi dolmuş planları reddetti.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
