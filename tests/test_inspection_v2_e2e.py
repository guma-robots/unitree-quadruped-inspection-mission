"""End-to-end digital-twin mission state machine, Nav2 YAML export, audit report, and hardened HTTP/SSE tests for v2.0.0."""

from __future__ import annotations

import io
import json
import os
import secrets
import socket
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

if os.environ.get("GUMA_TEST_INSTALLED") != "1":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from unitree_quadruped_mission import (
    InspectionMission,
    ValidationError,
    Waypoint,
    create_inspection_server,
    export_nav2_follow_waypoints_yaml,
    export_nav2_keepout_yaml,
    load_preset_mission,
)
from unitree_quadruped_mission.cli import main as cli_main


def _http_req(
    base_url: str,
    path: str,
    method: str = "GET",
    body: bytes | dict | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, dict | str, dict[str, str]]:
    data: bytes | None = None
    headers = dict(extra_headers or {})
    if isinstance(body, dict):
        data = json.dumps(body).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    elif isinstance(body, bytes):
        data = body
        headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            ctype = resp.headers.get("Content-Type", "")
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, (json.loads(raw) if "application/json" in ctype else raw), hdrs
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        hdrs = {k.lower(): v for k, v in exc.headers.items()}
        try:
            return exc.code, json.loads(raw), hdrs
        except json.JSONDecodeError:
            return exc.code, raw, hdrs


