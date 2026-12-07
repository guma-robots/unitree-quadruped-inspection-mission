"""Strict validation helpers and immutable conservative Unitree quadruped planning profiles."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import Any, Mapping

MAX_SITE_COORD_M = 1_000_000.0
MAX_EPOCH_MS = 10**15


class ValidationError(ValueError):
    """Raised when an input field violates schema or numeric safety constraints."""


def require_finite_float(
    value: Any,
    field: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    strict_min: bool = False,
) -> float:
    """Parse a strictly finite float while rejecting booleans, NaN, Inf, and overflows."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{field} must be a finite number")
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValidationError(f"{field} cannot be converted to a finite float") from exc
    if not math.isfinite(parsed):
        raise ValidationError(f"{field} must be finite")
    if min_value is not None:
        if strict_min and parsed <= min_value:
            raise ValidationError(f"{field} must be > {min_value}")
        if not strict_min and parsed < min_value:
            raise ValidationError(f"{field} must be >= {min_value}")
    if max_value is not None and parsed > max_value:
        raise ValidationError(f"{field} must be <= {max_value}")
    return parsed


def require_coord_m(value: Any, field: str) -> float:
    """Parse a bounded finite site-frame coordinate in meters."""
    return require_finite_float(
        value,
        field,
        min_value=-MAX_SITE_COORD_M,
        max_value=MAX_SITE_COORD_M,
    )


