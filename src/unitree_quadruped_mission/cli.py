"""Zero-dependency CLI for Unitree industrial quadruped inspection mission verification, simulation, and Nav2 export."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from .inspection_schema import validate_inspection_report
from .json_io import StrictJSONError, strict_json_dumps, strict_json_loads
from .nav2_export import export_nav2_follow_waypoints_yaml, export_nav2_keepout_yaml
from .planner import InspectionMission, validate_mission
from .profiles import BUILTIN_PROFILES, ValidationError
from .replay import replay_telemetry_lines
from .server import create_inspection_server
from .simulator import load_preset_mission
from .yaml_io import load_mission_file


def _load_json_file(path_str: str) -> dict:
    path = Path(path_str)
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"cannot read file '{path_str}': {exc}") from exc
    try:
        parsed = strict_json_loads(raw)
    except StrictJSONError as exc:
        raise RuntimeError(f"malformed JSON in '{path_str}': {exc}") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError(f"top-level JSON in '{path_str}' must be an object")
    return parsed


def _emit_json(payload: dict) -> None:
    print(strict_json_dumps(payload))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="inspection-mission",
        description="Unitree B2/B2-Ex/As2-W/Go2-W industrial inspection mission simulator, Nav2 exporter, and replay auditor.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("profiles", help="Print built-in Unitree industrial quadruped planning profiles.")

    p_srv = sub.add_parser("serve", help="Start the local HTTP + SSE oilfield/substation digital-twin inspection console.")
    p_srv.add_argument("--preset", choices=["oilfield", "substation"], default="oilfield", help="Built-in mission preset (default: oilfield).")
    p_srv.add_argument("--mission", default=None, help="Optional path to a custom mission JSON/YAML file (overrides --preset).")
    p_srv.add_argument("--host", default="127.0.0.1", help="IPv4 loopback bind host (default: 127.0.0.1).")
    p_srv.add_argument("--port", type=int, default=8890, help="Bind port (default: 8890).")
    p_srv.add_argument("--sim-speed", type=float, default=2.5, help="Simulation speed multiplier in [0.25, 20.0] (default: 2.5).")
    p_srv.add_argument("--auth-token", default=None, help="Optional Bearer token to require on state/command/export/SSE routes.")

    p_nav2 = sub.add_parser("export-nav2", help="Export a validated mission to ROS 2 Nav2 FollowWaypoints YAML.")
    p_nav2.add_argument("--preset", choices=["oilfield", "substation"], default="oilfield", help="Built-in mission preset (default: oilfield).")
    p_nav2.add_argument("--mission", default=None, help="Optional path to a mission JSON/YAML file (overrides --preset).")
    p_nav2.add_argument("--frame-id", default="map", help="ROS 2 TF frame_id for PoseStamped headers (default: map).")
    p_nav2.add_argument("--out", default=None, help="Optional output YAML file path for native Nav2 FollowWaypoints goal (defaults to stdout).")
    p_nav2.add_argument("--keepout-out", default=None, help="Optional companion YAML output path for 3D keepout zones and waypoint metadata.")

    p_mission = sub.add_parser("validate-mission", help="Validate a waypoint mission and geofence JSON or YAML file.")
    p_mission.add_argument("mission_json", help="Path to mission JSON or YAML file.")

    p_report = sub.add_parser("validate-report", help="Validate a thermal/gauge/gas inspection report JSON file.")
    p_report.add_argument("report_json", help="Path to inspection report JSON file.")
    p_report.add_argument(
        "--confidence-floor",
        type=float,
        default=0.85,
        help="Minimum dial gauge OCR confidence before manual review advisory (default: 0.85).",
    )
    p_report.add_argument(
        "--fail-on-critical",
        action="store_true",
        help="Return exit code 1 if any critical thermal/gauge/gas anomalies are present.",
    )

    p_replay = sub.add_parser("replay", help="Deterministically audit JSONL telemetry against a mission plan.")
    p_replay.add_argument("mission_json", help="Path to mission JSON or YAML file.")
    p_replay.add_argument("telemetry_jsonl", help="Path to JSONL telemetry trace.")
    p_replay.add_argument("--reference-now-ms", type=int, default=None, help="Explicit replay reference timestamp in epoch ms.")
    p_replay.add_argument("--max-stale-ms", type=int, default=None, help="Max allowed age of final frame relative to --reference-now-ms.")
    p_replay.add_argument("--max-future-skew-ms", type=int, default=None, help="Max allowed future clock skew relative to --reference-now-ms.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2

    try:
        if args.command == "profiles":
            _emit_json({"profiles": {k: v.to_dict() for k, v in BUILTIN_PROFILES.items()}})
            return 0

        if args.command == "serve":
            mission_obj = InspectionMission.from_dict(load_mission_file(args.mission)) if args.mission else None
            server = create_inspection_server(
                mission=mission_obj,
                preset=args.preset,
                host=args.host,
                port=args.port,
                sim_speed=args.sim_speed,
                auth_token=args.auth_token,
            )
            actual_host, actual_port = server.server_address[:2]
            h = server.simulator.get_health()
            print(
                f"[inspection-mission v2.0.0] preset={h['preset']} robot={h['robot_model']} "
                f"mission={h['mission_id']} auth_required={bool(server.auth_token)} "
                f"listening on http://{actual_host}:{actual_port}",
                flush=True,
            )
            try:
                server.serve_forever(poll_interval=0.2)
            except KeyboardInterrupt:
                pass
            finally:
                server.shutdown()
                server.simulator.stop()
                server.server_close()
            return 0

        if args.command == "export-nav2":
            mission_obj = (
                InspectionMission.from_dict(load_mission_file(args.mission))
                if args.mission
                else load_preset_mission(args.preset)
            )
            yaml_txt = export_nav2_follow_waypoints_yaml(mission_obj, frame_id=args.frame_id)
            if args.keepout_out:
                keepout_txt = export_nav2_keepout_yaml(mission_obj, frame_id=args.frame_id)
                Path(args.keepout_out).write_text(keepout_txt, encoding="utf-8")
            if args.out:
                Path(args.out).write_text(yaml_txt, encoding="utf-8")
                _emit_json({"exported": True, "mission_id": mission_obj.mission_id, "out": str(args.out), "bytes": len(yaml_txt)})
            else:
                sys.stdout.write(yaml_txt)
            return 0

        if args.command == "validate-mission":
            mission_dict = load_mission_file(args.mission_json)
            mission = InspectionMission.from_dict(mission_dict)
            result = validate_mission(mission)
            _emit_json(result.to_dict())
            return 0 if result.passed else 1

        if args.command == "validate-report":
            report_dict = _load_json_file(args.report_json)
            summary = validate_inspection_report(report_dict, gauge_confidence_floor=args.confidence_floor)
            _emit_json(summary.to_dict())
            if not summary.schema_valid:
                return 1
            if args.fail_on_critical and summary.critical_count > 0:
                return 1
            return 0

        if args.command == "replay":
            mission_dict = load_mission_file(args.mission_json)
            mission = InspectionMission.from_dict(mission_dict)
            telemetry_path = Path(args.telemetry_jsonl)
            try:
                raw_lines = telemetry_path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError) as exc:
                raise RuntimeError(f"cannot read telemetry file '{args.telemetry_jsonl}': {exc}") from exc
            audit = replay_telemetry_lines(
                mission,
                raw_lines,
                reference_now_ms=args.reference_now_ms,
                max_stale_ms=args.max_stale_ms,
                max_future_skew_ms=args.max_future_skew_ms,
            )
            _emit_json(audit.to_dict())
            return 0 if audit.passed else 1

        return 2
    except (ValidationError, ValueError, OverflowError) as exc:
        _emit_json({"error": "validation_error", "detail": str(exc)})
        return 1
    except (RuntimeError, OSError) as exc:
        _emit_json({"error": "input_error", "detail": str(exc)})
        return 2


if __name__ == "__main__":
    sys.exit(main())
