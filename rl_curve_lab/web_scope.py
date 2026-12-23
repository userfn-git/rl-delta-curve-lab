"""Localhost-only stdlib HTTP + SSE Live Scope & control-plane server (v2.1.0, zero dependencies)."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from typing import Callable

WEB_SCOPE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>RL Delta-Curve Lab v2.1.0 — Local Web Scope</title>
<style>
  :root {
    --bg: #0d1117; --card: #161b22; --border: #30363d; --fg: #e6edf3;
    --muted: #8b949e; --accent: #38bdf8; --good: #22c55e; --warn: #f59e0b; --bad: #ef4444;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--fg); padding: 14px; font-size: 13px; }
  h1 { margin: 0 0 4px; font-size: 18px; }
  .sub { color: var(--muted); font-size: 12px; margin-bottom: 10px; }
  .row { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 10px; background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }
  .banner { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 8px 12px; margin-bottom: 10px; font-family: ui-monospace, monospace; font-size: 11.5px; line-height: 1.5; }
  label { display: flex; align-items: center; gap: 6px; color: var(--muted); font-size: 12px; }
  select, input[type=range], button { accent-color: var(--accent); background: var(--bg); color: var(--fg); border: 1px solid var(--border); border-radius: 6px; padding: 4px 8px; font-size: 12px; }
  select:disabled { opacity: 0.45; }
  button { cursor: pointer; background: #1f2937; }
  button:hover { border-color: var(--accent); }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 12px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }
  .card h2 { margin: 0 0 8px; font-size: 13px; color: var(--fg); display: flex; justify-content: space-between; }
  canvas { width: 100%; height: 220px; display: block; background: #0b0f14; border-radius: 6px; border: 1px solid var(--border); }
  .metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 8px; margin-top: 12px; }
  .m { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; }
  .m .k { color: var(--muted); font-size: 11px; }
  .m .v { font-family: ui-monospace, monospace; font-size: 13.5px; margin-top: 2px; }
  .pill { font-size: 11px; padding: 2px 7px; border-radius: 999px; background: #1e293b; color: var(--accent); }
</style>
</head>
<body>
  <h1>RL Delta-Curve Lab v2.1.0 — Local Scope (Web Fallback)</h1>
  <div class="sub">Passive read-only telemetry • Real TAInput.ini sync • Auto Replay move/JSON/CSV • Exponential &amp; RL Physics (g = -650 uu/s²)</div>

  <div class="row">
    <label>Mode
      <select id="mode">
        <option value="live">live (REAL)</option>
        <option value="auto">auto (REAL)</option>
        <option value="xinput">xinput</option>
        <option value="kbm">kbm (TAInput)</option>
        <option value="sim">sim (Test)</option>
      </select>
    </label>
    <label>Equation
      <select id="family">
        <option value="speed_exp">speed_exp</option>
        <option value="exponential">exponential</option>
        <option value="power">power</option>
        <option value="s_curve">s_curve</option>
        <option value="dual_zone">dual_zone</option>
        <option value="cubic_bezier">cubic_bezier</option>
        <option value="newton_poly">newton_poly</option>
      </select>
    </label>
    <label>Sim Scenario
      <select id="maneuver" disabled>
        <option value="speedflip">speedflip</option>
        <option value="supersonic_drift">supersonic_drift</option>
        <option value="micro_dribble">micro_dribble</option>
        <option value="half_flip">half_flip</option>
        <option value="full_sweep">full_sweep</option>
      </select>
    </label>
    <label>DZ <input id="deadzone" type="range" min="0" max="0.4" step="0.01" value="0.05" /><span id="dzVal">0.05</span></label>
    <label><span id="expLabel">k</span> <input id="expSlider" type="range" min="-6" max="6" step="0.1" value="2.5" /><span id="expVal">2.50</span></label>
    <label>k(v) <input id="speed_coupling" type="range" min="-4" max="6" step="0.1" value="2.5" /><span id="spdKVal">2.50</span></label>
    <label>Tau ms <input id="tau_ms" type="range" min="0" max="60" step="1" value="0" /><span id="tauVal">0</span></label>
    <button id="engineBtn">Engine: ON</button>
    <button id="exportBtn">Export LUT + INI</button>
    <button id="scanBtn">Scan Replays</button>
    <button id="refillBtn">Refill Boost</button>
    <span id="status" class="pill">connecting...</span>
  </div>

  <div class="banner">
    <div id="taBanner">TAInput.ini: waiting...</div>
    <div id="repBanner" style="color: var(--muted);">Replay Pipeline: waiting...</div>
  </div>

  <div class="grid">
    <div class="card"><h2>Response Curve f(x, v) <span id="lutBadge" class="pill">LUT</span></h2><canvas id="curveCanvas"></canvas></div>
    <div class="card"><h2>2D Polar Stick Scope (30°–42° Cone) <span id="coneBadge" class="pill">OUT</span></h2><canvas id="polarCanvas"></canvas></div>
    <div class="card"><h2>Fixed-Scale dt [0..12ms] &amp; d/dt [-25..+25] <span id="hzBadge" class="pill">0 Hz</span></h2><canvas id="dtCanvas"></canvas></div>
  </div>

  <div class="metrics">
    <div class="m"><div class="k">Actual dt / Jitter</div><div class="v" id="mDt">-</div></div>
    <div class="m"><div class="k">Source / k_eff</div><div class="v" id="mSrc">-</div></div>
    <div class="m"><div class="k">Speed / Supersonic</div><div class="v" id="mSpeed">-</div></div>
    <div class="m"><div class="k">Boost Tank / Wasted</div><div class="v" id="mBoost">-</div></div>
    <div class="m"><div class="k">RL Air ω / 5.5 Cap</div><div class="v" id="mAir">-</div></div>
    <div class="m"><div class="k">Altitude Z / Pitch / Flip</div><div class="v" id="mFlip">-</div></div>
    <div class="m"><div class="k">Throttle / Aero Drag</div><div class="v" id="mAero">-</div></div>
    <div class="m"><div class="k">Launch.log Map</div><div class="v" id="mMap">-</div></div>
  </div>

<script>
const dtHist = [];
const d1Hist = [];
let latestState = null;
let syncedOnce = false;
const $ = (id) => document.getElementById(id);

function resizeCanvas(c) {
  const r = c.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(100, Math.floor(r.width * dpr));
  const h = Math.max(100, Math.floor(r.height * dpr));
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  return { ctx: c.getContext('2d'), w, h, dpr };
}

function updateExpRange(fam) {
  const sl = $('expSlider');
  if (fam === 'power' || fam === 's_curve') {
    $('expLabel').textContent = 'Exp';
    sl.min = '0.25'; sl.max = '3.0'; sl.step = '0.05';
  } else {
    $('expLabel').textContent = 'k';
    sl.min = '-6.0'; sl.max = '6.0'; sl.step = '0.1';
  }
}

function drawCurve(st) {
  const { ctx, w, h, dpr } = resizeCanvas($('curveCanvas'));
  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = '#1f2937'; ctx.lineWidth = dpr;
  ctx.beginPath(); ctx.moveTo(0, h / 2); ctx.lineTo(w, h / 2); ctx.moveTo(w / 2, 0); ctx.lineTo(w / 2, h); ctx.stroke();
  ctx.save(); ctx.setLineDash([4 * dpr, 4 * dpr]); ctx.strokeStyle = '#475569';
  ctx.beginPath(); ctx.moveTo(0, h); ctx.lineTo(w, 0); ctx.stroke(); ctx.restore();
  const pts = st.curve_points || [];
  if (pts.length > 1) {
    ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 2 * dpr; ctx.beginPath();
    pts.forEach(([x, y], i) => {
      const px = ((x + 1) / 2) * w, py = ((1 - y) / 2) * h;
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    });
    ctx.stroke();
  }
  const last = st.stats?.last;
  if (last) {
    const px = ((last.raw_steer + 1) / 2) * w;
    const py = ((1 - last.smooth_steer) / 2) * h;
    ctx.fillStyle = '#22c55e'; ctx.beginPath(); ctx.arc(px, py, 5 * dpr, 0, Math.PI * 2); ctx.fill();
  }
}

function drawPolar(st) {
  const { ctx, w, h, dpr } = resizeCanvas($('polarCanvas'));
  ctx.clearRect(0, 0, w, h);
  const cx = w / 2, cy = h / 2, R = Math.min(w, h) * 0.42;
  ctx.fillStyle = 'rgba(34,197,94,0.18)';
  for (const sign of [-1, 1]) {
    ctx.beginPath(); ctx.moveTo(cx, cy);
    const a1 = -Math.PI / 2 + sign * (30 * Math.PI / 180);
    const a2 = -Math.PI / 2 + sign * (42 * Math.PI / 180);
    ctx.arc(cx, cy, R, Math.min(a1, a2), Math.max(a1, a2)); ctx.closePath(); ctx.fill();
  }
  ctx.strokeStyle = '#30363d'; ctx.lineWidth = dpr;
  [0.25, 0.5, 0.75, 1.0].forEach(f => { ctx.beginPath(); ctx.arc(cx, cy, R * f, 0, Math.PI * 2); ctx.stroke(); });
  ctx.beginPath(); ctx.moveTo(cx - R, cy); ctx.lineTo(cx + R, cy); ctx.moveTo(cx, cy - R); ctx.lineTo(cx, cy + R); ctx.stroke();
  const last = st.stats?.last;
  if (last) {
    const vx = cx + last.smooth_steer * R;
    const vy = cy - last.smooth_pitch * R;
    ctx.strokeStyle = last.speedflip_in_cone ? '#22c55e' : '#38bdf8';
    ctx.lineWidth = 2.5 * dpr; ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(vx, vy); ctx.stroke();
    ctx.fillStyle = ctx.strokeStyle; ctx.beginPath(); ctx.arc(vx, vy, 4.5 * dpr, 0, Math.PI * 2); ctx.fill();
  }
}

function drawDt() {
  const { ctx, w, h, dpr } = resizeCanvas($('dtCanvas'));
  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = '#1f2937'; ctx.lineWidth = dpr;
  ctx.beginPath(); ctx.moveTo(0, h / 2); ctx.lineTo(w, h / 2); ctx.stroke();

  ctx.fillStyle = '#94a3b8'; ctx.font = `${Math.round(10.5 * dpr)}px ui-monospace, monospace`;
  ctx.fillText('Amber: dt ms [FIXED 0..12]  |  Cyan: d(steer)/dt [FIXED -25..+25 1/s]', 6 * dpr, 13 * dpr);

  if (dtHist.length < 2) return;
  ctx.strokeStyle = '#f59e0b'; ctx.lineWidth = 1.8 * dpr; ctx.beginPath();
  dtHist.forEach((v, i) => {
    const x = (i / (dtHist.length - 1)) * w;
    const norm = Math.max(0, Math.min(1, v / 12.0));
    const y = (h - 6 * dpr) - norm * (h - 28 * dpr);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();

  ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 1.6 * dpr; ctx.beginPath();
  d1Hist.forEach((v, i) => {
    const x = (i / (d1Hist.length - 1)) * w;
    const norm = Math.max(-1, Math.min(1, v / 25.0));
    const y = (h * 0.5 + 8 * dpr) - norm * (h * 0.36);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

function syncControls(st) {
  const cfg = st.config || {};
  const setIfIdle = (id, val) => {
    const el = $(id);
    if (el && document.activeElement !== el && val !== undefined && val !== null) el.value = String(val);
  };
  setIfIdle('mode', st.mode);
  $('maneuver').disabled = (st.mode !== 'sim');
  setIfIdle('family', cfg.family);
  setIfIdle('maneuver', st.maneuver);
  updateExpRange(cfg.family);
  if (typeof cfg.deadzone === 'number') { setIfIdle('deadzone', cfg.deadzone); $('dzVal').textContent = cfg.deadzone.toFixed(2); }
  const expV = (cfg.family === 'power' || cfg.family === 's_curve') ? cfg.exponent : cfg.exp_k;
  if (typeof expV === 'number') { setIfIdle('expSlider', expV); $('expVal').textContent = expV.toFixed(2); }
  if (typeof cfg.speed_coupling === 'number') { setIfIdle('speed_coupling', cfg.speed_coupling); $('spdKVal').textContent = cfg.speed_coupling.toFixed(2); }
  if (typeof st.tau_ms === 'number') { setIfIdle('tau_ms', Math.round(st.tau_ms)); $('tauVal').textContent = String(Math.round(st.tau_ms)); }
}

function render(st) {
  latestState = st;
  if (!syncedOnce) { syncControls(st); syncedOnce = true; }
  const engOn = st.engine_enabled !== false;
  $('engineBtn').textContent = engOn ? 'Engine: ON' : 'Engine: OFF';
  $('engineBtn').style.borderColor = engOn ? 'var(--good)' : 'var(--bad)';

  const ta = st.tainput || {};
  if (ta.exists) {
    $('taBanner').textContent = `TAInput.ini: SYNCED | DZ=${ta.gamepad_deadzone ?? '-'} DodgeDZ=${ta.dodge_deadzone ?? '-'} Steer=${ta.steering_sensitivity ?? '-'} Air=${ta.aerial_sensitivity ?? '-'} | ${ta.path}`;
    $('taBanner').style.color = 'var(--good)';
  } else {
    $('taBanner').textContent = `TAInput.ini: NOT FOUND (read-only watch on ${ta.path || 'Config/TAInput.ini'})`;
    $('taBanner').style.color = 'var(--warn)';
  }

  const rep = st.replays || {};
  const lat = rep.latest;
  let repLine = `Replay Pipeline (${rep.action || 'move'}): moved=${rep.moved_count || 0} parsed=${rep.parsed_count || 0}`;
  if (lat) repLine += ` | latest: ${lat.map_name || '?'} ${lat.team0_score}-${lat.team1_score} [${lat.player_name || '?'}]`;
  $('repBanner').textContent = repLine;

  const last = st.stats?.last;
  if (last) {
    dtHist.push(last.dt_ms); if (dtHist.length > 120) dtHist.shift();
    d1Hist.push(last.d_steer_dt); if (d1Hist.length > 120) d1Hist.shift();
    $('mDt').textContent = `${last.dt_ms.toFixed(2)} ms / ${(st.stats.jitter_us || 0).toFixed(0)} us`;
    $('mSrc').textContent = `${last.source_name || '-'} (k=${(last.effective_exp_k || 0).toFixed(2)})`;
    $('mSpeed').textContent = `${last.speed_uu.toFixed(0)} uu/s (${(last.supersonic_ratio * 100).toFixed(0)}%)`;
    $('mBoost').textContent = `${(last.rl_boost_amount ?? 100).toFixed(1)}% (w=${(last.rl_boost_wasted || 0).toFixed(1)})`;
    $('mAir').textContent = `${(last.rl_omega_norm || 0).toFixed(2)}/5.5 rad/s`;
    const flipTag = last.rl_flip_cancel ? 'CANCEL' : (last.rl_dodge_active ? 'DODGE' : (last.rl_grounded ? 'GND' : 'AIR'));
    $('mFlip').textContent = `Z=${(last.rl_pos_z || 0).toFixed(0)} | ${(last.rl_pitch_angle_deg || 0).toFixed(0)}° [${flipTag}]`;
    $('mAero').textContent = `${(last.rl_throttle_accel || 0).toFixed(0)} uu/s² | ${(last.drag_force_n || 0).toFixed(1)}N`;
    $('coneBadge').textContent = last.speedflip_in_cone ? 'IN CONE' : `${last.speedflip_angle_deg.toFixed(0)}°`;
  }
  $('mMap').textContent = `${st.log_watcher?.map_name || 'Unknown'} (${st.log_watcher?.match_state || 'WAIT'})`;
  $('lutBadge').textContent = `LUT ${st.lut?.checksum_short || '-'}`;
  $('hzBadge').textContent = engOn ? `${(st.stats?.effective_hz || 0).toFixed(0)} Hz` : 'PAUSED';
  drawCurve(st); drawPolar(st); drawDt();
}

async function postJson(url, body) {
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  if (res.ok) return await res.json();
  return null;
}

document.addEventListener('visibilitychange', async () => {
  if (document.visibilityState === 'visible') {
    try {
      const res = await fetch('/api/state', { cache: 'no-store' });
      if (res.ok) { const st = await res.json(); syncControls(st); render(st); }
    } catch (_) {}
  }
});

$('mode').addEventListener('change', (e) => { $('maneuver').disabled = (e.target.value !== 'sim'); postJson('/api/config', { mode: e.target.value }); });
$('family').addEventListener('change', (e) => { updateExpRange(e.target.value); postJson('/api/config', { family: e.target.value }); });
$('maneuver').addEventListener('change', (e) => postJson('/api/config', { maneuver: e.target.value }));
$('deadzone').addEventListener('input', (e) => { $('dzVal').textContent = parseFloat(e.target.value).toFixed(2); postJson('/api/config', { deadzone: parseFloat(e.target.value) }); });
$('expSlider').addEventListener('input', (e) => {
  const v = parseFloat(e.target.value);
  $('expVal').textContent = v.toFixed(2);
  const fam = $('family').value;
  const field = (fam === 'power' || fam === 's_curve') ? 'exponent' : 'exp_k';
  const patch = {}; patch[field] = v; postJson('/api/config', patch);
});
$('speed_coupling').addEventListener('input', (e) => { $('spdKVal').textContent = parseFloat(e.target.value).toFixed(2); postJson('/api/config', { speed_coupling: parseFloat(e.target.value) }); });
$('tau_ms').addEventListener('input', (e) => { $('tauVal').textContent = e.target.value; postJson('/api/config', { tau_ms: parseFloat(e.target.value) }); });
$('engineBtn').addEventListener('click', async () => {
  const next = latestState ? latestState.engine_enabled === false : false;
  const data = await postJson('/api/engine', { enabled: next });
  if (data) { render(data); $('status').textContent = data.engine_enabled ? 'ENGINE ON' : 'ENGINE OFF'; }
});
$('exportBtn').addEventListener('click', async () => {
  const data = await postJson('/api/export-lut', {});
  if (data) $('status').textContent = `Exported ${data.files.length} LUT + INI (${data.checksum_short})`;
});
$('scanBtn').addEventListener('click', async () => {
  const data = await postJson('/api/replays/scan', {});
  if (data) $('status').textContent = `Replays parsed: ${data.replays?.parsed_count || 0}`;
});
$('refillBtn').addEventListener('click', () => postJson('/api/config', { refill_boost: true }));

const es = new EventSource('/api/stream');
es.onopen = () => { $('status').textContent = 'LIVE SSE'; };
es.onmessage = (ev) => { try { render(JSON.parse(ev.data)); } catch (_) {} };
es.onerror = () => { $('status').textContent = 'reconnecting...'; };
</script>
</body>
</html>
"""


