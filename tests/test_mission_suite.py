"""Offline, tempfile-free test suite for unitree-quadruped-inspection-mission."""

from __future__ import annotations

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if os.environ.get("GUMA_TEST_INSTALLED") != "1" and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import unitree_quadruped_mission.profiles as profiles_mod
from unitree_quadruped_mission import (
    BUILTIN_PROFILES,
    GeofenceEvaluator,
    GeofenceZone,
    InspectionMission,
    Point3D,
    StrictJSONError,
    ThermalPolicy,
    ValidationError,
    Waypoint,
    get_profile,
    replay_telemetry_lines,
    resolve_profile,
    strict_json_dumps,
    strict_json_loads,
    validate_inspection_report,
    validate_mission,
)
from unitree_quadruped_mission.cli import main as cli_main
from unitree_quadruped_mission.profiles import require_finite_float, require_int


def _base_valid_mission() -> InspectionMission:
    data = json.loads((REPO_ROOT / "examples" / "oilfield_b2_ex_mission.json").read_text(encoding="utf-8"))
    return InspectionMission.from_dict(data)


class TestProfilesAndStrictParsing(unittest.TestCase):
    def test_builtin_profiles_immutable_no_exposed_raw_dict_and_oem_conservative(self) -> None:
        self.assertEqual(set(BUILTIN_PROFILES.keys()), {"B2", "B2-Ex", "As2-W", "Go2-W"})
        self.assertFalse(hasattr(profiles_mod, "_BUILTIN_PROFILES_RAW"))
        b2ex = get_profile("B2-Ex")
        self.assertEqual(b2ex.ex_rating, "zone1_explosive")
        self.assertLessEqual(b2ex.max_speed_mps, 1.0)
        self.assertLessEqual(b2ex.max_slope_deg, 30.0)
        self.assertEqual(b2ex.ingress_rating, "IP66")
        self.assertLessEqual(get_profile("As2-W").max_payload_kg, 15.0)
        with self.assertRaises(TypeError):
            BUILTIN_PROFILES["B2"] = b2ex  # type: ignore[index]

    def test_custom_profile_can_only_tighten_and_cannot_spoof_model(self) -> None:
        b2ex = get_profile("B2-Ex")
        tighter = replace(b2ex, max_speed_mps=0.8, nominal_speed_mps=0.6, min_return_battery_pct=30.0)
        self.assertEqual(resolve_profile("B2-Ex", tighter).max_speed_mps, 0.8)

        with self.assertRaises(ValidationError):
            resolve_profile("B2", b2ex)
        with self.assertRaises(ValidationError):
            resolve_profile("As2-W", replace(get_profile("As2-W"), heavy_duty=True))
        with self.assertRaises(ValidationError):
            resolve_profile("B2-Ex", replace(b2ex, max_speed_mps=1.5))

    def test_strict_numeric_and_json_reject_bad_inputs_overflow_and_deep_nesting(self) -> None:
        for bad in (True, False, float("nan"), float("inf"), float("-inf"), 10**400, "1.5"):
            with self.assertRaises(ValidationError):
                require_finite_float(bad, "x")
        for bad_int in (True, False, 1.5, "10"):
            with self.assertRaises(ValidationError):
                require_int(bad_int, "ts")
        for bad_json in (
            '{"robot_model": "B2", "robot_model": "B2-Ex"}',
            '{"x": 1e309}',
            '{"x": ' + ("9" * 40) + "}",
            ("[" * 100) + ("]" * 100),
        ):
            with self.assertRaises(StrictJSONError):
                strict_json_loads(bad_json)
        with self.assertRaises(ValueError):
            strict_json_dumps({"x": float("inf")})


