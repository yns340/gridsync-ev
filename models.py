from datetime import datetime, timezone

from extensions import db

ROLE_ADMIN = "admin"
ROLE_FLEET_MANAGER = "fleet_manager"
ROLE_STATION = "station"
ALLOWED_ROLES = (ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION)


def utc_now():
    return datetime.now(timezone.utc)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    station_id = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "email": self.email,
            "full_name": self.full_name,
            "role": self.role,
            "station_id": self.station_id,
            "created_at": as_utc(self.created_at).isoformat() if self.created_at else None,
        }


def as_utc(value):
    # SQLite, UTC olarak kaydettiğimiz zamanları saat dilimi olmadan döndürür.
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class Station(db.Model):
    __tablename__ = "stations"
    __table_args__ = (
        db.CheckConstraint("rated_power_kw > 0", name="ck_station_power"),
        db.CheckConstraint(
            "status IN ('ONLINE', 'OFFLINE', 'MAINTENANCE')", name="ck_station_status"
        ),
    )

    # JWT'deki station_id ile aynı kimlik.
    id = db.Column(db.String(50), primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    rated_power_kw = db.Column(db.Numeric(10, 3), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="ONLINE")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)


class Vehicle(db.Model):
    __tablename__ = "vehicles"
    __table_args__ = (
        db.CheckConstraint("required_energy_kwh >= 0", name="ck_vehicle_energy"),
        db.CheckConstraint("departure_time > available_from", name="ck_vehicle_window"),
    )

    id = db.Column(db.Integer, primary_key=True)
    plate_number = db.Column(db.String(20), unique=True, nullable=False)
    station_id = db.Column(db.ForeignKey("stations.id"), index=True)
    required_energy_kwh = db.Column(db.Numeric(10, 3), nullable=False)
    available_from = db.Column(db.DateTime(timezone=True), nullable=False)
    departure_time = db.Column(db.DateTime(timezone=True), nullable=False)
    archived_at = db.Column(db.DateTime(timezone=True))


class Session(db.Model):
    __tablename__ = "sessions"
    __table_args__ = (
        db.CheckConstraint(
            "started_at IS NOT NULL OR stopped_at IS NOT NULL", name="ck_session_reading"
        ),
        db.CheckConstraint(
            "(started_at IS NULL) = (start_meter_kwh IS NULL) AND "
            "(stopped_at IS NULL) = (stop_meter_kwh IS NULL)",
            name="ck_session_meter_times",
        ),
        db.CheckConstraint("stopped_at >= started_at", name="ck_session_time_order"),
        db.CheckConstraint("plan_version > 0", name="ck_session_plan_version"),
        db.CheckConstraint(
            "start_meter_kwh >= 0 AND stop_meter_kwh >= 0 AND "
            "stop_meter_kwh >= start_meter_kwh",
            name="ck_session_meter_order",
        ),
    )

    # İstasyon bu UUID'yi çevrimdışıyken üretir ve iki olayda da kullanır.
    id = db.Column(db.Uuid, primary_key=True)
    station_id = db.Column(db.ForeignKey("stations.id"), nullable=False, index=True)
    vehicle_id = db.Column(db.ForeignKey("vehicles.id"), nullable=False, index=True)
    plan_version = db.Column(db.Integer)
    started_at = db.Column(db.DateTime(timezone=True))
    stopped_at = db.Column(db.DateTime(timezone=True))
    start_meter_kwh = db.Column(db.Numeric(15, 3))
    stop_meter_kwh = db.Column(db.Numeric(15, 3))
    # STOP önce gelebilir. Durum, kaydedilmiş okumalardan türetilir.
    status = db.Column(
        db.String(10),
        db.Computed(
            "CASE WHEN started_at IS NULL THEN 'PENDING' "
            "WHEN stopped_at IS NULL THEN 'ACTIVE' ELSE 'CLOSED' END",
            persisted=True,
        ),
        nullable=False,
    )


