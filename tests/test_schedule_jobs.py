"""#12'nin senkron sözleşmesi ve #26'nın kalıcı iş kuyruğu."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from flask_jwt_extended import create_access_token
from sqlalchemy import select

from extensions import db
from models import (
    ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_STATION, CarbonReportInput, ChargingPlan, DepotConfig,
    Station, StationPlan, Vehicle, utc_now,
)
from operation_models import ScheduleJob
from postman.operations import test_server as create_server
from services.schedule_jobs import RECOVERY_DELAY, claim_job, run_one_job
from services.scheduler_service import generate_plan
from temporary_postgres import temporary_postgres

GENERATE = "/api/schedules/generate"


class JobTests(unittest.TestCase):
    def setUp(self):
        self.setup_server("sqlite:///:memory:")

    def setup_server(self, uri):
        self.app = create_server(uri)
        self.app.testing = True
        self.client = self.app.test_client()
        self.key = str(uuid4())
        self.headers = {}
        with self.app.app_context():
            self.addCleanup(db.engine.dispose)
            db.create_all()
            for user, role in enumerate((ROLE_ADMIN, ROLE_FLEET_MANAGER, ROLE_FLEET_MANAGER, ROLE_STATION), 1):
                token = create_access_token(identity=str(user), additional_claims={"role": role})
                self.headers[user] = {"Authorization": "Bearer " + token}

    def seed(self):
        with self.app.app_context():
            now = utc_now()
            db.session.add(Station(id="S", name="Test", rated_power_kw=22))
            db.session.add(DepotConfig(id=1, max_power_kw=22))
            db.session.flush()
            db.session.add(Vehicle(plate_number="JOB1", station_id="S", required_energy_kwh=8,
                                   available_from=now, departure_time=now + timedelta(hours=2)))
            db.session.commit()

    def submit(self, user=2, minutes=60, key=None):
        return self.client.post(GENERATE, json={"validity_minutes": minutes}, headers={
            **self.headers.get(user, {}), "Prefer": "respond-async", "Idempotency-Key": key or self.key
        })

    def test_sync_default_and_async_publication(self):
        self.seed()
        sync = self.client.post(GENERATE, headers=self.headers[1])
        self.assertEqual(sync.status_code, 201)
        self.assertEqual(sync.get_json()["plan_version"], 1)
        response = self.submit()
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.headers["Preference-Applied"], "respond-async")
        path = response.headers["Location"]
        for _ in range(2):  # GET tek başına plan üretmez.
            pending = self.client.get(path, headers=self.headers[2])
            self.assertEqual(pending.get_json()["status"], "QUEUED")
            self.assertIn("Retry-After", pending.headers)
        with self.app.app_context():
            self.assertTrue(run_one_job())
            self.assertFalse(run_one_job())
            self.assertEqual(db.session.scalars(select(CarbonReportInput.plan_version).order_by(
                CarbonReportInput.plan_version)).all(), [1, 2])
        result = self.client.get(path, headers=self.headers[1]).get_json()
        self.assertEqual((result["status"], result["plan_version"]), ("SUCCEEDED", 2))
        self.assertIsNotNone(result["finished_at"])
        self.assertEqual(result, self.submit().get_json())

    def test_role_scope_validation_and_idempotency(self):
        self.assertEqual(self.submit(user=0).status_code, 401)
        self.assertEqual(self.submit(user=4).status_code, 403)
        self.assertEqual(self.submit(minutes=0).status_code, 400)
        self.assertEqual(self.submit(key="invalid").status_code, 400)
        initial = self.submit()
        path = initial.headers["Location"]
        self.assertEqual(self.submit().headers["Location"], path)
        self.assertEqual(self.submit(minutes=120).status_code, 409)
        for user, expected in ((0, 401), (1, 200), (2, 200), (3, 404), (4, 403)):
            response = self.client.get(path, headers=self.headers.get(user, {}))
            self.assertEqual(response.status_code, expected)
        self.assertNotEqual(self.submit(user=3).headers["Location"], path)
        with self.app.app_context():
            self.assertEqual(ScheduleJob.query.count(), 2)

    def test_failed_job_and_rollback_of_partial_output(self):
        path = self.submit().headers["Location"]
        with self.app.app_context():
            self.assertTrue(run_one_job())  # Depo henüz yapılandırılmadı.
        self.assertEqual(self.client.get(path, headers=self.headers[1]).get_json()["status"], "FAILED")
        self.seed()
        path = self.submit(key=str(uuid4())).headers["Location"]

        def fail_after_insert(**kwargs):
            generate_plan(**kwargs)
            raise RuntimeError("internal data must not leak")

        with self.app.app_context(), patch("services.schedule_jobs.generate_plan", fail_after_insert):
            with self.assertLogs(self.app.logger, level="ERROR"):
                self.assertTrue(run_one_job())
            for model in (StationPlan, ChargingPlan, CarbonReportInput):
                self.assertEqual(model.query.count(), 0)
        job = self.client.get(path, headers=self.headers[1]).get_json()
        self.assertEqual((job["status"], job["plan_version"], job["error"]),
                         ("FAILED", None, "Scheduling failed"))

    def test_reclaim_interrupted_job(self):
        self.seed()
        path = self.submit().headers["Location"]
        with self.app.app_context():
            job_id = claim_job()
            self.assertIsNotNone(job_id)
            self.assertFalse(run_one_job())
        self.assertEqual(self.client.get(path, headers=self.headers[1]).get_json()["status"], "RUNNING")
        with self.app.app_context():
            job = db.session.get_one(ScheduleJob, job_id)
            job.started_at = utc_now() - RECOVERY_DELAY - timedelta(seconds=1)
            db.session.commit()
            self.assertTrue(run_one_job())
            self.assertEqual(ChargingPlan.query.count(), 1)
        self.assertEqual(self.client.get(path, headers=self.headers[1]).get_json()["status"], "SUCCEEDED")

    def test_competing_publishers_and_workers_in_postgres(self):
        self.setup_server(self.enterContext(temporary_postgres()))
        self.seed()
        gate = Barrier(4, timeout=15)

        def publish(_):
            gate.wait()
            response = self.app.test_client().post(GENERATE, headers={
                **self.headers[1], "Prefer": "respond-async", "Idempotency-Key": self.key,
            })
            self.assertEqual(response.status_code, 202)
            return response.headers["Location"]

        def work(_):
            with self.app.app_context():
                gate.wait()
                return run_one_job()

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(len(set(pool.map(publish, range(4)))), 1)
            self.assertEqual(sum(pool.map(work, range(4))), 1)
        with self.app.app_context():
            self.assertEqual(ScheduleJob.query.one().status, "SUCCEEDED")
            self.assertEqual(ChargingPlan.query.count(), 1)
            self.assertEqual(CarbonReportInput.query.count(), 1)
