"""Aynı depo, araç talepleri ve zaman aralıklarıyla iki şarj planını karşılaştırır."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from fractions import Fraction


@dataclass(frozen=True)
class Demand:
    vehicle: int
    station: str
    arrival: datetime
    departure: datetime
    kwh: Fraction


def _number(value) -> Fraction:
    if type(value) not in (int, float) or value < 0:
        raise ValueError("Expected a non-negative number")
    # Örneğin 20 dakikalık üç dilim yuvarlama nedeniyle açık üretmemeli.
    return Fraction(str(value))


def _instant(value) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Invalid timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timezone required")
    return parsed.astimezone(timezone.utc)


def _entries(value) -> list[dict]:
    if not isinstance(value, list) or not value or not all(isinstance(row, dict) for row in value):
        raise ValueError("Expected a non-empty list of records")
    return value


def _demands(snapshot: dict, stations: dict) -> list[Demand]:
    demands = []
    seen = set()
    for row in _entries(snapshot.get("requests")):
        vehicle = row.get("vehicle_id")
        station = row.get("station_id")
        if type(vehicle) is not int or vehicle <= 0 or vehicle in seen:
            raise ValueError("Invalid or duplicate vehicle")
        if not isinstance(station, str) or station not in stations:
            raise ValueError("Missing station limit")
        arrival = _instant(row.get("available_from"))
        departure = _instant(row.get("departure_time"))
        if arrival >= departure:
            raise ValueError("Invalid charging window")
        seen.add(vehicle)
        demands.append(Demand(vehicle, station, arrival, departure,
                              _number(row.get("required_energy_kwh"))))
    # İlk gelen önce şarj olur. Eşitlikte önce kalkış, sonra araç kimliği belirler.
    return sorted(demands, key=lambda d: (d.arrival, d.departure, d.vehicle))


class _Totals:
    def __init__(self, demands: list[Demand]):
        self.remaining = {str(d.vehicle): d.kwh for d in demands}
        self.energy = Fraction()
        self.emissions_g = Fraction()
        self.missing_intensity = False

    def add_period(self, energy: Fraction, intensity: Fraction | None) -> None:
        self.energy += energy
        if intensity is None:
            if energy:
                self.missing_intensity = True
        else:
            self.emissions_g += energy * intensity

    def summary(self) -> dict:
        return {
            "energy_kwh": float(self.energy),
            "emissions_kg_co2e": None if self.missing_intensity else float(self.emissions_g / 1000),
            "shortfall_kwh": float(sum(self.remaining.values())),
            "unmet_vehicle_kwh": {v: float(q) for v, q in self.remaining.items() if q > 0},
        }


def compare_plans(snapshot: dict) -> dict:
    """Hemen şarjı hesaplar ve yayımlanmış akıllı planı aynı limitlerle denetler."""
    if not isinstance(snapshot, dict):
        raise ValueError("Invalid plan")
    depot = _number(snapshot.get("depot_limit_kw"))
    limits = snapshot.get("station_limits_kw")
    if not isinstance(limits, dict) or not all(isinstance(k, str) and k for k in limits):
        raise ValueError("Invalid station limits")
    stations = {station: _number(kw) for station, kw in limits.items()}
    demands = _demands(snapshot, stations)
    immediate, smart = _Totals(demands), _Totals(demands)
    boundaries = set()
    previous_end = None

    for period in _entries(snapshot.get("periods")):
        start, end = _instant(period.get("start")), _instant(period.get("end"))
        if start >= end or (previous_end is not None and previous_end != start):
            raise ValueError("Periods must be ordered and contiguous")
        previous_end = end
        boundaries.update((start, end))
        hours = Fraction((end - start) // timedelta(microseconds=1), 3_600_000_000)
        intensity = period.get("carbon_g_per_kwh")
        if intensity is not None:
            intensity = _number(intensity)
        allocation = period.get("smart_kwh")
        if not isinstance(allocation, dict) or allocation.keys() - smart.remaining.keys():
            raise ValueError("Invalid allocation or unknown vehicle")

        for totals in (immediate, smart):
            capacity = depot * hours
            station_capacity = {s: kw * hours for s, kw in stations.items()}
            used = Fraction()
            for demand in demands:
                key = str(demand.vehicle)
                available = demand.arrival <= start and end <= demand.departure
                limit = min(totals.remaining[key], capacity - used, station_capacity[demand.station])
                if not available:
                    limit = Fraction()
                amount = limit if totals is immediate else _number(allocation.get(key, 0))
                if amount > limit:
                    raise ValueError("Allocation exceeds demand, time window or power limits")
                totals.remaining[key] -= amount
                station_capacity[demand.station] -= amount
                used += amount
            totals.add_period(used, intensity)

    if any(d.arrival not in boundaries or d.departure not in boundaries for d in demands):
        raise ValueError("Split periods at each arrival and departure")

    issues = []
    if any(immediate.remaining.values()) or any(smart.remaining.values()):
        issues.append("energy_shortfall")
    if immediate.missing_intensity or smart.missing_intensity:
        issues.append("missing_carbon_intensity")
    return {
        "immediate": immediate.summary(),
        "smart": smart.summary(),
        "comparable": not issues,
        "issues": issues,
        "savings_kg_co2e": None if issues else float((immediate.emissions_g - smart.emissions_g) / 1000),
    }
