"""Tests for runnable YAML industrial mission templates (quadruped logistics & 500 kV power grid) and strict YAML loader."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if os.environ.get("GUMA_TEST_INSTALLED") != "1" and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from unitree_quadruped_mission import (
    InspectionMission,
    InspectionMissionSimulator,
    StrictYAMLError,
    export_nav2_follow_waypoints_yaml,
    export_nav2_keepout_yaml,
    load_mission_file,
    strict_yaml_loads,
    validate_mission,
)
from unitree_quadruped_mission.cli import main as cli_main


MISSIONS_DIR = REPO_ROOT / "missions"
LOGISTICS_YAML = MISSIONS_DIR / "quadruped_logistics_campus.yaml"
POWER_GRID_YAML = MISSIONS_DIR / "power_grid_substation_500kv.yaml"
OILFIELD_B2EX_YAML = MISSIONS_DIR / "oilfield_valve_station_b2ex.yaml"


class TestIndustrialYAMLTemplates(unittest.TestCase):
    def test_quadruped_logistics_campus_yaml_validates_simulates_and_exports_nav2(self) -> None:
        self.assertTrue(LOGISTICS_YAML.is_file(), f"Missing {LOGISTICS_YAML}")
        data = load_mission_file(LOGISTICS_YAML)
        self.assertEqual(data["mission_id"], "campus-b2-heavy-logistics-loop-01")
        self.assertEqual(data["robot_model"], "B2")
        self.assertEqual(data["site_hazard_class"], "general_industrial")
        self.assertGreaterEqual(data["payload_mass_kg"], 30.0)
        self.assertLessEqual(data["payload_mass_kg"], 40.0)

        mission = InspectionMission.from_dict(data)
        res = validate_mission(mission)
        self.assertTrue(res.passed, f"Unexpected violations: {res.violations}")
        self.assertEqual(len(res.violations), 0)
        self.assertGreater(res.total_distance_m, 100.0)
        self.assertGreater(res.estimated_end_battery_pct, res.min_return_battery_pct)

        # CLI validate-mission exit 0
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["validate-mission", str(LOGISTICS_YAML)])
        self.assertEqual(rc, 0)
        cli_out = json.loads(buf.getvalue())
        self.assertTrue(cli_out["passed"])
        self.assertEqual(cli_out["violation_count"], 0)

        # Nav2 FollowWaypoints + 3D Keepout export
        nav2_yaml = export_nav2_follow_waypoints_yaml(mission, frame_id="map")
        keepout_yaml = export_nav2_keepout_yaml(mission, frame_id="map")
        self.assertIn("poses:", nav2_yaml)
        self.assertIn("building_b_elevator_lobby_transfer", nav2_yaml)
        self.assertIn("forklift-main-aisle-exclusion", keepout_yaml)

        # Digital-twin simulator bootstrap + clean start/stop
        sim = InspectionMissionSimulator(mission, preset_name="logistics_campus", sim_speed=10.0)
        try:
            health = sim.get_health()
            self.assertEqual(health["mission_id"], "campus-b2-heavy-logistics-loop-01")
            self.assertEqual(health["robot_model"], "B2")
            sim.start()
            sim.cmd_start()
            state = sim.get_state()
            self.assertIn(state["mission_state"], {"TRANSIT", "INSPECTING", "COMPLETED"})
        finally:
            sim.stop()

    def test_power_grid_substation_500kv_yaml_validates_simulates_and_exports_nav2(self) -> None:
        self.assertTrue(POWER_GRID_YAML.is_file(), f"Missing {POWER_GRID_YAML}")
        data = load_mission_file(POWER_GRID_YAML)
        self.assertEqual(data["mission_id"], "substation-500kv-b2-thermal-pd-loop-01")
        self.assertEqual(data["robot_model"], "B2")
        self.assertEqual(data["site_hazard_class"], "substation_hv")
        self.assertEqual(len(data["geofences"]), 4)
        self.assertEqual(len(data["waypoints"]), 9)

        mission = InspectionMission.from_dict(data)
        res = validate_mission(mission)
        self.assertTrue(res.passed, f"Unexpected violations: {res.violations}")
        self.assertEqual(len(res.violations), 0)
        self.assertGreater(res.total_distance_m, 100.0)
        self.assertGreater(res.estimated_end_battery_pct, res.min_return_battery_pct)

        # CLI validate-mission + export-nav2 with --out and --keepout-out
        with tempfile.TemporaryDirectory() as tmp:
            out_nav2 = Path(tmp) / "grid_500kv_nav2.yaml"
            out_keepout = Path(tmp) / "grid_500kv_keepout.yaml"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main([
                    "export-nav2",
                    "--mission", str(POWER_GRID_YAML),
                    "--frame-id", "map",
                    "--out", str(out_nav2),
                    "--keepout-out", str(out_keepout),
                ])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["exported"])
            self.assertIn("transformer_01_bushing_ir", out_nav2.read_text(encoding="utf-8"))
            self.assertIn("500kv-main-transformer-bay-exclusion", out_keepout.read_text(encoding="utf-8"))

        # Digital-twin simulator bootstrap + clean start/stop
        sim = InspectionMissionSimulator(mission, preset_name="power_grid_500kv", sim_speed=10.0)
        try:
            health = sim.get_health()
            self.assertEqual(health["mission_id"], "substation-500kv-b2-thermal-pd-loop-01")
            sim.start()
            sim.cmd_start()
            report = sim.get_audit_report()
            self.assertEqual(report["site_hazard_class"], "substation_hv")
        finally:
            sim.stop()

    def test_oilfield_valve_station_b2ex_yaml_validates_simulates_and_exports_nav2(self) -> None:
        self.assertTrue(OILFIELD_B2EX_YAML.is_file(), f"Missing {OILFIELD_B2EX_YAML}")
        data = load_mission_file(OILFIELD_B2EX_YAML)
        self.assertEqual(data["mission_id"], "oilfield-valve-station-b2ex-loop-01")
        self.assertEqual(data["robot_model"], "B2-Ex")
        self.assertEqual(data["site_hazard_class"], "oilfield_zone1_explosive")
        self.assertLessEqual(data["payload_mass_kg"], 25.0)

        mission = InspectionMission.from_dict(data)
        val = validate_mission(mission)
        self.assertTrue(val.passed, f"Validation violations: {val.violations}")
        self.assertEqual(len(val.violations), 0)

        nav2_yaml = export_nav2_follow_waypoints_yaml(mission, frame_id="map")
        keepout_yaml = export_nav2_keepout_yaml(mission, frame_id="map")
        self.assertIn("valve_manifold_rack_01_gauge", nav2_yaml)
        self.assertIn("flare-knockout-drum-exclusion", keepout_yaml)

        with tempfile.TemporaryDirectory() as tmp:
            out_nav2 = Path(tmp) / "oilfield_b2ex_nav2.yaml"
            out_keepout = Path(tmp) / "oilfield_b2ex_keepout.yaml"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main([
                    "export-nav2",
                    "--mission", str(OILFIELD_B2EX_YAML),
                    "--frame-id", "map",
                    "--out", str(out_nav2),
                    "--keepout-out", str(out_keepout),
                ])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["exported"])
            self.assertIn("compressor_discharge_thermal_02", out_nav2.read_text(encoding="utf-8"))
            self.assertIn("flare-knockout-drum-exclusion", out_keepout.read_text(encoding="utf-8"))

        sim = InspectionMissionSimulator(mission, preset_name="oilfield_valve_station_b2ex", sim_speed=10.0)
        try:
            health = sim.get_health()
            self.assertEqual(health["mission_id"], "oilfield-valve-station-b2ex-loop-01")
            self.assertEqual(health["version"], "2.1.0")
            sim.start()
            sim.cmd_start()
            report = sim.get_audit_report()
            self.assertEqual(report["site_hazard_class"], "oilfield_zone1_explosive")
        finally:
            sim.stop()

    def test_strict_yaml_loader_rejects_tabs_duplicate_keys_nonfinite_and_deep_nesting(self) -> None:
        bad_samples = [
            "a: 1\n\tb: 2\n",
            "robot_model: B2\nrobot_model: B2-Ex\n",
            "payload_mass_kg: .nan\n",
            "payload_mass_kg: .inf\n",
            "payload_mass_kg: " + ("9" * 40) + "\n",
            "nested: " + ("[" * 70) + ("]" * 70) + "\n",
            "   \n# comment only\n",
        ]
        for sample in bad_samples:
            with self.assertRaises(StrictYAMLError, msg=f"Should reject: {sample!r}"):
                strict_yaml_loads(sample)

        # CLI returns exit code 2 on malformed YAML
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "broken.yaml"
            bad_path.write_text("robot_model: B2\nrobot_model: B2-Ex\n", encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["validate-mission", str(bad_path)])
            self.assertEqual(rc, 2)
            err = json.loads(buf.getvalue())
            self.assertEqual(err["error"], "input_error")


if __name__ == "__main__":
    unittest.main()
