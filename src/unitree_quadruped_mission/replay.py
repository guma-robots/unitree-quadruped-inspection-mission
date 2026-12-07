"""Fail-closed offline telemetry replay and safety-state auditor."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from .geofence import GeofenceEvaluator, Point3D
from .inspection_schema import (
    CH4_CRITICAL_LEL_PCT,
    CO_CRITICAL_PPM,
    DEFAULT_THERMAL_CRITICAL_TEMP_C,
    H2S_CRITICAL_PPM,
    O2_MAX_SAFE_PCT,
    O2_MIN_SAFE_PCT,
)
from .json_io import StrictJSONError, strict_json_loads
from .planner import InspectionMission, validate_mission
from .profiles import (
    RobotProfile,
    ValidationError,
    require_bool,
    require_coord_m,
    require_epoch_ms,
    require_finite_float,
    require_str,
    resolve_profile,
)

VALID_MODES = {"docked", "executing", "paused", "return_home", "abort", "estop"}
STOPPED_MODES = {"docked", "abort", "estop"}
STATIONARY_MODES = {"docked", "paused", "abort", "estop"}
HAZARDOUS_GAS_SITES = {"oilfield_zone1_explosive", "fire_emergency"}
STILL_SPEED_EPS_MPS = 0.05
CONTROLLED_RETURN_MAX_SPEED_MPS = 0.5
KINEMATIC_SPEED_TOLERANCE_MPS = 0.05


@dataclass(frozen=True)
class ReplayFinding:
    """Single deterministic telemetry replay audit finding."""

    line_no: int
    code: str
    severity: str
    message: str


@dataclass(frozen=True)
class ReplayAuditResult:
    """Aggregated result of deterministic offline telemetry replay."""

    mission_id: str
    robot_model: str
    passed: bool
    mission_preflight_passed: bool
    total_frames: int
    accepted_frames: int
    rejected_frames: int
    trust_broken: bool
    estop_latched: bool
    safety_abort_latched: bool
    last_timestamp_ms: int | None
    findings: tuple[ReplayFinding, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mission_id": self.mission_id,
            "robot_model": self.robot_model,
            "passed": self.passed,
            "mission_preflight_passed": self.mission_preflight_passed,
            "total_frames": self.total_frames,
            "accepted_frames": self.accepted_frames,
            "rejected_frames": self.rejected_frames,
            "trust_broken": self.trust_broken,
            "estop_latched": self.estop_latched,
            "safety_abort_latched": self.safety_abort_latched,
            "last_timestamp_ms": self.last_timestamp_ms,
            "finding_count": len(self.findings),
            "findings": [asdict(item) for item in self.findings],
        }


def replay_telemetry_lines(
    mission: InspectionMission,
    lines: Iterable[str],
    *,
    profile: RobotProfile | None = None,
    reference_now_ms: int | None = None,
    max_stale_ms: int | None = None,
    max_future_skew_ms: int | None = None,
    thermal_abort_c: float = DEFAULT_THERMAL_CRITICAL_TEMP_C,
    enforce_mission_preflight: bool = True,
) -> ReplayAuditResult:
    """Audit JSONL mission telemetry frames deterministically with fail-closed safety latching.

    Post-latch motion policy:
    - Once ``estop_latched`` is set, any speed > 0.05 m/s, non-stopped mode, or cleared estop_active is a violation.
    - Once ``trust_broken`` is set, any motion > 0.05 m/s or active mode outside {docked, abort, estop} is a violation.
    - Once ``safety_abort_latched`` is set (gas, thermal, or geofence breach without E-stop/broken trust),
      only stopped modes or controlled low-speed retreat (mode='return_home' with speed <= min(0.5 m/s, profile cap)
      and clear geofences) is permitted.
    """
    prof = resolve_profile(mission.robot_model, profile)
    if reference_now_ms is not None:
        require_epoch_ms(reference_now_ms, "reference_now_ms")
    if max_stale_ms is not None:
        require_epoch_ms(max_stale_ms, "max_stale_ms")
        if reference_now_ms is None:
            raise ValidationError("max_stale_ms requires explicit reference_now_ms for deterministic replay")
    if max_future_skew_ms is not None:
        require_epoch_ms(max_future_skew_ms, "max_future_skew_ms")
        if reference_now_ms is None:
            raise ValidationError("max_future_skew_ms requires explicit reference_now_ms for deterministic replay")
    effective_future_skew = 0 if max_future_skew_ms is None else max_future_skew_ms

    require_finite_float(
        thermal_abort_c,
        "thermal_abort_c",
        min_value=20.0,
        max_value=DEFAULT_THERMAL_CRITICAL_TEMP_C,
    )

    preflight = validate_mission(mission, profile=prof)
    evaluator = GeofenceEvaluator(mission.geofences)
    findings: list[ReplayFinding] = []
    gas_mandatory = mission.site_hazard_class in HAZARDOUS_GAS_SITES
    thermal_mandatory = mission.site_hazard_class == "fire_emergency"

    if not preflight.passed and enforce_mission_preflight:
        findings.append(
            ReplayFinding(
                line_no=0,
                code="MISSION_PREFLIGHT_FAILED",
                severity="error",
                message=f"mission '{mission.mission_id}' failed preflight with {len(preflight.violations)} violation(s)",
            )
        )

    total_frames = 0
    accepted_frames = 0
    rejected_frames = 0
    trust_broken = False
    estop_latched = False
    safety_abort_latched = False
    last_ts: int | None = None
    prev_point: Point3D | None = None
    prev_line_no: int | None = None
    prev_mode: str | None = None
    prev_speed_mps: float | None = None

    for line_no, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        total_frames += 1
        estop_latched_before = estop_latched
        trust_broken_before = trust_broken
        abort_latched_before = safety_abort_latched

        try:
            frame = strict_json_loads(stripped)
        except StrictJSONError as exc:
            rejected_frames += 1
            trust_broken = True
            findings.append(
                ReplayFinding(line_no, "MALFORMED_JSON_FRAME", "error", f"invalid JSON telemetry frame: {exc}")
            )
            continue

        if not isinstance(frame, dict):
            rejected_frames += 1
            trust_broken = True
            findings.append(
                ReplayFinding(line_no, "INVALID_FRAME_TYPE", "error", "telemetry frame must be a JSON object")
            )
            continue

        # Preserve any visible E-stop signal BEFORE field validation so corrupt coordinates cannot erase E-stop.
        raw_estop = frame.get("estop_active")
        raw_mode = frame.get("mode")
        if raw_estop is True or raw_mode == "estop":
            estop_latched = True
            safety_abort_latched = True

        try:
            ts_ms = require_epoch_ms(frame.get("timestamp_ms"), "timestamp_ms")
            x_m = require_coord_m(frame.get("x_m"), "x_m")
            y_m = require_coord_m(frame.get("y_m"), "y_m")
            z_m = require_coord_m(frame.get("z_m", 0.0), "z_m")
            speed_mps = require_finite_float(frame.get("speed_mps"), "speed_mps", min_value=0.0, max_value=50.0)
            battery_pct = require_finite_float(frame.get("battery_pct"), "battery_pct", min_value=0.0, max_value=100.0)
            mode = require_str(frame.get("mode"), "mode")
            if mode not in VALID_MODES:
                raise ValidationError(f"mode must be one of {sorted(VALID_MODES)}")
            estop_active = require_bool(frame.get("estop_active"), "estop_active")

            ch4_lel_pct = _parse_optional_gas(frame, "gas_ch4_lel_pct", gas_mandatory, 0.0, 100.0)
            h2s_ppm = _parse_optional_gas(frame, "gas_h2s_ppm", gas_mandatory, 0.0, 1000.0)
            co_ppm = _parse_optional_gas(frame, "gas_co_ppm", gas_mandatory, 0.0, 5000.0)
            o2_pct = _parse_optional_gas(frame, "gas_o2_pct", gas_mandatory, 0.0, 100.0)

            max_thermal_c: float | None = None
            if "max_thermal_c" in frame and frame["max_thermal_c"] is not None:
                max_thermal_c = require_finite_float(
                    frame["max_thermal_c"], "max_thermal_c", min_value=-60.0, max_value=1200.0
                )
            elif thermal_mandatory:
                raise ValidationError(
                    "MISSING_MANDATORY_THERMAL_CHANNEL: max_thermal_c is required for fire_emergency missions"
                )
        except ValidationError as exc:
            rejected_frames += 1
            trust_broken = True
            code = "MISSING_MANDATORY_GAS_CHANNEL" if "MISSING_MANDATORY_GAS_CHANNEL" in str(exc) else (
                "MISSING_MANDATORY_THERMAL_CHANNEL" if "MISSING_MANDATORY_THERMAL_CHANNEL" in str(exc) else "INVALID_TELEMETRY_FIELD"
            )
            findings.append(ReplayFinding(line_no, code, "error", str(exc)))
            continue

        if mode == "estop" and not estop_active:
            rejected_frames += 1
            trust_broken = True
            findings.append(
                ReplayFinding(
                    line_no,
                    "CONTRADICTORY_ESTOP_FRAME",
                    "error",
                    "contradictory telemetry: mode='estop' with estop_active=false",
                )
            )
            continue

        if last_ts is not None and ts_ms <= last_ts:
            rejected_frames += 1
            trust_broken = True
            findings.append(
                ReplayFinding(
                    line_no,
                    "NON_MONOTONIC_TIMESTAMP",
                    "error",
                    f"timestamp_ms {ts_ms} must be strictly greater than previous {last_ts}",
                )
            )
            continue

        if reference_now_ms is not None and ts_ms > reference_now_ms + effective_future_skew:
            rejected_frames += 1
            trust_broken = True
            findings.append(
                ReplayFinding(
                    line_no,
                    "FUTURE_TIMESTAMP",
                    "error",
                    f"timestamp_ms {ts_ms} exceeds reference_now_ms {reference_now_ms} + skew {effective_future_skew}",
                )
            )
            continue

        # Enforce documented post-latch motion policies on every accepted frame.
        if estop_latched and (speed_mps > STILL_SPEED_EPS_MPS or mode not in STOPPED_MODES or not estop_active):
            findings.append(
                ReplayFinding(
                    line_no,
                    "MOTION_OR_EXECUTION_DURING_ESTOP",
                    "error",
                    (
                        f"post-E-stop violation (mode='{mode}', speed_mps={speed_mps:.2f}, "
                        f"estop_active={estop_active})"
                    ),
                )
            )

        if trust_broken and (speed_mps > STILL_SPEED_EPS_MPS or mode not in STOPPED_MODES):
            findings.append(
                ReplayFinding(
                    line_no,
                    "UNSAFE_OPERATION_WITH_BROKEN_TRUST",
                    "error",
                    f"robot operated after telemetry trust was invalidated (mode='{mode}', speed_mps={speed_mps:.2f})",
                )
            )

        if safety_abort_latched and not estop_latched and not trust_broken:
            retreat_cap = min(CONTROLLED_RETURN_MAX_SPEED_MPS, prof.max_speed_mps)
            controlled_retreat = mode == "return_home" and speed_mps <= retreat_cap
            if mode not in STOPPED_MODES and not controlled_retreat:
                findings.append(
                    ReplayFinding(
                        line_no,
                        "UNSAFE_OPERATION_AFTER_SAFETY_ABORT",
                        "error",
                        (
                            f"post-abort violation (mode='{mode}', speed_mps={speed_mps:.2f}; "
                            f"only stopped modes or controlled return_home <= {retreat_cap:.2f} m/s permitted)"
                        ),
                    )
                )

        if mode == "docked" and speed_mps > STILL_SPEED_EPS_MPS:
            findings.append(
                ReplayFinding(
                    line_no,
                    "MOTION_WHILE_DOCKED",
                    "error",
                    f"non-zero speed {speed_mps:.2f} m/s reported while mode='docked'",
                )
            )
        if mode == "paused" and speed_mps > STILL_SPEED_EPS_MPS:
            findings.append(
                ReplayFinding(
                    line_no,
                    "MOTION_WHILE_PAUSED",
                    "error",
                    f"non-zero speed {speed_mps:.2f} m/s reported while mode='paused'",
                )
            )
        if mode == "abort" and speed_mps > STILL_SPEED_EPS_MPS:
            findings.append(
                ReplayFinding(
                    line_no,
                    "MOTION_WHILE_ABORTED",
                    "error",
                    f"non-zero speed {speed_mps:.2f} m/s reported while mode='abort'",
                )
            )

        if speed_mps > prof.max_speed_mps:
            findings.append(
                ReplayFinding(
                    line_no,
                    "TELEMETRY_SPEED_EXCEEDED",
                    "error",
                    f"speed_mps {speed_mps:.2f} exceeds {prof.model} limit {prof.max_speed_mps:.2f}",
                )
            )

        if mode == "executing" and battery_pct < prof.min_return_battery_pct:
            findings.append(
                ReplayFinding(
                    line_no,
                    "REPLAY_LOW_BATTERY_EXECUTION",
                    "error",
                    (
                        f"battery_pct {battery_pct:.1f}% < {prof.model} min_return_battery_pct "
                        f"{prof.min_return_battery_pct:.1f}% during execution"
                    ),
                )
            )

        curr_point = Point3D(x_m, y_m, z_m)
        for hit in evaluator.check_point(curr_point, subject=f"frame:{line_no}"):
            if hit.kind == "exclusion":
                safety_abort_latched = True
                findings.append(ReplayFinding(line_no, "REPLAY_GEOFENCE_BREACH", "error", hit.reason))
            elif hit.max_speed_mps is not None and speed_mps > hit.max_speed_mps:
                findings.append(
                    ReplayFinding(
                        line_no,
                        "REPLAY_CAUTION_SPEED_EXCEEDED",
                        "error",
                        f"frame:{line_no} speed {speed_mps:.2f} m/s exceeds caution zone '{hit.zone_id}' cap {hit.max_speed_mps:.2f} m/s",
                    )
                )

        if prev_point is not None and prev_line_no is not None and last_ts is not None:
            dt_s = (ts_ms - last_ts) / 1000.0
            step_dist = math.hypot(
                math.hypot(curr_point.x_m - prev_point.x_m, curr_point.y_m - prev_point.y_m),
                curr_point.z_m - prev_point.z_m,
            )
            implied_speed = step_dist / dt_s
            if not math.isfinite(implied_speed) or implied_speed > prof.max_speed_mps + KINEMATIC_SPEED_TOLERANCE_MPS:
                findings.append(
                    ReplayFinding(
                        line_no,
                        "REPLAY_IMPLIED_SPEED_EXCEEDED",
                        "error",
                        (
                            f"frames:{prev_line_no}->{line_no} implied speed {implied_speed:.2f} m/s "
                            f"({step_dist:.2f} m in {dt_s:.2f} s) exceeds {prof.model} cap {prof.max_speed_mps:.2f} m/s"
                        ),
                    )
                )
            if (
                estop_latched_before
                or trust_broken_before
                or (prev_mode in STATIONARY_MODES and mode in STATIONARY_MODES)
                or (
                    prev_speed_mps is not None
                    and prev_speed_mps <= STILL_SPEED_EPS_MPS
                    and speed_mps <= STILL_SPEED_EPS_MPS
                )
                or (abort_latched_before and mode in STATIONARY_MODES and prev_mode != "return_home")
            ) and implied_speed > STILL_SPEED_EPS_MPS:
                findings.append(
                    ReplayFinding(
                        line_no,
                        "REPLAY_UNEXPECTED_DISPLACEMENT",
                        "error",
                        (
                            f"frames:{prev_line_no}->{line_no} moved {step_dist:.2f} m ({implied_speed:.2f} m/s) "
                            f"while expected stationary (prev_mode='{prev_mode}', mode='{mode}')"
                        ),
                    )
                )
            elif abort_latched_before and not estop_latched_before and not trust_broken_before:
                retreat_cap = min(CONTROLLED_RETURN_MAX_SPEED_MPS, prof.max_speed_mps)
                if implied_speed > retreat_cap + KINEMATIC_SPEED_TOLERANCE_MPS:
                    findings.append(
                        ReplayFinding(
                            line_no,
                            "REPLAY_POST_ABORT_IMPLIED_SPEED_EXCEEDED",
                            "error",
                            (
                                f"frames:{prev_line_no}->{line_no} post-abort implied speed {implied_speed:.2f} m/s "
                                f"exceeds controlled retreat cap {retreat_cap:.2f} m/s"
                            ),
                        )
                    )

            for hit in evaluator.check_segment(
                prev_point, curr_point, subject=f"frames:{prev_line_no}->{line_no}"
            ):
                if hit.kind == "exclusion":
                    safety_abort_latched = True
                    findings.append(ReplayFinding(line_no, "REPLAY_GEOFENCE_SEGMENT_BREACH", "error", hit.reason))
                elif hit.max_speed_mps is not None and (
                    speed_mps > hit.max_speed_mps or implied_speed > hit.max_speed_mps + KINEMATIC_SPEED_TOLERANCE_MPS
                ):
                    findings.append(
                        ReplayFinding(
                            line_no,
                            "REPLAY_CAUTION_SPEED_EXCEEDED",
                            "error",
                            (
                                f"frames:{prev_line_no}->{line_no} speed (reported={speed_mps:.2f}, "
                                f"implied={implied_speed:.2f} m/s) exceeds caution zone '{hit.zone_id}' cap {hit.max_speed_mps:.2f} m/s"
                            ),
                        )
                    )

        gas_breach = (
            (ch4_lel_pct is not None and ch4_lel_pct >= CH4_CRITICAL_LEL_PCT)
            or (h2s_ppm is not None and h2s_ppm >= H2S_CRITICAL_PPM)
            or (co_ppm is not None and co_ppm >= CO_CRITICAL_PPM)
            or (o2_pct is not None and (o2_pct < O2_MIN_SAFE_PCT or o2_pct > O2_MAX_SAFE_PCT))
        )
        if gas_breach:
            safety_abort_latched = True
            findings.append(
                ReplayFinding(
                    line_no,
                    "REPLAY_GAS_ABORT_TRIGGERED",
                    "error",
                    (
                        f"critical gas envelope breached (CH4={ch4_lel_pct}%LEL, "
                        f"H2S={h2s_ppm}ppm, CO={co_ppm}ppm, O2={o2_pct}%)"
                    ),
                )
            )

        if max_thermal_c is not None and max_thermal_c >= thermal_abort_c:
            safety_abort_latched = True
            findings.append(
                ReplayFinding(
                    line_no,
                    "REPLAY_THERMAL_ABORT_TRIGGERED",
                    "error",
                    f"max_thermal_c {max_thermal_c:.1f}C >= thermal abort ceiling {thermal_abort_c:.1f}C",
                )
            )

        accepted_frames += 1
        last_ts = ts_ms
        prev_point = curr_point
        prev_line_no = line_no
        prev_mode = mode
        prev_speed_mps = speed_mps

    if total_frames == 0:
        findings.append(
            ReplayFinding(
                line_no=0,
                code="NO_TELEMETRY_FRAMES",
                severity="error",
                message="telemetry stream contains zero frames",
            )
        )
    elif reference_now_ms is not None and max_stale_ms is not None and last_ts is not None:
        age_ms = reference_now_ms - last_ts
        if age_ms > max_stale_ms:
            findings.append(
                ReplayFinding(
                    line_no=0,
                    code="TELEMETRY_STALE",
                    severity="error",
                    message=f"last telemetry frame age {age_ms} ms exceeds max_stale_ms {max_stale_ms} ms",
                )
            )

    # Diagnostic replay (enforce_mission_preflight=False) still withholds passed=True if preflight failed.
    passed = preflight.passed and len(findings) == 0 and accepted_frames > 0 and not trust_broken

    return ReplayAuditResult(
        mission_id=mission.mission_id,
        robot_model=prof.model,
        passed=passed,
        mission_preflight_passed=preflight.passed,
        total_frames=total_frames,
        accepted_frames=accepted_frames,
        rejected_frames=rejected_frames,
        trust_broken=trust_broken,
        estop_latched=estop_latched,
        safety_abort_latched=safety_abort_latched,
        last_timestamp_ms=last_ts,
        findings=tuple(findings),
    )


def _parse_optional_gas(
    frame: dict[str, Any], field: str, mandatory: bool, min_val: float, max_val: float
) -> float | None:
    if field not in frame or frame[field] is None:
        if mandatory:
            raise ValidationError(
                f"MISSING_MANDATORY_GAS_CHANNEL: {field} is required for hazardous-site telemetry replay"
            )
        return None
    return require_finite_float(frame[field], field, min_value=min_val, max_value=max_val)