class TestGeofenceGeometry(unittest.TestCase):
    def setUp(self) -> None:
        self.flare_box = GeofenceZone(
            zone_id="flare-box",
            kind="exclusion",
            shape="polygon",
            hazard="flare",
            vertices=((10.0, 10.0), (20.0, 10.0), (20.0, 20.0), (10.0, 20.0)),
            z_min_m=0.0,
            z_max_m=5.0,
        )
        self.valve_circle = GeofenceZone(
            zone_id="valve-circle",
            kind="caution",
            shape="circle",
            hazard="pressure",
            center_x_m=30.0,
            center_y_m=30.0,
            radius_m=4.0,
            max_speed_mps=0.8,
            z_min_m=0.0,
            z_max_m=5.0,
        )

    def test_polygon_and_circle_z_boundary_symmetry(self) -> None:
        # Near-horizontal segment crossing inclusive z_max_m + 1e-9 must agree in BOTH directions.
        p_out = Point3D(5.0, 15.0, 5.0 + 1.2e-9)
        p_in = Point3D(25.0, 15.0, 5.0 + 0.5e-9)
        self.assertTrue(self.flare_box.contains_point(Point3D(15.0, 15.0, 5.0 + 0.5e-9)))
        self.assertTrue(self.flare_box.intersects_segment(p_out, p_in))
        self.assertTrue(self.flare_box.intersects_segment(p_in, p_out))

        c_out = Point3D(20.0, 30.0, 5.0 + 1.2e-9)
        c_in = Point3D(40.0, 30.0, 5.0 + 0.5e-9)
        self.assertTrue(self.valve_circle.intersects_segment(c_out, c_in))
        self.assertTrue(self.valve_circle.intersects_segment(c_in, c_out))

        # Short sub-epsilon segment touching unit circle near upper Z boundary must be symmetric.
        unit_c = GeofenceZone(
            zone_id="unit-c",
            kind="exclusion",
            shape="circle",
            center_x_m=0.0,
            center_y_m=0.0,
            radius_m=1.0,
            z_min_m=0.0,
            z_max_m=5.0,
        )
        s1 = Point3D(1.0 + 1.4e-9, 0.0, 5.0 + 1.2e-9)
        s2 = Point3D(1.0 + 0.8e-9, 0.0, 5.0 + 0.5e-9)
        self.assertEqual(unit_c.intersects_segment(s1, s2), unit_c.intersects_segment(s2, s1))
        self.assertTrue(unit_c.intersects_segment(s1, s2))

    def test_rejects_self_intersecting_repeated_and_foldback_polygons(self) -> None:
        with self.assertRaises(ValidationError):
            GeofenceZone(
                zone_id="bowtie",
                kind="exclusion",
                shape="polygon",
                vertices=((0.0, 0.0), (10.0, 10.0), (10.0, 0.0), (0.0, 10.0)),
            )
        with self.assertRaises(ValidationError):
            GeofenceZone(
                zone_id="repeated",
                kind="exclusion",
                shape="polygon",
                vertices=((0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 0.0)),
            )
        with self.assertRaises(ValidationError):
            GeofenceZone(
                zone_id="foldback",
                kind="exclusion",
                shape="polygon",
                vertices=((0.0, 0.0), (10.0, 0.0), (5.0, 0.0), (5.0, 10.0)),
            )

    def test_large_bounded_circle_crossing_no_overflow(self) -> None:
        zone = GeofenceZone(
            zone_id="large-circle",
            kind="exclusion",
            shape="circle",
            center_x_m=0.0,
            center_y_m=0.0,
            radius_m=10.0,
        )
        self.assertTrue(zone.intersects_segment(Point3D(-900_000.0, 0.0), Point3D(900_000.0, 0.0)))
        with self.assertRaises(ValidationError):
            Point3D(1e160, 0.0)

    def test_duplicate_geofence_ids_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            GeofenceEvaluator([self.flare_box, self.flare_box])


