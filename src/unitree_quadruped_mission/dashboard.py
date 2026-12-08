"""Self-contained zero-CDN HTML5 interactive oilfield/substation digital-twin inspection console."""

from __future__ import annotations

import base64
import hashlib

DASHBOARD_SCRIPT = r"""
const canvas = document.getElementById('mapCanvas');
const ctx = canvas.getContext('2d');
const alertBanner = document.getElementById('estop-alert');
const alertMsg = document.getElementById('estop-alert-msg');
const chkClear = document.getElementById('chk-clear');
const lblEstopId = document.getElementById('lbl-estop-id');

let streamAbort = null;
let bearerToken = '';
let lastEstopId = 0;
let dismissedAlertId = -1;
let latestState = null;
const logs = [];

function addLog(msg) {
  logs.unshift(new Date().toISOString().slice(11, 23) + ' ' + msg);
  if (logs.length > 16) logs.pop();
  document.getElementById('log').textContent = logs.join('\n');
}

function showBanner(text) {
  alertMsg.textContent = text;
  alertBanner.style.display = 'flex';
}

function hideBanner() {
  dismissedAlertId = lastEstopId;
  alertBanner.style.display = 'none';
}

function authHeaders(withJson) {
  const h = {};
  if (withJson) h['Content-Type'] = 'application/json';
  if (bearerToken) h['Authorization'] = 'Bearer ' + bearerToken;
  return h;
}

function worldToCanvas(x, y, bounds, w, h) {
  const pad = 38;
  const spanX = Math.max(1.0, bounds.maxX - bounds.minX);
  const spanY = Math.max(1.0, bounds.maxY - bounds.minY);
  const scale = Math.min((w - 2 * pad) / spanX, (h - 2 * pad) / spanY);
  const ox = (w - spanX * scale) * 0.5 - bounds.minX * scale;
  const oy = (h - spanY * scale) * 0.5 + bounds.maxY * scale;
  return {cx: ox + x * scale, cy: oy - y * scale, scale};
}

function computeBounds(st) {
  let minX = -2, maxX = 30, minY = -2, maxY = 26;
  (st.waypoints || []).forEach(w => {
    minX = Math.min(minX, w.x_m - 2); maxX = Math.max(maxX, w.x_m + 2);
    minY = Math.min(minY, w.y_m - 2); maxY = Math.max(maxY, w.y_m + 2);
  });
  (st.geofences || []).forEach(z => {
    if (z.shape === 'polygon') {
      (z.vertices || []).forEach(v => {
        minX = Math.min(minX, v[0] - 2); maxX = Math.max(maxX, v[0] + 2);
        minY = Math.min(minY, v[1] - 2); maxY = Math.max(maxY, v[1] + 2);
      });
    } else if (z.center_x_m != null && z.center_y_m != null && z.radius_m != null) {
      minX = Math.min(minX, z.center_x_m - z.radius_m - 2);
      maxX = Math.max(maxX, z.center_x_m + z.radius_m + 2);
      minY = Math.min(minY, z.center_y_m - z.radius_m - 2);
      maxY = Math.max(maxY, z.center_y_m + z.radius_m + 2);
    }
  });
  return {minX, maxX, minY, maxY};
}

function drawMap(st) {
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  const b = computeBounds(st);

  // Subtle metric grid
  ctx.strokeStyle = '#1e293b'; ctx.lineWidth = 1;
  for (let gx = Math.floor(b.minX / 5) * 5; gx <= b.maxX; gx += 5) {
    const p1 = worldToCanvas(gx, b.minY, b, w, h);
    const p2 = worldToCanvas(gx, b.maxY, b, w, h);
    ctx.beginPath(); ctx.moveTo(p1.cx, p1.cy); ctx.lineTo(p2.cx, p2.cy); ctx.stroke();
  }
  for (let gy = Math.floor(b.minY / 5) * 5; gy <= b.maxY; gy += 5) {
    const p1 = worldToCanvas(b.minX, gy, b, w, h);
    const p2 = worldToCanvas(b.maxX, gy, b, w, h);
    ctx.beginPath(); ctx.moveTo(p1.cx, p1.cy); ctx.lineTo(p2.cx, p2.cy); ctx.stroke();
  }

  // Geofences (exclusion red, caution amber)
  (st.geofences || []).forEach(z => {
    const isExcl = z.kind === 'exclusion';
    ctx.fillStyle = isExcl ? 'rgba(239,68,68,0.22)' : 'rgba(245,158,11,0.16)';
    ctx.strokeStyle = isExcl ? '#ef4444' : '#f59e0b';
    ctx.lineWidth = 2;
    let lx = 0, ly = 0;
    if (z.shape === 'polygon' && z.vertices && z.vertices.length >= 3) {
      ctx.beginPath();
      z.vertices.forEach((v, i) => {
        const pt = worldToCanvas(v[0], v[1], b, w, h);
        lx += pt.cx; ly += pt.cy;
        if (i === 0) ctx.moveTo(pt.cx, pt.cy); else ctx.lineTo(pt.cx, pt.cy);
      });
      ctx.closePath(); ctx.fill(); ctx.stroke();
      lx /= z.vertices.length; ly /= z.vertices.length;
    } else if (z.shape === 'circle') {
      const c = worldToCanvas(z.center_x_m, z.center_y_m, b, w, h);
      ctx.beginPath(); ctx.arc(c.cx, c.cy, z.radius_m * c.scale, 0, Math.PI * 2);
      ctx.fill(); ctx.stroke();
      lx = c.cx; ly = c.cy;
    }
    ctx.fillStyle = isExcl ? '#fca5a5' : '#fcd34d';
    ctx.font = '10.5px ui-monospace, monospace';
    ctx.textAlign = 'center';
    ctx.fillText(z.zone_id, lx, ly);
    ctx.textAlign = 'left';
  });

  // Planned patrol route
  const wps = st.waypoints || [];
  if (wps.length >= 2) {
    ctx.strokeStyle = '#334155'; ctx.lineWidth = 2; ctx.setLineDash([5, 4]);
    ctx.beginPath();
    wps.forEach((wp, i) => {
      const p = worldToCanvas(wp.x_m, wp.y_m, b, w, h);
      if (i === 0) ctx.moveTo(p.cx, p.cy); else ctx.lineTo(p.cx, p.cy);
    });
    ctx.stroke(); ctx.setLineDash([]);
  }

  // Breadcrumb trail
  const tr = st.trail || [];
  if (tr.length >= 2) {
    ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 2.5;
    ctx.beginPath();
    tr.forEach((pt, i) => {
      const c = worldToCanvas(pt[0], pt[1], b, w, h);
      if (i === 0) ctx.moveTo(c.cx, c.cy); else ctx.lineTo(c.cx, c.cy);
    });
    ctx.stroke();
  }

  // Waypoint markers
  wps.forEach(wp => {
    const p = worldToCanvas(wp.x_m, wp.y_m, b, w, h);
    const col = wp.status === 'DONE' ? '#22c55e' : wp.status === 'ACTIVE' ? '#38bdf8' : wp.status === 'ALARM' ? '#ef4444' : wp.status === 'SKIPPED' ? '#a855f7' : '#64748b';
    ctx.fillStyle = col;
    ctx.beginPath(); ctx.arc(p.cx, p.cy, wp.task_type === 'dock' ? 7 : 5.5, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = '#e5e7eb'; ctx.font = '10px ui-monospace, monospace';
    ctx.fillText(`${wp.index}:${wp.waypoint_id}`, p.cx + 8, p.cy + 3);
  });

  // Robot marker + heading arrow
  const pose = st.pose || {x_m: 0, y_m: 0, yaw_deg: 0};
  const rp = worldToCanvas(pose.x_m, pose.y_m, b, w, h);
  const rad = (pose.yaw_deg || 0) * Math.PI / 180.0;
  ctx.save();
  ctx.translate(rp.cx, rp.cy);
  ctx.rotate(-rad);
  ctx.fillStyle = st.estop_latched ? '#ef4444' : st.mission_state === 'RTH_LOW_BATTERY' ? '#f59e0b' : '#22d3ee';
  ctx.beginPath();
  ctx.moveTo(12, 0); ctx.lineTo(-8, -7); ctx.lineTo(-5, 0); ctx.lineTo(-8, 7); ctx.closePath();
  ctx.fill();
  ctx.restore();
}

function renderWaypoints(wps) {
  const body = document.getElementById('wp-list');
  body.textContent = '';
  (wps || []).forEach(wp => {
    const row = document.createElement('div');
    row.className = 'wp-row';
    const left = document.createElement('span');
    left.textContent = `#${wp.index} ${wp.waypoint_id} (${wp.task_type})`;
    const badge = document.createElement('span');
    badge.className = 'pill ' + (wp.status === 'DONE' ? 'ok' : wp.status === 'ALARM' ? 'err' : wp.status === 'ACTIVE' ? 'warn' : '');
    badge.textContent = wp.status + (wp.retries > 0 ? ` ×${wp.retries}` : '');
    const acts = document.createElement('span');
    acts.style.display = 'flex'; acts.style.gap = '4px';
    if (wp.task_type !== 'dock') {
      const bRetry = document.createElement('button');
      bRetry.type = 'button'; bRetry.textContent = 'Retry'; bRetry.className = 'mini';
      bRetry.addEventListener('click', () => postCmd('/api/v1/cmd/retry', {waypoint_index: wp.index}));
      const bSkip = document.createElement('button');
      bSkip.type = 'button'; bSkip.textContent = 'Skip'; bSkip.className = 'mini';
      bSkip.addEventListener('click', () => postCmd('/api/v1/cmd/skip', {waypoint_index: wp.index}));
      acts.appendChild(bRetry); acts.appendChild(bSkip);
    }
    row.appendChild(left); row.appendChild(badge); row.appendChild(acts);
    body.appendChild(row);
  });
}

function renderState(st) {
  if (!st || !st.pose) return;
  latestState = st;
  if (typeof st.estop_event_id === 'number' && st.estop_event_id !== lastEstopId) {
    lastEstopId = st.estop_event_id;
    chkClear.checked = false;
  }
  lblEstopId.textContent = String(lastEstopId);
  if (st.estop_latched && dismissedAlertId !== lastEstopId) {
    showBanner(`E-STOP #${lastEstopId} LATCHED — ROBOT VELOCITY ZEROED. Confirm physical safety before clearing.`);
  }
  document.getElementById('pill-robot').textContent = `${st.robot_model} · ${st.mission_id}`;
  const sp = document.getElementById('pill-state');
  sp.textContent = `state: ${st.mission_state}`;
  sp.className = 'pill ' + (st.estop_latched || st.mission_state === 'ALARM_PAUSED' ? 'err' : st.mission_state === 'RTH_LOW_BATTERY' ? 'warn' : 'ok');

  document.getElementById('kpi-bat').textContent = `${st.battery_pct}% (RTH ${st.rth_threshold_pct}%)`;
  document.getElementById('kpi-spd').textContent = `${st.pose.speed_mps} m/s · ${st.distance_traveled_m} m`;
  const s = st.sensors || {};
  document.getElementById('kpi-thm').textContent = `${s.peak_thermal_c} °C`;
  document.getElementById('kpi-gas').textContent = `H2S ${s.h2s_ppm}ppm · CH4 ${s.ch4_lel_pct}%`;

  const abox = document.getElementById('alarm-box');
  if (st.active_alarm) {
    abox.style.display = 'flex';
    document.getElementById('alarm-text').textContent = `${st.active_alarm.code}: ${st.active_alarm.detail}`;
  } else {
    abox.style.display = 'none';
  }
  renderWaypoints(st.waypoints);
  drawMap(st);
}

async function postCmd(path, body) {
  try {
    const r = await fetch(path, {method: 'POST', headers: authHeaders(true), body: JSON.stringify(body || {})});
    const d = await r.json();
    addLog(`POST ${path} -> ${r.status} ${d.status || ''}`);
    if (path.endsWith('/estop') && (!r.ok || !d.accepted)) {
      showBanner(`E-STOP HTTP FAILED (${r.status}) — CUT PHYSICAL ROBOT POWER IMMEDIATELY!`);
    }
    if (path.endsWith('/clear_estop') && r.ok && d.accepted) {
      chkClear.checked = false;
      hideBanner();
    }
  } catch (e) {
    addLog(`ERR ${path}: ${e}`);
    if (path.endsWith('/estop')) showBanner(`E-STOP UNREACHABLE (${e}) — CUT PHYSICAL ROBOT POWER!`);
  }
}

async function downloadFile(url, filename) {
  const r = await fetch(url, {headers: authHeaders(false)});
  if (!r.ok) { addLog(`Download failed (${r.status}): ${url}`); return; }
  const txt = await r.text();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([txt], {type: 'text/plain'}));
  a.download = filename;
  a.click();
}

function triggerEstop() { postCmd('/api/v1/cmd/estop', {}); }
function clearEstop() {
  if (!chkClear.checked) {
    addLog('Clear E-Stop blocked: tick explicit confirmation checkbox for event #' + lastEstopId + ' first.');
    return;
  }
  postCmd('/api/v1/cmd/clear_estop', {operator_confirmed: true, fault_cleared: true, estop_event_id: lastEstopId});
}

document.getElementById('btn-estop').addEventListener('click', triggerEstop);
document.getElementById('btn-clear').addEventListener('click', clearEstop);
document.getElementById('btn-dismiss-alert').addEventListener('click', hideBanner);
document.getElementById('btn-start').addEventListener('click', () => postCmd('/api/v1/cmd/start', {}));
document.getElementById('btn-pause').addEventListener('click', () => postCmd('/api/v1/cmd/pause', {}));
document.getElementById('btn-resume').addEventListener('click', () => postCmd('/api/v1/cmd/resume', {}));
document.getElementById('btn-rth').addEventListener('click', () => postCmd('/api/v1/cmd/rth', {reason: 'OPERATOR_RTH'}));
document.getElementById('btn-ack').addEventListener('click', () => postCmd('/api/v1/cmd/ack_alarm', {}));
document.getElementById('btn-fault-thm').addEventListener('click', () => postCmd('/api/v1/cmd/inject_fault', {fault_type: 'thermal_hotspot'}));
document.getElementById('btn-fault-gas').addEventListener('click', () => postCmd('/api/v1/cmd/inject_fault', {fault_type: 'gas_h2s'}));
document.getElementById('btn-fault-bat').addEventListener('click', () => postCmd('/api/v1/cmd/inject_fault', {fault_type: 'low_battery'}));
document.getElementById('btn-preset-oil').addEventListener('click', () => postCmd('/api/v1/cmd/reset', {preset: 'oilfield'}));
document.getElementById('btn-preset-sub').addEventListener('click', () => postCmd('/api/v1/cmd/reset', {preset: 'substation'}));
document.getElementById('btn-dl-nav2').addEventListener('click', () => downloadFile('/api/v1/export/nav2_waypoints.yaml', 'nav2_follow_waypoints.yaml'));
document.getElementById('btn-dl-json').addEventListener('click', () => downloadFile('/api/v1/export/audit_report.json', 'inspection_audit_report.json'));
document.getElementById('btn-dl-md').addEventListener('click', () => downloadFile('/api/v1/export/audit_report.md', 'inspection_audit_report.md'));
document.getElementById('btn-dl-tel').addEventListener('click', () => downloadFile('/api/v1/export/telemetry.jsonl', 'inspection_telemetry.jsonl'));
document.getElementById('btn-connect').addEventListener('click', () => {
  bearerToken = (document.getElementById('tok-input').value || '').trim();
  connectStream();
});

async function connectStream() {
  if (streamAbort) { try { streamAbort.abort(); } catch (_) {} }
  streamAbort = new AbortController();
  const lp = document.getElementById('pill-link');
  lp.textContent = 'connecting...'; lp.className = 'pill warn';
  try {
    const r = await fetch('/api/v1/events', {headers: authHeaders(false), signal: streamAbort.signal});
    if (!r.ok || !r.body) {
      lp.textContent = r.status === 401 ? 'auth failed' : 'disconnected';
      lp.className = 'pill err';
      return;
    }
    lp.textContent = 'SSE live'; lp.className = 'pill ok';
    const reader = r.body.getReader();
    const decoder = new TextDecoder();
    let buf = '';
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      buf += decoder.decode(value, {stream: true});
      const parts = buf.split('\n\n');
      buf = parts.pop() || '';
      for (const chunk of parts) {
        for (const line of chunk.split('\n')) {
          if (line.startsWith('data: ')) {
            try { renderState(JSON.parse(line.slice(6))); } catch (_) {}
          }
        }
      }
    }
    lp.textContent = 'disconnected'; lp.className = 'pill err';
  } catch (e) {
    if (e && e.name === 'AbortError') return;
    lp.textContent = 'disconnected'; lp.className = 'pill err';
  }
}

async function boot() {
  try {
    const r = await fetch('/api/v1/health');
    const h = await r.json();
    if (h.auth_required) {
      document.getElementById('auth-wrap').style.display = 'flex';
      addLog('Bearer token required — paste session token above.');
      return;
    }
  } catch (_) {}
  connectStream();
}

window.addEventListener('keydown', e => {
  const t = e.target;
  if (t && (t.tagName === 'TEXTAREA' || (t.tagName === 'INPUT' && (t.type === 'password' || t.type === 'text')))) return;
  if (e.code === 'Space') { e.preventDefault(); triggerEstop(); }
});
boot();
"""

