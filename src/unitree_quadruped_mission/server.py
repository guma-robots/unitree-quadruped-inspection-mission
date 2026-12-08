"""Hardened pure-stdlib HTTP + SSE digital-twin inspection console server (`inspection-mission serve`)."""

from __future__ import annotations

import hmac
import io
import ipaddress
import json
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from .dashboard import DASHBOARD_HTML, DASHBOARD_SCRIPT_SHA256
from .json_io import StrictJSONError, strict_json_dumps, strict_json_loads
from .planner import InspectionMission
from .profiles import ValidationError
from .simulator import InspectionMissionSimulator, load_preset_mission

MAX_HTTP_BODY_BYTES = 16384
MAX_HTTP_HEADER_BYTES = 32768
MAX_CONCURRENT_CONNECTIONS = 32
ESTOP_RESERVED_SLOTS = 8
HTTP_HEADER_DEADLINE_S = 2.0
HTTP_SOCKET_TIMEOUT_S = 5.0


def _canonicalize_ipv4_loopback_host(host: str) -> str:
    h = host.strip().lower()
    if h == "localhost":
        return "127.0.0.1"
    try:
        addr = ipaddress.ip_address(h)
        if isinstance(addr, ipaddress.IPv4Address) and addr.is_loopback:
            return str(addr)
    except ValueError:
        pass
    raise ValueError(
        f"Plain HTTP server is restricted to IPv4 loopback hosts (127.0.0.1 / localhost), got {host!r}. "
        "Use ssh -L or a TLS reverse proxy for remote access."
    )


class _PrefixReader:
    def __init__(self, prefix: bytes, stream: Any) -> None:
        self._buf = io.BytesIO(prefix)
        self._stream = stream

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            return self._buf.read() + self._stream.read()
        head = self._buf.read(size)
        rem = size - len(head)
        return head if rem <= 0 else head + self._stream.read(rem)

    def readline(self, size: int = -1) -> bytes:
        line = self._buf.readline(size)
        if line.endswith(b"\n") or (size >= 0 and len(line) >= size):
            return line
        rem = -1 if size < 0 else (size - len(line))
        return line + self._stream.readline(rem)


def _read_http_head_with_deadline(sock: Any, deadline: float, initial: bytes = b"") -> Tuple[bytes, bytes, bool]:
    """Read raw HTTP head under a single monotonic completion deadline. Returns (head, body_prefix, complete)."""
    buf = bytearray(initial)
    while True:
        idx = buf.find(b"\r\n\r\n")
        sep_len = 4
        if idx < 0:
            idx = buf.find(b"\n\n")
            sep_len = 2
        if idx >= 0:
            if time.monotonic() > deadline:
                raise TimeoutError("HTTP header deadline exceeded")
            end = idx + sep_len
            return bytes(buf[:end]), bytes(buf[end:]), True
        if len(buf) >= MAX_HTTP_HEADER_BYTES:
            raise ValueError("HTTP_HEADERS_TOO_LARGE")
        rem = deadline - time.monotonic()
        if rem <= 0.0:
            raise TimeoutError("HTTP header deadline exceeded")
        sock.settimeout(max(0.01, rem))
        chunk = sock.recv(min(4096, MAX_HTTP_HEADER_BYTES - len(buf)))
        if not chunk:
            return bytes(buf), b"", False
        buf.extend(chunk)


