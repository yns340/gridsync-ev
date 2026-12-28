"""İstasyonun plan kabul kurallarını ve kesinti senaryosunu ortak veritabanı olmadan sınar."""

import contextlib
import io
import unittest
from datetime import datetime, timedelta, timezone

from extensions import db
from simulator.outage_simulator import (
    DEPOT_KW, ScenarioError, SimulatedStation, create_isolated_app, main, run_outage_scenario,
)

NOW = datetime(2026, 12, 25, 15, tzinfo=timezone.utc)


def payload(version, minutes=60):
    return {
        "plan_version": version,
        "station_id": "ST-01",
        "expires_at": (NOW + timedelta(minutes=minutes)).isoformat(),
        "allocations": [{"vehicle_id": version, "energy_kwh": 5}],
    }


class SimulatedStationTests(unittest.TestCase):
    def setUp(self):
        self.station = SimulatedStation("ST-01")

    def assert_rejected(self, plan, reason, now=NOW):
        before = self.station.active_plan
        self.assertEqual(self.station.apply_plan(plan, now), (False, reason))
        self.assertEqual(self.station.active_plan, before)

    def test_new_versions_are_accepted(self):
        for version in (1, 2, 5):
            self.assertEqual(self.station.apply_plan(payload(version), NOW), (True, "accepted"))
            self.assertEqual(self.station.active_plan["plan_version"], version)
        self.assertEqual(self.station.active_plan["allocations"], payload(5)["allocations"])

    def test_delayed_older_version_is_rejected(self):
        self.station.apply_plan(payload(2), NOW)
        self.assert_rejected(payload(1), "stale_version")

    def test_expired_plan_is_rejected(self):
        self.assert_rejected(payload(1, minutes=-1), "expired")
        self.assert_rejected(payload(1, minutes=0), "expired")
        self.station.apply_plan(payload(2), NOW)
        self.assert_rejected(payload(3, minutes=-1), "expired")
        self.assert_rejected(payload(1, minutes=-1), "expired")

    def test_same_version_is_idempotent(self):
        self.station.apply_plan(payload(2), NOW)
        self.assert_rejected(payload(2), "already_current")
        self.assert_rejected(payload(2), "already_current")

    def test_old_version_stays_rejected_after_active_plan_expires(self):
        self.station.apply_plan(payload(2, minutes=10), NOW)
        later = NOW + timedelta(minutes=30)
        self.assertTrue(self.station.can_follow_plan(NOW))
        self.assertFalse(self.station.can_follow_plan(later))
        self.assert_rejected(payload(1), "stale_version", later)

    def test_accepted_plan_is_a_copy(self):
        plan = payload(1)
        self.station.apply_plan(plan, NOW)
        plan["allocations"].clear()
        self.assertEqual(len(self.station.active_plan["allocations"]), 1)


class OutageScenarioTests(unittest.TestCase):
    def setUp(self):
        self.app = create_isolated_app()

        def dispose():
            with self.app.app_context():
                db.engine.dispose()

        self.addCleanup(dispose)

    def test_outage_end_to_end(self):
        result = run_outage_scenario(self.app.test_client())
        self.assertEqual(len(result["steps"]), 10)
        plans = result["plans"]
        self.assertEqual([plans[v]["reserved_from_versions"] for v in (1, 2, 3)], [[], [1], [2]])
        self.assertEqual(result["stale"], (False, "stale_version"))
        self.assertEqual(result["expired"], (False, "expired"))
        self.assertEqual(result["station"].active_plan["plan_version"], 2)
        self.assertTrue(result["carbon"]["comparable"])
        self.assertGreater(result["carbon"]["savings_kg_co2e"], 0)

    def test_offline_v1_and_new_v2_fit_depot_together(self):
        plans = run_outage_scenario(self.app.test_client())["plans"]

        def slots(plan, station_ids):
            return [
                (datetime.fromisoformat(a["start"]), datetime.fromisoformat(a["end"]), a["power_kw"])
                for s in plan["stations"] if s["station_id"] in station_ids for a in s["allocations"]
            ]

        # ST-01 hâlâ v1'i, ST-02 ise v2'yi uyguluyor.
        running = slots(plans[1], {"ST-01"}) + slots(plans[2], {"ST-02"})
        for moment, _, _ in running:
            total = sum(kw for start, end, kw in running if start <= moment < end)
            self.assertLessEqual(total, DEPOT_KW)

    def test_unexpected_response_fails_scenario(self):
        with self.assertRaises(ScenarioError):
            run_outage_scenario(self.app.test_client(), admin_password="wrong-password")

    def test_command_line_demo(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(), 0)
        self.assertIn("[10/10]", output.getvalue())
        self.assertIn("PASSED", output.getvalue())


if __name__ == "__main__":
    unittest.main()