def require_int(
    value: Any,
    field: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    """Parse an exact integer while rejecting booleans and floats."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field} must be an integer")
    if min_value is not None and value < min_value:
        raise ValidationError(f"{field} must be >= {min_value}")
    if max_value is not None and value > max_value:
        raise ValidationError(f"{field} must be <= {max_value}")
    return value


def require_epoch_ms(value: Any, field: str) -> int:
    """Parse a bounded non-negative millisecond timestamp/duration safe for float arithmetic."""
    return require_int(value, field, min_value=0, max_value=MAX_EPOCH_MS)


def require_str(value: Any, field: str, *, allow_empty: bool = False) -> str:
    """Validate a string field."""
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    if not allow_empty and not value.strip():
        raise ValidationError(f"{field} must be a non-empty string")
    return value


def require_bool(value: Any, field: str) -> bool:
    """Validate an explicit boolean field."""
    if not isinstance(value, bool):
        raise ValidationError(f"{field} must be a boolean")
    return value


@dataclass(frozen=True)
class RobotProfile:
    """Conservative software planning envelope for a Unitree quadruped platform."""

    model: str
    locomotion: str
    ex_rating: str
    heavy_duty: bool
    ingress_rating: str
    max_speed_mps: float
    nominal_speed_mps: float
    max_slope_deg: float
    max_step_height_m: float
    max_payload_kg: float
    max_endurance_min: float
    min_return_battery_pct: float
    notes: str

    def __post_init__(self) -> None:
        require_str(self.model, "profile.model")
        if self.locomotion not in {"legged", "wheeled_legged"}:
            raise ValidationError("profile.locomotion must be 'legged' or 'wheeled_legged'")
        if self.ex_rating not in {"none", "zone1_explosive"}:
            raise ValidationError("profile.ex_rating must be 'none' or 'zone1_explosive'")
        require_bool(self.heavy_duty, "profile.heavy_duty")
        require_str(self.ingress_rating, "profile.ingress_rating")
        max_spd = require_finite_float(self.max_speed_mps, "profile.max_speed_mps", min_value=0.0, strict_min=True)
        nom_spd = require_finite_float(
            self.nominal_speed_mps, "profile.nominal_speed_mps", min_value=0.0, strict_min=True
        )
        if nom_spd > max_spd:
            raise ValidationError("profile.nominal_speed_mps must be <= profile.max_speed_mps")
        require_finite_float(self.max_slope_deg, "profile.max_slope_deg", min_value=0.0, max_value=60.0)
        require_finite_float(self.max_step_height_m, "profile.max_step_height_m", min_value=0.0, max_value=1.0)
        require_finite_float(self.max_payload_kg, "profile.max_payload_kg", min_value=0.0, strict_min=True)
        require_finite_float(self.max_endurance_min, "profile.max_endurance_min", min_value=1.0)
        require_finite_float(
            self.min_return_battery_pct,
            "profile.min_return_battery_pct",
            min_value=5.0,
            max_value=80.0,
        )
        require_str(self.notes, "profile.notes")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _build_builtin_profiles() -> Mapping[str, RobotProfile]:
    """Build an immutable mapping with no module-level mutable backing dictionary."""
    return MappingProxyType(
        {
            "B2": RobotProfile(
                model="B2",
                locomotion="legged",
                ex_rating="none",
                heavy_duty=True,
                ingress_rating="IP67",
                max_speed_mps=3.0,
                nominal_speed_mps=1.2,
                max_slope_deg=40.0,
                max_step_height_m=0.25,
                max_payload_kg=40.0,
                max_endurance_min=180.0,
                min_return_battery_pct=20.0,
                notes="Conservative industrial planning envelope for Unitree B2 (non-Ex sites; IP67).",
            ),
            "B2-Ex": RobotProfile(
                model="B2-Ex",
                locomotion="legged",
                ex_rating="zone1_explosive",
                heavy_duty=True,
                ingress_rating="IP66",
                max_speed_mps=1.0,
                nominal_speed_mps=0.8,
                max_slope_deg=30.0,
                max_step_height_m=0.20,
                max_payload_kg=25.0,
                max_endurance_min=120.0,
                min_return_battery_pct=25.0,
                notes=(
                    "Conservative planning envelope for Unitree B2-Ex inspection configuration "
                    "(1.0 m/s, 30 deg, IP66; site ATEX/IECEx verification mandatory)."
                ),
            ),
            "As2-W": RobotProfile(
                model="As2-W",
                locomotion="wheeled_legged",
                ex_rating="none",
                heavy_duty=False,
                ingress_rating="IP54",
                max_speed_mps=3.0,
                nominal_speed_mps=1.4,
                max_slope_deg=28.0,
                max_step_height_m=0.18,
                max_payload_kg=15.0,
                max_endurance_min=140.0,
                min_return_battery_pct=20.0,
                notes=(
                    "Conservative wheeled-legged patrol envelope for Unitree As2-W "
                    "(15 kg payload cap below published ~16 kg walking load; non-Ex sites)."
                ),
            ),
            "Go2-W": RobotProfile(
                model="Go2-W",
                locomotion="wheeled_legged",
                ex_rating="none",
                heavy_duty=False,
                ingress_rating="IP54",
                max_speed_mps=2.0,
                nominal_speed_mps=1.0,
                max_slope_deg=25.0,
                max_step_height_m=0.14,
                max_payload_kg=7.0,
                max_endurance_min=85.0,
                min_return_battery_pct=25.0,
                notes="Conservative light patrol envelope for Unitree Go2-W (non-Ex, light payload sites).",
            ),
        }
    )


BUILTIN_PROFILES: Mapping[str, RobotProfile] = _build_builtin_profiles()


def get_profile(model: str) -> RobotProfile:
    """Retrieve a built-in immutable Unitree quadruped planning profile by exact model name."""
    key = require_str(model, "robot_model")
    if key not in BUILTIN_PROFILES:
        supported = ", ".join(sorted(BUILTIN_PROFILES))
        raise ValidationError(f"unsupported robot_model '{key}'; supported: {supported}")
    return BUILTIN_PROFILES[key]


def resolve_profile(model: str, custom_profile: RobotProfile | None = None) -> RobotProfile:
    """Resolve a canonical model profile; optional custom profile may only tighten limits."""
    base = get_profile(model)
    if custom_profile is None:
        return base
    if not isinstance(custom_profile, RobotProfile):
        raise ValidationError("profile must be a RobotProfile instance")
    if custom_profile.model != base.model:
        raise ValidationError(
            f"profile.model '{custom_profile.model}' does not match mission robot_model '{base.model}'"
        )
    if custom_profile.locomotion != base.locomotion:
        raise ValidationError("custom profile cannot alter hardware locomotion class")
    if custom_profile.ex_rating != base.ex_rating:
        raise ValidationError("custom profile cannot alter hardware ex_rating eligibility")
    if custom_profile.heavy_duty != base.heavy_duty:
        raise ValidationError("custom profile cannot alter hardware heavy_duty classification")
    if custom_profile.ingress_rating != base.ingress_rating:
        raise ValidationError("custom profile cannot alter hardware ingress_rating")

    if custom_profile.max_speed_mps > base.max_speed_mps:
        raise ValidationError("custom profile cannot exceed built-in max_speed_mps")
    if custom_profile.nominal_speed_mps > base.nominal_speed_mps:
        raise ValidationError("custom profile cannot exceed built-in nominal_speed_mps")
    if custom_profile.max_slope_deg > base.max_slope_deg:
        raise ValidationError("custom profile cannot exceed built-in max_slope_deg")
    if custom_profile.max_step_height_m > base.max_step_height_m:
        raise ValidationError("custom profile cannot exceed built-in max_step_height_m")
    if custom_profile.max_payload_kg > base.max_payload_kg:
        raise ValidationError("custom profile cannot exceed built-in max_payload_kg")
    if custom_profile.max_endurance_min > base.max_endurance_min:
        raise ValidationError("custom profile cannot exceed built-in max_endurance_min")
    if custom_profile.min_return_battery_pct < base.min_return_battery_pct:
        raise ValidationError("custom profile cannot lower built-in min_return_battery_pct")
    return custom_profile
