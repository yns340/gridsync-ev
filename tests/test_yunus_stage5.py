"""OpenAPI belgesini, Swagger sayfasını ve Postman koleksiyonunu veritabanı olmadan sınar."""

import json
import re
import unittest
from pathlib import Path

from flask import Flask

from routes.auth_routes import auth_bp
from routes.carbon_routes import carbon_bp
from routes.depot_routes import depot_bp
from routes.docs_routes import docs_bp
from routes.report_routes import report_bp
from routes.schedule_routes import schedule_bp
from routes.session_routes import session_bp
from routes.station_routes import station_bp
from routes.user_routes import user_bp
from routes.vehicle_routes import vehicle_bp

COLLECTION = Path(__file__).resolve().parents[1] / "postman" / "Yunus.postman_collection.json"

# Proje önerisinin 5. sayfasındaki tablo.
PROPOSAL = {
    1: ("POST", "/api/auth/register"), 2: ("POST", "/api/auth/login"),
    3: ("GET", "/api/users"), 4: ("GET", "/api/users/{id}"), 5: ("PUT", "/api/users/{id}"),
    6: ("POST", "/api/stations"), 7: ("GET", "/api/stations"), 8: ("PUT", "/api/stations/{id}"),
    9: ("POST", "/api/vehicles"), 10: ("GET", "/api/vehicles"),
    11: ("POST", "/api/carbon-intensity"), 12: ("POST", "/api/schedules/generate"),
    13: ("GET", "/api/schedules/{station_id}"), 14: ("POST", "/api/sessions/events"),
    15: ("GET", "/api/reports/carbon"), 16: ("GET", "/api/statistics"),
    17: ("GET", "/api/depot"), 18: ("PUT", "/api/depot"),
    19: ("PUT", "/api/vehicles/{id}"), 20: ("DELETE", "/api/vehicles/{id}"),
    21: ("GET", "/api/sessions"), 22: ("GET", "/api/sessions/{id}"),
    23: ("GET", "/api/schedules/history"),
}
YUNUS = (1, 2, 3, 4, 5, 11, 12, 13, 17, 18, 23)


def shape(path):
    """Parametre adından bağımsız yol: /api/users/{}"""
    return re.sub(r"\{\{?[^}]+\}?\}|<[^>]+>", "{}", path)


class DocumentationTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, static_folder=None)
        for blueprint in (auth_bp, user_bp, depot_bp, carbon_bp, schedule_bp, station_bp,
                          vehicle_bp, session_bp, report_bp, docs_bp):
            self.app.register_blueprint(blueprint)
        self.client = self.app.test_client()

    def spec(self):
        response = self.client.get("/api/openapi.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/json")
        return response.get_json()

    @staticmethod
    def operations(spec):
        return {(method.upper(), path): operation
                for path, item in spec["paths"].items() for method, operation in item.items()}

    def test_spec_contains_exactly_the_proposal_endpoints(self):
        spec = self.spec()
        self.assertEqual(spec["openapi"], "3.0.3")
        self.assertTrue(spec["info"]["title"] and spec["info"]["version"])
        operations = self.operations(spec)
        self.assertEqual(set(operations), set(PROPOSAL.values()))
        self.assertEqual(len(operations), 23)
        for number, key in PROPOSAL.items():
            self.assertTrue(operations[key]["summary"].startswith(f"#{number} "), key)

    def test_spec_matches_registered_routes(self):
        undocumented = {("GET", "/api/auth/me"), ("GET", "/api/openapi.json"), ("GET", "/api/docs")}
        routes = {(method, shape(rule.rule)) for rule in self.app.url_map.iter_rules()
                  for method in rule.methods - {"HEAD", "OPTIONS"}}
        documented = {(method, shape(path)) for method, path in self.operations(self.spec())}
        self.assertEqual(documented, routes - undocumented)

    def test_bearer_auth_protects_every_non_public_operation(self):
        spec = self.spec()
        scheme = spec["components"]["securitySchemes"]["BearerAuth"]
        self.assertEqual((scheme["type"], scheme["scheme"], scheme["bearerFormat"]),
                         ("http", "bearer", "JWT"))
        for key, operation in self.operations(spec).items():
            public = key in (PROPOSAL[1], PROPOSAL[2])
            self.assertEqual(operation["security"], [] if public else [{"BearerAuth": []}], key)

    def test_spec_references_and_parameters_are_complete(self):
        spec = self.spec()
        schemas = spec["components"]["schemas"]
        for name in re.findall(r'"#/components/schemas/([^"]+)"', json.dumps(spec)):
            self.assertIn(name, schemas)
        operations = self.operations(spec)
        ids = [operation["operationId"] for operation in operations.values()]
        self.assertEqual(len(ids), len(set(ids)))
        for (method, path), operation in operations.items():
            with self.subTest(method=method, path=path):
                in_path = {p["name"] for p in operation.get("parameters", ()) if p["in"] == "path"}
                self.assertEqual(in_path, set(re.findall(r"\{(\w+)\}", path)))
                self.assertEqual("requestBody" in operation, method in ("POST", "PUT"))
                self.assertTrue(any(code.startswith("2") for code in operation["responses"]))

    def test_swagger_page_is_public_html(self):
        response = self.client.get("/api/docs")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/html")
        page = response.get_data(as_text=True)
        self.assertIn("/api/openapi.json", page)
        self.assertIn("SwaggerUIBundle", page)


class PostmanCollectionTests(unittest.TestCase):
    def setUp(self):
        self.collection = json.loads(COLLECTION.read_text(encoding="utf-8"))
        self.requests = [item for folder in self.collection["item"] for item in folder["item"]]

    def test_collection_covers_all_yunus_endpoints_and_live_report(self):
        self.assertIn("v2.1.0", self.collection["info"]["schema"])
        covered = {
            (item["request"]["method"],
             shape(item["request"]["url"].removeprefix("{{baseUrl}}").partition("?")[0]))
            for item in self.requests
        }
        # Gerçek kimlikli yollar (users/2147483648, schedules/PM-01) aynı uca karşılık gelir.
        covered |= {(method, re.sub(r"^/api/schedules/PM-\d+$", "/api/schedules/{}", path))
                    for method, path in covered}
        for number in (*YUNUS, 15):
            method, path = PROPOSAL[number]
            self.assertIn((method, shape(path)), covered, number)

    def test_every_request_has_tests_and_errors_are_covered(self):
        statuses = set()
        for item in self.requests:
            script = "\n".join(line for event in item["event"] if event["listen"] == "test"
                               for line in event["script"]["exec"])
            self.assertIn("pm.test(", script, item["name"])
            statuses.update(re.findall(r"have\.status\((\d+)\)", script))
        self.assertLessEqual({"200", "201", "400", "401", "403", "404", "409"}, statuses)

    def test_collection_contains_no_saved_secrets(self):
        self.assertTrue(all(variable["value"] == "" for variable in self.collection["variable"]))
        self.assertNotIn("Admin123!", COLLECTION.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
