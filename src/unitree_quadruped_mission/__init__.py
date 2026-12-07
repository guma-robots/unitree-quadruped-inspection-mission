"""Unitree industrial quadruped inspection mission planner, geofence guard, and replay auditor."""

from .geofence import GeofenceEvaluator, GeofenceHit, GeofenceZone, Point3D
from .inspection_schema import (
    InspectionAnomaly,
    InspectionReportSummary,
    ThermalPolicy,
    validate_inspection_report,
)
from .json_io import StrictJSONError, strict_json_dumps, strict_json_loads
from .planner import InspectionMission, MissionValidationResult, PolicyFinding, Waypoint, validate_mission
from .profiles import BUILTIN_PROFILES, RobotProfile, ValidationError, get_profile, resolve_profile
from .replay import ReplayAuditResult, ReplayFinding, replay_telemetry_lines

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "BUILTIN_PROFILES",
    "GeofenceEvaluator",
    "GeofenceHit",
    "GeofenceZone",
    "InspectionAnomaly",
    "InspectionMission",
    "InspectionReportSummary",
    "MissionValidationResult",
    "Point3D",
    "PolicyFinding",
    "ReplayAuditResult",
    "ReplayFinding",
    "RobotProfile",
    "StrictJSONError",
    "ThermalPolicy",
    "ValidationError",
    "Waypoint",
    "get_profile",
    "replay_telemetry_lines",
    "resolve_profile",
    "strict_json_dumps",
    "strict_json_loads",
    "validate_inspection_report",
    "validate_mission",
]
