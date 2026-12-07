"""Deterministic validation for industrial thermal, analog gauge, and gas detector reports."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import Any, Mapping

from .profiles import (
    ValidationError,
    get_profile,
    require_epoch_ms,
    require_finite_float,
    require_str,
)

VALID_SITE_HAZARD_CLASSES = frozenset(
    {"general_industrial", "substation_hv", "oilfield_zone1_explosive", "fire_emergency"}
)
HAZARDOUS_GAS_SITE_CLASSES = frozenset({"oilfield_zone1_explosive", "fire_emergency"})

VALID_GAUGE_UNITS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "pressure_bar": frozenset({"bar"}),
        "sf6_mpa": frozenset({"MPa"}),
        "oil_level_pct": frozenset({"%"}),
        "voltage_kv": frozenset({"kV"}),
        "temp_c": frozenset({"C", "degC"}),
    }
)
VALID_GAUGE_TYPES = frozenset(VALID_GAUGE_UNITS.keys())

# Conservative industrial gas safety thresholds (trusted policy defaults).
CH4_ADVISORY_LEL_PCT = 10.0
CH4_CRITICAL_LEL_PCT = 20.0
H2S_ADVISORY_PPM = 5.0
H2S_CRITICAL_PPM = 10.0
CO_ADVISORY_PPM = 20.0
CO_CRITICAL_PPM = 35.0
O2_MIN_SAFE_PCT = 19.5
O2_MAX_SAFE_PCT = 23.5

# Trusted thermal policy defaults (payloads may only tighten, never weaken).
DEFAULT_THERMAL_ADVISORY_DELTA_C = 20.0
DEFAULT_THERMAL_CRITICAL_TEMP_C = 85.0


@dataclass(frozen=True)
class ThermalPolicy:
    """Trusted thermal anomaly thresholds; individual captures may only tighten them."""

    advisory_delta_c: float = DEFAULT_THERMAL_ADVISORY_DELTA_C
    critical_temp_c: float = DEFAULT_THERMAL_CRITICAL_TEMP_C

    def __post_init__(self) -> None:
        require_finite_float(self.advisory_delta_c, "thermal_policy.advisory_delta_c", min_value=1.0, max_value=500.0)
        require_finite_float(self.critical_temp_c, "thermal_policy.critical_temp_c", min_value=-20.0, max_value=1200.0)


@dataclass(frozen=True)
class InspectionAnomaly:
    """Classified anomaly produced during payload report evaluation."""

    category: str
    capture_id: str
    waypoint_id: str
    severity: str
    code: str
    message: str


@dataclass(frozen=True)
class InspectionReportSummary:
    """Aggregated schema validation & anomaly summary for an inspection report."""

    report_id: str
    mission_id: str
    robot_model: str
    schema_valid: bool
    thermal_count: int
    gauge_count: int
    gas_count: int
    advisory_count: int
    critical_count: int
    schema_errors: tuple[str, ...]
    anomalies: tuple[InspectionAnomaly, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "mission_id": self.mission_id,
            "robot_model": self.robot_model,
            "schema_valid": self.schema_valid,
            "counts": {
                "thermal_captures": self.thermal_count,
                "gauge_readings": self.gauge_count,
                "gas_readings": self.gas_count,
                "advisory_anomalies": self.advisory_count,
                "critical_anomalies": self.critical_count,
                "schema_errors": len(self.schema_errors),
            },
            "schema_errors": list(self.schema_errors),
            "anomalies": [asdict(item) for item in self.anomalies],
        }


def validate_inspection_report(
    data: dict[str, Any],
    *,
    gauge_confidence_floor: float = 0.85,
    thermal_policy: ThermalPolicy | None = None,
    site_hazard_class: str | None = None,
    require_gas_readings: bool | None = None,
) -> InspectionReportSummary:
    """Validate an industrial inspection report dict and classify thermal/gauge/gas anomalies."""
    require_finite_float(gauge_confidence_floor, "gauge_confidence_floor", min_value=0.0, max_value=1.0)
    policy = thermal_policy if thermal_policy is not None else ThermalPolicy()
    if not isinstance(policy, ThermalPolicy):
        raise ValidationError("thermal_policy must be a ThermalPolicy instance")
    if site_hazard_class is not None:
        require_str(site_hazard_class, "site_hazard_class")
        if site_hazard_class not in VALID_SITE_HAZARD_CLASSES:
            raise ValidationError(
                f"site_hazard_class must be one of {sorted(VALID_SITE_HAZARD_CLASSES)}"
            )
    if require_gas_readings is not None and not isinstance(require_gas_readings, bool):
        raise ValidationError("require_gas_readings must be a boolean or None")
    if not isinstance(data, dict):
        raise ValidationError("inspection report must be a JSON object")

    schema_errors: list[str] = []
    anomalies: list[InspectionAnomaly] = []

    report_id = _safe_str(data.get("report_id"), "report_id", schema_errors)
    mission_id = _safe_str(data.get("mission_id"), "mission_id", schema_errors)
    robot_model = _safe_str(data.get("robot_model"), "robot_model", schema_errors)
    if robot_model:
        try:
            get_profile(robot_model)
        except ValidationError as exc:
            schema_errors.append(str(exc))

    report_hazard = data.get("site_hazard_class")
    effective_hazard = site_hazard_class
    if report_hazard is not None:
        try:
            parsed_hazard = require_str(report_hazard, "site_hazard_class")
            if parsed_hazard not in VALID_SITE_HAZARD_CLASSES:
                raise ValidationError(
                    f"site_hazard_class must be one of {sorted(VALID_SITE_HAZARD_CLASSES)}"
                )
            if effective_hazard is not None and parsed_hazard != effective_hazard:
                raise ValidationError(
                    f"report site_hazard_class '{parsed_hazard}' does not match policy '{effective_hazard}'"
                )
            effective_hazard = parsed_hazard
        except ValidationError as exc:
            schema_errors.append(str(exc))

    try:
        require_epoch_ms(data.get("generated_at_ms"), "generated_at_ms")
    except ValidationError as exc:
        schema_errors.append(str(exc))

    raw_thermal = data.get("thermal_captures", [])
    raw_gauges = data.get("gauge_readings", [])
    raw_gas = data.get("gas_readings", [])

    if not isinstance(raw_thermal, list):
        schema_errors.append("thermal_captures must be a list")
        raw_thermal = []
    if not isinstance(raw_gauges, list):
        schema_errors.append("gauge_readings must be a list")
        raw_gauges = []
    if not isinstance(raw_gas, list):
        schema_errors.append("gas_readings must be a list")
        raw_gas = []

    if len(raw_thermal) + len(raw_gauges) + len(raw_gas) == 0:
        schema_errors.append("EMPTY_INSPECTION_REPORT: report must include at least one capture or reading")

    mandatory_by_policy = effective_hazard in HAZARDOUS_GAS_SITE_CLASSES or robot_model == "B2-Ex"
    if require_gas_readings is False and mandatory_by_policy:
        raise ValidationError(
            "require_gas_readings=False cannot disable mandatory gas readings for hazardous sites or B2-Ex"
        )
    gas_required = mandatory_by_policy or bool(require_gas_readings)
    if len(raw_gas) == 0:
        if gas_required:
            schema_errors.append(
                "MISSING_MANDATORY_GAS_READINGS: hazardous-site or B2-Ex report requires at least one complete 4-channel gas reading"
            )
        elif len(raw_thermal) + len(raw_gauges) > 0:
            anomalies.append(
                InspectionAnomaly(
                    category="gas",
                    capture_id="report",
                    waypoint_id="report",
                    severity="advisory",
                    code="GAS_READINGS_OMITTED",
                    message="no gas_readings present; atmospheric safety was not measured in this report",
                )
            )

    # Enforce report-wide capture_id uniqueness across all sensor categories.
    seen_capture_ids: set[str] = set()
    _validate_thermal_list(raw_thermal, policy, seen_capture_ids, schema_errors, anomalies)
    _validate_gauge_list(raw_gauges, gauge_confidence_floor, seen_capture_ids, schema_errors, anomalies)
    _validate_gas_list(raw_gas, seen_capture_ids, schema_errors, anomalies)

    advisory_count = sum(1 for item in anomalies if item.severity == "advisory")
    critical_count = sum(1 for item in anomalies if item.severity == "critical")

    return InspectionReportSummary(
        report_id=report_id,
        mission_id=mission_id,
        robot_model=robot_model,
        schema_valid=len(schema_errors) == 0,
        thermal_count=len(raw_thermal),
        gauge_count=len(raw_gauges),
        gas_count=len(raw_gas),
        advisory_count=advisory_count,
        critical_count=critical_count,
        schema_errors=tuple(schema_errors),
        anomalies=tuple(anomalies),
    )


def _safe_str(value: Any, field: str, errors: list[str]) -> str:
    try:
        return require_str(value, field)
    except ValidationError as exc:
        errors.append(str(exc))
        return ""


def _validate_thermal_list(
    items: list[Any],
    policy: ThermalPolicy,
    seen_ids: set[str],
    errors: list[str],
    anomalies: list[InspectionAnomaly],
) -> None:
    for idx, item in enumerate(items):
        prefix = f"thermal_captures[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        try:
            cid = require_str(item.get("capture_id"), f"{prefix}.capture_id")
            if cid in seen_ids:
                raise ValidationError(f"duplicate report capture_id '{cid}'")
            seen_ids.add(cid)
            wid = require_str(item.get("waypoint_id"), f"{prefix}.waypoint_id")
            require_epoch_ms(item.get("timestamp_ms"), f"{prefix}.timestamp_ms")
            ambient_c = require_finite_float(
                item.get("ambient_c"), f"{prefix}.ambient_c", min_value=-60.0, max_value=120.0
            )
            min_temp_c = require_finite_float(
                item.get("min_temp_c"), f"{prefix}.min_temp_c", min_value=-60.0, max_value=1200.0
            )
            max_temp_c = require_finite_float(
                item.get("max_temp_c"), f"{prefix}.max_temp_c", min_value=-60.0, max_value=1200.0
            )
            if min_temp_c > max_temp_c:
                raise ValidationError(f"{prefix}.min_temp_c must be <= max_temp_c")
            require_finite_float(item.get("emissivity", 0.95), f"{prefix}.emissivity", min_value=0.05, max_value=1.0)

            req_advisory = (
                require_finite_float(
                    item["advisory_delta_c"], f"{prefix}.advisory_delta_c", min_value=1.0, max_value=500.0
                )
                if "advisory_delta_c" in item and item["advisory_delta_c"] is not None
                else policy.advisory_delta_c
            )
            req_critical = (
                require_finite_float(
                    item["critical_temp_c"], f"{prefix}.critical_temp_c", min_value=-20.0, max_value=1200.0
                )
                if "critical_temp_c" in item and item["critical_temp_c"] is not None
                else policy.critical_temp_c
            )
        except ValidationError as exc:
            errors.append(str(exc))
            continue

        # Captures cannot weaken (raise) thresholds above trusted policy.
        if req_advisory > policy.advisory_delta_c:
            errors.append(
                f"THERMAL_THRESHOLD_WEAKENING_REJECTED: {prefix}.advisory_delta_c ({req_advisory:.1f}C) "
                f"exceeds trusted policy ceiling ({policy.advisory_delta_c:.1f}C)"
            )
        if req_critical > policy.critical_temp_c:
            errors.append(
                f"THERMAL_THRESHOLD_WEAKENING_REJECTED: {prefix}.critical_temp_c ({req_critical:.1f}C) "
                f"exceeds trusted policy ceiling ({policy.critical_temp_c:.1f}C)"
            )

        effective_advisory = min(req_advisory, policy.advisory_delta_c)
        effective_critical = min(req_critical, policy.critical_temp_c)

        delta_t = max_temp_c - ambient_c
        if max_temp_c >= effective_critical:
            anomalies.append(
                InspectionAnomaly(
                    category="thermal",
                    capture_id=cid,
                    waypoint_id=wid,
                    severity="critical",
                    code="THERMAL_CRITICAL_HOTSPOT",
                    message=(
                        f"max_temp_c {max_temp_c:.1f}C >= critical threshold {effective_critical:.1f}C "
                        f"(delta_t={delta_t:.1f}C)"
                    ),
                )
            )
        elif delta_t >= effective_advisory:
            anomalies.append(
                InspectionAnomaly(
                    category="thermal",
                    capture_id=cid,
                    waypoint_id=wid,
                    severity="advisory",
                    code="THERMAL_ADVISORY_DELTA",
                    message=(
                        f"thermal rise delta_t {delta_t:.1f}C >= advisory threshold {effective_advisory:.1f}C "
                        f"(max={max_temp_c:.1f}C)"
                    ),
                )
            )


def _validate_gauge_list(
    items: list[Any],
    confidence_floor: float,
    seen_ids: set[str],
    errors: list[str],
    anomalies: list[InspectionAnomaly],
) -> None:
    for idx, item in enumerate(items):
        prefix = f"gauge_readings[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        try:
            cid = require_str(item.get("capture_id"), f"{prefix}.capture_id")
            if cid in seen_ids:
                raise ValidationError(f"duplicate report capture_id '{cid}'")
            seen_ids.add(cid)
            wid = require_str(item.get("waypoint_id"), f"{prefix}.waypoint_id")
            ts_ms = require_epoch_ms(item.get("timestamp_ms"), f"{prefix}.timestamp_ms")
            gtype = require_str(item.get("gauge_type"), f"{prefix}.gauge_type")
            if gtype not in VALID_GAUGE_TYPES:
                raise ValidationError(f"{prefix}.gauge_type must be one of {sorted(VALID_GAUGE_TYPES)}")
            unit = require_str(item.get("unit"), f"{prefix}.unit")
            allowed_units = VALID_GAUGE_UNITS[gtype]
            if unit not in allowed_units:
                raise ValidationError(
                    f"{prefix}.unit '{unit}' is invalid for gauge_type '{gtype}'; expected one of {sorted(allowed_units)}"
                )
            value = require_finite_float(item.get("value"), f"{prefix}.value")
            min_limit = require_finite_float(item.get("min_limit"), f"{prefix}.min_limit")
            max_limit = require_finite_float(item.get("max_limit"), f"{prefix}.max_limit")
            if min_limit >= max_limit:
                raise ValidationError(f"{prefix}.min_limit must be < max_limit")
            confidence = require_finite_float(
                item.get("confidence"), f"{prefix}.confidence", min_value=0.0, max_value=1.0
            )
            cal_until = (
                require_epoch_ms(item["calibration_valid_until_ms"], f"{prefix}.calibration_valid_until_ms")
                if "calibration_valid_until_ms" in item and item["calibration_valid_until_ms"] is not None
                else None
            )
        except ValidationError as exc:
            errors.append(str(exc))
            continue

        if cal_until is None:
            anomalies.append(
                InspectionAnomaly(
                    category="gauge",
                    capture_id=cid,
                    waypoint_id=wid,
                    severity="advisory",
                    code="GAUGE_CALIBRATION_MISSING",
                    message=f"gauge '{cid}' omitted calibration_valid_until_ms; manual verification required",
                )
            )
        elif ts_ms > cal_until:
            anomalies.append(
                InspectionAnomaly(
                    category="gauge",
                    capture_id=cid,
                    waypoint_id=wid,
                    severity="advisory",
                    code="GAUGE_CALIBRATION_EXPIRED",
                    message=f"gauge '{cid}' calibration expired at {cal_until} ms (captured at {ts_ms} ms)",
                )
            )
        if confidence < confidence_floor:
            anomalies.append(
                InspectionAnomaly(
                    category="gauge",
                    capture_id=cid,
                    waypoint_id=wid,
                    severity="advisory",
                    code="GAUGE_LOW_CONFIDENCE",
                    message=(
                        f"gauge '{cid}' OCR confidence {confidence:.2f} < floor {confidence_floor:.2f}; "
                        f"manual verification required"
                    ),
                )
            )
        if value < min_limit or value > max_limit:
            anomalies.append(
                InspectionAnomaly(
                    category="gauge",
                    capture_id=cid,
                    waypoint_id=wid,
                    severity="critical",
                    code="GAUGE_OUT_OF_RANGE",
                    message=f"{gtype} reading {value:.3f} {unit} outside [{min_limit:.3f}, {max_limit:.3f}]",
                )
            )


def _validate_gas_list(
    items: list[Any],
    seen_ids: set[str],
    errors: list[str],
    anomalies: list[InspectionAnomaly],
) -> None:
    for idx, item in enumerate(items):
        prefix = f"gas_readings[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        try:
            cid = require_str(item.get("capture_id"), f"{prefix}.capture_id")
            if cid in seen_ids:
                raise ValidationError(f"duplicate report capture_id '{cid}'")
            seen_ids.add(cid)
            wid = require_str(item.get("waypoint_id"), f"{prefix}.waypoint_id")
            require_epoch_ms(item.get("timestamp_ms"), f"{prefix}.timestamp_ms")
            for req_key in ("ch4_lel_pct", "h2s_ppm", "co_ppm", "o2_pct"):
                if req_key not in item or item[req_key] is None:
                    raise ValidationError(
                        f"INCOMPLETE_GAS_CHANNEL: {prefix}.{req_key} is required and cannot be assumed safe"
                    )
            ch4 = require_finite_float(item["ch4_lel_pct"], f"{prefix}.ch4_lel_pct", min_value=0.0, max_value=100.0)
            h2s = require_finite_float(item["h2s_ppm"], f"{prefix}.h2s_ppm", min_value=0.0, max_value=1000.0)
            co = require_finite_float(item["co_ppm"], f"{prefix}.co_ppm", min_value=0.0, max_value=5000.0)
            o2 = require_finite_float(item["o2_pct"], f"{prefix}.o2_pct", min_value=0.0, max_value=100.0)
        except ValidationError as exc:
            errors.append(str(exc))
            continue

        if ch4 >= CH4_CRITICAL_LEL_PCT:
            anomalies.append(
                InspectionAnomaly(
                    "gas", cid, wid, "critical", "GAS_CH4_CRITICAL", f"CH4 {ch4:.1f}% LEL >= {CH4_CRITICAL_LEL_PCT:.1f}% LEL"
                )
            )
        elif ch4 >= CH4_ADVISORY_LEL_PCT:
            anomalies.append(
                InspectionAnomaly(
                    "gas", cid, wid, "advisory", "GAS_CH4_ADVISORY", f"CH4 {ch4:.1f}% LEL >= {CH4_ADVISORY_LEL_PCT:.1f}% LEL"
                )
            )

        if h2s >= H2S_CRITICAL_PPM:
            anomalies.append(
                InspectionAnomaly(
                    "gas", cid, wid, "critical", "GAS_H2S_CRITICAL", f"H2S {h2s:.1f} ppm >= {H2S_CRITICAL_PPM:.1f} ppm"
                )
            )
        elif h2s >= H2S_ADVISORY_PPM:
            anomalies.append(
                InspectionAnomaly(
                    "gas", cid, wid, "advisory", "GAS_H2S_ADVISORY", f"H2S {h2s:.1f} ppm >= {H2S_ADVISORY_PPM:.1f} ppm"
                )
            )

        if co >= CO_CRITICAL_PPM:
            anomalies.append(
                InspectionAnomaly(
                    "gas", cid, wid, "critical", "GAS_CO_CRITICAL", f"CO {co:.1f} ppm >= {CO_CRITICAL_PPM:.1f} ppm"
                )
            )
        elif co >= CO_ADVISORY_PPM:
            anomalies.append(
                InspectionAnomaly(
                    "gas", cid, wid, "advisory", "GAS_CO_ADVISORY", f"CO {co:.1f} ppm >= {CO_ADVISORY_PPM:.1f} ppm"
                )
            )

        if o2 < O2_MIN_SAFE_PCT or o2 > O2_MAX_SAFE_PCT:
            anomalies.append(
                InspectionAnomaly(
                    "gas",
                    cid,
                    wid,
                    "critical",
                    "GAS_O2_UNSAFE",
                    f"O2 {o2:.1f}% outside [{O2_MIN_SAFE_PCT:.1f}%, {O2_MAX_SAFE_PCT:.1f}%]",
                )
            )
