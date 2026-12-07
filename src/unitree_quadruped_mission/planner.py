"""Waypoint mission planning and deterministic safety-envelope validation."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

from .geofence import GeofenceEvaluator, GeofenceZone, Point3D
from .profiles import (
    RobotProfile,
    ValidationError,
    get_profile,
    require_coord_m,
    require_finite_float,
    require_str,
    resolve_profile,
)

VALID_SITE_HAZARD_CLASSES = {
    "general_industrial",
    "substation_hv",
    "oilfield_zone1_explosive",
    "fire_emergency",
}
VALID_TASK_TYPES = {"transit", "thermal_hotspot", "analog_gauge", "gas_sniff", "dock"}


@dataclass(frozen=True)
class Waypoint:
    """Single 3D inspection waypoint in bounded local site coordinates."""

    waypoint_id: str
    x_m: float
    y_m: float
    z_m: float = 0.0
    task_type: str = "transit"
    dwell_s: float = 0.0
    max_speed_mps: float | None = None
    step_height_m: float = 0.0

    def __post_init__(self) -> None:
        require_str(self.waypoint_id, "waypoint.waypoint_id")
        require_coord_m(self.x_m, "waypoint.x_m")
        require_coord_m(self.y_m, "waypoint.y_m")
        require_coord_m(self.z_m, "waypoint.z_m")
        if self.task_type not in VALID_TASK_TYPES:
            raise ValidationError(f"waypoint.task_type must be one of {sorted(VALID_TASK_TYPES)}")
        require_finite_float(self.dwell_s, "waypoint.dwell_s", min_value=0.0, max_value=3600.0)
        if self.max_speed_mps is not None:
            require_finite_float(
                self.max_speed_mps, "waypoint.max_speed_mps", min_value=0.0, max_value=50.0, strict_min=True
            )
        require_finite_float(self.step_height_m, "waypoint.step_height_m", min_value=0.0, max_value=5.0)

    @property
    def point(self) -> Point3D:
        return Point3D(self.x_m, self.y_m, self.z_m)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Waypoint":
        if not isinstance(data, dict):
            raise ValidationError("waypoint entry must be an object")
        return cls(
            waypoint_id=require_str(data.get("waypoint_id"), "waypoint.waypoint_id"),
            x_m=require_coord_m(data.get("x_m"), "waypoint.x_m"),
            y_m=require_coord_m(data.get("y_m"), "waypoint.y_m"),
            z_m=require_coord_m(data.get("z_m", 0.0), "waypoint.z_m"),
            task_type=require_str(data.get("task_type", "transit"), "waypoint.task_type"),
            dwell_s=require_finite_float(data.get("dwell_s", 0.0), "waypoint.dwell_s", min_value=0.0, max_value=3600.0),
            max_speed_mps=(
                require_finite_float(
                    data["max_speed_mps"],
                    "waypoint.max_speed_mps",
                    min_value=0.0,
                    max_value=50.0,
                    strict_min=True,
                )
                if "max_speed_mps" in data and data["max_speed_mps"] is not None
                else None
            ),
            step_height_m=require_finite_float(
                data.get("step_height_m", 0.0), "waypoint.step_height_m", min_value=0.0, max_value=5.0
            ),
        )


@dataclass(frozen=True)
class InspectionMission:
    """Complete quadruped inspection mission definition with explicit battery and payload."""

    mission_id: str
    robot_model: str
    site_hazard_class: str
    payload_mass_kg: float
    start_battery_pct: float
    waypoints: tuple[Waypoint, ...]
    geofences: tuple[GeofenceZone, ...] = ()

    def __post_init__(self) -> None:
        require_str(self.mission_id, "mission.mission_id")
        get_profile(self.robot_model)
        if self.site_hazard_class not in VALID_SITE_HAZARD_CLASSES:
            raise ValidationError(
                f"mission.site_hazard_class must be one of {sorted(VALID_SITE_HAZARD_CLASSES)}"
            )
        require_finite_float(self.payload_mass_kg, "mission.payload_mass_kg", min_value=0.0, max_value=200.0)
        require_finite_float(self.start_battery_pct, "mission.start_battery_pct", min_value=0.0, max_value=100.0)
        if len(self.waypoints) < 2:
            raise ValidationError("mission requires at least 2 waypoints")
        seen_wp: set[str] = set()
        for wp in self.waypoints:
            if wp.waypoint_id in seen_wp:
                raise ValidationError(f"duplicate waypoint_id '{wp.waypoint_id}'")
            seen_wp.add(wp.waypoint_id)
        GeofenceEvaluator(self.geofences)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "InspectionMission":
        if not isinstance(data, dict):
            raise ValidationError("mission payload must be a JSON object")
        if "payload_mass_kg" not in data or data["payload_mass_kg"] is None:
            raise ValidationError("mission.payload_mass_kg is required and cannot be omitted")
        if "start_battery_pct" not in data or data["start_battery_pct"] is None:
            raise ValidationError("mission.start_battery_pct is required and cannot be omitted")
        raw_wps = data.get("waypoints")
        if not isinstance(raw_wps, list):
            raise ValidationError("mission.waypoints must be a list")
        raw_zones = data.get("geofences", [])
        if not isinstance(raw_zones, list):
            raise ValidationError("mission.geofences must be a list")
        return cls(
            mission_id=require_str(data.get("mission_id"), "mission.mission_id"),
            robot_model=require_str(data.get("robot_model"), "mission.robot_model"),
            site_hazard_class=require_str(data.get("site_hazard_class"), "mission.site_hazard_class"),
            payload_mass_kg=require_finite_float(data["payload_mass_kg"], "mission.payload_mass_kg"),
            start_battery_pct=require_finite_float(data["start_battery_pct"], "mission.start_battery_pct"),
            waypoints=tuple(Waypoint.from_dict(item) for item in raw_wps),
            geofences=tuple(GeofenceZone.from_dict(item) for item in raw_zones),
        )


@dataclass(frozen=True)
class PolicyFinding:
    """Single deterministic mission validation finding."""

    code: str
    severity: str
    subject: str
    message: str


@dataclass(frozen=True)
class MissionValidationResult:
    """Structured result of offline mission validation."""

    mission_id: str
    robot_model: str
    site_hazard_class: str
    passed: bool
    total_distance_m: float
    estimated_duration_min: float
    estimated_battery_burn_pct: float
    estimated_end_battery_pct: float
    min_return_battery_pct: float
    violations: tuple[PolicyFinding, ...]
    warnings: tuple[PolicyFinding, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mission_id": self.mission_id,
            "robot_model": self.robot_model,
            "site_hazard_class": self.site_hazard_class,
            "passed": self.passed,
            "total_distance_m": round(self.total_distance_m, 3),
            "estimated_duration_min": round(self.estimated_duration_min, 3),
            "estimated_battery_burn_pct": round(self.estimated_battery_burn_pct, 2),
            "estimated_end_battery_pct": round(self.estimated_end_battery_pct, 2),
            "min_return_battery_pct": round(self.min_return_battery_pct, 2),
            "violation_count": len(self.violations),
            "warning_count": len(self.warnings),
            "violations": [asdict(v) for v in self.violations],
            "warnings": [asdict(w) for w in self.warnings],
        }


def validate_mission(
    mission: InspectionMission,
    *,
    profile: RobotProfile | None = None,
) -> MissionValidationResult:
    """Validate an inspection mission against immutable model limits, dock return, geofences, and battery budget."""
    prof = resolve_profile(mission.robot_model, profile)
    evaluator = GeofenceEvaluator(mission.geofences)
    violations: list[PolicyFinding] = []
    warnings: list[PolicyFinding] = []

    # 1. Site hazard / model eligibility gates (fail-closed).
    if mission.site_hazard_class == "oilfield_zone1_explosive" and prof.ex_rating != "zone1_explosive":
        violations.append(
            PolicyFinding(
                code="EX_MODEL_ELIGIBILITY_REQUIRED",
                severity="error",
                subject=mission.robot_model,
                message=(
                    f"site_hazard_class 'oilfield_zone1_explosive' requires an Ex-eligible model "
                    f"(ex_rating='zone1_explosive', e.g. B2-Ex); '{prof.model}' has '{prof.ex_rating}'. "
                    f"Site verification of installed robot and payload ATEX/IECEx certification is also required."
                ),
            )
        )
    if mission.site_hazard_class == "fire_emergency" and not prof.heavy_duty:
        violations.append(
            PolicyFinding(
                code="HEAVY_DUTY_PLATFORM_REQUIRED",
                severity="error",
                subject=mission.robot_model,
                message=(
                    f"site_hazard_class 'fire_emergency' requires a heavy-duty industrial quadruped "
                    f"(e.g. B2 IP67 or B2-Ex IP66); '{prof.model}' ({prof.ingress_rating}) is not rated heavy_duty"
                ),
            )
        )

    # 2. Closed return-to-dock route requirement (endpoints must be docks at matching coordinates).
    start_wp = mission.waypoints[0]
    end_wp = mission.waypoints[-1]
    if start_wp.task_type != "dock":
        violations.append(
            PolicyFinding(
                code="START_DOCK_REQUIRED",
                severity="error",
                subject=start_wp.waypoint_id,
                message="mission must begin at a waypoint with task_type='dock'",
            )
        )
    if end_wp.task_type != "dock":
        violations.append(
            PolicyFinding(
                code="RETURN_DOCK_REQUIRED",
                severity="error",
                subject=end_wp.waypoint_id,
                message="mission must end at a waypoint with task_type='dock' so the return-to-dock leg is validated",
            )
        )
    dock_gap_m = math.hypot(
        math.hypot(end_wp.x_m - start_wp.x_m, end_wp.y_m - start_wp.y_m),
        end_wp.z_m - start_wp.z_m,
    )
    if start_wp.task_type == "dock" and end_wp.task_type == "dock" and dock_gap_m > 0.05:
        violations.append(
            PolicyFinding(
                code="RETURN_DOCK_LOOP_OPEN",
                severity="error",
                subject=f"{start_wp.waypoint_id}->{end_wp.waypoint_id}",
                message=(
                    f"return dock '{end_wp.waypoint_id}' is {dock_gap_m:.3f} m from start dock "
                    f"'{start_wp.waypoint_id}' (loop closure requires <= 0.05 m)"
                ),
            )
        )

    # 3. Payload ceiling check.
    if mission.payload_mass_kg > prof.max_payload_kg:
        violations.append(
            PolicyFinding(
                code="PAYLOAD_LIMIT_EXCEEDED",
                severity="error",
                subject="payload_mass_kg",
                message=(
                    f"payload_mass_kg {mission.payload_mass_kg:.2f} kg exceeds {prof.model} "
                    f"limit {prof.max_payload_kg:.2f} kg"
                ),
            )
        )

    # 4. Waypoint-level checks (geofences, step height, speed cap).
    total_dwell_s = 0.0
    for wp in mission.waypoints:
        total_dwell_s += wp.dwell_s
        if wp.step_height_m > prof.max_step_height_m:
            violations.append(
                PolicyFinding(
                    code="STEP_HEIGHT_EXCEEDED",
                    severity="error",
                    subject=wp.waypoint_id,
                    message=(
                        f"waypoint '{wp.waypoint_id}' step_height_m {wp.step_height_m:.3f} m "
                        f"exceeds {prof.model} limit {prof.max_step_height_m:.3f} m"
                    ),
                )
            )
        if wp.max_speed_mps is not None and wp.max_speed_mps > prof.max_speed_mps:
            violations.append(
                PolicyFinding(
                    code="SPEED_LIMIT_EXCEEDED",
                    severity="error",
                    subject=wp.waypoint_id,
                    message=(
                        f"waypoint '{wp.waypoint_id}' max_speed_mps {wp.max_speed_mps:.2f} m/s "
                        f"exceeds {prof.model} limit {prof.max_speed_mps:.2f} m/s"
                    ),
                )
            )
        for hit in evaluator.check_point(wp.point, subject=f"waypoint:{wp.waypoint_id}"):
            if hit.kind == "exclusion":
                violations.append(
                    PolicyFinding(
                        code="GEOFENCE_EXCLUSION_BREACH",
                        severity="error",
                        subject=wp.waypoint_id,
                        message=hit.reason,
                    )
                )
            else:
                warnings.append(
                    PolicyFinding(
                        code="GEOFENCE_CAUTION_WAYPOINT",
                        severity="warning",
                        subject=wp.waypoint_id,
                        message=hit.reason,
                    )
                )

    # 5. Transit-leg checks (slope, geofence segment intersection, caution speed limit, transit time).
    total_distance_m = 0.0
    total_transit_s = 0.0
    for idx in range(len(mission.waypoints) - 1):
        w_from = mission.waypoints[idx]
        w_to = mission.waypoints[idx + 1]
        leg_label = f"{w_from.waypoint_id}->{w_to.waypoint_id}"
        dx = w_to.x_m - w_from.x_m
        dy = w_to.y_m - w_from.y_m
        dz = w_to.z_m - w_from.z_m
        horiz = math.hypot(dx, dy)
        dist_3d = math.hypot(horiz, dz)
        total_distance_m += dist_3d

        if horiz <= 1e-9 and abs(dz) > 1e-9:
            slope_deg = 90.0
        elif horiz <= 1e-9:
            slope_deg = 0.0
        else:
            slope_deg = math.degrees(math.atan2(abs(dz), horiz))

        if slope_deg > prof.max_slope_deg:
            violations.append(
                PolicyFinding(
                    code="SLOPE_LIMIT_EXCEEDED",
                    severity="error",
                    subject=leg_label,
                    message=(
                        f"leg '{leg_label}' slope {slope_deg:.2f} deg exceeds {prof.model} "
                        f"limit {prof.max_slope_deg:.2f} deg"
                    ),
                )
            )

        leg_speed = w_to.max_speed_mps if w_to.max_speed_mps is not None else prof.nominal_speed_mps
        effective_speed = min(leg_speed, prof.max_speed_mps)
        if dist_3d > 0.0:
            total_transit_s += dist_3d / effective_speed

        for hit in evaluator.check_segment(w_from.point, w_to.point, subject=leg_label):
            if hit.kind == "exclusion":
                violations.append(
                    PolicyFinding(
                        code="GEOFENCE_SEGMENT_BREACH",
                        severity="error",
                        subject=leg_label,
                        message=hit.reason,
                    )
                )
            else:
                warnings.append(
                    PolicyFinding(
                        code="GEOFENCE_CAUTION_SEGMENT",
                        severity="warning",
                        subject=leg_label,
                        message=hit.reason,
                    )
                )
                if hit.max_speed_mps is not None and leg_speed > hit.max_speed_mps:
                    violations.append(
                        PolicyFinding(
                            code="CAUTION_ZONE_SPEED_EXCEEDED",
                            severity="error",
                            subject=leg_label,
                            message=(
                                f"leg '{leg_label}' speed {leg_speed:.2f} m/s exceeds caution zone "
                                f"'{hit.zone_id}' limit {hit.max_speed_mps:.2f} m/s"
                            ),
                        )
                    )

    # 6. Endurance & return-to-dock battery reserve budget (verify derived quantities stay finite).
    estimated_duration_min = (total_transit_s + total_dwell_s) / 60.0
    payload_factor = 1.0 + 0.25 * (mission.payload_mass_kg / prof.max_payload_kg)
    estimated_burn_pct = (estimated_duration_min / prof.max_endurance_min) * 100.0 * payload_factor
    estimated_end_battery_pct = mission.start_battery_pct - estimated_burn_pct

    for name, val in (
        ("total_distance_m", total_distance_m),
        ("estimated_duration_min", estimated_duration_min),
        ("estimated_battery_burn_pct", estimated_burn_pct),
        ("estimated_end_battery_pct", estimated_end_battery_pct),
    ):
        if not math.isfinite(val):
            raise ValidationError(f"derived mission metric '{name}' overflowed finite bounds")

    if estimated_duration_min > prof.max_endurance_min:
        violations.append(
            PolicyFinding(
                code="ENDURANCE_LIMIT_EXCEEDED",
                severity="error",
                subject="mission_duration",
                message=(
                    f"estimated_duration_min {estimated_duration_min:.2f} min exceeds "
                    f"{prof.model} max_endurance_min {prof.max_endurance_min:.2f} min"
                ),
            )
        )
    if estimated_end_battery_pct < prof.min_return_battery_pct:
        violations.append(
            PolicyFinding(
                code="BATTERY_RESERVE_INSUFFICIENT",
                severity="error",
                subject="battery_reserve",
                message=(
                    f"estimated_end_battery_pct {estimated_end_battery_pct:.2f}% falls below "
                    f"{prof.model} min_return_battery_pct {prof.min_return_battery_pct:.2f}%"
                ),
            )
        )

    return MissionValidationResult(
        mission_id=mission.mission_id,
        robot_model=prof.model,
        site_hazard_class=mission.site_hazard_class,
        passed=len(violations) == 0,
        total_distance_m=total_distance_m,
        estimated_duration_min=estimated_duration_min,
        estimated_battery_burn_pct=estimated_burn_pct,
        estimated_end_battery_pct=estimated_end_battery_pct,
        min_return_battery_pct=prof.min_return_battery_pct,
        violations=tuple(violations),
        warnings=tuple(warnings),
    )
