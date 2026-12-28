"""Karbon duyarlı şarj planı üretir, sürümler ve istasyon onaylarını kaydeder.

Tahsis hesabı veritabanından bağımsızdır (allocate). Yayımlama tek transaction'dır:
plan, istasyon planları ve rapor girdisi birlikte commit edilir veya hiç yazılmaz.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise

from werkzeug.exceptions import BadRequest, Conflict

from extensions import db
from models import (
    CarbonIntensity, CarbonReportInput, ChargingPlan, DepotConfig, Station, StationPlan,
    Vehicle, as_utc, utc_now,
)
from services.report_service import record_report_input

DEFAULT_VALIDITY_MINUTES = 60
MAX_VALIDITY_MINUTES = 1440

# Plan üretimini ve istasyon onaylarını sıraya koyan sabit kilit anahtarı.
PLAN_LOCK = 465_012
# Tahsisler 10^-6 kWh'ye aşağı yuvarlanır. 10/3 gibi değerler JSON'da tam yazılamaz
# ve yukarı yuvarlanırsa rapor servisi planı limit aşımı sayarak reddeder.
STEP = 1_000_000
# Enerji 3 ondalıkla saklanır. Bunun yarısından küçük kalan açık değil, yuvarlamadır.
ROUNDING_KWH = Fraction(1, 2000)


@dataclass(frozen=True)
class Request:
    vehicle_id: int
    station_id: str
    arrival: datetime
    departure: datetime
    kwh: Fraction


@dataclass(frozen=True)
class Reservation:
    station_id: str
    start: datetime
    end: datetime
    kw: Fraction


@dataclass
class Period:
    start: datetime
    end: datetime
    carbon: Decimal | None
    depot_left: Fraction
    station_left: dict[str, Fraction]
    allocations: dict[int, Fraction] = field(default_factory=dict)

    @property
    def hours(self) -> Fraction:
        return _hours(self.start, self.end)


def _hours(start: datetime, end: datetime) -> Fraction:
    return Fraction((end - start) // timedelta(microseconds=1), 3_600_000_000)


def _round_kwh(value: Fraction) -> Decimal:
    return Decimal(int(value * 1000 + Fraction(1, 2))) / 1000


def lock_plans() -> None:
    """Kilit commit veya rollback ile bırakılır. SQLite yazmaları zaten sıralar."""
    if db.session.get_bind().dialect.name == "postgresql":
        db.session.execute(db.select(db.func.pg_advisory_xact_lock(PLAN_LOCK)))


def build_periods(requests, reservations, carbon, depot_kw, station_kw) -> list[Period]:
    """Her varış, kalkış, karbon ve rezervasyon sınırında bölünmüş bitişik dönemler."""
    first = min(r.arrival for r in requests)
    last = max(r.departure for r in requests)
    points = {first, last}
    for start, end in (
        *((r.arrival, r.departure) for r in requests),
        *((r.start, r.end) for r in reservations),
        *((start, end) for start, end, _ in carbon),
    ):
        points.update(point for point in (start, end) if first < point < last)

    periods = []
    for start, end in pairwise(sorted(points)):
        hours = _hours(start, end)
        period = Period(
            start, end,
            next((g for s, e, g in carbon if s <= start and end <= e), None),
            depot_kw * hours,
            {station: kw * hours for station, kw in station_kw.items()},
        )
        for held in reservations:
            if held.start <= start and end <= held.end:
                period.depot_left -= held.kw * hours
                if held.station_id in period.station_left:
                    period.station_left[held.station_id] -= held.kw * hours
        periods.append(period)
    return periods


def allocate(requests, periods) -> dict[int, Fraction]:
    """Dönemleri doldurur ve araç başına karşılanamayan enerjiyi döndürür.

    Araç sırası: önce kalkan önce. Dönem sırası: düşük karbon önce, bilinmeyen en son.
    """
    greenest = sorted(periods, key=lambda p: (p.carbon is None, p.carbon or 0, p.start))
    remaining = {}
    for request in requests:
        left = request.kwh
        for period in greenest:
            if left <= 0:
                break
            if period.start < request.arrival or period.end > request.departure:
                continue
            limit = min(left, period.depot_left, period.station_left[request.station_id])
            # Limitler sonradan düşürüldüyse rezervasyon kapasiteyi aşabilir.
            amount = Fraction(int(max(limit, 0) * STEP), STEP)
            if amount:
                period.allocations[request.vehicle_id] = amount
                period.depot_left -= amount
                period.station_left[request.station_id] -= amount
                left -= amount
        remaining[request.vehicle_id] = left
    return remaining


def _load_requests(now: datetime) -> list[Request]:
    vehicles = db.session.scalars(
        db.select(Vehicle)
        .where(
            Vehicle.archived_at.is_(None),
            Vehicle.station_id.is_not(None),
            Vehicle.departure_time > now,
        )
        .order_by(Vehicle.departure_time, Vehicle.available_from, Vehicle.id)
    )
    # Geçmişe şarj planlanamaz. Hemen şarj karşılaştırması da aynı pencereyi kullanır.
    return [
        Request(v.id, v.station_id, max(as_utc(v.available_from), now),
                as_utc(v.departure_time), Fraction(v.required_energy_kwh))
        for v in vehicles
    ]


def _load_reservations(now: datetime) -> tuple[list[Reservation], list[int]]:
    """İstasyonların en son onayladığı ve süresi dolmamış tahsisler.

    Bağlantısı kopan istasyon bu planı süresi dolana kadar uygulayabilir. Yeni bir
    sürümü onayladığında en son onayı değişir ve eski rezervasyon kendiliğinden kalkar.
    """
    latest = (
        db.select(StationPlan.station_id, db.func.max(StationPlan.plan_version).label("version"))
        .where(StationPlan.acknowledged_at.is_not(None))
        .group_by(StationPlan.station_id)
        .subquery()
    )
    plans = db.session.scalars(
        db.select(StationPlan)
        .join(latest, db.and_(StationPlan.station_id == latest.c.station_id,
                              StationPlan.plan_version == latest.c.version))
        .where(StationPlan.expires_at > now)
    )
    reservations, versions = [], set()
    for plan in plans:
        for slot in plan.allocations:
            start = datetime.fromisoformat(slot["start"])
            end = datetime.fromisoformat(slot["end"])
            kw = Fraction(str(slot["energy_kwh"])) / _hours(start, end)
            # Süresi dolan talimat uygulanamaz, geçmiş kapasite de geri gelmez.
            start, end = max(start, now), min(end, as_utc(plan.expires_at))
            if start < end:
                reservations.append(Reservation(plan.station_id, start, end, kw))
                versions.add(plan.plan_version)
    return reservations, sorted(versions)


def _load_carbon(start: datetime, end: datetime) -> list[tuple]:
    rows = db.session.execute(
        db.select(CarbonIntensity.start_time, CarbonIntensity.end_time,
                  CarbonIntensity.carbon_g_per_kwh)
        .where(CarbonIntensity.start_time < end, CarbonIntensity.end_time > start)
        .order_by(CarbonIntensity.start_time)
    )
    return [(as_utc(s), as_utc(e), carbon) for s, e, carbon in rows]


def _stations_to_notify(now: datetime) -> set[str]:
    # Artık aracı olmayan istasyon da yeni sürümü görmeli. Yoksa eski planını
    # güncel sanır, onaylar ve başka istasyona verilen kapasiteyi kullanır.
    return set(db.session.scalars(
        db.select(StationPlan.station_id).where(StationPlan.expires_at > now).distinct()
    ))


def _next_version() -> int:
    # Rapor girdisi yayımlanmış bir sürümün numarası yeniden kullanılmamalı.
    return 1 + max(
        db.session.scalar(db.select(db.func.max(column))) or 0
        for column in (ChargingPlan.plan_version, CarbonReportInput.plan_version)
    )


def _snapshot(depot_kw, station_kw, requests, periods, remaining) -> dict:
    """examples/carbon_plan.json biçimindeki rapor girdisi."""
    def demand(request):
        left = remaining[request.vehicle_id]
        # Yalnızca yuvarlamadan kalan fark raporda sahte enerji açığı oluşturmasın.
        return float(request.kwh - left if left < ROUNDING_KWH else request.kwh)

    return {
        "depot_limit_kw": float(depot_kw),
        "station_limits_kw": {station: float(kw) for station, kw in station_kw.items()},
        "requests": [
            {
                "vehicle_id": r.vehicle_id,
                "station_id": r.station_id,
                "available_from": r.arrival.isoformat(),
                "departure_time": r.departure.isoformat(),
                "required_energy_kwh": demand(r),
            }
            for r in requests
        ],
        "periods": [
            {
                "start": p.start.isoformat(),
                "end": p.end.isoformat(),
                "carbon_g_per_kwh": None if p.carbon is None else float(p.carbon),
                "smart_kwh": {str(v): float(kwh) for v, kwh in p.allocations.items()},
            }
            for p in periods
        ],
    }


def _station_allocations(station_id, requests, periods) -> list[dict]:
    vehicles = [r.vehicle_id for r in requests if r.station_id == station_id]
    return [
        {
            "start": p.start.isoformat(),
            "end": p.end.isoformat(),
            "vehicle_id": vehicle,
            "energy_kwh": float(p.allocations[vehicle]),
            "power_kw": float(_round_kwh(p.allocations[vehicle] / p.hours)),
            "carbon_g_per_kwh": None if p.carbon is None else float(p.carbon),
        }
        for p in periods for vehicle in vehicles if vehicle in p.allocations
    ]


def generate_plan(
    validity_minutes: int = DEFAULT_VALIDITY_MINUTES, now: datetime | None = None
) -> tuple[ChargingPlan, list[StationPlan]]:
    """Yeni sürümü oturuma yazar. Commit çağırana aittir."""
    lock_plans()
    # Kilidi bekleyen istek, bekleme bittikten sonraki saati kullanmalı.
    now = utc_now() if now is None else as_utc(now)
    depot = db.session.get(DepotConfig, 1)
    if depot is None:
        raise Conflict("Depot power limit must be configured before generating a schedule")
    requests = _load_requests(now)
    if not requests:
        raise BadRequest("No active vehicle with a station and a future departure to schedule")

    planned = {r.station_id for r in requests}
    station_kw = {
        s.id: Fraction(s.rated_power_kw)
        for s in db.session.scalars(
            db.select(Station).where(Station.id.in_(planned)).order_by(Station.id)
        )
    }
    depot_kw = Fraction(depot.max_power_kw)
    reservations, reserved_versions = _load_reservations(now)
    carbon = _load_carbon(min(r.arrival for r in requests), max(r.departure for r in requests))
    periods = build_periods(requests, reservations, carbon, depot_kw, station_kw)
    remaining = allocate(requests, periods)
    shortfall = {
        r.vehicle_id: _round_kwh(remaining[r.vehicle_id])
        for r in requests if remaining[r.vehicle_id] >= ROUNDING_KWH
    }

    def totals(rows):
        missing = sum((shortfall.get(r.vehicle_id, Decimal()) for r in rows), Decimal())
        return _round_kwh(sum((r.kwh for r in rows), Fraction())) - missing, missing

    version = _next_version()
    scheduled, missing = totals(requests)
    plan = ChargingPlan(
        plan_version=version,
        depot_limit_kw=depot.max_power_kw,
        created_at=now,
        expires_at=now + timedelta(minutes=validity_minutes),
        total_scheduled_kwh=scheduled,
        total_shortfall_kwh=missing,
        shortfall_details={str(v): float(kwh) for v, kwh in shortfall.items()},
        reserved_from_versions=reserved_versions,
    )
    station_plans = []
    for station_id in sorted(planned | _stations_to_notify(now)):
        scheduled, missing = totals([r for r in requests if r.station_id == station_id])
        station_plans.append(StationPlan(
            plan_version=version,
            station_id=station_id,
            expires_at=plan.expires_at,
            allocations=_station_allocations(station_id, requests, periods),
            scheduled_kwh=scheduled,
            shortfall_kwh=missing,
        ))
    # İstasyon planlarının yabancı anahtarı için önce ana kaydı yaz.
    db.session.add(plan)
    db.session.flush()
    db.session.add_all(station_plans)
    record_report_input(version, _snapshot(depot_kw, station_kw, requests, periods, remaining))
    db.session.flush()
    return plan, station_plans


def latest_station_plan(station_id: str) -> StationPlan | None:
    return db.session.scalar(
        db.select(StationPlan)
        .where(StationPlan.station_id == station_id)
        .order_by(StationPlan.plan_version.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


def collect_station_plan(station_id: str, now: datetime | None = None) -> StationPlan | None:
    """İstasyonun güncel planını verir ve geçerliyse teslim alındığını işaretler."""
    plan = latest_station_plan(station_id)
    if plan is None or plan.acknowledged_at is not None:
        return plan
    # Aynı anda üretilen plan bu onayı görmezse kapasiteyi iki kez dağıtır.
    # Kilitten sonra yeniden oku: bu sırada daha yeni bir sürüm çıkmış olabilir.
    lock_plans()
    plan = latest_station_plan(station_id)
    now = now or utc_now()
    if plan.acknowledged_at is None and as_utc(plan.expires_at) > now:
        plan.acknowledged_at = now
    db.session.commit()
    return plan
