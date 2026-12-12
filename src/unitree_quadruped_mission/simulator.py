"""Real-time quadruped inspection mission state machine simulator (oilfield & substation digital twin)."""

from __future__ import annotations

import collections
import math
import threading
import time
from typing import Any, Deque, Dict, List, Optional

from .geofence import GeofenceEvaluator, Point3D
from .inspection_schema import (
    CH4_CRITICAL_LEL_PCT,
    CO_CRITICAL_PPM,
    DEFAULT_THERMAL_CRITICAL_TEMP_C,
    H2S_CRITICAL_PPM,
    O2_MAX_SAFE_PCT,
    O2_MIN_SAFE_PCT,
    validate_inspection_report,
)
from .json_io import strict_json_dumps
from .nav2_export import export_audit_report_markdown, export_nav2_follow_waypoints_yaml, export_nav2_keepout_yaml
from .planner import InspectionMission, validate_mission
from .profiles import ValidationError, get_profile

BUILTIN_PRESET_DICTS: Dict[str, Dict[str, Any]] = {
    "oilfield": {
        "mission_id": "oilfield-pad04-b2ex-loop-01",
        "robot_model": "B2-Ex",
        "site_hazard_class": "oilfield_zone1_explosive",
        "payload_mass_kg": 12.5,
        "start_battery_pct": 94.0,
        "geofences": [
            {
                "zone_id": "flare-pit-exclusion",
                "kind": "exclusion",
                "shape": "polygon",
                "hazard": "open_flare_radiation",
                "vertices": [[10.0, 10.0], [20.0, 10.0], [20.0, 20.0], [10.0, 20.0]],
            },
            {
                "zone_id": "separator-valve-caution",
                "kind": "caution",
                "shape": "circle",
                "hazard": "pressurized_manifold",
                "center_x_m": 25.0,
                "center_y_m": 5.0,
                "radius_m": 4.0,
                "max_speed_mps": 0.8,
            },
        ],
        "waypoints": [
            {"waypoint_id": "dock_0", "x_m": 0.0, "y_m": 0.0, "z_m": 0.0, "task_type": "dock", "dwell_s": 2.0},
            {"waypoint_id": "manifold_north_bypass", "x_m": 5.0, "y_m": 5.0, "z_m": 0.2, "task_type": "gas_sniff", "dwell_s": 4.0, "max_speed_mps": 1.0, "step_height_m": 0.12},
            {"waypoint_id": "separator_gauge_01", "x_m": 25.0, "y_m": 5.0, "z_m": 0.4, "task_type": "analog_gauge", "dwell_s": 5.0, "max_speed_mps": 0.75},
            {"waypoint_id": "compressor_thermal_02", "x_m": 26.0, "y_m": 24.0, "z_m": 0.5, "task_type": "thermal_hotspot", "dwell_s": 5.0, "max_speed_mps": 0.8},
            {"waypoint_id": "west_corridor_return", "x_m": 4.0, "y_m": 24.0, "z_m": 0.2, "task_type": "transit", "dwell_s": 0.0, "max_speed_mps": 1.0},
            {"waypoint_id": "dock_return", "x_m": 0.0, "y_m": 0.0, "z_m": 0.0, "task_type": "dock", "dwell_s": 2.0, "max_speed_mps": 1.0},
        ],
    },
    "substation": {
        "mission_id": "substation-220kv-as2w-loop-01",
        "robot_model": "As2-W",
        "site_hazard_class": "substation_hv",
        "payload_mass_kg": 8.5,
        "start_battery_pct": 92.0,
        "geofences": [
            {
                "zone_id": "hv-busbar-exclusion",
                "kind": "exclusion",
                "shape": "polygon",
                "hazard": "220kv_live_busbar",
                "vertices": [[12.0, 8.0], [22.0, 8.0], [22.0, 18.0], [12.0, 18.0]],
            },
            {
                "zone_id": "sf6-breaker-caution",
                "kind": "caution",
                "shape": "circle",
                "hazard": "high_voltage_switchyard",
                "center_x_m": 28.0,
                "center_y_m": 5.0,
                "radius_m": 4.0,
                "max_speed_mps": 0.9,
            },
        ],
        "waypoints": [
            {"waypoint_id": "dock_substation", "x_m": 0.0, "y_m": 0.0, "z_m": 0.0, "task_type": "dock", "dwell_s": 2.0},
            {"waypoint_id": "transformer_bay_a", "x_m": 6.0, "y_m": 3.0, "z_m": 0.0, "task_type": "thermal_hotspot", "dwell_s": 4.0, "max_speed_mps": 1.2},
            {"waypoint_id": "sf6_breaker_gauge_01", "x_m": 28.0, "y_m": 5.0, "z_m": 0.0, "task_type": "analog_gauge", "dwell_s": 5.0, "max_speed_mps": 0.85},
            {"waypoint_id": "switchgear_gas_bay", "x_m": 28.0, "y_m": 24.0, "z_m": 0.0, "task_type": "gas_sniff", "dwell_s": 4.0, "max_speed_mps": 0.85},
            {"waypoint_id": "north_feeder_thermal", "x_m": 6.0, "y_m": 23.0, "z_m": 0.0, "task_type": "thermal_hotspot", "dwell_s": 4.0, "max_speed_mps": 1.2},
            {"waypoint_id": "dock_substation_return", "x_m": 0.0, "y_m": 0.0, "z_m": 0.0, "task_type": "dock", "dwell_s": 2.0, "max_speed_mps": 1.2},
        ],
    },
}


