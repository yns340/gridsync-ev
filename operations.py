"""Ek operasyonların Flask'a kaydı ve paylaşılan şemanın ilk kurulumu."""

from threading import Event

from flask import Flask, request
from sqlalchemy import func, select

from extensions import db
from routes.applied_plan_routes import applied_plan_bp
from routes.operations_spec import extend_spec
from routes.resolution_routes import resolution_bp
from routes.schedule_job_routes import job_bp
from services.schedule_jobs import serve_jobs


def register_operations(app: Flask) -> None:
    for blueprint in (resolution_bp, applied_plan_bp, job_bp):
        app.register_blueprint(blueprint)

    @app.after_request
    def document_operations(response):
        # Yalnızca bu üç uç noktanın etkin olduğu uygulamada şemayı genişlet.
        if request.endpoint == "docs.openapi" and request.method == "GET" and response.status_code == 200:
            response.set_data(app.json.dumps(extend_spec(response.get_json())))
        return response

    @app.cli.command("schedule-worker")
    def schedule_worker():
        """Bekleyen planlama işlerini ayrı bir süreçte çalıştır."""
        serve_jobs(app, Event())


def create_project_tables() -> bool:
    """Rolün tablolarını hazırla. Kullanıcıları da bu rol kuruyorsa True döndür."""
    # Paylaşılan PostgreSQL'de eksik tabloları ilk açan kişiye devretme.
    # Yerel tek kullanıcılı kurulumda bütün tablolar birlikte oluşur.
    with db.engine.begin() as connection:
        tables = db.metadata.sorted_tables
        role = None
        if connection.dialect.name == "postgresql":
            role = connection.scalar(select(func.current_user()))
            if role in ("gridsync_kerem", "gridsync_yunus"):
                yunus = {"users", "depot_config", "carbon_intensities", "charging_plans", "station_plans"}
                tables = [table for table in tables
                          if (table.name in yunus) == (role == "gridsync_yunus")]
        db.metadata.create_all(bind=connection, tables=tables)
        return role != "gridsync_kerem"