DASHBOARD_SCRIPT_SHA256 = base64.b64encode(hashlib.sha256(DASHBOARD_SCRIPT.encode("utf-8")).digest()).decode("ascii")

_HTML_BODY = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Unitree Quadruped Inspection Mission — Digital Twin Console</title>
<style>
  :root {
    --bg: #0b1120; --panel: #111827; --border: #1f2937;
    --text: #e5e7eb; --muted: #9ca3af; --accent: #38bdf8;
    --green: #22c55e; --amber: #f59e0b; --red: #ef4444;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: ui-sans-serif, system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); }
  .alert-banner { display: none; justify-content: space-between; align-items: center; gap: 12px; padding: 12px 20px; background: #7f1d1d; color: #fff; font-weight: 700; border-bottom: 2px solid #ef4444; }
  header { display: flex; justify-content: space-between; align-items: center; padding: 12px 20px; border-bottom: 1px solid var(--border); background: #0f172a; flex-wrap: wrap; gap: 8px; }
  header h1 { margin: 0; font-size: 17px; }
  .pill { display: inline-flex; align-items: center; padding: 4px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 600; background: #1e293b; border: 1px solid var(--border); }
  .pill.ok { color: var(--green); border-color: #166534; }
  .pill.warn { color: var(--amber); border-color: #92400e; }
  .pill.err { color: var(--red); border-color: #991b1b; }
  main { display: grid; grid-template-columns: 1.25fr 1fr; gap: 14px; padding: 14px 18px; max-width: 1380px; margin: 0 auto; }
  @media (max-width: 960px) { main { grid-template-columns: 1fr; } }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }
  .card h2 { margin: 0 0 10px 0; font-size: 12.5px; text-transform: uppercase; letter-spacing: 0.7px; color: var(--muted); }
  .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }
  .kpi { background: #0f172a; border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; }
  .kpi .label { font-size: 10.5px; color: var(--muted); }
  .kpi .val { font-size: 14.5px; font-weight: 700; margin-top: 2px; font-variant-numeric: tabular-nums; }
  canvas { width: 100%; height: 340px; background: #020617; border: 1px solid var(--border); border-radius: 8px; display: block; }
  .btn-row { display: flex; flex-wrap: wrap; gap: 7px; margin: 8px 0; }
  button { cursor: pointer; border: 1px solid var(--border); border-radius: 7px; padding: 8px 11px; font-size: 12.5px; font-weight: 600; background: #1e293b; color: var(--text); }
  button:hover { background: #334155; }
  button.primary { background: #0369a1; border-color: #0284c7; }
  button.warn { background: #92400e; border-color: #f59e0b; }
  button.estop { background: #b91c1c; border-color: #ef4444; color: #fff; width: 100%; padding: 12px; font-size: 15px; }
  button.estop:hover { background: #dc2626; }
  button.mini { padding: 3px 8px; font-size: 11px; }
  .alarm-box { display: none; justify-content: space-between; align-items: center; gap: 10px; padding: 10px 12px; margin: 8px 0; border-radius: 8px; background: #451a03; border: 1px solid #f59e0b; color: #fde68a; font-size: 12.5px; }
  .clear-confirm { display: flex; align-items: center; gap: 8px; margin: 6px 0 8px 0; font-size: 12px; color: #fca5a5; }
  .wp-list { display: grid; gap: 6px; margin-top: 8px; font-size: 12px; }
  .wp-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 6px 8px; background: #0f172a; border: 1px solid var(--border); border-radius: 6px; }
  .auth-bar { display: flex; gap: 6px; margin-bottom: 8px; }
  .auth-bar input { flex: 1; background: #020617; color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 6px 10px; font-size: 12px; }
  pre { margin: 8px 0 0 0; background: #020617; border: 1px solid var(--border); border-radius: 8px; padding: 9px; font-size: 11px; max-height: 115px; overflow: auto; color: #93c5fd; }
</style>
</head>
<body>
<div id="estop-alert" class="alert-banner">
  <span id="estop-alert-msg">E-STOP LATCHED</span>
  <button id="btn-dismiss-alert" type="button">Dismiss</button>
</div>
<header>
  <h1>🐕 Unitree Quadruped Inspection Digital Twin <span style="color:#38bdf8;font-weight:500;">v2.0</span></h1>
  <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
    <span id="pill-robot" class="pill">robot: ...</span>
    <span id="pill-link" class="pill warn">connecting...</span>
    <span id="pill-state" class="pill">state: ...</span>
  </div>
</header>
<main>
  <section class="card">
    <h2>Live Oilfield / Substation Site Map &amp; 3D Geofence Guard</h2>
    <div class="kpis">
      <div class="kpi"><div class="label">Battery / RTH</div><div id="kpi-bat" class="val">-- %</div></div>
      <div class="kpi"><div class="label">Speed / Odo</div><div id="kpi-spd" class="val">0.0 m/s</div></div>
      <div class="kpi"><div class="label">Peak Thermal</div><div id="kpi-thm" class="val">-- °C</div></div>
      <div class="kpi"><div class="label">4-Ch Gas</div><div id="kpi-gas" class="val">--</div></div>
    </div>
    <canvas id="mapCanvas" width="700" height="340"></canvas>
    <div class="btn-row" style="margin-top:10px;">
      <button id="btn-dl-nav2" type="button">Export Nav2 FollowWaypoints YAML</button>
      <button id="btn-dl-json" type="button">Audit Report JSON</button>
      <button id="btn-dl-md" type="button">Audit Report MD</button>
      <button id="btn-dl-tel" type="button">Telemetry JSONL</button>
    </div>
  </section>

  <section class="card">
    <h2>Mission State Machine &amp; Safety Controls</h2>
    <div id="auth-wrap" class="auth-bar" style="display:none;">
      <input id="tok-input" type="password" placeholder="Paste Bearer token">
      <button id="btn-connect" type="button">Connect</button>
    </div>
    <button id="btn-estop" class="estop" type="button">⛔ EMERGENCY STOP (Space)</button>
    <div class="btn-row">
      <button id="btn-start" class="primary" type="button">Start Patrol</button>
      <button id="btn-pause" type="button">Pause</button>
      <button id="btn-resume" class="primary" type="button">Resume</button>
      <button id="btn-rth" class="warn" type="button">Return to Dock (RTH)</button>
      <button id="btn-clear" type="button">Clear E-Stop</button>
    </div>
    <label class="clear-confirm">
      <input id="chk-clear" type="checkbox">
      <span>Confirm site clear &amp; fault resolved for E-Stop #<span id="lbl-estop-id">0</span></span>
    </label>
    <div id="alarm-box" class="alarm-box">
      <span id="alarm-text">Alarm</span>
      <button id="btn-ack" class="warn mini" type="button">Acknowledge Alarm</button>
    </div>
    <div class="btn-row">
      <button id="btn-preset-oil" type="button">Preset: Oilfield (B2-Ex)</button>
      <button id="btn-preset-sub" type="button">Preset: Substation (As2-W)</button>
    </div>
    <div class="btn-row">
      <button id="btn-fault-thm" class="warn mini" type="button">Test Thermal 94.5°C</button>
      <button id="btn-fault-gas" class="warn mini" type="button">Test H2S 18 ppm</button>
      <button id="btn-fault-bat" class="warn mini" type="button">Test Low-Battery RTH</button>
    </div>
    <h2 style="margin-top:10px;">Waypoints (Retry / Skip)</h2>
    <div id="wp-list" class="wp-list"></div>
    <pre id="log">Ready.</pre>
  </section>
</main>
"""

DASHBOARD_HTML = _HTML_BODY + "<script>" + DASHBOARD_SCRIPT + "</script>\n</body>\n</html>\n"