def load_preset_mission(preset_name: str) -> InspectionMission:
    key = preset_name.strip().lower()
    if key not in BUILTIN_PRESET_DICTS:
        raise ValidationError(f"Unknown mission preset '{preset_name}'; expected one of {sorted(BUILTIN_PRESET_DICTS)}")
    return InspectionMission.from_dict(BUILTIN_PRESET_DICTS[key])


class InspectionMissionSimulator:
    """Thread-safe 20 Hz quadruped inspection mission state machine & digital-twin simulator."""

    def __init__(
        self,
        mission: InspectionMission,
        *,
        preset_name: str = "custom",
        sim_speed: float = 2.5,
        sim_hz: float = 20.0,
    ) -> None:
        val = validate_mission(mission)
        if not val.passed:
            codes = ", ".join(v.code for v in val.violations)
            raise ValidationError(f"Mission '{mission.mission_id}' failed preflight validation: {codes}")
        if isinstance(sim_speed, bool) or not isinstance(sim_speed, (int, float)) or not math.isfinite(sim_speed) or not (0.25 <= float(sim_speed) <= 20.0):
            raise ValidationError("sim_speed must be a finite number in [0.25, 20.0]")
        if isinstance(sim_hz, bool) or not isinstance(sim_hz, (int, float)) or not math.isfinite(sim_hz) or not (5.0 <= float(sim_hz) <= 50.0):
            raise ValidationError("sim_hz must be a finite number in [5.0, 50.0]")

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sim_speed = float(sim_speed)
        self._sim_hz = float(sim_hz)
        self._started_mono = time.monotonic()

        self.estop_latched: bool = False
        self.estop_event_id: int = 0
        self._shutting_down: bool = False
        self._preset_name = preset_name
        self._load_mission_locked(mission, preset_name)

    def _load_mission_locked(self, mission: InspectionMission, preset_name: str) -> None:
        self._mission = mission
        self._preset_name = preset_name
        self._profile = get_profile(mission.robot_model)
        self._geofence = GeofenceEvaluator(mission.geofences)
        self._rth_threshold_pct = min(85.0, self._profile.min_return_battery_pct + 2.0)

        start_wp = mission.waypoints[0]
        self._x_m = start_wp.x_m
        self._y_m = start_wp.y_m
        self._z_m = start_wp.z_m
        self._yaw_rad = 0.0
        self._speed_mps = 0.0
        self._battery_pct = mission.start_battery_pct
        self._distance_m = 0.0

        self._state = "IDLE"  # IDLE | TRANSIT | INSPECTING | PAUSED | ALARM_PAUSED | RTH_LOW_BATTERY | ESTOP_LATCHED | COMPLETED
        self._pre_pause_state = "TRANSIT"
        self._pre_estop_state = "IDLE"
        self._active_wp_idx = 0
        self._visited_corridor: List[int] = [0]
        self._dwell_elapsed_s = 0.0
        self._rth_queue: List[int] = []
        self._skip_transit_only_indices: set[int] = set()

        self._wp_status: List[str] = ["DONE" if i == 0 else "PENDING" for i in range(len(mission.waypoints))]
        self._wp_retries: List[int] = [0 for _ in mission.waypoints]

        # Live sensors (nominal safe baseline)
        self._ambient_c = 24.0
        self._thermal_c = 34.0
        self._gas_ch4_lel = 0.8
        self._gas_h2s_ppm = 0.4
        self._gas_co_ppm = 2.0
        self._gas_o2_pct = 20.9

        self._injected_thermal_c: Optional[float] = None
        self._injected_h2s_ppm: Optional[float] = None
        self._active_alarm: Optional[Dict[str, Any]] = None

        self._capture_seq = 0
        self._thermal_captures: List[Dict[str, Any]] = []
        self._gauge_readings: List[Dict[str, Any]] = []
        self._gas_readings: List[Dict[str, Any]] = []
        self._alarm_events: List[Dict[str, Any]] = []
        self._rth_events: List[Dict[str, Any]] = []
        self._trail: Deque[List[float]] = collections.deque(maxlen=300)
        self._trail.append([round(self._x_m, 2), round(self._y_m, 2)])
        self._telemetry_log: Deque[Dict[str, Any]] = collections.deque(maxlen=400)
        self._last_tel_emit_mono = 0.0
        self._report_id = f"rpt-{mission.mission_id}-{int(time.time())}"
        # Record initial baseline gas check at dock so audit report always includes valid atmospheric baseline
        self._record_gas_capture_locked(start_wp.waypoint_id)
        self._record_telemetry_sample_locked(force=True)

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._shutting_down = False
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._loop, name="inspection-mission-sim", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._shutting_down = True
        self._stop_event.set()
        th = self._thread
        if th is not None and th.is_alive():
            th.join(timeout=2.0)

    def _loop(self) -> None:
        period = 1.0 / self._sim_hz
        last = time.monotonic()
        while not self._stop_event.is_set():
            self._stop_event.wait(period)
            now = time.monotonic()
            dt = min(0.15, max(0.005, now - last))
            last = now
            with self._lock:
                self._step_locked(dt)

    def _now_ms(self) -> int:
        return int(time.time() * 1000)

    def _next_capture_id_locked(self, prefix: str) -> str:
        self._capture_seq += 1
        return f"{prefix}-{self._capture_seq:04d}"

    def _record_gas_capture_locked(self, wp_id: str) -> None:
        self._gas_readings.append(
            {
                "capture_id": self._next_capture_id_locked("gas"),
                "waypoint_id": wp_id,
                "timestamp_ms": self._now_ms(),
                "ch4_lel_pct": round(self._gas_ch4_lel, 2),
                "h2s_ppm": round(self._gas_h2s_ppm, 2),
                "co_ppm": round(self._gas_co_ppm, 2),
                "o2_pct": round(self._gas_o2_pct, 2),
            }
        )

    def _record_waypoint_capture_locked(self, wp_idx: int) -> None:
        wp = self._mission.waypoints[wp_idx]
        ts = self._now_ms()
        if wp.task_type == "thermal_hotspot":
            max_t = round(self._thermal_c, 2)
            self._thermal_captures.append(
                {
                    "capture_id": self._next_capture_id_locked("thm"),
                    "waypoint_id": wp.waypoint_id,
                    "timestamp_ms": ts,
                    "ambient_c": self._ambient_c,
                    "min_temp_c": round(min(self._ambient_c, max_t - 4.0), 2),
                    "max_temp_c": max_t,
                    "emissivity": 0.95,
                }
            )
        elif wp.task_type == "analog_gauge":
            is_sf6 = self._mission.site_hazard_class == "substation_hv"
            self._gauge_readings.append(
                {
                    "capture_id": self._next_capture_id_locked("gug"),
                    "waypoint_id": wp.waypoint_id,
                    "timestamp_ms": ts,
                    "gauge_type": "sf6_mpa" if is_sf6 else "pressure_bar",
                    "unit": "MPa" if is_sf6 else "bar",
                    "value": 0.56 if is_sf6 else 14.2,
                    "min_limit": 0.50 if is_sf6 else 10.0,
                    "max_limit": 0.65 if is_sf6 else 18.0,
                    "confidence": 0.96,
                    "calibration_valid_until_ms": ts + 180 * 86400 * 1000,
                }
            )
        elif wp.task_type == "gas_sniff":
            self._record_gas_capture_locked(wp.waypoint_id)

    def _record_telemetry_sample_locked(self, *, force: bool = False) -> None:
        now = time.monotonic()
        if not force and (now - self._last_tel_emit_mono) < 0.5:
            return
        self._last_tel_emit_mono = now
        mode_map = {
            "IDLE": "docked",
            "COMPLETED": "docked",
            "TRANSIT": "executing",
            "INSPECTING": "executing",
            "PAUSED": "paused",
            "ALARM_PAUSED": "abort",
            "RTH_LOW_BATTERY": "return_to_dock",
            "ESTOP_LATCHED": "estop",
        }
        self._telemetry_log.append(
            {
                "timestamp_ms": self._now_ms(),
                "x_m": round(self._x_m, 3),
                "y_m": round(self._y_m, 3),
                "z_m": round(self._z_m, 3),
                "speed_mps": round(self._speed_mps, 3),
                "battery_pct": round(self._battery_pct, 2),
                "mode": mode_map.get(self._state, "paused"),
                "estop_active": self.estop_latched,
                "gas_ch4_lel_pct": round(self._gas_ch4_lel, 2),
                "gas_h2s_ppm": round(self._gas_h2s_ppm, 2),
                "gas_co_ppm": round(self._gas_co_ppm, 2),
                "gas_o2_pct": round(self._gas_o2_pct, 2),
                "max_thermal_c": round(self._thermal_c, 2),
            }
        )

    def _update_sensors_locked(self) -> None:
        # Smooth nominal readings unless a fault is actively injected
        phase = time.monotonic() * 0.6
        self._thermal_c = self._injected_thermal_c if self._injected_thermal_c is not None else round(36.0 + 3.0 * math.sin(phase), 1)
        self._gas_h2s_ppm = self._injected_h2s_ppm if self._injected_h2s_ppm is not None else round(0.4 + 0.2 * abs(math.sin(phase)), 2)
        self._gas_ch4_lel = round(0.8 + 0.3 * abs(math.cos(phase)), 2)
        self._gas_co_ppm = round(2.0 + 0.4 * abs(math.sin(phase * 0.7)), 2)
        self._gas_o2_pct = 20.9

    def _trigger_alarm_locked(self, code: str, detail: str) -> None:
        wp_id = self._mission.waypoints[self._active_wp_idx].waypoint_id
        ev = {
            "timestamp_ms": self._now_ms(),
            "code": code,
            "waypoint_id": wp_id,
            "detail": detail,
            "acknowledged": False,
        }
        self._active_alarm = ev
        self._alarm_events.append(ev)
        if self._state in ("TRANSIT", "INSPECTING", "RTH_LOW_BATTERY"):
            self._pre_pause_state = self._state
            self._state = "ALARM_PAUSED"
            self._speed_mps = 0.0
            if 0 < self._active_wp_idx < len(self._mission.waypoints) - 1:
                self._wp_status[self._active_wp_idx] = "ALARM"
        self._record_gas_capture_locked(wp_id)
        if code == "THERMAL_CRITICAL_ALARM":
            self._thermal_captures.append(
                {
                    "capture_id": self._next_capture_id_locked("thm"),
                    "waypoint_id": wp_id,
                    "timestamp_ms": self._now_ms(),
                    "ambient_c": self._ambient_c,
                    "min_temp_c": self._ambient_c,
                    "max_temp_c": round(self._thermal_c, 2),
                    "emissivity": 0.95,
                }
            )
        self._record_telemetry_sample_locked(force=True)

    def _plan_safe_rth_locked(self, reason: str) -> None:
        """Build or preserve a geofence-safe return path retracing ONLY actually traversed corridor waypoints to dock_0."""
        already_in_rth = self._state == "RTH_LOW_BATTERY" and bool(self._rth_queue)
        if not already_in_rth:
            rev: List[int] = []
            for idx in reversed(self._visited_corridor):
                if not rev or rev[-1] != idx:
                    rev.append(idx)
            if not rev or rev[-1] != 0:
                rev.append(0)
            self._rth_queue = rev
        self._state = "RTH_LOW_BATTERY"
        self._rth_events.append(
            {
                "timestamp_ms": self._now_ms(),
                "reason": reason,
                "battery_pct": round(self._battery_pct, 2),
                "from_pos": [round(self._x_m, 2), round(self._y_m, 2)],
                "route_indices": list(self._rth_queue),
                "preserved_existing_route": already_in_rth,
            }
        )
        self._record_telemetry_sample_locked(force=True)

    def _effective_speed_locked(self, requested_mps: float) -> float:
        cap_speed = min(requested_mps, self._profile.max_speed_mps)
        for hit in self._geofence.check_point(Point3D(self._x_m, self._y_m, self._z_m), subject="robot"):
            if hit.kind == "caution" and hit.max_speed_mps is not None:
                cap_speed = min(cap_speed, hit.max_speed_mps)
        return cap_speed

    def _step_locked(self, dt: float) -> None:
        self._update_sensors_locked()

        if self.estop_latched:
            self._state = "ESTOP_LATCHED"
            self._speed_mps = 0.0
            return

        if self._state in ("IDLE", "PAUSED", "ALARM_PAUSED", "COMPLETED"):
            self._speed_mps = 0.0
            return

        # 1. Check critical thermal / gas alarms during active mission AND RTH retreat
        if self._state in ("TRANSIT", "INSPECTING", "RTH_LOW_BATTERY") and self._active_alarm is None:
            if self._thermal_c >= DEFAULT_THERMAL_CRITICAL_TEMP_C:
                self._trigger_alarm_locked("THERMAL_CRITICAL_ALARM", f"Peak thermal {self._thermal_c:.1f} C >= {DEFAULT_THERMAL_CRITICAL_TEMP_C:.1f} C")
                return
            if self._gas_h2s_ppm >= H2S_CRITICAL_PPM:
                self._trigger_alarm_locked("GAS_H2S_CRITICAL_ALARM", f"H2S {self._gas_h2s_ppm:.1f} ppm >= {H2S_CRITICAL_PPM:.1f} ppm")
                return
            if self._gas_ch4_lel >= CH4_CRITICAL_LEL_PCT:
                self._trigger_alarm_locked("GAS_CH4_CRITICAL_ALARM", f"CH4 {self._gas_ch4_lel:.1f}% LEL >= {CH4_CRITICAL_LEL_PCT:.1f}% LEL")
                return
            if self._gas_co_ppm >= CO_CRITICAL_PPM or not (O2_MIN_SAFE_PCT <= self._gas_o2_pct <= O2_MAX_SAFE_PCT):
                self._trigger_alarm_locked("GAS_ATMOSPHERE_ALARM", f"CO={self._gas_co_ppm:.1f} ppm O2={self._gas_o2_pct:.1f}%")
                return

        # 2. Check automatic low-battery Return-To-Home trigger
        if self._state in ("TRANSIT", "INSPECTING") and self._battery_pct <= self._rth_threshold_pct:
            self._plan_safe_rth_locked(f"AUTO_LOW_BATTERY ({self._battery_pct:.1f}% <= {self._rth_threshold_pct:.1f}%)")

        sim_dt = dt * self._sim_speed
        drain_per_s = (100.0 / (self._profile.max_endurance_min * 60.0)) * (1.25 if self._state in ("TRANSIT", "RTH_LOW_BATTERY") else 0.7)
        self._battery_pct = max(0.0, self._battery_pct - drain_per_s * sim_dt)

        if self._state == "RTH_LOW_BATTERY":
            if not self._rth_queue:
                self._state = "COMPLETED"
                self._speed_mps = 0.0
                self._record_telemetry_sample_locked(force=True)
                return
            target_idx = self._rth_queue[0]
            wp = self._mission.waypoints[target_idx]
            rth_req = wp.max_speed_mps if wp.max_speed_mps is not None else self._profile.nominal_speed_mps
            eff_speed = self._effective_speed_locked(min(rth_req, self._profile.nominal_speed_mps))
            arrived = self._advance_toward_locked(wp.x_m, wp.y_m, wp.z_m, eff_speed, sim_dt)
            if arrived:
                self._rth_queue.pop(0)
                if not self._rth_queue:
                    self._active_wp_idx = 0
                    self._visited_corridor = [0]
                    self._state = "COMPLETED"
                    self._speed_mps = 0.0
                    self._record_telemetry_sample_locked(force=True)
            else:
                self._record_telemetry_sample_locked()
            return

        if self._state == "TRANSIT":
            wp = self._mission.waypoints[self._active_wp_idx]
            cap_speed = wp.max_speed_mps if wp.max_speed_mps is not None else self._profile.nominal_speed_mps
            eff_speed = self._effective_speed_locked(cap_speed)
            arrived = self._advance_toward_locked(wp.x_m, wp.y_m, wp.z_m, eff_speed, sim_dt)
            if arrived:
                if not self._visited_corridor or self._visited_corridor[-1] != self._active_wp_idx:
                    self._visited_corridor.append(self._active_wp_idx)
                if self._active_wp_idx in self._skip_transit_only_indices:
                    self._skip_transit_only_indices.discard(self._active_wp_idx)
                    self._advance_to_next_waypoint_locked()
                elif wp.dwell_s > 0.0:
                    self._state = "INSPECTING"
                    self._dwell_elapsed_s = 0.0
                    self._speed_mps = 0.0
                    self._wp_status[self._active_wp_idx] = "ACTIVE"
                else:
                    self._wp_status[self._active_wp_idx] = "DONE"
                    self._record_waypoint_capture_locked(self._active_wp_idx)
                    self._advance_to_next_waypoint_locked()
                self._record_telemetry_sample_locked(force=True)
            else:
                self._record_telemetry_sample_locked()
            return

        if self._state == "INSPECTING":
            self._speed_mps = 0.0
            wp = self._mission.waypoints[self._active_wp_idx]
            self._dwell_elapsed_s += sim_dt
            if self._dwell_elapsed_s >= wp.dwell_s:
                self._wp_status[self._active_wp_idx] = "DONE"
                self._record_waypoint_capture_locked(self._active_wp_idx)
                self._advance_to_next_waypoint_locked()
                self._record_telemetry_sample_locked(force=True)

    def _advance_toward_locked(self, tx: float, ty: float, tz: float, speed_mps: float, sim_dt: float) -> bool:
        dx = tx - self._x_m
        dy = ty - self._y_m
        dz = tz - self._z_m
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        cur_pt = Point3D(self._x_m, self._y_m, self._z_m)
        if dist <= 0.08:
            target_pt = Point3D(tx, ty, tz)
            if any(h.kind == "exclusion" for h in self._geofence.check_segment(cur_pt, target_pt, subject="sim_snap")):
                self._speed_mps = 0.0
                self._trigger_alarm_locked("GEOFENCE_EXCLUSION_GUARD", "Simulated arrival snap blocked before exclusion geofence.")
                return False
            self._x_m, self._y_m, self._z_m = tx, ty, tz
            self._speed_mps = 0.0
            return True
        self._yaw_rad = math.atan2(dy, dx)
        step = min(dist, speed_mps * sim_dt)
        ratio = step / dist
        nx = self._x_m + dx * ratio
        ny = self._y_m + dy * ratio
        nz = self._z_m + dz * ratio
        # Hard fail-closed geofence guard: NEVER enter an exclusion zone!
        if any(h.kind == "exclusion" for h in self._geofence.check_segment(cur_pt, Point3D(nx, ny, nz), subject="sim_step")):
            self._speed_mps = 0.0
            self._trigger_alarm_locked("GEOFENCE_EXCLUSION_GUARD", "Simulated motion step blocked before exclusion geofence.")
            return False
        self._x_m, self._y_m, self._z_m = nx, ny, nz
        self._distance_m += step
        self._speed_mps = speed_mps
        if not self._trail or math.hypot(self._x_m - self._trail[-1][0], self._y_m - self._trail[-1][1]) >= 0.4:
            self._trail.append([round(self._x_m, 2), round(self._y_m, 2)])
        return False

    def _advance_to_next_waypoint_locked(self) -> None:
        if self._active_wp_idx + 1 >= len(self._mission.waypoints):
            self._state = "COMPLETED"
            self._speed_mps = 0.0
            return
        self._active_wp_idx += 1
        self._state = "TRANSIT"
        self._wp_status[self._active_wp_idx] = "ACTIVE"

    # ---------------- Operator Commands ----------------

    def get_health(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "version": "2.1.0",
                "mission_id": self._mission.mission_id,
                "robot_model": self._mission.robot_model,
                "preset": self._preset_name,
                "mission_state": self._state,
                "estop_latched": self.estop_latched,
                "estop_event_id": self.estop_event_id,
                "uptime_s": round(time.monotonic() - self._started_mono, 2),
            }

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            wps = [
                {
                    "index": i,
                    "waypoint_id": w.waypoint_id,
                    "x_m": w.x_m,
                    "y_m": w.y_m,
                    "z_m": w.z_m,
                    "task_type": w.task_type,
                    "dwell_s": w.dwell_s,
                    "status": self._wp_status[i],
                    "retries": self._wp_retries[i],
                }
                for i, w in enumerate(self._mission.waypoints)
            ]
            zones = [
                {
                    "zone_id": z.zone_id,
                    "kind": z.kind,
                    "shape": z.shape,
                    "hazard": z.hazard,
                    "vertices": [list(v) for v in z.vertices],
                    "center_x_m": z.center_x_m,
                    "center_y_m": z.center_y_m,
                    "radius_m": z.radius_m,
                    "max_speed_mps": z.max_speed_mps,
                }
                for z in self._mission.geofences
            ]
            return {
                "schema": "guma_inspection_twin_state/2.0",
                "preset": self._preset_name,
                "mission_id": self._mission.mission_id,
                "robot_model": self._mission.robot_model,
                "site_hazard_class": self._mission.site_hazard_class,
                "mission_state": self._state,
                "estop_latched": self.estop_latched,
                "estop_event_id": self.estop_event_id,
                "active_waypoint_index": self._active_wp_idx,
                "active_waypoint_id": self._mission.waypoints[self._active_wp_idx].waypoint_id,
                "pose": {
                    "x_m": round(self._x_m, 2),
                    "y_m": round(self._y_m, 2),
                    "z_m": round(self._z_m, 2),
                    "yaw_deg": round(math.degrees(self._yaw_rad), 1),
                    "speed_mps": round(self._speed_mps, 2),
                },
                "battery_pct": round(self._battery_pct, 1),
                "rth_threshold_pct": round(self._rth_threshold_pct, 1),
                "distance_traveled_m": round(self._distance_m, 2),
                "sensors": {
                    "ambient_c": self._ambient_c,
                    "peak_thermal_c": round(self._thermal_c, 1),
                    "ch4_lel_pct": round(self._gas_ch4_lel, 2),
                    "h2s_ppm": round(self._gas_h2s_ppm, 2),
                    "co_ppm": round(self._gas_co_ppm, 2),
                    "o2_pct": round(self._gas_o2_pct, 2),
                },
                "active_alarm": dict(self._active_alarm) if self._active_alarm else None,
                "alarm_count": len(self._alarm_events),
                "rth_count": len(self._rth_events),
                "captures_count": len(self._thermal_captures) + len(self._gauge_readings) + len(self._gas_readings),
                "waypoints": wps,
                "geofences": zones,
                "trail": list(self._trail),
            }

    def cmd_start(self) -> Dict[str, Any]:
        with self._lock:
            if self.estop_latched:
                return {"accepted": False, "status": "BLOCKED_ESTOP_LATCHED", "estop_latched": True, "estop_event_id": self.estop_event_id}
            if self._active_alarm is not None:
                return {"accepted": False, "status": "BLOCKED_ACTIVE_ALARM", "active_alarm": dict(self._active_alarm)}
            if self._state == "COMPLETED":
                self._load_mission_locked(self._mission, self._preset_name)
            if self._state == "IDLE":
                self._active_wp_idx = 1
                self._state = "TRANSIT"
                self._wp_status[1] = "ACTIVE"
            elif self._state == "PAUSED":
                self._state = self._pre_pause_state
            return {"accepted": True, "status": "MISSION_RUNNING", "mission_state": self._state}

    def cmd_pause(self) -> Dict[str, Any]:
        with self._lock:
            if self.estop_latched:
                return {"accepted": False, "status": "BLOCKED_ESTOP_LATCHED", "estop_latched": True, "estop_event_id": self.estop_event_id}
            if self._state in ("TRANSIT", "INSPECTING", "RTH_LOW_BATTERY"):
                self._pre_pause_state = self._state
                self._state = "PAUSED"
                self._speed_mps = 0.0
                return {"accepted": True, "status": "MISSION_PAUSED", "mission_state": self._state}
            return {"accepted": False, "status": "NOT_RUNNING", "mission_state": self._state}

    def cmd_resume(self) -> Dict[str, Any]:
        with self._lock:
            if self.estop_latched:
                return {"accepted": False, "status": "BLOCKED_ESTOP_LATCHED", "estop_latched": True, "estop_event_id": self.estop_event_id}
            if self._active_alarm is not None:
                return {"accepted": False, "status": "BLOCKED_UNACKNOWLEDGED_ALARM", "active_alarm": dict(self._active_alarm)}
            if self._state in ("PAUSED", "ALARM_PAUSED"):
                self._state = self._pre_pause_state if self._pre_pause_state in ("TRANSIT", "INSPECTING", "RTH_LOW_BATTERY") else "TRANSIT"
                return {"accepted": True, "status": "MISSION_RESUMED", "mission_state": self._state}
            return {"accepted": False, "status": "NOT_PAUSED", "mission_state": self._state}

    def cmd_retry_waypoint(self, waypoint_index: Optional[int] = None) -> Dict[str, Any]:
        with self._lock:
            if self.estop_latched:
                return {"accepted": False, "status": "BLOCKED_ESTOP_LATCHED", "estop_latched": True, "estop_event_id": self.estop_event_id}
            if self._active_alarm is not None:
                return {"accepted": False, "status": "BLOCKED_UNACKNOWLEDGED_ALARM"}
            idx = self._active_wp_idx if waypoint_index is None else waypoint_index
            if isinstance(idx, bool) or not isinstance(idx, int) or not (1 <= idx <= len(self._mission.waypoints) - 2):
                raise ValidationError(f"waypoint_index must be an inspectable waypoint in [1, {len(self._mission.waypoints) - 2}]")
            cur_pt = Point3D(self._x_m, self._y_m, self._z_m)
            target_wp = self._mission.waypoints[idx]
            if any(h.kind == "exclusion" for h in self._geofence.check_segment(cur_pt, target_wp.point, subject="retry_reroute")):
                return {
                    "accepted": False,
                    "status": "BLOCKED_GEOFENCE_REROUTE",
                    "reason": f"Direct reroute to '{target_wp.waypoint_id}' crosses an exclusion geofence.",
                }
            self._wp_retries[idx] += 1
            self._wp_status[idx] = "ACTIVE"
            self._active_wp_idx = idx
            self._rth_queue.clear()
            self._dwell_elapsed_s = 0.0
            self._skip_transit_only_indices.discard(idx)
            self._state = "TRANSIT"
            return {
                "accepted": True,
                "status": "WAYPOINT_RETRY_SCHEDULED",
                "waypoint_index": idx,
                "waypoint_id": target_wp.waypoint_id,
                "retries": self._wp_retries[idx],
            }

    def cmd_skip_waypoint(self, waypoint_index: Optional[int] = None) -> Dict[str, Any]:
        with self._lock:
            if self.estop_latched:
                return {"accepted": False, "status": "BLOCKED_ESTOP_LATCHED", "estop_latched": True, "estop_event_id": self.estop_event_id}
            if self._active_alarm is not None:
                return {"accepted": False, "status": "BLOCKED_UNACKNOWLEDGED_ALARM"}
            idx = self._active_wp_idx if waypoint_index is None else waypoint_index
            if isinstance(idx, bool) or not isinstance(idx, int) or not (1 <= idx <= len(self._mission.waypoints) - 2):
                raise ValidationError(f"Cannot skip dock waypoints; waypoint_index must be in [1, {len(self._mission.waypoints) - 2}]")
            if idx != self._active_wp_idx:
                return {
                    "accepted": False,
                    "status": "ONLY_ACTIVE_WAYPOINT_SKIPPABLE",
                    "reason": f"Only active waypoint index {self._active_wp_idx} may be skipped safely.",
                }
            self._wp_status[idx] = "SKIPPED"
            next_idx = idx + 1
            next_wp = self._mission.waypoints[next_idx]
            cur_pt = Point3D(self._x_m, self._y_m, self._z_m)
            shortcut_blocked = any(
                h.kind == "exclusion" for h in self._geofence.check_segment(cur_pt, next_wp.point, subject="skip_shortcut")
            )
            if shortcut_blocked:
                self._skip_transit_only_indices.add(idx)
                self._state = "TRANSIT"
                mode = "SKIPPED_VIA_SAFE_CORNER"
            else:
                self._active_wp_idx = next_idx
                self._wp_status[next_idx] = "ACTIVE"
                self._dwell_elapsed_s = 0.0
                self._state = "TRANSIT"
                mode = "WAYPOINT_SKIPPED"
            return {
                "accepted": True,
                "status": mode,
                "skipped_waypoint_id": self._mission.waypoints[idx].waypoint_id,
                "next_waypoint_id": self._mission.waypoints[self._active_wp_idx].waypoint_id,
            }

    def cmd_trigger_rth(self, reason: str = "OPERATOR_RTH") -> Dict[str, Any]:
        with self._lock:
            if self.estop_latched:
                return {"accepted": False, "status": "BLOCKED_ESTOP_LATCHED", "estop_latched": True, "estop_event_id": self.estop_event_id}
            if self._state in ("IDLE", "COMPLETED"):
                return {"accepted": False, "status": "ALREADY_AT_DOCK", "mission_state": self._state}
            if self._active_alarm is not None:
                self._active_alarm["acknowledged"] = True
                self._active_alarm = None
            self._injected_thermal_c = None
            self._injected_h2s_ppm = None
            self._plan_safe_rth_locked(reason)
            return {
                "accepted": True,
                "status": "RTH_INITIATED",
                "mission_state": self._state,
                "rth_route_indices": list(self._rth_queue),
            }

    def cmd_inject_fault(self, fault_type: str) -> Dict[str, Any]:
        key = fault_type.strip().lower()
        with self._lock:
            if key == "thermal_hotspot":
                self._injected_thermal_c = 94.5
                self._thermal_c = 94.5
                if self._state in ("TRANSIT", "INSPECTING", "RTH_LOW_BATTERY"):
                    self._trigger_alarm_locked("THERMAL_CRITICAL_ALARM", "Injected thermal hotspot 94.5 C >= 85.0 C")
                return {"accepted": True, "status": "FAULT_INJECTED_THERMAL", "mission_state": self._state}
            if key == "gas_h2s":
                self._injected_h2s_ppm = 18.0
                self._gas_h2s_ppm = 18.0
                if self._state in ("TRANSIT", "INSPECTING", "RTH_LOW_BATTERY"):
                    self._trigger_alarm_locked("GAS_H2S_CRITICAL_ALARM", "Injected H2S plume 18.0 ppm >= 10.0 ppm")
                return {"accepted": True, "status": "FAULT_INJECTED_GAS_H2S", "mission_state": self._state}
            if key == "low_battery":
                self._battery_pct = max(5.0, self._rth_threshold_pct - 2.0)
                if self._state in ("TRANSIT", "INSPECTING", "PAUSED"):
                    self._plan_safe_rth_locked(f"AUTO_LOW_BATTERY ({self._battery_pct:.1f}% <= {self._rth_threshold_pct:.1f}%)")
                return {"accepted": True, "status": "FAULT_INJECTED_LOW_BATTERY", "battery_pct": round(self._battery_pct, 1), "mission_state": self._state}
            if key == "clear_injected_fault":
                self._injected_thermal_c = None
                self._injected_h2s_ppm = None
                return {"accepted": True, "status": "INJECTED_FAULTS_CLEARED"}
            raise ValidationError("fault_type must be one of: thermal_hotspot, gas_h2s, low_battery, clear_injected_fault")

    def cmd_ack_alarm(self) -> Dict[str, Any]:
        with self._lock:
            if self._active_alarm is None:
                return {"accepted": False, "status": "NO_ACTIVE_ALARM"}
            self._active_alarm["acknowledged"] = True
            self._active_alarm = None
            self._injected_thermal_c = None
            self._injected_h2s_ppm = None
            if self._state == "ALARM_PAUSED":
                self._state = "PAUSED"
            return {"accepted": True, "status": "ALARM_ACKNOWLEDGED", "mission_state": self._state}

    def cmd_estop(self) -> Dict[str, Any]:
        """Unconditional immediate zero-velocity E-stop — NEVER gated."""
        with self._lock:
            if not self.estop_latched:
                self._pre_estop_state = self._state
            self.estop_latched = True
            self.estop_event_id += 1
            self._state = "ESTOP_LATCHED"
            self._speed_mps = 0.0
            self._record_telemetry_sample_locked(force=True)
            return {
                "accepted": True,
                "status": "ESTOP_LATCHED",
                "estop_latched": True,
                "estop_event_id": self.estop_event_id,
            }

    def cmd_clear_estop(
        self,
        *,
        operator_confirmed: Any,
        fault_cleared: Any,
        estop_event_id: Any = None,
    ) -> Dict[str, Any]:
        if operator_confirmed is not True or fault_cleared is not True:
            return {
                "accepted": False,
                "status": "REJECTED_CLEAR_PRECONDITION",
                "reason": "Strict booleans operator_confirmed=true and fault_cleared=true are required.",
                "estop_latched": self.estop_latched,
                "estop_event_id": self.estop_event_id,
            }
        with self._lock:
            if not self.estop_latched:
                return {
                    "accepted": False,
                    "status": "ESTOP_NOT_LATCHED",
                    "reason": "E-stop is not currently latched.",
                    "estop_latched": False,
                    "estop_event_id": self.estop_event_id,
                }
            if isinstance(estop_event_id, bool) or not isinstance(estop_event_id, int) or estop_event_id != self.estop_event_id:
                return {
                    "accepted": False,
                    "status": "REJECTED_EVENT_ID_MISMATCH",
                    "reason": f"Exact current estop_event_id={self.estop_event_id} is required.",
                    "estop_latched": self.estop_latched,
                    "estop_event_id": self.estop_event_id,
                }
            if self._active_alarm is not None:
                return {
                    "accepted": False,
                    "status": "BLOCKED_UNACKNOWLEDGED_ALARM",
                    "estop_latched": True,
                    "estop_event_id": self.estop_event_id,
                }
            self.estop_latched = False
            if self._pre_estop_state in ("TRANSIT", "INSPECTING", "RTH_LOW_BATTERY"):
                self._pre_pause_state = self._pre_estop_state
                self._state = "PAUSED"
            elif self._pre_estop_state == "PAUSED":
                self._state = "PAUSED"
            else:
                self._state = "IDLE" if self._active_wp_idx == 0 else "PAUSED"
            return {
                "accepted": True,
                "status": "ESTOP_CLEARED",
                "estop_latched": False,
                "estop_event_id": self.estop_event_id,
                "mission_state": self._state,
                "resume_target_state": self._pre_pause_state,
            }

    def cmd_reset(self, preset: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            if self.estop_latched:
                return {"accepted": False, "status": "BLOCKED_ESTOP_LATCHED", "estop_latched": True, "estop_event_id": self.estop_event_id}
            if self._active_alarm is not None:
                return {"accepted": False, "status": "BLOCKED_UNACKNOWLEDGED_ALARM", "active_alarm": dict(self._active_alarm)}
            preserved_alarms = list(self._alarm_events)
            if preset is not None:
                new_mission = load_preset_mission(preset)
                val = validate_mission(new_mission)
                if not val.passed:
                    codes = ", ".join(v.code for v in val.violations)
                    raise ValidationError(f"Preset '{preset}' failed preflight validation: {codes}")
                self._load_mission_locked(new_mission, preset.strip().lower())
            else:
                self._load_mission_locked(self._mission, self._preset_name)
            self._alarm_events = preserved_alarms
            return {
                "accepted": True,
                "status": "MISSION_RESET",
                "preset": self._preset_name,
                "mission_id": self._mission.mission_id,
                "mission_state": self._state,
            }

    # ---------------- Export Helpers ----------------

    def export_nav2_yaml(self, frame_id: str = "map") -> str:
        with self._lock:
            mission = self._mission
        return export_nav2_follow_waypoints_yaml(mission, frame_id=frame_id)

    def export_nav2_keepout_yaml(self, frame_id: str = "map") -> str:
        with self._lock:
            mission = self._mission
        return export_nav2_keepout_yaml(mission, frame_id=frame_id)

    def get_audit_report(self) -> Dict[str, Any]:
        with self._lock:
            raw_report = {
                "report_id": self._report_id,
                "mission_id": self._mission.mission_id,
                "robot_model": self._mission.robot_model,
                "site_hazard_class": self._mission.site_hazard_class,
                "generated_at_ms": self._now_ms(),
                "thermal_captures": list(self._thermal_captures),
                "gauge_readings": list(self._gauge_readings),
                "gas_readings": list(self._gas_readings),
            }
            summary = validate_inspection_report(raw_report)
            return {
                "schema": "guma_inspection_audit_report/2.0",
                "report_id": self._report_id,
                "mission_id": self._mission.mission_id,
                "robot_model": self._mission.robot_model,
                "site_hazard_class": self._mission.site_hazard_class,
                "mission_state": self._state,
                "start_battery_pct": self._mission.start_battery_pct,
                "end_battery_pct": round(self._battery_pct, 2),
                "rth_battery_pct": round(self._rth_threshold_pct, 2),
                "distance_traveled_m": round(self._distance_m, 2),
                "estop_event_id": self.estop_event_id,
                "rth_events": list(self._rth_events),
                "alarm_events": list(self._alarm_events),
                "waypoints": [
                    {
                        "index": i,
                        "waypoint_id": w.waypoint_id,
                        "task_type": w.task_type,
                        "status": self._wp_status[i],
                        "retries": self._wp_retries[i],
                    }
                    for i, w in enumerate(self._mission.waypoints)
                ],
                "inspection_payload": raw_report,
                "schema_validation": summary.to_dict(),
            }

    def export_audit_markdown(self) -> str:
        return export_audit_report_markdown(self.get_audit_report())

    def export_telemetry_jsonl(self) -> str:
        with self._lock:
            rows = list(self._telemetry_log)
        return "\n".join(strict_json_dumps(r) for r in rows) + ("\n" if rows else "")
