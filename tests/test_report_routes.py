"""Karbon raporunun yetki, plan sürümü ve işlem sınırları."""

import json
import unittest
from pathlib import Path

from flask import Flask
from flask_jwt_extended import create_access_token

from extensions import db, jwt
from models import ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, CarbonReportInput
from routes.report_routes import report_bp
from services.report_service import record_report_input


class CarbonRouteTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(
            TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            JWT_SECRET_KEY="test-only-secret-for-carbon-report-api",
        )
        db.init_app(app)
        jwt.init_app(app)
        app.register_blueprint(report_bp)
        self.client = app.test_client()
        ctx = app.app_context()
        ctx.push()
        self.addCleanup(db.engine.dispose)
        self.addCleanup(ctx.pop)
        db.create_all()
        example = Path(__file__).resolve().parents[1] / "examples" / "carbon_plan.json"
        self.snapshot = json.loads(example.read_text(encoding="utf-8"))

    def report(self, query="", role: str | None = ROLE_FLEET_MANAGER, expected=200):
        headers = {}
        if role:
            token = create_access_token(identity="1", additional_claims={"role": role})
            headers["Authorization"] = "Bearer " + token
        response = self.client.get("/api/reports/carbon" + query, headers=headers)
        self.assertEqual(response.status_code, expected)
        body = response.get_json()
        if body is None:
            self.fail("Expected a JSON response")
        return body

    def test_no_default_data_and_access_control(self):
        self.report(role=None, expected=401)
        self.report(role=ROLE_STATION, expected=403)
        self.report(expected=404)
        for value in ("", "-1", "0", "1.5", "2147483648", "1&plan_version=2"):
            with self.subTest(value=value):
                self.report("?plan_version=" + value, expected=400)

    def test_latest_and_historical_results_are_isolated(self):
        self.assertTrue(record_report_input(2, self.snapshot))
        self.snapshot["periods"][1]["smart_kwh"]["1"] = 8
        self.assertTrue(record_report_input(1, self.snapshot))
        db.session.commit()
        latest = self.report(role=ROLE_ADMIN)
        self.assertEqual(latest["plan_version"], 2)
        self.assertEqual(latest["savings_kg_co2e"], 4)
        first = self.report("?plan_version=1")
        self.assertEqual(first["smart"]["shortfall_kwh"], 2)
        self.assertIsNone(first["savings_kg_co2e"])
        self.report("?plan_version=3", expected=404)

    def test_plan_retry_and_conflicting_republication(self):
        self.assertTrue(record_report_input(1, self.snapshot))
        db.session.commit()
        self.assertFalse(record_report_input(1, self.snapshot))
        self.snapshot["periods"][1]["carbon_g_per_kwh"] = 200
        with self.assertRaises(ValueError):
            record_report_input(1, self.snapshot)
        db.session.rollback()
        self.assertEqual(self.report()["savings_kg_co2e"], 4)

    def test_rollback_does_not_expose_unpublished_plan(self):
        record_report_input(1, self.snapshot)
        db.session.rollback()
        self.report(expected=404)

    def test_invalid_plan_is_not_reported_as_zero_emissions(self):
        with self.assertRaises(ValueError):
            record_report_input(1, {})
        db.session.add(CarbonReportInput(plan_version=2, snapshot={}))
        db.session.commit()
        self.report(expected=409)