class _DedicatedEstopServer(ThreadingHTTPServer):
    """Independent loopback-only E-stop listener isolated from ordinary HTTP connection saturation."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, bind_host: str, simulator: InspectionMissionSimulator, auth_token: Optional[str]) -> None:
        self.simulator = simulator
        self.auth_token = auth_token
        self.shutdown_event = threading.Event()
        self._conn_sem = threading.BoundedSemaphore(ESTOP_RESERVED_SLOTS)
        self._stream_sem = threading.BoundedSemaphore(1)
        self._estop_reserve_sem = threading.BoundedSemaphore(ESTOP_RESERVED_SLOTS)
        super().__init__((bind_host, 0), InspectionRequestHandler)
        bound_host, bound_port = self.server_address[:2]
        self.allowed_hosts = frozenset({f"127.0.0.1:{bound_port}", f"localhost:{bound_port}", f"{bound_host}:{bound_port}"})

    def _run_worker(self, request: Any, client_address: Any) -> None:
        try:
            self.RequestHandlerClass(request, client_address, self, estop_only=True)  # type: ignore[call-arg]
        except Exception:
            self.handle_error(request, client_address)
        finally:
            self.shutdown_request(request)
            self._conn_sem.release()

    def process_request(self, request: Any, client_address: Any) -> None:
        if self._conn_sem.acquire(blocking=False):
            threading.Thread(target=self._run_worker, args=(request, client_address), daemon=True).start()
            return
        self.shutdown_request(request)


class InspectionHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        simulator: InspectionMissionSimulator,
        *,
        auth_token: Optional[str] = None,
        max_connections: int = MAX_CONCURRENT_CONNECTIONS,
    ) -> None:
        bind_host = _canonicalize_ipv4_loopback_host(server_address[0])
        bind_port = server_address[1]
        if isinstance(bind_port, bool) or not isinstance(bind_port, int) or not (0 <= bind_port <= 65535):
            raise ValueError(f"port must be an integer in [0, 65535], got {bind_port!r}")
        resolved_tok: Optional[str] = None
        if auth_token is not None:
            if not isinstance(auth_token, str):
                raise ValueError("auth_token must be an ASCII string or None")
            stripped = auth_token.strip()
            if stripped:
                if not stripped.isascii() or any(ord(c) < 0x21 or ord(c) > 0x7E for c in stripped):
                    raise ValueError("auth_token must contain only printable non-whitespace ASCII characters")
                resolved_tok = stripped

        self.simulator = simulator
        self.auth_token = resolved_tok
        self.shutdown_event = threading.Event()
        cap = max(4, int(max_connections))
        self._conn_sem = threading.BoundedSemaphore(cap)
        self._stream_sem = threading.BoundedSemaphore(max(1, cap // 4))
        self._estop_reserve_sem = threading.BoundedSemaphore(ESTOP_RESERVED_SLOTS)
        super().__init__((bind_host, bind_port), InspectionRequestHandler)
        bound_host, bound_port = self.server_address[:2]
        if not ipaddress.ip_address(bound_host).is_loopback:
            self.server_close()
            raise ValueError(f"Bound address {bound_host!r} is not loopback.")
        allowed = {f"127.0.0.1:{bound_port}", f"localhost:{bound_port}", f"{bound_host}:{bound_port}"}
        if bound_port == 80:
            allowed |= {"127.0.0.1", "localhost", bound_host}
        self.allowed_hosts = frozenset(h.lower() for h in allowed)
        # Dedicated out-of-band loopback E-stop listener isolated from ordinary HTTP traffic
        self._estop_server = _DedicatedEstopServer(bound_host, simulator, resolved_tok)
        self.estop_port: int = int(self._estop_server.server_address[1])
        self.estop_control_url: str = f"http://{bound_host}:{self.estop_port}/api/v1/cmd/estop"
        self._estop_thread = threading.Thread(
            target=self._estop_server.serve_forever, kwargs={"poll_interval": 0.05}, name="inspection-estop-ctrl", daemon=True
        )
        self._estop_thread.start()

    def _run_worker(self, request: Any, client_address: Any, estop_only: bool) -> None:
        try:
            self.RequestHandlerClass(request, client_address, self, estop_only=estop_only)  # type: ignore[call-arg]
        except Exception:
            self.handle_error(request, client_address)
        finally:
            self.shutdown_request(request)
            if estop_only:
                self._estop_reserve_sem.release()
            else:
                self._conn_sem.release()

    def process_request(self, request: Any, client_address: Any) -> None:
        if self._conn_sem.acquire(blocking=False):
            threading.Thread(target=self._run_worker, args=(request, client_address, False), daemon=True).start()
            return
        if self._estop_reserve_sem.acquire(blocking=False):
            threading.Thread(target=self._run_worker, args=(request, client_address, True), daemon=True).start()
            return
        busy = b'{"accepted":false,"status":"SERVER_BUSY"}\n'
        try:
            request.settimeout(1.0)
            request.sendall(
                b"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\n"
                + f"Content-Length: {len(busy)}\r\nConnection: close\r\n\r\n".encode("ascii")
                + busy
            )
        except OSError:
            pass
        self.shutdown_request(request)

    def shutdown(self) -> None:
        self.shutdown_event.set()
        if hasattr(self, "_estop_server"):
            self._estop_server.shutdown()
        super().shutdown()

    def server_close(self) -> None:
        if hasattr(self, "_estop_server"):
            self._estop_server.server_close()
        if hasattr(self, "_estop_thread") and self._estop_thread.is_alive():
            self._estop_thread.join(timeout=2.0)
        super().server_close()


class InspectionRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = HTTP_SOCKET_TIMEOUT_S

    def __init__(self, request: Any, client_address: Any, server: InspectionHTTPServer, *, estop_only: bool = False) -> None:
        self._estop_only = estop_only
        super().__init__(request, client_address, server)

    def setup(self) -> None:
        super().setup()
        self._pending_bytes = b""
        self.connection.settimeout(HTTP_HEADER_DEADLINE_S if self._estop_only else HTTP_SOCKET_TIMEOUT_S)

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def handle_expect_100(self) -> bool:
        """Never emit 100 Continue prior to Host/Origin/Auth/Framing checks."""
        self._send_json(417, {"accepted": False, "status": "EXPECTATION_FAILED"}, close=True)
        return False

    def handle_one_request(self) -> None:
        orig_rfile = self.rfile
        deadline = time.monotonic() + HTTP_HEADER_DEADLINE_S
        try:
            head_bytes, body_prefix, complete = _read_http_head_with_deadline(self.connection, deadline, self._pending_bytes)
            self._pending_bytes = b""
        except ValueError:
            self._send_json(431, {"accepted": False, "status": "HEADERS_TOO_LARGE"}, close=True)
            return
        except (TimeoutError, OSError):
            self.close_connection = True
            return
        if not head_bytes:
            self.close_connection = True
            return
        if not complete:
            self._send_json(400, {"accepted": False, "status": "INCOMPLETE_HEADERS"}, close=True)
            return

        head_io = io.BytesIO(head_bytes)
        self.rfile = head_io  # type: ignore[assignment]
        try:
            self.raw_requestline = head_io.readline(65537)
            if not self.raw_requestline or not self.parse_request():
                self.close_connection = True
                return
            if getattr(self.headers, "defects", None):
                self._send_json(400, {"accepted": False, "status": "MALFORMED_HEADERS"}, close=True)
                return
        finally:
            self.rfile = _PrefixReader(body_prefix, orig_rfile)  # type: ignore[assignment]
            try:
                self.connection.settimeout(HTTP_HEADER_DEADLINE_S if self._estop_only else HTTP_SOCKET_TIMEOUT_S)
            except OSError:
                pass

        mname = "do_" + self.command
        if not hasattr(self, mname):
            self.send_error(HTTPStatus.NOT_IMPLEMENTED, f"Unsupported method ({self.command!r})")
            self.close_connection = True
            return
        getattr(self, mname)()
        if not self.close_connection and isinstance(self.rfile, _PrefixReader):
            self._pending_bytes = self.rfile._buf.read()
        self.rfile = orig_rfile
        try:
            self.wfile.flush()
        except OSError:
            self.close_connection = True

    def _add_security_headers(self) -> None:
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            f"default-src 'self'; script-src 'sha256-{DASHBOARD_SCRIPT_SHA256}'; "
            "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
        )

    def _send_json(self, code: int, payload: Dict[str, Any], *, close: bool = False) -> None:
        raw = strict_json_dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._add_security_headers()
        if close or self._estop_only:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError):
            self.close_connection = True

    def _send_text(self, text: str, content_type: str = "text/plain; charset=utf-8") -> None:
        raw = text.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._add_security_headers()
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError):
            self.close_connection = True

    def _check_host_and_origin(self) -> bool:
        srv: InspectionHTTPServer = self.server  # type: ignore[assignment]
        host_vals = self.headers.get_all("Host") or []
        if len(host_vals) != 1:
            self._send_json(400, {"accepted": False, "status": "INVALID_OR_DUPLICATE_HOST"}, close=True)
            return False
        host_hdr = host_vals[0].strip().lower()
        if not host_hdr or host_hdr not in srv.allowed_hosts:
            self._send_json(403, {"accepted": False, "status": "FORBIDDEN_HOST"}, close=True)
            return False
        origin_vals = self.headers.get_all("Origin") or []
        if len(origin_vals) > 1:
            self._send_json(400, {"accepted": False, "status": "DUPLICATE_ORIGIN"}, close=True)
            return False
        if len(origin_vals) == 1 and origin_vals[0].strip() != f"http://{host_hdr}":
            self._send_json(403, {"accepted": False, "status": "FORBIDDEN_ORIGIN"}, close=True)
            return False
        return True

    def _check_auth(self) -> bool:
        srv: InspectionHTTPServer = self.server  # type: ignore[assignment]
        expected = srv.auth_token
        if not expected:
            return True
        auth_vals = self.headers.get_all("Authorization") or []
        if len(auth_vals) != 1:
            self._send_json(401, {"accepted": False, "status": "UNAUTHORIZED"}, close=True)
            return False
        auth_hdr = auth_vals[0].strip()
        if not auth_hdr.lower().startswith("bearer "):
            self._send_json(401, {"accepted": False, "status": "UNAUTHORIZED"}, close=True)
            return False
        supplied = auth_hdr[7:].strip()
        if not supplied or not supplied.isascii() or not hmac.compare_digest(supplied.encode("ascii"), expected.encode("ascii")):
            self._send_json(401, {"accepted": False, "status": "UNAUTHORIZED"}, close=True)
            return False
        return True

    def _validate_no_body_framing(self) -> bool:
        if self.headers.get("Transfer-Encoding") is not None:
            self._send_json(400, {"accepted": False, "status": "UNEXPECTED_TRANSFER_ENCODING"}, close=True)
            return False
        cl_headers = self.headers.get_all("Content-Length") or []
        if len(cl_headers) > 1:
            self._send_json(400, {"accepted": False, "status": "AMBIGUOUS_CONTENT_LENGTH"}, close=True)
            return False
        if len(cl_headers) == 1 and cl_headers[0].strip() != "0":
            self._send_json(400, {"accepted": False, "status": "GET_BODY_NOT_ALLOWED"}, close=True)
            return False
        return True

    def do_GET(self) -> None:
        if self._estop_only:
            self._send_json(503, {"accepted": False, "status": "SERVER_BUSY"}, close=True)
            return
        if not self._check_host_and_origin() or not self._validate_no_body_framing():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        srv: InspectionHTTPServer = self.server  # type: ignore[assignment]
        sim = srv.simulator

        if path in ("/", "/index.html"):
            self._send_text(DASHBOARD_HTML, "text/html; charset=utf-8")
            return
        if path == "/api/v1/health":
            h = sim.get_health()
            h["auth_required"] = bool(srv.auth_token)
            h["estop_control_url"] = getattr(srv, "estop_control_url", None)
            self._send_json(200, h)
            return
        if not self._check_auth():
            return
        if path == "/api/v1/state":
            self._send_json(200, sim.get_state())
            return
        if path == "/api/v1/events":
            self._handle_sse(parsed.query)
            return
        if path == "/api/v1/export/nav2_waypoints.yaml":
            qs = parse_qs(parsed.query)
            frame_id = qs.get("frame_id", ["map"])[0]
            try:
                self._send_text(sim.export_nav2_yaml(frame_id=frame_id), "application/x-yaml; charset=utf-8")
            except ValidationError as exc:
                self._send_json(400, {"accepted": False, "status": "INVALID_PARAMETER", "reason": str(exc)})
            return
        if path == "/api/v1/export/nav2_keepout.yaml":
            qs = parse_qs(parsed.query)
            frame_id = qs.get("frame_id", ["map"])[0]
            try:
                self._send_text(sim.export_nav2_keepout_yaml(frame_id=frame_id), "application/x-yaml; charset=utf-8")
            except ValidationError as exc:
                self._send_json(400, {"accepted": False, "status": "INVALID_PARAMETER", "reason": str(exc)})
            return
        if path == "/api/v1/export/audit_report.json":
            self._send_json(200, sim.get_audit_report())
            return
        if path == "/api/v1/export/audit_report.md":
            self._send_text(sim.export_audit_markdown(), "text/markdown; charset=utf-8")
            return
        if path == "/api/v1/export/telemetry.jsonl":
            self._send_text(sim.export_telemetry_jsonl(), "application/x-ndjson; charset=utf-8")
            return
        self._send_json(404, {"error": "NOT_FOUND", "path": path})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if self._estop_only and path != "/api/v1/cmd/estop":
            self._send_json(503, {"accepted": False, "status": "SERVER_BUSY"}, close=True)
            return
        if not self._check_host_and_origin() or not self._check_auth():
            return

        te_headers = self.headers.get_all("Transfer-Encoding") or []
        if te_headers:
            codings = [c.strip().lower() for h in te_headers for c in h.split(",") if c.strip()]
            if not codings or codings[-1] != "chunked":
                self._send_json(400, {"accepted": False, "status": "INVALID_TRANSFER_ENCODING"}, close=True)
                return
            self._send_json(501, {"accepted": False, "status": "UNSUPPORTED_TRANSFER_ENCODING"}, close=True)
            return
        cl_headers = self.headers.get_all("Content-Length") or []
        if len(cl_headers) > 1:
            self._send_json(400, {"accepted": False, "status": "AMBIGUOUS_CONTENT_LENGTH"}, close=True)
            return
        clen = 0
        if len(cl_headers) == 1:
            cl_str = cl_headers[0].strip()
            if not cl_str.isascii() or not cl_str.isdigit() or len(cl_str) > 10:
                self._send_json(400, {"accepted": False, "status": "INVALID_CONTENT_LENGTH"}, close=True)
                return
            clen = int(cl_str)

        sim: InspectionMissionSimulator = self.server.simulator  # type: ignore[attr-defined]
        # Header-time immediate unconditional E-stop (NEVER waits for body, always closes connection)
        if path == "/api/v1/cmd/estop":
            res = sim.cmd_estop()
            self._send_json(200 if res.get("accepted") else 503, res, close=True)
            return

        if not path.startswith("/api/v1/cmd/"):
            self._send_json(404, {"error": "NOT_FOUND", "path": path}, close=True)
            return
        if clen > MAX_HTTP_BODY_BYTES:
            self._send_json(413, {"accepted": False, "status": "PAYLOAD_TOO_LARGE"}, close=True)
            return

        try:
            raw = self.rfile.read(clen) if clen > 0 else b""
        except (TimeoutError, OSError):
            self._send_json(408, {"accepted": False, "status": "REQUEST_BODY_TIMEOUT"}, close=True)
            return
        if len(raw) != clen:
            self._send_json(400, {"accepted": False, "status": "INCOMPLETE_BODY"}, close=True)
            return
        try:
            text = raw.decode("utf-8").strip()
            body = strict_json_loads(text) if text else {}
            if not isinstance(body, dict):
                raise StrictJSONError("JSON request body must be an object")
        except (StrictJSONError, UnicodeDecodeError, ValueError) as exc:
            self._send_json(400, {"accepted": False, "status": "INVALID_JSON", "reason": str(exc)}, close=True)
            return

        cmd = path[len("/api/v1/cmd/"):]
        try:
            if cmd == "start":
                res = sim.cmd_start()
            elif cmd == "pause":
                res = sim.cmd_pause()
            elif cmd == "resume":
                res = sim.cmd_resume()
            elif cmd == "retry":
                res = sim.cmd_retry_waypoint(body.get("waypoint_index"))
            elif cmd == "skip":
                res = sim.cmd_skip_waypoint(body.get("waypoint_index"))
            elif cmd == "rth":
                reason = body.get("reason", "OPERATOR_RTH")
                if not isinstance(reason, str) or not reason.strip():
                    raise ValidationError("reason must be a non-empty string")
                res = sim.cmd_trigger_rth(reason.strip())
            elif cmd == "inject_fault":
                ft = body.get("fault_type")
                if not isinstance(ft, str) or not ft.strip():
                    raise ValidationError("fault_type must be a non-empty string")
                res = sim.cmd_inject_fault(ft)
            elif cmd == "ack_alarm":
                res = sim.cmd_ack_alarm()
            elif cmd == "clear_estop":
                res = sim.cmd_clear_estop(
                    operator_confirmed=body.get("operator_confirmed", False),
                    fault_cleared=body.get("fault_cleared", False),
                    estop_event_id=body.get("estop_event_id"),
                )
            elif cmd == "reset":
                preset = body.get("preset")
                if preset is not None and not isinstance(preset, str):
                    raise ValidationError("preset must be a string")
                res = sim.cmd_reset(preset=preset)
            else:
                self._send_json(404, {"accepted": False, "status": "UNKNOWN_COMMAND"})
                return
            self._send_json(200 if res.get("accepted") else 409, res)
        except ValidationError as exc:
            self._send_json(400, {"accepted": False, "status": "INVALID_PARAMETER", "reason": str(exc)})

    def _handle_sse(self, query: str) -> None:
        srv: InspectionHTTPServer = self.server  # type: ignore[assignment]
        if not srv._stream_sem.acquire(blocking=False):
            self._send_json(503, {"accepted": False, "status": "STREAM_CAPACITY_REACHED"}, close=True)
            return
        try:
            qs = parse_qs(query)
            try:
                hz = max(1.0, min(15.0, float(qs.get("hz", ["5"])[0])))
            except ValueError:
                hz = 5.0
            period = 1.0 / hz
            self.connection.settimeout(2.0)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self._add_security_headers()
            self.end_headers()
            self.close_connection = True
            while not srv.shutdown_event.is_set():
                line = f"data: {json.dumps(srv.simulator.get_state(), ensure_ascii=True, allow_nan=False)}\n\n"
                self.wfile.write(line.encode("utf-8"))
                self.wfile.flush()
                srv.shutdown_event.wait(period)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError):
            return
        finally:
            srv._stream_sem.release()


def create_inspection_server(
    *,
    mission: Optional[InspectionMission] = None,
    preset: str = "oilfield",
    host: str = "127.0.0.1",
    port: int = 8890,
    sim_speed: float = 2.5,
    auth_token: Optional[str] = None,
    max_connections: int = MAX_CONCURRENT_CONNECTIONS,
) -> InspectionHTTPServer:
    canon_host = _canonicalize_ipv4_loopback_host(host)
    if isinstance(port, bool) or not isinstance(port, int) or not (0 <= port <= 65535):
        raise ValueError(f"port must be an integer in [0, 65535], got {port!r}")
    resolved_mission = mission if mission is not None else load_preset_mission(preset)
    resolved_preset = "custom" if mission is not None else preset.strip().lower()
    sim = InspectionMissionSimulator(resolved_mission, preset_name=resolved_preset, sim_speed=sim_speed)
    sim.start()
    try:
        return InspectionHTTPServer((canon_host, port), sim, auth_token=auth_token, max_connections=max_connections)
    except BaseException:
        sim.stop()
        raise
