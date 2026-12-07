"""Zero-dependency CLI for Unitree industrial quadruped inspection mission verification."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from .inspection_schema import validate_inspection_report
from .json_io import StrictJSONError, strict_json_dumps, strict_json_loads
from .planner import InspectionMission, validate_mission
from .profiles import BUILTIN_PROFILES, ValidationError
from .replay import replay_telemetry_lines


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
        prog="unitree-inspection-mission",
        description="Unitree B2/B2-Ex/As2-W/Go2-W industrial inspection mission planner and replay auditor.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("profiles", help="Print built-in Unitree industrial quadruped planning profiles.")

    p_mission = sub.add_parser("validate-mission", help="Validate a waypoint mission and geofence JSON file.")
    p_mission.add_argument("mission_json", help="Path to mission JSON file.")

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
    p_replay.add_argument("mission_json", help="Path to mission JSON file.")
    p_replay.add_argument("telemetry_jsonl", help="Path to JSONL telemetry trace.")
    p_replay.add_argument(
        "--reference-now-ms",
        type=int,
        default=None,
        help="Explicit replay reference timestamp in epoch milliseconds.",
    )
    p_replay.add_argument(
        "--max-stale-ms",
        type=int,
        default=None,
        help="Maximum allowed age of final frame relative to --reference-now-ms.",
    )
    p_replay.add_argument(
        "--max-future-skew-ms",
        type=int,
        default=None,
        help="Maximum allowed future clock skew relative to --reference-now-ms (requires --reference-now-ms).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return code

    try:
        if args.command == "profiles":
            _emit_json({"profiles": {k: v.to_dict() for k, v in BUILTIN_PROFILES.items()}})
            return 0

        if args.command == "validate-mission":
            mission_dict = _load_json_file(args.mission_json)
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
            mission_dict = _load_json_file(args.mission_json)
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
    except (ValidationError, OverflowError) as exc:
        _emit_json({"error": "validation_error", "detail": str(exc)})
        return 1
    except RuntimeError as exc:
        _emit_json({"error": "input_error", "detail": str(exc)})
        return 2


if __name__ == "__main__":
    sys.exit(main())
