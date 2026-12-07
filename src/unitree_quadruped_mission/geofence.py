"""2D/3D hazardous-zone geofence evaluation with simple-ring, boundary-inclusive, and segment checks."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

from .profiles import (
    MAX_SITE_COORD_M,
    ValidationError,
    require_coord_m,
    require_finite_float,
    require_str,
)

_EPS = 1e-9
VALID_ZONE_KINDS = {"exclusion", "caution"}
VALID_SHAPES = {"polygon", "circle"}


@dataclass(frozen=True)
class Point3D:
    """Bounded 3D site-frame point in meters."""

    x_m: float
    y_m: float
    z_m: float = 0.0

    def __post_init__(self) -> None:
        require_coord_m(self.x_m, "point.x_m")
        require_coord_m(self.y_m, "point.y_m")
        require_coord_m(self.z_m, "point.z_m")


@dataclass(frozen=True)
class GeofenceZone:
    """Exclusion or caution geofence defined as a simple polygon or circle with optional Z bounds."""

    zone_id: str
    kind: str
    shape: str
    hazard: str = "general"
    vertices: tuple[tuple[float, float], ...] = ()
    center_x_m: float | None = None
    center_y_m: float | None = None
    radius_m: float | None = None
    z_min_m: float | None = None
    z_max_m: float | None = None
    max_speed_mps: float | None = None

    def __post_init__(self) -> None:
        require_str(self.zone_id, "zone.zone_id")
        if self.kind not in VALID_ZONE_KINDS:
            raise ValidationError(f"zone.kind must be one of {sorted(VALID_ZONE_KINDS)}")
        if self.shape not in VALID_SHAPES:
            raise ValidationError(f"zone.shape must be one of {sorted(VALID_SHAPES)}")
        require_str(self.hazard, "zone.hazard")

        if self.z_min_m is not None:
            require_coord_m(self.z_min_m, "zone.z_min_m")
        if self.z_max_m is not None:
            require_coord_m(self.z_max_m, "zone.z_max_m")
        if self.z_min_m is not None and self.z_max_m is not None and self.z_min_m > self.z_max_m:
            raise ValidationError("zone.z_min_m must be <= zone.z_max_m")

        if self.max_speed_mps is not None:
            require_finite_float(self.max_speed_mps, "zone.max_speed_mps", min_value=0.0, strict_min=True, max_value=50.0)

        if self.shape == "polygon":
            if len(self.vertices) < 3:
                raise ValidationError("polygon geofence requires at least 3 vertices")
            for idx, v in enumerate(self.vertices):
                if not isinstance(v, tuple) or len(v) != 2:
                    raise ValidationError(f"polygon vertex[{idx}] must be an (x, y) pair")
                require_coord_m(v[0], f"zone.vertices[{idx}].x")
                require_coord_m(v[1], f"zone.vertices[{idx}].y")
            _validate_simple_polygon(self.vertices)
        else:
            if self.center_x_m is None or self.center_y_m is None or self.radius_m is None:
                raise ValidationError("circle geofence requires center_x_m, center_y_m, and radius_m")
            require_coord_m(self.center_x_m, "zone.center_x_m")
            require_coord_m(self.center_y_m, "zone.center_y_m")
            require_finite_float(
                self.radius_m,
                "zone.radius_m",
                min_value=0.0,
                max_value=MAX_SITE_COORD_M,
                strict_min=True,
            )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GeofenceZone":
        if not isinstance(data, dict):
            raise ValidationError("geofence zone entry must be an object")
        shape = require_str(data.get("shape"), "zone.shape")
        vertices_tuple: tuple[tuple[float, float], ...] = ()
        if shape == "polygon":
            raw_vertices = data.get("vertices")
            if not isinstance(raw_vertices, list):
                raise ValidationError("polygon zone.vertices must be a list")
            parsed: list[tuple[float, float]] = []
            for idx, item in enumerate(raw_vertices):
                if not isinstance(item, (list, tuple)) or len(item) != 2:
                    raise ValidationError(f"zone.vertices[{idx}] must be [x, y]")
                vx = require_coord_m(item[0], f"zone.vertices[{idx}][0]")
                vy = require_coord_m(item[1], f"zone.vertices[{idx}][1]")
                parsed.append((vx, vy))
            vertices_tuple = tuple(parsed)
        return cls(
            zone_id=require_str(data.get("zone_id"), "zone.zone_id"),
            kind=require_str(data.get("kind"), "zone.kind"),
            shape=shape,
            hazard=require_str(data.get("hazard", "general"), "zone.hazard"),
            vertices=vertices_tuple,
            center_x_m=(
                require_coord_m(data["center_x_m"], "zone.center_x_m")
                if "center_x_m" in data and data["center_x_m"] is not None
                else None
            ),
            center_y_m=(
                require_coord_m(data["center_y_m"], "zone.center_y_m")
                if "center_y_m" in data and data["center_y_m"] is not None
                else None
            ),
            radius_m=(
                require_finite_float(
                    data["radius_m"],
                    "zone.radius_m",
                    min_value=0.0,
                    max_value=MAX_SITE_COORD_M,
                    strict_min=True,
                )
                if "radius_m" in data and data["radius_m"] is not None
                else None
            ),
            z_min_m=(
                require_coord_m(data["z_min_m"], "zone.z_min_m")
                if "z_min_m" in data and data["z_min_m"] is not None
                else None
            ),
            z_max_m=(
                require_coord_m(data["z_max_m"], "zone.z_max_m")
                if "z_max_m" in data and data["z_max_m"] is not None
                else None
            ),
            max_speed_mps=(
                require_finite_float(
                    data["max_speed_mps"],
                    "zone.max_speed_mps",
                    min_value=0.0,
                    max_value=50.0,
                    strict_min=True,
                )
                if "max_speed_mps" in data and data["max_speed_mps"] is not None
                else None
            ),
        )

    def _z_contains(self, z_m: float) -> bool:
        if self.z_min_m is not None and z_m < self.z_min_m - _EPS:
            return False
        if self.z_max_m is not None and z_m > self.z_max_m + _EPS:
            return False
        return True

    def _clip_segment_z(self, start: Point3D, end: Point3D) -> tuple[float, float] | None:
        """Clip parametric t in [0, 1] symmetrically using the exact inclusive Z bounds as _z_contains."""
        t0, t1 = 0.0, 1.0
        dz = end.z_m - start.z_m
        z_seg_min = min(start.z_m, end.z_m)
        z_seg_max = max(start.z_m, end.z_m)
        if self.z_min_m is not None:
            z_lo = self.z_min_m - _EPS
            if z_seg_max < z_lo:
                return None
            if abs(dz) > 1e-15:
                t_cross = (z_lo - start.z_m) / dz
                if dz > 0:
                    t0 = max(t0, t_cross)
                else:
                    t1 = min(t1, t_cross)
        if self.z_max_m is not None:
            z_hi = self.z_max_m + _EPS
            if z_seg_min > z_hi:
                return None
            if abs(dz) > 1e-15:
                t_cross = (z_hi - start.z_m) / dz
                if dz > 0:
                    t1 = min(t1, t_cross)
                else:
                    t0 = max(t0, t_cross)
        if t0 > t1 + 1e-12:
            return None
        return (max(0.0, min(1.0, t0)), max(0.0, min(1.0, t1)))

    def contains_point(self, pt: Point3D) -> bool:
        """Return True if point is strictly inside OR on the boundary of the zone (fail-closed)."""
        if not self._z_contains(pt.z_m):
            return False
        if self.shape == "circle":
            assert self.center_x_m is not None and self.center_y_m is not None and self.radius_m is not None
            dist = math.hypot(pt.x_m - self.center_x_m, pt.y_m - self.center_y_m)
            return dist <= self.radius_m + _EPS
        return _point_in_or_on_polygon(pt.x_m, pt.y_m, self.vertices)

    def intersects_segment(self, start: Point3D, end: Point3D) -> bool:
        """Return True if the 3D segment touches or crosses this geofence zone."""
        clipped = self._clip_segment_z(start, end)
        if clipped is None:
            return False
        t0, t1 = clipped
        ax = start.x_m + t0 * (end.x_m - start.x_m)
        ay = start.y_m + t0 * (end.y_m - start.y_m)
        bx = start.x_m + t1 * (end.x_m - start.x_m)
        by = start.y_m + t1 * (end.y_m - start.y_m)

        if self.shape == "circle":
            assert self.center_x_m is not None and self.center_y_m is not None and self.radius_m is not None
            dist = _segment_distance_to_point(ax, ay, bx, by, self.center_x_m, self.center_y_m)
            if not math.isfinite(dist):
                raise ValidationError("non-finite segment-to-circle distance")
            return dist <= self.radius_m + _EPS

        if _point_in_or_on_polygon(ax, ay, self.vertices) or _point_in_or_on_polygon(bx, by, self.vertices):
            return True
        n = len(self.vertices)
        for i in range(n):
            cx, cy = self.vertices[i]
            dx, dy = self.vertices[(i + 1) % n]
            if _segments_intersect(ax, ay, bx, by, cx, cy, dx, dy):
                return True
        return False


@dataclass(frozen=True)
class GeofenceHit:
    """Single geofence touch/crossing event."""

    zone_id: str
    kind: str
    hazard: str
    subject: str
    reason: str
    max_speed_mps: float | None = None


class GeofenceEvaluator:
    """Deterministic evaluator for a collection of exclusion and caution zones."""

    def __init__(self, zones: Sequence[GeofenceZone]) -> None:
        seen_ids: set[str] = set()
        validated: list[GeofenceZone] = []
        for zone in zones:
            if not isinstance(zone, GeofenceZone):
                raise ValidationError("zones must contain GeofenceZone instances")
            if zone.zone_id in seen_ids:
                raise ValidationError(f"duplicate geofence zone_id '{zone.zone_id}'")
            seen_ids.add(zone.zone_id)
            validated.append(zone)
        self._zones = tuple(validated)

    @property
    def zones(self) -> tuple[GeofenceZone, ...]:
        return self._zones

    def check_point(self, pt: Point3D, *, subject: str) -> list[GeofenceHit]:
        hits: list[GeofenceHit] = []
        for zone in self._zones:
            if zone.contains_point(pt):
                hits.append(
                    GeofenceHit(
                        zone_id=zone.zone_id,
                        kind=zone.kind,
                        hazard=zone.hazard,
                        subject=subject,
                        reason=f"{subject} is inside or on boundary of {zone.kind} zone '{zone.zone_id}' ({zone.hazard})",
                        max_speed_mps=zone.max_speed_mps,
                    )
                )
        return hits

    def check_segment(self, start: Point3D, end: Point3D, *, subject: str) -> list[GeofenceHit]:
        hits: list[GeofenceHit] = []
        for zone in self._zones:
            if zone.intersects_segment(start, end):
                hits.append(
                    GeofenceHit(
                        zone_id=zone.zone_id,
                        kind=zone.kind,
                        hazard=zone.hazard,
                        subject=subject,
                        reason=f"transit segment {subject} intersects {zone.kind} zone '{zone.zone_id}' ({zone.hazard})",
                        max_speed_mps=zone.max_speed_mps,
                    )
                )
        return hits


def _validate_simple_polygon(vertices: Sequence[tuple[float, float]]) -> None:
    """Reject duplicate vertices, zero-length edges, zero-area rings, and self-intersections."""
    n = len(vertices)
    for i in range(n):
        ax, ay = vertices[i]
        bx, by = vertices[(i + 1) % n]
        if math.hypot(bx - ax, by - ay) <= _EPS:
            raise ValidationError(f"polygon geofence contains zero-length edge at vertex {i}")
        for j in range(i + 1, n):
            cx, cy = vertices[j]
            if math.hypot(cx - ax, cy - ay) <= _EPS:
                raise ValidationError(f"polygon geofence contains repeated vertex ({i} and {j})")

    area = _polygon_signed_area(vertices)
    if not math.isfinite(area) or abs(area) <= _EPS:
        raise ValidationError("polygon geofence must have finite non-zero area")

    # Adjacent edges must not fold back 180 degrees onto each other.
    for i in range(n):
        ax, ay = vertices[i]
        bx, by = vertices[(i + 1) % n]
        cx, cy = vertices[(i + 2) % n]
        if _orientation(ax, ay, bx, by, cx, cy) == 0:
            dot = (bx - ax) * (cx - bx) + (by - ay) * (cy - by)
            if dot < 0.0:
                raise ValidationError(f"polygon geofence folds back collinearly at vertex {(i + 1) % n}")

    # Non-adjacent edges must not intersect or touch.
    for i in range(n):
        ax, ay = vertices[i]
        bx, by = vertices[(i + 1) % n]
        for j in range(i + 1, n):
            if j == (i + 1) % n or (j + 1) % n == i:
                continue
            cx, cy = vertices[j]
            dx, dy = vertices[(j + 1) % n]
            if _segments_intersect(ax, ay, bx, by, cx, cy, dx, dy):
                raise ValidationError(
                    f"polygon geofence is self-intersecting between edges {i} and {j}"
                )


def _polygon_signed_area(vertices: Sequence[tuple[float, float]]) -> float:
    area = 0.0
    n = len(vertices)
    for i in range(n):
        x1, y1 = vertices[i]
        x2, y2 = vertices[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def _point_on_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> bool:
    cross = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    if abs(cross) > _EPS * max(1.0, math.hypot(bx - ax, by - ay)):
        return False
    return (
        min(ax, bx) - _EPS <= px <= max(ax, bx) + _EPS
        and min(ay, by) - _EPS <= py <= max(ay, by) + _EPS
    )


def _point_in_or_on_polygon(px: float, py: float, vertices: Sequence[tuple[float, float]]) -> bool:
    n = len(vertices)
    inside = False
    for i in range(n):
        ax, ay = vertices[i]
        bx, by = vertices[(i + 1) % n]
        if _point_on_segment(px, py, ax, ay, bx, by):
            return True
        if (ay > py) != (by > py):
            x_intersect = ax + (py - ay) * (bx - ax) / (by - ay)
            if px < x_intersect:
                inside = not inside
    return inside


def _orientation(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> int:
    val = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    if abs(val) <= _EPS:
        return 0
    return 1 if val > 0 else -1


def _segments_intersect(
    ax: float,
    ay: float,
    bx: float,
    by: float,
    cx: float,
    cy: float,
    dx: float,
    dy: float,
) -> bool:
    o1 = _orientation(ax, ay, bx, by, cx, cy)
    o2 = _orientation(ax, ay, bx, by, dx, dy)
    o3 = _orientation(cx, cy, dx, dy, ax, ay)
    o4 = _orientation(cx, cy, dx, dy, bx, by)

    if o1 != o2 and o3 != o4:
        return True
    if o1 == 0 and _point_on_segment(cx, cy, ax, ay, bx, by):
        return True
    if o2 == 0 and _point_on_segment(dx, dy, ax, ay, bx, by):
        return True
    if o3 == 0 and _point_on_segment(ax, ay, cx, cy, dx, dy):
        return True
    if o4 == 0 and _point_on_segment(bx, by, cx, cy, dx, dy):
        return True
    return False


def _segment_distance_to_point(
    ax: float, ay: float, bx: float, by: float, px: float, py: float
) -> float:
    dx = bx - ax
    dy = by - ay
    seg_len = math.hypot(dx, dy)
    if seg_len <= _EPS:
        return min(math.hypot(px - ax, py - ay), math.hypot(px - bx, py - by))
    # Normalized direction avoids intermediate dx*dx + dy*dy overflow on large coordinates.
    ux = dx / seg_len
    uy = dy / seg_len
    proj = (px - ax) * ux + (py - ay) * uy
    clamped = max(0.0, min(seg_len, proj))
    proj_x = ax + clamped * ux
    proj_y = ay + clamped * uy
    return math.hypot(px - proj_x, py - proj_y)