class SessionEvent(db.Model):
    __tablename__ = "session_events"
    __table_args__ = (
        db.UniqueConstraint("session_id", "event_type", name="uq_session_event_type"),
        db.CheckConstraint("event_type IN ('START', 'STOP')", name="ck_event_type"),
        db.CheckConstraint("meter_kwh >= 0", name="ck_event_meter"),
        db.CheckConstraint("retry_count >= 0", name="ck_event_retries"),
    )

    id = db.Column(db.Integer, primary_key=True)
    # Bir olay yeniden gönderildiğinde istasyon aynı UUID'yi kullanır.
    event_id = db.Column(db.Uuid, unique=True, nullable=False)
    session_id = db.Column(db.ForeignKey("sessions.id"), nullable=False)
    event_type = db.Column(db.String(5), nullable=False)
    meter_kwh = db.Column(db.Numeric(15, 3), nullable=False)
    occurred_at = db.Column(db.DateTime(timezone=True), nullable=False)
    received_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    retry_count = db.Column(db.Integer, nullable=False, server_default="0")


class CarbonReportInput(db.Model):
    """Bir depo planının yayımlandığı andaki istekler, limitler ve zaman dilimleri."""

    __tablename__ = "carbon_report_inputs"
    __table_args__ = (db.CheckConstraint("plan_version > 0", name="ck_report_version"),)

    plan_version = db.Column(db.Integer, primary_key=True, autoincrement=False)
    snapshot = db.Column(db.JSON, nullable=False)
    recorded_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)


class DepotConfig(db.Model):
    """Tek deponun ortak güç limiti. Tabloda en fazla bir satır bulunur."""

    __tablename__ = "depot_config"
    __table_args__ = (
        db.CheckConstraint("id = 1", name="ck_depot_singleton"),
        db.CheckConstraint("max_power_kw > 0", name="ck_depot_power"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=False, default=1)
    max_power_kw = db.Column(db.Numeric(10, 3), nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)


class CarbonIntensity(db.Model):
    """Operatörün sağladığı, birbiriyle çakışmayan karbon yoğunluğu dönemleri."""

    __tablename__ = "carbon_intensities"
    __table_args__ = (
        db.CheckConstraint("end_time > start_time", name="ck_carbon_window"),
        db.CheckConstraint("carbon_g_per_kwh >= 0", name="ck_carbon_intensity"),
        db.UniqueConstraint("start_time", "end_time", name="uq_carbon_period"),
    )

    id = db.Column(db.Integer, primary_key=True)
    start_time = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    end_time = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    carbon_g_per_kwh = db.Column(db.Numeric(10, 3), nullable=False)
    source = db.Column(db.String(100))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)


class ChargingPlan(db.Model):
    """Bir depo planının sürümü, geçerlilik süresi ve toplamları."""

    __tablename__ = "charging_plans"
    __table_args__ = (
        db.CheckConstraint("plan_version > 0", name="ck_plan_version"),
        db.CheckConstraint("depot_limit_kw > 0", name="ck_plan_depot_limit"),
        db.CheckConstraint("expires_at > created_at", name="ck_plan_validity"),
    )

    plan_version = db.Column(db.Integer, primary_key=True, autoincrement=False)
    depot_limit_kw = db.Column(db.Numeric(10, 3), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    total_scheduled_kwh = db.Column(db.Numeric(12, 3), nullable=False)
    total_shortfall_kwh = db.Column(db.Numeric(12, 3), nullable=False)
    # {"<vehicle_id>": kWh}. Yalnızca talebi karşılanamayan araçlar.
    shortfall_details = db.Column(db.JSON, nullable=False)
    # Bu plan üretilirken kapasitesi ayrılan eski sürümler.
    reserved_from_versions = db.Column(db.JSON, nullable=False)


class StationPlan(db.Model):
    """Bir plan sürümünün tek istasyona düşen tahsisleri ve istasyonun onayı."""

    __tablename__ = "station_plans"
    __table_args__ = (
        db.UniqueConstraint("plan_version", "station_id", name="uq_station_plan_version"),
    )

    id = db.Column(db.Integer, primary_key=True)
    plan_version = db.Column(db.ForeignKey("charging_plans.plan_version"), nullable=False)
    station_id = db.Column(db.ForeignKey("stations.id"), nullable=False, index=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    # İstasyon planı kendi token'ıyla ilk çektiğinde dolar.
    acknowledged_at = db.Column(db.DateTime(timezone=True))
    allocations = db.Column(db.JSON, nullable=False)
    scheduled_kwh = db.Column(db.Numeric(12, 3), nullable=False)
    shortfall_kwh = db.Column(db.Numeric(12, 3), nullable=False)