class TestMissionPlanner(unittest.TestCase):
    def test_example_b2_ex_oilfield_mission_passes(self) -> None:
        result = validate_mission(_base_valid_mission())
        self.assertTrue(result.passed, msg=result.to_dict())
        self.assertEqual(len(result.violations), 0)
        self.assertGreater(result.estimated_end_battery_pct, result.min_return_battery_pct)

    def test_missing_battery_payload_docks_or_open_dock_loop_rejected(self) -> None:
        raw = json.loads((REPO_ROOT / "examples" / "oilfield_b2_ex_mission.json").read_text(encoding="utf-8"))
        no_bat = dict(raw)
        no_bat.pop("start_battery_pct")
        with self.assertRaises(ValidationError):
            InspectionMission.from_dict(no_bat)

        no_payload = dict(raw)
        no_payload.pop("payload_mass_kg")
        with self.assertRaises(ValidationError):
            InspectionMission.from_dict(no_payload)

        mismatched_dock = InspectionMission(
            mission_id="open-dock-loop",
            robot_model="B2",
            site_hazard_class="general_industrial",
            payload_mass_kg=5.0,
            start_battery_pct=90.0,
            waypoints=(
                Waypoint("dock_a", 0.0, 0.0, task_type="dock"),
                Waypoint("dock_b", 10.0, 0.0, task_type="dock"),
            ),
        )
        res = validate_mission(mismatched_dock)
        self.assertFalse(res.passed)
        self.assertIn("RETURN_DOCK_LOOP_OPEN", {v.code for v in res.violations})

    def test_non_ex_robot_rejected_in_zone1_and_light_robot_rejected_in_fire(self) -> None:
        base = json.loads((REPO_ROOT / "examples" / "oilfield_b2_ex_mission.json").read_text(encoding="utf-8"))
        base["robot_model"] = "B2"
        result = validate_mission(InspectionMission.from_dict(base))
        self.assertFalse(result.passed)
        self.assertIn("EX_MODEL_ELIGIBILITY_REQUIRED", {v.code for v in result.violations})

        fire = InspectionMission(
            mission_id="fire-01",
            robot_model="Go2-W",
            site_hazard_class="fire_emergency",
            payload_mass_kg=4.0,
            start_battery_pct=90.0,
            waypoints=(
                Waypoint("d0", 0.0, 0.0, task_type="dock"),
                Waypoint("w1", 5.0, 0.0, task_type="thermal_hotspot"),
                Waypoint("d1", 0.0, 0.0, task_type="dock"),
            ),
        )
        res_fire = validate_mission(fire)
        self.assertFalse(res_fire.passed)
        self.assertIn("HEAVY_DUTY_PLATFORM_REQUIRED", {v.code for v in res_fire.violations})

    def test_segment_slicing_and_overlimit_checks(self) -> None:
        flare = GeofenceZone(
            zone_id="flare",
            kind="exclusion",
            shape="polygon",
            vertices=((10.0, 10.0), (20.0, 10.0), (20.0, 20.0), (10.0, 20.0)),
        )
        caution = GeofenceZone(
            zone_id="narrow-bay",
            kind="caution",
            shape="circle",
            center_x_m=5.0,
            center_y_m=15.0,
            radius_m=3.0,
            max_speed_mps=0.5,
        )
        mission = InspectionMission(
            mission_id="over-limit",
            robot_model="Go2-W",
            site_hazard_class="substation_hv",
            payload_mass_kg=10.0,
            start_battery_pct=26.0,
            waypoints=(
                Waypoint("start", 5.0, 15.0, 0.0, task_type="dock", dwell_s=180.0),
                Waypoint("mid", 25.0, 15.0, 15.0, task_type="analog_gauge", max_speed_mps=1.5, step_height_m=0.25),
                Waypoint("end", 5.0, 15.0, 0.0, task_type="dock"),
            ),
            geofences=(flare, caution),
        )
        result = validate_mission(mission)
        self.assertFalse(result.passed)
        codes = {v.code for v in result.violations}
        self.assertTrue(
            {
                "PAYLOAD_LIMIT_EXCEEDED",
                "STEP_HEIGHT_EXCEEDED",
                "SLOPE_LIMIT_EXCEEDED",
                "GEOFENCE_SEGMENT_BREACH",
                "CAUTION_ZONE_SPEED_EXCEEDED",
                "BATTERY_RESERVE_INSUFFICIENT",
            }.issubset(codes)
        )