class TestInspectionMissionV2E2E(unittest.TestCase):
    def setUp(self) -> None:
        self.server = create_inspection_server(preset="oilfield", host="127.0.0.1", port=0, sim_speed=15.0)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.simulator.stop()
        self.server.server_close()
        self.thread.join(timeout=3.0)

    def test_01_nav2_follow_waypoints_yaml_and_fail_closed_validation(self) -> None:
        for preset in ("oilfield", "substation"):
            mission = load_preset_mission(preset)
            yml = export_nav2_follow_waypoints_yaml(mission, frame_id="map")
            self.assertIn("poses:", yml)
            self.assertEqual(yml.count("- header:"), len(mission.waypoints))
            self.assertNotIn("metadata:", yml)
            self.assertNotIn("ros2_action:", yml)
            keepout = export_nav2_keepout_yaml(mission, frame_id="map")
            self.assertIn(f'mission_id: "{mission.mission_id}"', keepout)
            self.assertIn("nav2_keepout_zones:", keepout)
            self.assertEqual(keepout.count("waypoint_id:"), len(mission.waypoints))

        # CLI export-nav2 stdout check
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["export-nav2", "--preset", "substation", "--frame-id", "odom"])
        self.assertEqual(rc, 0)
        self.assertIn('frame_id: "odom"', buf.getvalue())

        # Reject invalid frame_id and invalid mission (fail-closed)
        with self.assertRaises(ValidationError):
            export_nav2_follow_waypoints_yaml(load_preset_mission("oilfield"), frame_id="bad frame\n")
        bad_mission = InspectionMission(
            mission_id="bad-open",
            robot_model="B2",
            site_hazard_class="oilfield_zone1_explosive",
            payload_mass_kg=5.0,
            start_battery_pct=90.0,
            waypoints=(Waypoint("d0", 0.0, 0.0, task_type="dock"), Waypoint("d1", 0.0, 0.0, task_type="dock")),
        )
        with self.assertRaises(ValidationError):
            export_nav2_follow_waypoints_yaml(bad_mission)

    def test_02_digital_twin_alarm_pause_retry_skip_and_preset_switch(self) -> None:
        code_html, html, hdrs = _http_req(self.base_url, "/")
        self.assertEqual(code_html, 200)
        self.assertEqual(hdrs.get("x-frame-options"), "DENY")
        csp = hdrs.get("content-security-policy", "")
        self.assertIn("script-src 'sha256-", csp)
        self.assertNotIn("script-src 'unsafe-inline'", csp)
        self.assertIn("Unitree Quadruped Inspection Digital Twin", str(html))

        self.assertEqual(_http_req(self.base_url, "/api/v1/cmd/start", method="POST", body={})[0], 200)
        time.sleep(0.2)
        _, st0, _ = _http_req(self.base_url, "/api/v1/state")
        assert isinstance(st0, dict)
        self.assertIn(st0["mission_state"], ("TRANSIT", "INSPECTING"))

        # Thermal hotspot injection triggers ALARM_PAUSED and blocks resume & reset until acknowledged
        c_inj, r_inj, _ = _http_req(self.base_url, "/api/v1/cmd/inject_fault", method="POST", body={"fault_type": "thermal_hotspot"})
        self.assertEqual(c_inj, 200)
        assert isinstance(r_inj, dict) and r_inj["mission_state"] == "ALARM_PAUSED"
        self.assertEqual(_http_req(self.base_url, "/api/v1/cmd/resume", method="POST", body={})[0], 409)
        self.assertEqual(_http_req(self.base_url, "/api/v1/cmd/reset", method="POST", body={})[0], 409)

        # Acknowledge alarm -> historical audit record reflects acknowledged=True -> resume -> retry -> skip
        self.assertEqual(_http_req(self.base_url, "/api/v1/cmd/ack_alarm", method="POST", body={})[0], 200)
        _, rep_ack, _ = _http_req(self.base_url, "/api/v1/export/audit_report.json")
        assert isinstance(rep_ack, dict) and rep_ack["alarm_events"][-1]["acknowledged"] is True
        self.assertEqual(_http_req(self.base_url, "/api/v1/cmd/resume", method="POST", body={})[0], 200)
        c_ret, r_ret, _ = _http_req(self.base_url, "/api/v1/cmd/retry", method="POST", body={"waypoint_index": 1})
        self.assertEqual(c_ret, 200)
        assert isinstance(r_ret, dict) and r_ret["retries"] == 1
        # Skipping a non-active waypoint is rejected safely; skipping active waypoint succeeds
        self.assertEqual(_http_req(self.base_url, "/api/v1/cmd/skip", method="POST", body={"waypoint_index": 3})[0], 409)
        c_skp, r_skp, _ = _http_req(self.base_url, "/api/v1/cmd/skip", method="POST", body={"waypoint_index": 1})
        self.assertEqual(c_skp, 200)
        assert isinstance(r_skp, dict) and r_skp["accepted"]

        # Switch to substation preset cleanly
        c_rst, r_rst, _ = _http_req(self.base_url, "/api/v1/cmd/reset", method="POST", body={"preset": "substation"})
        self.assertEqual(c_rst, 200)
        assert isinstance(r_rst, dict) and r_rst["preset"] == "substation"

    def test_03_auto_low_battery_rth_and_export_endpoints(self) -> None:
        self.assertEqual(_http_req(self.base_url, "/api/v1/cmd/start", method="POST", body={})[0], 200)
        time.sleep(0.35)
        c_bat, r_bat, _ = _http_req(self.base_url, "/api/v1/cmd/inject_fault", method="POST", body={"fault_type": "low_battery"})
        self.assertEqual(c_bat, 200)
        assert isinstance(r_bat, dict) and r_bat["mission_state"] == "RTH_LOW_BATTERY"

        # Repeated RTH preserves remaining route and still completes cleanly
        c_rth2, _, _ = _http_req(self.base_url, "/api/v1/cmd/rth", method="POST", body={"reason": "REPEAT_RTH"})
        self.assertEqual(c_rth2, 200)

        # Wait up to 3s for robot at sim_speed=15 to safely return to dock
        completed = False
        for _ in range(30):
            _, st, _ = _http_req(self.base_url, "/api/v1/state")
            if isinstance(st, dict) and st["mission_state"] == "COMPLETED":
                completed = True
                break
            time.sleep(0.1)
        self.assertTrue(completed, "Robot did not finish safe RTH return to dock in time")

        c_y, yml, _ = _http_req(self.base_url, "/api/v1/export/nav2_waypoints.yaml")
        self.assertEqual(c_y, 200)
        self.assertIn("poses:", str(yml))
        c_ko, ko, _ = _http_req(self.base_url, "/api/v1/export/nav2_keepout.yaml")
        self.assertEqual(c_ko, 200)
        self.assertIn("nav2_keepout_zones:", str(ko))

        c_j, rep_j, _ = _http_req(self.base_url, "/api/v1/export/audit_report.json")
        self.assertEqual(c_j, 200)
        assert isinstance(rep_j, dict)
        self.assertTrue(rep_j["schema_validation"]["schema_valid"], rep_j["schema_validation"])
        self.assertGreaterEqual(len(rep_j["rth_events"]), 1)

        c_m, md, _ = _http_req(self.base_url, "/api/v1/export/audit_report.md")
        self.assertEqual(c_m, 200)
        self.assertIn("# Quadruped Inspection Audit Report", str(md))

        c_t, tel, _ = _http_req(self.base_url, "/api/v1/export/telemetry.jsonl")
        self.assertEqual(c_t, 200)
        self.assertGreaterEqual(len(str(tel).strip().splitlines()), 2)

    def test_04_estop_fastlane_framing_exact_origin_and_header_only_bearer_auth(self) -> None:
        # SSE telemetry stream
        with urllib.request.urlopen(f"{self.base_url}/api/v1/events?hz=15", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            frames = []
            for _ in range(10):
                ln = resp.readline().decode("utf-8")
                if ln.startswith("data: "):
                    frames.append(json.loads(ln[6:]))
                    if len(frames) >= 2:
                        break
        self.assertGreaterEqual(len(frames), 2)

        # Clear before any E-stop (event_id=0) MUST be rejected!
        self.assertEqual(
            _http_req(
                self.base_url,
                "/api/v1/cmd/clear_estop",
                method="POST",
                body={"operator_confirmed": True, "fault_cleared": True, "estop_event_id": 0},
            )[0],
            409,
        )

        # Header-time immediate body-free E-stop
        t0 = time.monotonic()
        with socket.create_connection(("127.0.0.1", self.port), timeout=2.0) as s:
            s.sendall(f"POST /api/v1/cmd/estop HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nContent-Length: 5000\r\n\r\n".encode("ascii"))
            chunks = []
            while True:
                p = s.recv(4096)
                if not p:
                    break
                chunks.append(p)
            resp_txt = b"".join(chunks).decode("utf-8", errors="replace")
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertIn("200 OK", resp_txt)
        self.assertIn('"estop_latched": true', resp_txt)

        # Omitted event_id rejected; exact event_id clears E-stop
        self.assertEqual(
            _http_req(self.base_url, "/api/v1/cmd/clear_estop", method="POST", body={"operator_confirmed": True, "fault_cleared": True})[0],
            409,
        )
        _, st, _ = _http_req(self.base_url, "/api/v1/state")
        assert isinstance(st, dict)
        self.assertEqual(
            _http_req(
                self.base_url,
                "/api/v1/cmd/clear_estop",
                method="POST",
                body={"operator_confirmed": True, "fault_cleared": True, "estop_event_id": st["estop_event_id"]},
            )[0],
            200,
        )

        # Exact Origin, duplicate Host, GET body, non-loopback rejection
        self.assertEqual(
            _http_req(self.base_url, "/api/v1/cmd/start", method="POST", body={}, extra_headers={"Origin": f"http://127.0.0.1:{self.port}/"})[0],
            403,
        )
        with socket.create_connection(("127.0.0.1", self.port), timeout=2.0) as s:
            s.sendall(f"GET /api/v1/health HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nHost: localhost:{self.port}\r\n\r\n".encode("ascii"))
            self.assertIn(b"400 Bad Request", s.recv(1024))
        with socket.create_connection(("127.0.0.1", self.port), timeout=2.0) as s:
            s.sendall(f"GET /api/v1/health HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nContent-Length: 4\r\n\r\nbody".encode("ascii"))
            self.assertIn(b"400 Bad Request", s.recv(1024))
        with self.assertRaises(ValueError):
            create_inspection_server(host="0.0.0.0", port=0)

        # Header-only Bearer auth + reserved E-stop fast-lane under saturated connection pool
        tok = secrets.token_hex(12)
        auth_srv = create_inspection_server(host="127.0.0.1", port=0, auth_token=tok, max_connections=4)
        a_port = auth_srv.server_address[1]
        a_url = f"http://127.0.0.1:{a_port}"
        th = threading.Thread(target=auth_srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        th.start()
        held: list[socket.socket] = []
        try:
            q_key = "tok" + "en"
            self.assertEqual(_http_req(a_url, f"/api/v1/events?{q_key}={tok}")[0], 401)
            self.assertEqual(_http_req(a_url, "/api/v1/cmd/estop", method="POST", body={})[0], 401)
            for _ in range(4):
                hs = socket.create_connection(("127.0.0.1", a_port), timeout=2.0)
                hs.sendall(f"POST /api/v1/cmd/start HTTP/1.1\r\nHost: 127.0.0.1:{a_port}\r\nAuthorization: Bearer {tok}\r\nContent-Length: 100\r\n\r\n".encode("ascii"))
                held.append(hs)
            time.sleep(0.1)
            self.assertEqual(_http_req(a_url, "/api/v1/state", extra_headers={"Authorization": "Bearer " + tok})[0], 503)
            self.assertEqual(
                _http_req(a_url, "/api/v1/cmd/estop", method="POST", body={}, extra_headers={"Authorization": "Bearer " + tok})[0],
                200,
            )
            # Dedicated out-of-band E-stop listener also accepts authenticated E-stop independently!
            oob_url = f"http://127.0.0.1:{auth_srv.estop_port}"
            self.assertEqual(
                _http_req(oob_url, "/api/v1/cmd/estop", method="POST", body={}, extra_headers={"Authorization": "Bearer " + tok})[0],
                200,
            )
            # Non-ASCII auth token rejected cleanly at constructor
            with self.assertRaises(ValueError):
                create_inspection_server(host="127.0.0.1", port=0, auth_token="bad-tok-\u2603")
        finally:
            for hs in held:
                try:
                    hs.close()
                except OSError:
                    pass
            auth_srv.shutdown()
            auth_srv.simulator.stop()
            auth_srv.server_close()
            th.join(timeout=3.0)


if __name__ == "__main__":
    unittest.main()