class WebScopeServer:
    """Thread-safe localhost HTTP/SSE server exposing state, config, LUT export, and replay APIs."""

    def __init__(
        self,
        get_state: Callable[[], dict],
        apply_config: Callable[[dict], dict],
        export_lut: Callable[[], dict],
        set_engine_enabled: Callable[[bool], dict] | None = None,
        get_replays: Callable[[], dict] | None = None,
        scan_replays: Callable[[], dict] | None = None,
        host: str = "127.0.0.1",
        port: int = 8765,
        stream_interval_s: float = 0.04,
    ) -> None:
        self._get_state = get_state
        self._apply_config = apply_config
        self._export_lut = export_lut
        self._set_engine_enabled = set_engine_enabled
        self._get_replays = get_replays
        self._scan_replays = scan_replays
        self._host = host
        self._port = int(port)
        self._stream_interval_s = max(0.02, float(stream_interval_s))
        self._stop_event = threading.Event()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        if self._httpd is None:
            return f"http://{self._host}:{self._port}"
        actual_port = self._httpd.server_address[1]
        return f"http://{self._host}:{actual_port}"

    @property
    def port(self) -> int:
        if self._httpd is None:
            return self._port
        return int(self._httpd.server_address[1])

    def start(self) -> str:
        parent = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

            def _send_json(self, payload: dict, status: int = 200) -> None:
                raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path == "/":
                    raw = WEB_SCOPE_HTML.encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

                if path == "/api/state":
                    self._send_json(parent._get_state())
                    return

                if path == "/api/replays":
                    if parent._get_replays is not None:
                        self._send_json(parent._get_replays())
                    else:
                        self._send_json(parent._get_state().get("replays", {}))
                    return

                if path == "/api/stream":
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    try:
                        while not parent._stop_event.is_set():
                            snap = json.dumps(parent._get_state(), separators=(",", ":"))
                            frame = f"data: {snap}\n\n".encode("utf-8")
                            self.wfile.write(frame)
                            self.wfile.flush()
                            parent._stop_event.wait(parent._stream_interval_s)
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    return

                self._send_json({"error": "Not found"}, status=404)

            def do_POST(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path == "/api/export-lut":
                    self._send_json(parent._export_lut())
                    return

                if path == "/api/replays/scan":
                    if parent._scan_replays is not None:
                        self._send_json(parent._scan_replays())
                    else:
                        self._send_json({"newly_processed": [], "replays": {}})
                    return

                if path == "/api/engine":
                    try:
                        length = int(self.headers.get("Content-Length", "0"))
                    except ValueError:
                        self._send_json({"error": "Invalid Content-Length"}, status=400)
                        return
                    if length < 0 or length > 4096:
                        self._send_json({"error": "Payload too large"}, status=413)
                        return
                    body = self.rfile.read(length) if length > 0 else b"{}"
                    try:
                        payload = json.loads(body.decode("utf-8"))
                        if not isinstance(payload, dict) or "enabled" not in payload:
                            raise ValueError("JSON body must include boolean 'enabled'")
                        enabled = bool(payload["enabled"])
                        if parent._set_engine_enabled is not None:
                            result = parent._set_engine_enabled(enabled)
                        else:
                            result = parent._apply_config({"engine_enabled": enabled})
                        self._send_json(result)
                    except (ValueError, TypeError, json.JSONDecodeError) as exc:
                        self._send_json({"error": str(exc)}, status=400)
                    return

                if path == "/api/config":
                    try:
                        length = int(self.headers.get("Content-Length", "0"))
                    except ValueError:
                        self._send_json({"error": "Invalid Content-Length"}, status=400)
                        return
                    if length < 0 or length > 65536:
                        self._send_json({"error": "Payload too large"}, status=413)
                        return
                    body = self.rfile.read(length) if length > 0 else b"{}"
                    try:
                        patch = json.loads(body.decode("utf-8"))
                        if not isinstance(patch, dict):
                            raise ValueError("JSON body must be an object")
                        result = parent._apply_config(patch)
                        self._send_json(result)
                    except (ValueError, TypeError, json.JSONDecodeError) as exc:
                        self._send_json({"error": str(exc)}, status=400)
                    return

                self._send_json({"error": "Not found"}, status=404)

        class _Server(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._stop_event.clear()
        self._httpd = _Server((self._host, self._port), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="rl-web-scope", daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        self._stop_event.set()
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