class TestInspectionSchema(unittest.TestCase):
    def test_example_substation_report_valid_with_one_advisory(self) -> None:
        data = json.loads((REPO_ROOT / "examples" / "substation_as2w_report.json").read_text(encoding="utf-8"))
        summary = validate_inspection_report(data)
        self.assertTrue(summary.schema_valid)
        self.assertEqual(summary.advisory_count, 1)
        self.assertEqual(summary.critical_count, 0)
        self.assertEqual(summary.anomalies[0].code, "THERMAL_ADVISORY_DELTA")

    def test_zone1_report_without_gas_readings_fails_schema(self) -> None:
        report = {
            "report_id": "rpt-zone1-nogas",
            "mission_id": "m-zone1",
            "robot_model": "B2-Ex",
            "site_hazard_class": "oilfield_zone1_explosive",
            "generated_at_ms": 1770000100000,
            "thermal_captures": [
                {
                    "capture_id": "t-ok",
                    "waypoint_id": "wp1",
                    "timestamp_ms": 1770000050000,
                    "ambient_c": 22.0,
                    "min_temp_c": 24.0,
                    "max_temp_c": 35.0,
                }
            ],
        }
        summary = validate_inspection_report(report)
        self.assertFalse(summary.schema_valid)
        self.assertTrue(any("MISSING_MANDATORY_GAS_READINGS" in e for e in summary.schema_errors))
        with self.assertRaises(ValidationError):
            validate_inspection_report(report, require_gas_readings=False)

    def test_rejects_missing_gas_unit_mismatch_cross_dup_id_and_thermal_suppression(self) -> None:
        report = {
            "report_id": "rpt-hardening-01",
            "mission_id": "m-01",
            "robot_model": "B2-Ex",
            "generated_at_ms": 1770000100000,
            "thermal_captures": [
                {
                    "capture_id": "shared-id",
                    "waypoint_id": "wp1",
                    "timestamp_ms": 1770000050000,
                    "ambient_c": 22.0,
                    "min_temp_c": 30.0,
                    "max_temp_c": 150.0,
                    "critical_temp_c": 200.0,
                }
            ],
            "gauge_readings": [
                {
                    "capture_id": "g-bad-unit",
                    "waypoint_id": "wp1",
                    "timestamp_ms": 1770000050000,
                    "gauge_type": "sf6_mpa",
                    "unit": "psi",
                    "value": 0.55,
                    "min_limit": 0.50,
                    "max_limit": 0.65,
                    "confidence": 0.95,
                },
                {
                    "capture_id": "g-no-cal",
                    "waypoint_id": "wp1",
                    "timestamp_ms": 1770000050000,
                    "gauge_type": "sf6_mpa",
                    "unit": "MPa",
                    "value": 0.55,
                    "min_limit": 0.50,
                    "max_limit": 0.65,
                    "confidence": 0.95,
                },
            ],
            "gas_readings": [
                {
                    "capture_id": "shared-id",
                    "waypoint_id": "wp1",
                    "timestamp_ms": 1770000050000,
                    "ch4_lel_pct": 0.0,
                    "h2s_ppm": 0.0,
                    "co_ppm": 0.0,
                    "o2_pct": 20.9,
                },
                {
                    "capture_id": "gas-missing-channels",
                    "waypoint_id": "wp1",
                    "timestamp_ms": 1770000050000,
                },
            ],
        }
        summary = validate_inspection_report(report, thermal_policy=ThermalPolicy(20.0, 85.0))
        self.assertFalse(summary.schema_valid)
        joined_errors = "\n".join(summary.schema_errors)
        self.assertIn("THERMAL_THRESHOLD_WEAKENING_REJECTED", joined_errors)
        self.assertIn("invalid for gauge_type 'sf6_mpa'", joined_errors)
        self.assertIn("duplicate report capture_id 'shared-id'", joined_errors)
        self.assertIn("INCOMPLETE_GAS_CHANNEL", joined_errors)
        anomaly_codes = {a.code for a in summary.anomalies}
        self.assertIn("THERMAL_CRITICAL_HOTSPOT", anomaly_codes)
        self.assertIn("GAUGE_CALIBRATION_MISSING", anomaly_codes)


