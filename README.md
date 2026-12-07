# unitree-quadruped-inspection-mission

Zero-dependency Python 3.10+ mission planning, hazardous-zone geofence verification, industrial payload report validation, and offline fail-closed telemetry replay toolkit for **Unitree B2, B2-Ex, As2-W, and Go2-W** quadruped inspection deployments in oilfields, high-voltage substations, and emergency fire-response sites.

![Architecture](docs/architecture.svg)

## Why This Exists

Industrial quadruped deployments fail most often at the **mission-planning and safety-envelope boundary** before a single motor command reaches the field:

- Assigning a non-Ex-eligible model (`B2`, `As2-W`, `Go2-W`) to a Zone-1 oilfield loop instead of `B2-Ex`.
- Leaving out starting battery, payload mass, or a closed return-to-dock leg while assuming a route has sufficient reserve.
- Placing two individually valid waypoints whose straight transit leg slices through a flare pit, high-voltage bay, or toxic gas exclusion zone.
- Accepting duplicate JSON keys, silent `NaN`/`Inf` telemetry, missing gas channels, mismatched gauge units, self-weakened thermal alert thresholds, or contradictory `mode="estop"` + `estop_active=false` frames during post-mission audits.

`unitree-quadruped-inspection-mission` provides deterministic, zero-dependency, offline-verifiable safety gates and replay diagnostics that run cleanly in CI/CD, field laptops, or edge pre-flight checks.

> **Engineering Notice**: Built-in robot profiles (`B2`, `B2-Ex`, `As2-W`, `Go2-W`) are immutable, conservative software planning envelopes (e.g., `B2-Ex`: `1.0 m/s`, `30°`, `IP66`; `As2-W`: `15 kg` payload cap). They enforce **model eligibility**, not physical site certification. Operators must independently verify installed robot/payload ATEX/IECEx certificates, OEM datasheets, and physical clearances before live deployment.

## Key Capabilities

| Module | Responsibility |
| --- | --- |
| `json_io.py` | Strict JSON decoder and serializer (`strict_json_loads` / `strict_json_dumps`) rejecting duplicate keys, `NaN`/`Infinity`, oversized integers, and excessive nesting, with `allow_nan=False` output. |
| `profiles.py` | Strict finite-number and bounded-coordinate (`±1e6 m`) parsers plus an immutable `BUILTIN_PROFILES` registry (`B2`, `B2-Ex`, `As2-W`, `Go2-W`) where custom profiles may only tighten limits. |
| `geofence.py` | 2D/3D simple-polygon (rejecting self-intersections, repeated vertices, and collinear fold-backs) and circular geofences with boundary-inclusive checks, consistent Z-tolerance clipping, overflow-safe circle math, and **transit-segment intersection blocking**. |
| `planner.py` | Closed dock-to-dock waypoint validator: Zone-1 Ex model eligibility gate, fire-emergency heavy-duty gate, explicit starting battery & payload requirements, per-leg slope/step/speed/caution checks, and finite return-to-dock reserve budgeting. |
| `inspection_schema.py` | Deterministic report validator with report-wide `capture_id` uniqueness, trusted-policy thermal thresholds (captures cannot raise ceilings), gauge-type unit enforcement, calibration missing/expiry advisories, OCR confidence floor, and mandatory 4-channel gas readings (`CH4 %LEL`, `H2S`, `CO`, `O2`). |
| `replay.py` | Fail-closed JSONL telemetry replay auditor: strict monotonic clock, explicit `reference_now_ms` for staleness/future-skew checks, kinematic position/time speed consistency, consecutive-frame geofence segment checks, mandatory hazardous-site gas/thermal channels, and distinct `trust_broken`, `estop_latched`, and `safety_abort_latched` policies. |
| `cli.py` | Stdlib CLI (`profiles`, `validate-mission`, `validate-report`, `replay`) with strict JSON output and deterministic exit codes. |

## Post-Latch Replay Motion Policy

