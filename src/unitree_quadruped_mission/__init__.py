"""Unitree industrial quadruped inspection mission planner, digital-twin simulator, Nav2 exporter, and replay auditor."""

from .geofence import GeofenceEvaluator, GeofenceHit, GeofenceZone, Point3D
from .inspection_schema import (
    InspectionAnomaly,
    InspectionReportSummary,
    ThermalPolicy,
    validate_inspection_report,
)
from .json_io import StrictJSONError, strict_json_dumps, strict_json_loads
from .nav2_export import export_audit_report_markdown, export_nav2_follow_waypoints_yaml, export_nav2_keepout_yaml
from .planner import InspectionMission, MissionValidationResult, PolicyFinding, Waypoint, validate_mission
from .profiles import BUILTIN_PROFILES, RobotProfile, ValidationError, get_profile, resolve_profile
from .replay import ReplayAuditResult, ReplayFinding, replay_telemetry_lines
from .server import InspectionHTTPServer, create_inspection_server
from .simulator import BUILTIN_PRESET_DICTS, InspectionMissionSimulator, load_preset_mission
from .yaml_io import StrictYAMLError, load_mission_file, strict_yaml_loads

__version__ = "2.0.0"

__all__ = [
    "__version__",
    "BUILTIN_PRESET_DICTS",
    "BUILTIN_PROFILES",
    "GeofenceEvaluator",
    "GeofenceHit",
    "GeofenceZone",
    "InspectionAnomaly",
    "InspectionHTTPServer",
    "InspectionMission",
    "InspectionMissionSimulator",
    "InspectionReportSummary",
    "MissionValidationResult",
    "Point3D",
    "PolicyFinding",
    "ReplayAuditResult",
    "ReplayFinding",
    "RobotProfile",
    "StrictJSONError",
    "StrictYAMLError",
    "ThermalPolicy",
    "ValidationError",
    "Waypoint",
    "create_inspection_server",
    "export_audit_report_markdown",
    "export_nav2_follow_waypoints_yaml",
    "export_nav2_keepout_yaml",
    "get_profile",
    "load_mission_file",
    "load_preset_mission",
    "replay_telemetry_lines",
    "resolve_profile",
    "strict_json_dumps",
    "strict_json_loads",
    "strict_yaml_loads",
    "validate_inspection_report",
    "validate_mission",
]