class TestReplayAuditor(unittest.TestCase):
    def setUp(self) -> None:
        self.mission = _base_valid_mission()

    def test_nominal_example_replay_passes_with_kinematic_checks(self) -> None:
        lines = (REPO_ROOT / "examples" / "oilfield_replay_nominal.jsonl").read_text(encoding="utf-8").splitlines()
        audit = replay_telemetry_lines(
            self.mission, lines, reference_now_ms=1770000135000, max_stale_ms=15000
        )
        self.assertTrue(audit.passed, msg=audit.to_dict())
        self.assertEqual(audit.accepted_frames, 6)
        self.assertEqual(audit.rejected_frames, 0)
        self.assertFalse(audit.trust_broken)

    def test_geofence_segment_and_h2s_abort_fault_trace_caught(self) -> None:
        lines = (REPO_ROOT / "examples" / "oilfield_replay_geofence_breach.jsonl").read_text(encoding="utf-8").splitlines()
        audit = replay_telemetry_lines(self.mission, lines)
        self.assertFalse(audit.passed)
        codes = {f.code for f in audit.findings}
        self.assertTrue(
            {
                "REPLAY_GEOFENCE_SEGMENT_BREACH",
                "REPLAY_GAS_ABORT_TRIGGERED",
                "UNSAFE_OPERATION_AFTER_SAFETY_ABORT",
            }.issubset(codes)
        )
        self.assertTrue(audit.safety_abort_latched)

    def test_post_abort_motion_zero_speed_drift_and_displacement_across_rejected_frame(self) -> None:
        # 1) abort frame with 0.4 m/s reported speed -> MOTION_WHILE_ABORTED
        # 2) abort frame with 0.4 m displacement at speed=0.0 -> REPLAY_UNEXPECTED_DISPLACEMENT
        abort_drift = [
            json.dumps(
                {
                    "timestamp_ms": 1000,
                    "x_m": 0.0,
                    "y_m": 0.0,
                    "speed_mps": 0.0,
                    "battery_pct": 90.0,
                    "mode": "docked",
                    "estop_active": False,
                    "gas_ch4_lel_pct": 0.0,
                    "gas_h2s_ppm": 0.0,
                    "gas_co_ppm": 0.0,
                    "gas_o2_pct": 20.9,
                    "max_thermal_c": 95.0,
                }
            ),
            json.dumps(
                {
                    "timestamp_ms": 2000,
                    "x_m": 0.4,
                    "y_m": 0.0,
                    "speed_mps": 0.0,
                    "battery_pct": 89.8,
                    "mode": "abort",
                    "estop_active": False,
                    "gas_ch4_lel_pct": 0.0,
                    "gas_h2s_ppm": 0.0,
                    "gas_co_ppm": 0.0,
                    "gas_o2_pct": 20.9,
                    "max_thermal_c": 40.0,
                }
            ),
            json.dumps(
                {
                    "timestamp_ms": 3000,
                    "x_m": 0.8,
                    "y_m": 0.0,
                    "speed_mps": 0.4,
                    "battery_pct": 89.6,
                    "mode": "abort",
                    "estop_active": False,
                    "gas_ch4_lel_pct": 0.0,
                    "gas_h2s_ppm": 0.0,
                    "gas_co_ppm": 0.0,
                    "gas_o2_pct": 20.9,
                    "max_thermal_c": 40.0,
                }
            ),
        ]
        audit_drift = replay_telemetry_lines(self.mission, abort_drift)
        self.assertFalse(audit_drift.passed)
        codes_drift = {f.code for f in audit_drift.findings}
        self.assertTrue(
            {"REPLAY_THERMAL_ABORT_TRIGGERED", "REPLAY_UNEXPECTED_DISPLACEMENT", "MOTION_WHILE_ABORTED"}.issubset(
                codes_drift
            )
        )

        # 3) Displacement spanning a rejected E-stop frame is caught immediately on the next accepted frame.
        span_rejected = [
            json.dumps(
                {
                    "timestamp_ms": 1000,
                    "x_m": 0.0,
                    "y_m": 0.0,
                    "speed_mps": 0.5,
                    "battery_pct": 90.0,
                    "mode": "executing",
                    "estop_active": False,
                    "gas_ch4_lel_pct": 0.0,
                    "gas_h2s_ppm": 0.0,
                    "gas_co_ppm": 0.0,
                    "gas_o2_pct": 20.9,
                }
            ),
            json.dumps(
                {
                    "timestamp_ms": 2000,
                    "x_m": "corrupt",
                    "y_m": 0.0,
                    "speed_mps": 0.0,
                    "battery_pct": 89.9,
                    "mode": "estop",
                    "estop_active": True,
                }
            ),
            json.dumps(
                {
                    "timestamp_ms": 2000,
                    "x_m": 1.2,
                    "y_m": 0.0,
                    "speed_mps": 0.0,
                    "battery_pct": 89.8,
                    "mode": "estop",
                    "estop_active": True,
                    "gas_ch4_lel_pct": 0.0,
                    "gas_h2s_ppm": 0.0,
                    "gas_co_ppm": 0.0,
                    "gas_o2_pct": 20.9,
                }
            ),
        ]
        audit_span = replay_telemetry_lines(self.mission, span_rejected)
        self.assertFalse(audit_span.passed)
        span_codes = {f.code for f in audit_span.findings}
        self.assertIn("REPLAY_IMPLIED_SPEED_EXCEEDED", span_codes)
        self.assertIn("REPLAY_UNEXPECTED_DISPLACEMENT", span_codes)

    def test_preflight_disabled_withholds_pass_and_oversized_timestamp_no_overflow(self) -> None:
        raw = json.loads((REPO_ROOT / "examples" / "oilfield_b2_ex_mission.json").read_text(encoding="utf-8"))
        raw["robot_model"] = "B2"
        bad_mission = InspectionMission.from_dict(raw)
        nominal_lines = (REPO_ROOT / "examples" / "oilfield_replay_nominal.jsonl").read_text(encoding="utf-8").splitlines()
        diag = replay_telemetry_lines(bad_mission, nominal_lines, enforce_mission_preflight=False)
        self.assertFalse(diag.mission_preflight_passed)
        self.assertFalse(diag.passed)

        with self.assertRaises(ValidationError):
            replay_telemetry_lines(self.mission, [], max_future_skew_ms=0)

        # Oversized timestamp (10^20 > MAX_EPOCH_MS) cleanly rejected without OverflowError.
        huge_ts = [
            json.dumps(
                {
                    "timestamp_ms": 10**20,
                    "x_m": 0.0,
                    "y_m": 0.0,
                    "speed_mps": 0.0,
                    "battery_pct": 90.0,
                    "mode": "docked",
                    "estop_active": False,
                    "gas_ch4_lel_pct": 0.0,
                    "gas_h2s_ppm": 0.0,
                    "gas_co_ppm": 0.0,
                    "gas_o2_pct": 20.9,
                }
            )
        ]
        audit_ts = replay_telemetry_lines(self.mission, huge_ts)
        self.assertFalse(audit_ts.passed)
        self.assertIn("INVALID_TELEMETRY_FIELD", {f.code for f in audit_ts.findings})