- **`estop_latched`**: Preserved immediately even if other fields on that frame are corrupt. Any subsequent frame with `speed_mps > 0.05`, `mode not in {docked, abort, estop}`, or `estop_active=false` emits `MOTION_OR_EXECUTION_DURING_ESTOP`.
- **`trust_broken`**: Triggered by malformed JSONL, missing mandatory channels, contradictory E-stop, or timestamp violations. Any subsequent motion (`speed_mps > 0.05`) or active mode outside `{docked, abort, estop}` emits `UNSAFE_OPERATION_WITH_BROKEN_TRUST`.
- **`safety_abort_latched`**: Triggered by exclusion-zone breach, critical gas alarm, or thermal ceiling breach (`max_thermal_c >= thermal_abort_c`). When neither `estop_latched` nor `trust_broken` is active, only stopped modes or controlled retreat (`mode="return_home"` at `<= min(0.5 m/s, profile.max_speed_mps)` clear of exclusion zones) is permitted.

## Quickstart (Zero Dependencies)

Requires Python `>= 3.10` with standard library only:

```bash
# 1. Inspect immutable built-in Unitree quadruped planning profiles
PYTHONPATH=src python3 -B -m unitree_quadruped_mission profiles

# 2. Validate a B2-Ex Zone-1 oilfield dock-to-dock mission & geofences
PYTHONPATH=src python3 -B -m unitree_quadruped_mission validate-mission \
  examples/oilfield_b2_ex_mission.json

# 3. Validate a substation thermal + SF6 gauge + gas inspection report
PYTHONPATH=src python3 -B -m unitree_quadruped_mission validate-report \
  examples/substation_as2w_report.json

# 4. Replay nominal vs. fault telemetry against mission geofences & kinematics
PYTHONPATH=src python3 -B -m unitree_quadruped_mission replay \
  examples/oilfield_b2_ex_mission.json \
  examples/oilfield_replay_nominal.jsonl \
  --reference-now-ms 1770000135000 --max-stale-ms 15000

PYTHONPATH=src python3 -B -m unitree_quadruped_mission replay \
  examples/oilfield_b2_ex_mission.json \
  examples/oilfield_replay_geofence_breach.jsonl
```

Or install locally in editable mode:

```bash
pip install -e .
unitree-inspection-mission profiles
```

## Running the Offline Test Suite

All unit tests run completely offline without writing temporary files:

```bash
PYTHONPATH=src python3 -B -m unittest discover -s tests -v
```

## Exit Code Contract

- `0`: `profiles` succeeded; `validate-mission` or `replay` passed all safety, kinematic, and schema checks; or `validate-report` passed schema validation (note: critical thermal/gauge/gas anomalies are always included in the JSON output and only switch `validate-report` from exit `0` to exit `1` when `--fail-on-critical` is passed).
- `1`: Safety policy violation, geofence breach, model eligibility mismatch, schema error, empty or malformed JSONL telemetry frame(s) in `replay`, or `validate-report --fail-on-critical` with one or more critical anomalies.
- `2`: Unreadable/non-UTF-8 file, malformed top-level JSON document (`mission_json` / `report_json`, including duplicate keys, non-finite floats, oversized integers, or excessive nesting), or CLI usage error.

## Related Open-Source Repositories (`guma-robots`)

- [`guma-unitree-devkit`](https://github.com/guma-robots/guma-unitree-devkit) — Unified Unitree developer CLI & preflight toolkit
- [`unitree-layered-semantic-map`](https://github.com/guma-robots/unitree-layered-semantic-map) — Multi-floor semantic map & 6-tool geofence reference schema
- [`unitree-app-bridge-sdk`](https://github.com/guma-robots/unitree-app-bridge-sdk) — App/DDS state bridge schema & safety-gated task orchestrator
- [`unitree-embodied-brain-v1`](https://github.com/guma-robots/unitree-embodied-brain-v1) — Embodied task planner & fail-closed safety guardrails

## License & Commercial Support

Licensed under the **Apache License 2.0** ([`LICENSE`](LICENSE), [`NOTICE`](NOTICE)).

For commercial multi-robot fleet orchestration (**GUMA Robots Studio**), Shanghai Experience Center demonstrations, or complete-robot industrial inspection quotes (**Written Quote in 1 Business Day** for Unitree B2 / B2-Ex / As2 / Go2 platforms), see [`COMMERCIAL_LICENSE.md`](COMMERCIAL_LICENSE.md).
