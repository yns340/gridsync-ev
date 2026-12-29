"""Ana API sözleşmesi ve iki ayrı PostgreSQL rolüyle sıfırdan kurulum."""

import re
import unittest

from flask import Flask
from sqlalchemy import create_engine, text

from extensions import db
from operations import create_project_tables, register_operations
from routes.docs_routes import build_spec, docs_bp
from temporary_postgres import temporary_postgres


class OperationsTests(unittest.TestCase):
    def test_extra_contract_does_not_mutate_proposal(self):
        app = Flask(__name__)
        app.register_blueprint(docs_bp)
        register_operations(app)
        client = app.test_client()
        base = build_spec()
        spec = client.get("/api/openapi.json").get_json()
        self.assertEqual(sum(map(len, base["paths"].values())), 23)
        self.assertEqual(sum(map(len, spec["paths"].values())), 26)
        for number, method, path in (
            (24, "post", "/api/sessions/{id}/resolutions"),
            (25, "put", "/api/stations/{id}/applied-plan"),
            (26, "get", "/api/schedule-jobs/{id}"),
        ):
            operation = spec["paths"][path][method]
            self.assertTrue(operation["summary"].startswith(f"#{number} "))
            self.assertEqual(operation["security"], [{"BearerAuth": []}])
            self.assertEqual("requestBody" in operation, method != "get")
            rule = next(rule for rule in app.url_map.iter_rules()
                        if re.sub("<[^>]+>", "{id}", rule.rule) == path)
            self.assertIn(method.upper(), rule.methods or set())
        publish = spec["paths"]["/api/schedules/generate"]["post"]
        self.assertLessEqual({"201", "202"}, set(publish["responses"]))
        self.assertEqual(spec, client.get("/api/openapi.json").get_json())
        self.assertEqual(base, build_spec())
        self.assertIn("schedule-worker", app.cli.commands)

    def test_role_ownership_and_foreign_keys_in_disposable_postgres(self):
        # İzole kümenin süper kullanıcısı yalnızca test için iki yerel rol açar.
        uri = self.enterContext(temporary_postgres())
        self.assertEqual(uri.host, "127.0.0.1")
        engine = create_engine(uri)
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            connection.execute(text("CREATE ROLE gridsync_kerem"))
            connection.execute(text("CREATE ROLE gridsync_yunus"))
            connection.execute(text("CREATE SCHEMA gridsync"))
            connection.execute(text("GRANT USAGE, CREATE ON SCHEMA gridsync TO gridsync_kerem, gridsync_yunus"))

        def bootstrap(role):
            app = Flask(__name__)
            app.config.update(SQLALCHEMY_DATABASE_URI=uri, SQLALCHEMY_ENGINE_OPTIONS={
                "execution_options": {"schema_translate_map": {None: "gridsync"}},
                "connect_args": {"options": "-c role=" + role},
            })
            db.init_app(app)
            with app.app_context():
                self.addCleanup(db.engine.dispose)
                self.assertEqual(create_project_tables(), role == "gridsync_yunus")

        bootstrap("gridsync_kerem")
        owners = text("SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'gridsync'")
        with engine.begin() as connection:
            self.assertEqual({name for name, owner in connection.execute(owners)}, {
                "stations", "vehicles", "sessions", "session_events", "carbon_report_inputs",
                "session_resolutions", "applied_plans", "schedule_jobs",
            })
            connection.execute(text("GRANT REFERENCES (id) ON gridsync.stations TO gridsync_yunus"))
        bootstrap("gridsync_yunus")
        bootstrap("gridsync_kerem")
        with engine.begin() as connection:
            tables = dict(connection.execute(owners).tuples().all())
            self.assertEqual({name for name, role in tables.items() if role == "gridsync_yunus"},
                             {"users", "depot_config", "carbon_intensities", "charging_plans", "station_plans"})
            self.assertEqual(set(tables), set(db.metadata.tables))