class TestCLIExitCodes(unittest.TestCase):
    def _run_cli(self, argv: list[str]) -> tuple[int, dict]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(argv)
        return rc, json.loads(buf.getvalue())

    def test_cli_quickstart_commands_all_match_contract(self) -> None:
        rc, out = self._run_cli(["profiles"])
        self.assertEqual(rc, 0)
        self.assertIn("B2-Ex", out["profiles"])

        rc, out = self._run_cli(["validate-mission", str(REPO_ROOT / "examples" / "oilfield_b2_ex_mission.json")])
        self.assertEqual(rc, 0)
        self.assertTrue(out["passed"])

        rc, out = self._run_cli(["validate-report", str(REPO_ROOT / "examples" / "substation_as2w_report.json")])
        self.assertEqual(rc, 0)
        self.assertTrue(out["schema_valid"])

        rc, out = self._run_cli(
            [
                "replay",
                str(REPO_ROOT / "examples" / "oilfield_b2_ex_mission.json"),
                str(REPO_ROOT / "examples" / "oilfield_replay_nominal.jsonl"),
                "--reference-now-ms",
                "1770000135000",
                "--max-stale-ms",
                "15000",
            ]
        )
        self.assertEqual(rc, 0)
        self.assertTrue(out["passed"])

        rc, out = self._run_cli(
            [
                "replay",
                str(REPO_ROOT / "examples" / "oilfield_b2_ex_mission.json"),
                str(REPO_ROOT / "examples" / "oilfield_replay_geofence_breach.jsonl"),
            ]
        )
        self.assertEqual(rc, 1)
        self.assertFalse(out["passed"])

    def test_cli_rejects_bad_json_and_oversized_int_and_deep_nesting_with_exit_2(self) -> None:
        rc, out = self._run_cli(["validate-mission", str(REPO_ROOT / "examples" / "does_not_exist.json")])
        self.assertEqual(rc, 2)
        self.assertEqual(out["error"], "input_error")

        for raw in (
            '{"x": NaN}',
            '{"x": 1e309}',
            '{"robot_model": "B2", "robot_model": "B2-Ex"}',
            '{"start_battery_pct": ' + ("9" * 40) + "}",
            ("[" * 100) + ("]" * 100),
        ):
            with mock.patch.object(Path, "read_text", return_value=raw):
                rc, out = self._run_cli(["validate-mission", "virtual_bad.json"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"], "input_error")


if __name__ == "__main__":
    unittest.main()
