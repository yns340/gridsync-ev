"""Raporların veri erişimi. Plan yayımlama işleminin commit'i çağırana aittir."""

from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite

from extensions import db
from models import CarbonReportInput, Session, SessionEvent
from services.carbon_report import compare_plans


def session_statistics(station_id: str | None = None) -> dict:
    # İki olay taşıyan bir oturumun tüketimini iki kez saymamak için
    # tekrarları ayrı topla. Tek SQL ifadesi tüm sayaçları aynı anda okur.
    retries = select(func.coalesce(func.sum(SessionEvent.retry_count), 0))
    if station_id is not None:
        retries = retries.join(Session, Session.id == SessionEvent.session_id).where(
            Session.station_id == station_id
        )
    energy = func.sum(Session.stop_meter_kwh - Session.start_meter_kwh).filter(
        Session.status == "CLOSED"
    )
    query = select(
        func.coalesce(energy, 0).label("total_kwh"),
        func.count().filter(Session.status == "ACTIVE").label("active_sessions"),
        func.count().filter(Session.status == "PENDING").label("pending_sessions"),
        func.count().filter(Session.status == "CLOSED").label("closed_sessions"),
        retries.correlate(None).scalar_subquery().label("retries"),
    )
    if station_id is not None:
        query = query.where(Session.station_id == station_id)
    result = dict(db.session.execute(query).mappings().one())
    result["total_kwh"] = float(result["total_kwh"])
    return result


def record_report_input(plan_version: int, snapshot: dict) -> bool:
    """Planla aynı işlemde çağrılır. İlk kayıtta True, aynı tekrarda False döner."""
    if type(plan_version) is not int or not 1 <= plan_version <= 2_147_483_647:
        raise ValueError("Invalid plan version")
    compare_plans(snapshot)  # Eksik veya olanaksız planı yayımlamadan önce doğrula.
    # İki işçi aynı sürümü yayımlarsa ilk kaydı koru. Önce SELECT yapmak yarışa açıktır.
    insert = sqlite.insert if db.session.get_bind().dialect.name == "sqlite" else postgresql.insert
    statement = (
        insert(CarbonReportInput)
        .values(plan_version=plan_version, snapshot=snapshot)
        .on_conflict_do_nothing(index_elements=[CarbonReportInput.plan_version])
        .returning(CarbonReportInput.plan_version)
    )
    if db.session.scalar(statement) is not None:
        return True
    existing = db.session.get_one(CarbonReportInput, plan_version)
    if existing.snapshot != snapshot:
        raise ValueError("Plan version already exists with different inputs")
    return False


def carbon_report(plan_version: int | None = None) -> dict | None:
    query = select(CarbonReportInput)
    if plan_version is not None:
        query = query.where(CarbonReportInput.plan_version == plan_version)
    plan = db.session.scalar(query.order_by(CarbonReportInput.plan_version.desc()).limit(1))
    if plan is None:
        return None
    return {"plan_version": plan.plan_version, **compare_plans(plan.snapshot)}
