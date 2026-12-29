"""İstasyonun uyguladığını bildirdiği son sürümü, plan tesliminden ayrı tutar."""

from werkzeug.exceptions import Conflict, NotFound

from extensions import db
from models import as_utc, utc_now
from operation_models import AppliedPlan
from services.scheduler_service import latest_station_plan, lock_plans


def record_applied_plan(station_id: str, plan_version: int) -> AppliedPlan:
    # Yeni plan yayını ve teslimi ile aynı kilit. Yanıtı hazırlayan rota commit eder.
    lock_plans()
    plan = latest_station_plan(station_id)
    if plan is None:
        raise NotFound("No charging plan is available for this station")
    if plan.plan_version != plan_version:
        raise Conflict("Only the latest station plan can be applied")
    now = utc_now()
    if as_utc(plan.expires_at) <= now:
        raise Conflict("The station plan has expired")
    if plan.acknowledged_at is None:
        raise Conflict("The station must collect the plan before reporting it as applied")

    applied = db.session.get(AppliedPlan, station_id, populate_existing=True)
    if applied is None:
        applied = AppliedPlan(station_id=station_id)
        db.session.add(applied)
    elif applied.plan_version > plan_version:
        raise Conflict("A newer plan was already applied")
    elif applied.plan_version == plan_version:
        return applied

    applied.plan_version = plan_version
    applied.applied_at = now
    return applied
