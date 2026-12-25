"""Karbon karşılaştırmasını yalnızca yayımlanan planın verileriyle sınar."""

import unittest
from copy import deepcopy
from typing import Any

from services.carbon_report import compare_plans


class CarbonReportTests(unittest.TestCase):
    def setUp(self):
        self.plan: dict[str, Any] = {
            "depot_limit_kw": 10,
            "station_limits_kw": {"S1": 10},
            "requests": [{
                "vehicle_id": 1,
                "station_id": "S1",
                "available_from": "2026-12-25T10:00:00Z",
                "departure_time": "2026-12-25T12:00:00Z",
                "required_energy_kwh": 10,
            }],
            "periods": [
                {"start": "2026-12-25T10:00:00Z", "end": "2026-12-25T11:00:00Z",
                 "carbon_g_per_kwh": 500, "smart_kwh": {}},
                {"start": "2026-12-25T11:00:00Z", "end": "2026-12-25T12:00:00Z",
                 "carbon_g_per_kwh": 100, "smart_kwh": {"1": 10}},
            ],
        }

    def test_same_energy_shifted_to_cleaner_period(self):
        before = deepcopy(self.plan)
        result = compare_plans(self.plan)
        self.assertEqual(self.plan, before)
        self.assertTrue(result["comparable"])
        self.assertEqual(result["issues"], [])
        for name, emissions in (("immediate", 5), ("smart", 1)):
            self.assertEqual(result[name]["energy_kwh"], 10)
            self.assertEqual(result[name]["shortfall_kwh"], 0)
            self.assertEqual(result[name]["unmet_vehicle_kwh"], {})
            self.assertEqual(result[name]["emissions_kg_co2e"], emissions)
        self.assertEqual(result["savings_kg_co2e"], 4)

    def test_negative_savings_are_preserved(self):
        first, last = self.plan["periods"]
        first["carbon_g_per_kwh"], last["carbon_g_per_kwh"] = 100, 500
        result = compare_plans(self.plan)
        self.assertTrue(result["comparable"])
        self.assertEqual(result["savings_kg_co2e"], -4)

    def test_unserved_energy_is_not_a_saving(self):
        self.plan["periods"][1]["smart_kwh"] = {"1": 7.5}
        result = compare_plans(self.plan)
        self.assertEqual(result["immediate"]["shortfall_kwh"], 0)
        self.assertEqual(result["smart"]["unmet_vehicle_kwh"], {"1": 2.5})
        self.assertEqual(result["smart"]["shortfall_kwh"], 2.5)
        self.assertFalse(result["comparable"])
        self.assertIsNone(result["savings_kg_co2e"])
        self.assertTrue(result["issues"])

    def test_missing_intensity_on_either_used_period(self):
        for index in (0, 1):
            with self.subTest(index=index):
                plan = deepcopy(self.plan)
                plan["periods"][index]["carbon_g_per_kwh"] = None
                result = compare_plans(plan)
                self.assertFalse(result["comparable"])
                self.assertIsNone(result["savings_kg_co2e"])
                self.assertTrue(result["issues"])

    def test_shared_station_and_depot_limits_apply_to_both_plans(self):
        for station, depot_kw in (("S1", 20), ("S2", 10)):
            with self.subTest(second_station=station):
                plan = deepcopy(self.plan)
                plan["depot_limit_kw"] = depot_kw
                plan["station_limits_kw"][station] = 10
                second = dict(plan["requests"][0], vehicle_id=2, station_id=station)
                plan["requests"].append(second)
                first, last = plan["periods"]
                first["smart_kwh"] = {"2": 10}
                result = compare_plans(plan)
                # Ortak sınır nedeniyle iki araç aynı saatte 20 kWh alamaz.
                self.assertEqual(result["immediate"]["energy_kwh"], 20)
                self.assertEqual(result["immediate"]["emissions_kg_co2e"], 6)
                self.assertEqual(result["savings_kg_co2e"], 0)
                first["smart_kwh"]["1"] = 10
                last["smart_kwh"] = {}
                with self.assertRaises(ValueError):
                    compare_plans(plan)

    def test_half_hour_limits_energy_to_five_kwh(self):
        first, last = self.plan["periods"]
        first["end"] = last["start"] = "2026-12-25T10:30:00Z"
        self.plan["requests"][0]["departure_time"] = last["end"] = "2026-12-25T11:00:00Z"
        first["smart_kwh"], last["smart_kwh"] = {"1": 5}, {"1": 5}
        result = compare_plans(self.plan)
        self.assertEqual(result["immediate"]["emissions_kg_co2e"], 3)
        self.assertEqual(result["smart"]["emissions_kg_co2e"], 3)
        first["smart_kwh"], last["smart_kwh"] = {"1": 6}, {"1": 4}
        with self.assertRaises(ValueError):
            compare_plans(self.plan)

    def test_energy_above_request_even_with_spare_capacity(self):
        self.plan["periods"][0]["smart_kwh"] = {"1": 1}
        with self.assertRaises(ValueError):
            compare_plans(self.plan)

    def test_allocation_after_departure(self):
        self.plan["requests"][0]["departure_time"] = self.plan["periods"][0]["end"]
        with self.assertRaises(ValueError):
            compare_plans(self.plan)

    def test_immediate_plan_can_miss_an_early_departure(self):
        # İlk gelen 10 kWh alırsa ikinci araç, 11.00 kalkışını kaçırır.
        first, last = self.plan["periods"]
        first["end"] = last["start"] = "2026-12-25T10:30:00Z"
        second = dict(self.plan["requests"][0], vehicle_id=2,
                      available_from=last["start"], departure_time="2026-12-25T11:00:00Z",
                      required_energy_kwh=5)
        self.plan["requests"].append(second)
        first["smart_kwh"] = {"1": 5}
        self.plan["periods"].insert(1, dict(
            last, end=second["departure_time"], smart_kwh={"2": 5},
        ))
        last.update(start=second["departure_time"], smart_kwh={"1": 5})
        result = compare_plans(self.plan)
        self.assertEqual(result["immediate"]["unmet_vehicle_kwh"], {"2": 5})
        self.assertEqual(result["smart"]["shortfall_kwh"], 0)
        self.assertIsNone(result["savings_kg_co2e"])

    def test_gap_or_overlap_between_periods(self):
        for start in ("2026-12-25T10:55:00Z", "2026-12-25T11:05:00Z"):
            with self.subTest(start=start):
                self.plan["periods"][1]["start"] = start
                self.plan["periods"][1]["smart_kwh"] = {"1": 8}
                with self.assertRaises(ValueError):
                    compare_plans(self.plan)
