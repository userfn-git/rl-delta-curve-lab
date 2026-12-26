"""Localhost-only stdlib HTTP + SSE Motorsport Telemetry Cockpit server (v2.2.1, shared broadcast cache)."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
from typing import Callable

WEB_SCOPE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>RL Delta-Curve Lab v2.2.1 — Telemetry Cockpit</title>
<style>
  :root {
    --obsidian: #070a10; --panel: #0e1420; --panel-alt: #111827; --scope: #080c14;
    --border: #1e293b; --grid: #182234; --fg: #eaf2fc; --muted: #8696ae;
    --cyan: #00e5ff; --cyan-bg: rgba(0,229,255,0.12); --amber: #ffb020;
    --emerald: #10b981; --violet: #a855f7; --bad: #ef4444;
    --mono: ui-monospace, 'Cascadia Mono', Consolas, monospace;
    --ui: system-ui, -apple-system, 'Segoe UI', sans-serif;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: var(--ui); background: radial-gradient(circle at top right, #0d1b2e 0%, var(--obsidian) 55%); color: var(--fg); min-height: 100vh; font-size: 12px; }
  .shell { display: flex; flex-direction: column; min-height: 100vh; }
  .topbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 9px 14px; background: rgba(10,14,23,0.95); border-bottom: 1px solid var(--border); flex-wrap: wrap; }
  .brand { display: flex; align-items: center; gap: 8px; }
  .dot { width: 9px; height: 9px; border-radius: 50%; background: var(--amber); box-shadow: 0 0 8px var(--amber); }
  .brand h1 { margin: 0; font-size: 14px; letter-spacing: 0.04em; }
  .ver { font-family: var(--mono); color: var(--cyan); font-size: 11.5px; }
  .chip { font-family: var(--mono); font-size: 10px; font-weight: 700; padding: 2px 7px; border-radius: 4px; background: var(--cyan-bg); color: var(--cyan); border: 1px solid var(--cyan); }
  .topkpis { font-family: var(--mono); font-size: 11px; color: var(--muted); }
  .body { display: grid; grid-template-columns: 274px 1fr; gap: 10px; padding: 10px; flex: 1; }
  .view-charts .body { grid-template-columns: 1fr; }
  .view-charts .sidebar, .view-charts #consoleCard, .view-charts #opsGrid { display: none; }
  .view-console #chartsStage { display: none; }
  @media (max-width: 960px) { .body { grid-template-columns: 1fr; } }
  .sidebar, .card { background: rgba(14,20,32,0.94); border: 1px solid var(--border); border-radius: 10px; padding: 10px; }
  .sec { font-family: var(--mono); font-size: 9.5px; font-weight: 700; color: var(--muted); letter-spacing: 0.08em; margin: 10px 0 6px; }
  .sec:first-child { margin-top: 0; }
  .pills { display: flex; flex-wrap: wrap; gap: 5px; }
  .pills.two { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }
  .pill { font-family: var(--mono); font-size: 10px; font-weight: 700; padding: 5px 8px; border-radius: 6px; background: var(--panel-alt); color: var(--muted); border: 1px solid var(--border); cursor: pointer; text-align: center; transition: 0.12s; }
  .pill:hover { border-color: var(--cyan); color: var(--fg); }
  .pill.active { background: #083344; border-color: var(--cyan); color: var(--cyan); box-shadow: 0 0 10px rgba(0,229,255,0.22); }
  .formula { font-family: var(--mono); font-size: 9.5px; color: var(--cyan); margin: 6px 0 4px; opacity: 0.9; }
  .srow { margin: 7px 0; }
  .srow .hd { display: flex; justify-content: space-between; font-family: var(--mono); font-size: 9.5px; color: var(--muted); margin-bottom: 2px; }
  .srow .hd b { color: var(--fg); font-weight: 600; }
  input[type=range] { width: 100%; accent-color: var(--cyan); }
  .act { width: 100%; font-family: var(--mono); font-size: 10px; font-weight: 700; padding: 7px; border-radius: 6px; background: var(--panel-alt); cursor: pointer; margin-bottom: 5px; }
  .act.green { color: var(--emerald); border: 1px solid var(--emerald); }
  .act.cyan { color: var(--cyan); border: 1px solid var(--cyan); }
  .act.amber { color: var(--amber); border: 1px solid var(--amber); }
  .act.red { color: var(--bad); border: 1px solid var(--bad); }
  .act.violet { color: var(--violet); border: 1px solid var(--violet); }
  .io2 { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }
  .status-card { background: var(--panel-alt); border: 1px solid var(--border); border-radius: 6px; padding: 7px 8px; margin-top: 5px; font-family: var(--mono); font-size: 10px; line-height: 1.45; }
  .stage { display: flex; flex-direction: column; gap: 10px; }
  .ops-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; }
  @media (max-width: 1120px) { .ops-grid { grid-template-columns: 1fr; } }
  .hero { display: grid; grid-template-columns: 1fr 1.15fr; gap: 10px; margin-bottom: 10px; }
  @media (max-width: 1120px) { .hero { grid-template-columns: 1fr; } }
  .card-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 7px; font-family: var(--mono); font-size: 10px; font-weight: 700; color: var(--muted); letter-spacing: 0.05em; gap: 8px; }
  .badge { color: var(--cyan); }
  .kv { font-family: var(--mono); font-size: 10px; line-height: 1.55; color: var(--muted); }
  .kv b { color: var(--fg); }
  .cluster { display: grid; grid-template-columns: 1.05fr 0.95fr; grid-template-rows: 220px 88px; gap: 8px; }
  canvas { width: 100%; height: 100%; display: block; background: var(--scope); border: 1px solid var(--border); border-radius: 6px; }
  .curve-wrap { height: 316px; }
  .scope-wrap { height: 195px; }
  .console-log { height: 220px; overflow-y: auto; background: var(--scope); border: 1px solid var(--border); border-radius: 6px; padding: 6px 8px; font-family: var(--mono); font-size: 10.5px; line-height: 1.45; }
  .view-full .console-log { height: 140px; }
  .console-line { white-space: pre-wrap; word-break: break-word; }
  .lv-MISTAKE { color: var(--bad); }
  .lv-WARN { color: var(--amber); }
  .lv-GOOD { color: var(--emerald); }
  .lv-ACTION { color: var(--cyan); }
  .lv-SYS, .lv-CMD { color: var(--violet); }
  .console-prompt { display: flex; align-items: center; gap: 6px; margin-top: 6px; background: var(--scope); border: 1px solid var(--border); border-radius: 6px; padding: 4px 8px; }
  .console-prompt span { font-family: var(--mono); color: var(--cyan); font-weight: 700; }
  .console-prompt input { flex: 1; background: transparent; border: none; outline: none; color: var(--fg); font-family: var(--mono); font-size: 11px; }
  .mini-pill { font-family: var(--mono); font-size: 9px; font-weight: 700; padding: 2px 7px; border-radius: 4px; background: var(--panel-alt); color: var(--muted); border: 1px solid var(--border); cursor: pointer; }
  .mini-pill:hover { border-color: var(--cyan); color: var(--fg); }
  .foot { background: rgba(14,20,32,0.94); border: 1px solid var(--border); border-radius: 8px; padding: 7px 12px; font-family: var(--mono); font-size: 10.5px; color: var(--muted); }
  .compact .body { display: none; }
  .compact-bar { display: none; margin: 10px; padding: 10px 14px; background: rgba(7,10,16,0.92); border: 1px solid var(--cyan); border-radius: 10px; font-family: var(--mono); justify-content: space-between; align-items: center; }
  .compact .compact-bar { display: flex; }
  .minibar { width: 280px; height: 5px; background: var(--grid); border-radius: 3px; overflow: hidden; margin-top: 5px; }
  .minibar > i { display: block; height: 100%; background: var(--amber); width: 100%; }
  .skill-row { display: flex; justify-content: space-between; border-bottom: 1px solid #162033; padding: 2px 0; }
  .ok { color: var(--emerald); } .warn { color: var(--amber); } .bad { color: var(--bad); }
</style>
</head>
<body>
<div class="shell view-console" id="shell">
  <div class="topbar">
    <div class="brand">
      <div class="dot" id="liveDot"></div>
      <h1>RL DELTA LAB</h1>
      <span class="ver">// v2.2.1</span>
      <span class="chip">SHARED BROADCAST</span>
    </div>
    <div class="topkpis" id="topKpi">0 Hz  |  dt -- ms  |  jit -- us</div>
    <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
      <span id="status" class="ver" style="color:var(--amber);">CONNECTING</span>
      <div class="pills" id="viewPills">
        <button class="pill active" data-view="console">CONSOLE</button>
        <button class="pill" data-view="charts">CHARTS</button>
        <button class="pill" data-view="full">FULL</button>
      </div>
      <button class="pill" id="chartsWinBtn">CHARTS WIN</button>
      <button class="pill" id="compactBtn">COMPACT</button>
    </div>
  </div>

  <div class="compact-bar">
    <div>
      <div id="hudMain">WEB // connecting...</div>
      <div class="minibar"><i id="hudBoost"></i></div>
    </div>
    <div style="display:flex;gap:12px;align-items:center;">
      <span id="hudState" style="color:var(--emerald);font-weight:700;">GROUND</span>
      <button class="pill active" id="expandBtn">EXPAND</button>
    </div>
  </div>

  <div class="body">
    <div class="sidebar">
      <div class="sec">INPUT SOURCE</div>
      <div class="pills" id="modePills">
        <button class="pill active" data-mode="live">LIVE</button>
        <button class="pill" data-mode="xinput">XINPUT</button>
        <button class="pill" data-mode="kbm">KBM</button>
        <button class="pill" data-mode="sim">SIM</button>
      </div>

      <div id="simGroup" style="display:none;">
        <div class="sec">SIM SCENARIO</div>
        <div class="pills" id="simPills">
          <button class="pill active" data-mv="speedflip">SPEEDFLIP</button>
          <button class="pill" data-mv="supersonic_drift">SUPERSONIC</button>
          <button class="pill" data-mv="micro_dribble">DRIBBLE</button>
          <button class="pill" data-mv="half_flip">HALF-FLIP</button>
          <button class="pill" data-mv="full_sweep">SWEEP</button>
        </div>
      </div>

      <div class="sec">RESPONSE EQUATION</div>
      <div class="pills two" id="curvePills">
        <button class="pill active" data-fam="speed_exp">speed_exp</button>
        <button class="pill" data-fam="exponential">exponential</button>
        <button class="pill" data-fam="power">power</button>
        <button class="pill" data-fam="s_curve">s_curve</button>
        <button class="pill" data-fam="dual_zone">dual_zone</button>
        <button class="pill" data-fam="cubic_bezier">cubic_bezier</button>
        <button class="pill" data-fam="newton_poly" style="grid-column: span 2;">newton_poly</button>
      </div>
      <div class="formula" id="formulaTxt">f(a,v) = expm1(k_eff(v)*a) / expm1(k_eff(v))</div>

      <div class="sec">TUNING PARAMETERS</div>
      <div class="srow"><div class="hd"><span>DEADZONE</span><b id="dzVal">0.05</b></div><input id="deadzone" type="range" min="0" max="0.4" step="0.01" value="0.05" /></div>
      <div class="srow"><div class="hd"><span id="expLabel">CURVATURE (k)</span><b id="expVal">2.50</b></div><input id="expSlider" type="range" min="-6" max="6" step="0.1" value="2.5" /></div>
      <div class="srow"><div class="hd"><span style="color:var(--violet);">SPEED k(v)</span><b id="spdKVal">2.50</b></div><input id="speed_coupling" type="range" min="-4" max="6" step="0.1" value="2.5" /></div>
      <div class="srow"><div class="hd"><span>SMOOTH TAU</span><b id="tauVal">0 ms</b></div><input id="tau_ms" type="range" min="0" max="60" step="1" value="0" /></div>

      <div class="sec">ENGINE &amp; I/O</div>
      <button class="act green" id="engineBtn">ENGINE: ACTIVE</button>
      <div class="io2">
        <button class="act cyan" id="exportBtn">EXPORT LUT+INI</button>
        <button class="act amber" id="scanBtn">SCAN REPLAYS</button>
      </div>
      <button class="act green" id="refillBtn">REFILL BOOST TANK</button>
      <div class="io2">
        <button class="act red" id="recBtn">REC ACTIONS</button>
        <button class="act violet" id="luajitBtn">LUAJIT CONSOLE</button>
      </div>

      <div class="sec">LIVE SYNC STATUS</div>
      <div class="status-card"><div id="taBadge" style="color:var(--amber);font-weight:700;">TAInput.ini // WAIT</div><div id="taDetail" style="color:var(--muted);">Read-only watcher active</div></div>
      <div class="status-card"><div id="repBadge" style="color:var(--cyan);font-weight:700;">REPLAYS // move (0/0)</div><div id="repDetail" style="color:var(--muted);">Ready: Demos -&gt; replays/archive</div></div>
    </div>

    <div class="stage">
      <div class="ops-grid" id="opsGrid">
        <div class="card">
          <div class="card-head"><span>HARDWARE &amp; RL SERVER STATUS</span><span class="badge" id="rlBadge">WAITING</span></div>
          <div class="kv" id="hwStatusBox">XInput: checking...<br>KBM Focus Gate: ON<br>Server: -</div>
        </div>
        <div class="card">
          <div class="card-head"><span>1 TRUNK + 4 BRIDGES + 4 LOCAL LAYERS</span><span class="badge" id="dbBadge">HEALTHY</span></div>
          <div class="kv" id="dbStatusBox">L1 RAM: 0 | L2 JSONL: 0<br>L3 SQLite: 0 | L4 Agg: 0<br>EMA alpha: 1.00 | pull: 0.000</div>
        </div>
        <div class="card">
          <div class="card-head"><span>PASSIVE ML, SKILLS &amp; BLOCKS</span><span class="badge" id="mlBadge">0/5 OK</span></div>
          <div class="kv" id="mlStatusBox">Pred: idle | Consist: 100%<br>Zone: MIDFIELD | Blocks: 0</div>
        </div>
      </div>

      <div id="chartsStage">
        <div class="hero">
          <div class="card">
            <div class="card-head"><span>RESPONSE CURVE &amp; SPEED ENVELOPE</span><span class="badge" id="curveBadge">k_eff=0.00 | v=0</span></div>
            <div class="curve-wrap"><canvas id="curveCanvas"></canvas></div>
          </div>
          <div class="card">
            <div class="card-head"><span>SPEED / BOOST TACHOMETER + RADAR + AIR OMEGA</span><span class="badge" id="physBadge" style="color:var(--emerald);">GROUND</span></div>
            <div class="cluster">
              <canvas id="gaugeCanvas"></canvas>
              <canvas id="polarCanvas"></canvas>
              <canvas id="attCanvas" style="grid-column: span 2;"></canvas>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><span>DUAL-CHANNEL DELTA-TIME OSCILLOSCOPE</span><span class="badge" style="color:var(--amber);">FIXED 0..12ms  |  -25..+25 1/s</span></div>
          <div class="scope-wrap"><canvas id="dtCanvas"></canvas></div>
        </div>
      </div>

      <div class="card" id="consoleCard">
        <div class="card-head">
          <span>TELEMETRY &amp; MISTAKE CONSOLE</span>
          <div style="display:flex;gap:6px;align-items:center;">
            <span class="badge" id="consoleMeta" style="color:var(--emerald);">MISTAKES 0 | CONE 0/0 | REC OFF</span>
            <button class="mini-pill" id="verifyBtn">VERIFY</button>
            <button class="mini-pill" id="mistakesBtn">MISTAKES</button>
            <button class="mini-pill" id="clearConsoleBtn">CLEAR</button>
          </div>
        </div>
        <div class="console-log" id="consoleLog"></div>
        <div class="console-prompt">
          <span>&gt;</span>
          <input id="consoleInput" type="text" autocomplete="off" spellcheck="false" placeholder="help | layers | rules | ml | verify | blocks | rlstatus | algo | focus rl|any | inject jitter_pulse|off | mistakes | clear" />
        </div>
      </div>

      <div class="foot" id="footStrip">Accel 0 uu/s²  |  AeroDrag 0.0 N  |  P_drag 0 W  |  Gravity -650 uu/s²  |  Map Unknown  |  LUT -</div>
    </div>
  </div>
</div>

<script>
const dtHist = [], d1Hist = [], polarTrail = [];
const params = new URLSearchParams(window.location.search);
let viewMode = ['console', 'charts', 'full'].includes(params.get('view')) ? params.get('view') : 'console';
let latestState = null, activeFam = 'speed_exp', activeMode = 'live', activeMv = 'speedflip';
let lastDiagSeq = 0, isRecording = false, draggingSlider = false, cfgTimer = null, pendingPatch = {};
const $ = (id) => document.getElementById(id);

function setViewMode(mode) {
  viewMode = mode;
  const sh = $('shell');
  sh.classList.remove('view-console', 'view-charts', 'view-full');
  sh.classList.add('view-' + mode);
  setActivePill($('viewPills'), 'data-view', mode);
  if (mode !== 'console' && latestState) {
    const last = latestState.stats && latestState.stats.last;
    drawCurve(latestState, last); drawGauge(last); drawPolar(last); drawAttitude(last); drawDt();
  }
}

function resizeCanvas(c) {
  const r = c.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(80, Math.floor(r.width * dpr));
  const h = Math.max(40, Math.floor(r.height * dpr));
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  return { ctx: c.getContext('2d'), w, h, dpr };
}

function setActivePill(container, attr, val) {
  container.querySelectorAll('.pill').forEach(el => el.classList.toggle('active', el.getAttribute(attr) === val));
}

function scheduleConfigPatch(patch) {
  Object.assign(pendingPatch, patch);
  if (cfgTimer) clearTimeout(cfgTimer);
  cfgTimer = setTimeout(() => {
    const p = pendingPatch; pendingPatch = {}; cfgTimer = null;
    postJson('/api/config', p);
  }, 60);
}

function updateFormula(fam) {
  const map = {
    speed_exp: 'f(a,v) = expm1(k_eff(v)*a) / expm1(k_eff(v))',
    exponential: 'f(a)   = (exp(k*a) - 1) / (exp(k) - 1)',
    power: 'f(a)   = sign(a) * |a| ^ Exp',
    s_curve: 'f(a)   = lerp(a^p, smoothstep(a^p), b)',
    dual_zone: 'f(a)   = piecewise power @ knee (kx, ky)',
    newton_poly: 'N(a)   = sum f[x0..xj] prod(a - xi)',
    cubic_bezier: 'B(t)   = 28-step bisection cubic Bezier',
  };
  $('formulaTxt').textContent = map[fam] || map.speed_exp;
  const sl = $('expSlider');
  if (fam === 'power' || fam === 's_curve') {
    $('expLabel').textContent = 'EXPONENT (p)'; sl.min = '0.25'; sl.max = '3.0'; sl.step = '0.05';
  } else {
    $('expLabel').textContent = 'CURVATURE (k)'; sl.min = '-6.0'; sl.max = '6.0'; sl.step = '0.1';
  }
  $('speed_coupling').disabled = (fam !== 'speed_exp');
}

function evalExp(a, k) {
  if (a <= 0) return 0; if (a >= 1) return 1;
  if (Math.abs(k) < 1e-6) return a * (1 + 0.5 * k * (a - 1));
  return Math.max(0, Math.min(1, Math.expm1(k * a) / Math.expm1(k)));
}

function drawGhost(ctx, w, h, dpr, dz, k, col) {
  ctx.save(); ctx.setLineDash([4 * dpr, 3 * dpr]); ctx.strokeStyle = col; ctx.lineWidth = 1.3 * dpr;
  ctx.beginPath();
  for (let i = 0; i <= 60; i++) {
    const x = -1 + (2 * i) / 60, ax = Math.abs(x);
    let y = 0;
    if (ax > dz) { const m = evalExp((ax - dz) / (1 - dz), k); y = x < 0 ? -m : m; }
    const px = ((x + 1) / 2) * w, py = ((1 - y) / 2) * h;
    if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
  }
  ctx.stroke(); ctx.restore();
}

function drawCurve(st, last) {
  const { ctx, w, h, dpr } = resizeCanvas($('curveCanvas'));
  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = '#182234'; ctx.lineWidth = dpr;
  for (let i = 1; i < 4; i++) {
    ctx.beginPath(); ctx.moveTo(w * i / 4, 0); ctx.lineTo(w * i / 4, h); ctx.moveTo(0, h * i / 4); ctx.lineTo(w, h * i / 4); ctx.stroke();
  }
  ctx.strokeStyle = '#1e293b'; ctx.beginPath(); ctx.moveTo(0, h / 2); ctx.lineTo(w, h / 2); ctx.moveTo(w / 2, 0); ctx.lineTo(w / 2, h); ctx.stroke();
  ctx.save(); ctx.setLineDash([4 * dpr, 4 * dpr]); ctx.strokeStyle = '#475569'; ctx.beginPath(); ctx.moveTo(0, h); ctx.lineTo(w, 0); ctx.stroke(); ctx.restore();
  const cfg = st.config || {};
  if (cfg.family === 'speed_exp') {
    drawGhost(ctx, w, h, dpr, cfg.deadzone || 0.05, cfg.exp_k || 2.5, '#a855f7');
    drawGhost(ctx, w, h, dpr, cfg.deadzone || 0.05, (cfg.exp_k || 2.5) + (cfg.speed_coupling || 2.5), '#ffb020');
    ctx.fillStyle = '#8696ae'; ctx.font = `${Math.round(9.5 * dpr)}px ui-monospace, monospace`;
    ctx.fillText('Violet: v=0  |  Cyan: live v  |  Amber: v=2300', 8 * dpr, 13 * dpr);
  }
  const pts = st.curve_points || [];
  if (pts.length > 1) {
    ctx.beginPath(); ctx.moveTo(0, h / 2);
    pts.forEach(([x, y]) => ctx.lineTo(((x + 1) / 2) * w, ((1 - y) / 2) * h));
    ctx.lineTo(w, h / 2); ctx.closePath(); ctx.fillStyle = 'rgba(0,229,255,0.09)'; ctx.fill();
    ctx.strokeStyle = '#00e5ff'; ctx.lineWidth = 2.4 * dpr; ctx.beginPath();
    pts.forEach(([x, y], i) => { const px = ((x + 1) / 2) * w, py = ((1 - y) / 2) * h; i === 0 ? ctx.moveTo(px, py) : ctx.lineTo(px, py); });
    ctx.stroke();
  }
  if (last) {
    const px = ((last.raw_steer + 1) / 2) * w, py = ((1 - last.smooth_steer) / 2) * h;
    ctx.fillStyle = 'rgba(16,185,129,0.28)'; ctx.beginPath(); ctx.arc(px, py, 8 * dpr, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = '#10b981'; ctx.beginPath(); ctx.arc(px, py, 4.5 * dpr, 0, Math.PI * 2); ctx.fill();
  }
}

function drawGauge(last) {
  const { ctx, w, h, dpr } = resizeCanvas($('gaugeCanvas'));
  ctx.clearRect(0, 0, w, h);
  const speed = last ? last.speed_uu : 0, boost = last ? (last.rl_boost_amount ?? 100) : 100, waste = last ? (last.rl_boost_wasted || 0) : 0;
  const cx = w / 2, cy = h * 0.56, rO = Math.min(w, h) * 0.42, rI = rO * 0.76;
  const a0 = (150 * Math.PI) / 180, sw = (240 * Math.PI) / 180;
  ctx.lineCap = 'round';
  ctx.strokeStyle = '#182234'; ctx.lineWidth = 9 * dpr; ctx.beginPath(); ctx.arc(cx, cy, rO, a0, a0 + sw); ctx.stroke();
  ctx.strokeStyle = 'rgba(16,185,129,0.35)'; ctx.beginPath(); ctx.arc(cx, cy, rO, a0 + sw * (2200 / 2300), a0 + sw); ctx.stroke();
  ctx.strokeStyle = speed >= 2200 ? '#10b981' : '#00e5ff'; ctx.beginPath(); ctx.arc(cx, cy, rO, a0, a0 + sw * Math.min(1, speed / 2300)); ctx.stroke();
  ctx.strokeStyle = '#182234'; ctx.lineWidth = 6 * dpr; ctx.beginPath(); ctx.arc(cx, cy, rI, a0, a0 + sw); ctx.stroke();
  ctx.strokeStyle = boost > 20 ? '#ffb020' : '#ef4444'; ctx.beginPath(); ctx.arc(cx, cy, rI, a0, a0 + sw * Math.min(1, boost / 100)); ctx.stroke();
  ctx.textAlign = 'center'; ctx.fillStyle = '#eaf2fc'; ctx.font = `700 ${Math.round(22 * dpr)}px ui-monospace, monospace`;
  ctx.fillText(speed.toFixed(0), cx, cy + 4 * dpr);
  ctx.fillStyle = '#8696ae'; ctx.font = `${Math.round(9 * dpr)}px ui-monospace, monospace`; ctx.fillText('UU/S', cx, cy + 17 * dpr);
  ctx.fillStyle = '#ffb020'; ctx.font = `700 ${Math.round(10 * dpr)}px ui-monospace, monospace`; ctx.fillText(`BOOST ${boost.toFixed(0)}%`, cx, cy + rI * 0.65);
  ctx.fillStyle = '#8696ae'; ctx.font = `${Math.round(8.5 * dpr)}px ui-monospace, monospace`; ctx.fillText(`WASTE ${waste.toFixed(1)}`, cx, cy + rI * 0.88);
}

function drawPolar(last) {
  const { ctx, w, h, dpr } = resizeCanvas($('polarCanvas'));
  ctx.clearRect(0, 0, w, h);
  const cx = w / 2, cy = h * 0.54, R = Math.min(w, h) * 0.39;
  const dz = (latestState && latestState.config && latestState.config.deadzone) || 0.05;
  ctx.fillStyle = 'rgba(16,185,129,0.22)';
  for (const s of [-1, 1]) {
    ctx.beginPath(); ctx.moveTo(cx, cy);
    const a1 = -Math.PI / 2 + s * (30 * Math.PI / 180), a2 = -Math.PI / 2 + s * (42 * Math.PI / 180);
    ctx.arc(cx, cy, R, Math.min(a1, a2), Math.max(a1, a2)); ctx.closePath(); ctx.fill();
  }
  ctx.strokeStyle = '#182234'; ctx.lineWidth = dpr;
  [0.33, 0.66, 1.0].forEach(f => { ctx.beginPath(); ctx.arc(cx, cy, R * f, 0, Math.PI * 2); ctx.stroke(); });
  ctx.strokeStyle = 'rgba(239,68,68,0.45)'; ctx.beginPath(); ctx.arc(cx, cy, R * dz, 0, Math.PI * 2); ctx.stroke();
  ctx.strokeStyle = '#1e293b'; ctx.beginPath(); ctx.moveTo(cx - R, cy); ctx.lineTo(cx + R, cy); ctx.moveTo(cx, cy - R); ctx.lineTo(cx, cy + R); ctx.stroke();

  let label = 'RAW + CURVED RADAR', col = '#8696ae';
  if (last) {
    // 16-point fading trail
    for (let i = 0; i < polarTrail.length; i++) {
      const pt = polarTrail[i], alpha = ((i + 1) / polarTrail.length) * 0.55;
      ctx.fillStyle = `rgba(0,229,255,${alpha.toFixed(2)})`;
      ctx.beginPath(); ctx.arc(cx + pt[0] * R, cy - pt[1] * R, 2.2 * dpr, 0, Math.PI * 2); ctx.fill();
    }
    // RAW dashed amber vector
    const rx = cx + (last.raw_steer || 0) * R, ry = cy - (last.raw_pitch || 0) * R;
    ctx.save(); ctx.setLineDash([3 * dpr, 3 * dpr]); ctx.strokeStyle = '#ffb020'; ctx.lineWidth = 1.6 * dpr;
    ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(rx, ry); ctx.stroke(); ctx.restore();
    // CURVED solid vector + filled arrowhead
    col = last.speedflip_in_cone ? '#10b981' : '#00e5ff';
    label = last.speedflip_in_cone ? `IN CONE (${last.speedflip_angle_deg.toFixed(0)}°)` : `${last.speedflip_angle_deg.toFixed(0)}°`;
    const vx = cx + (last.smooth_steer || 0) * R, vy = cy - (last.smooth_pitch || 0) * R;
    ctx.strokeStyle = col; ctx.lineWidth = 2.6 * dpr; ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(vx, vy); ctx.stroke();
    const dx = vx - cx, dy = vy - cy, mag = Math.hypot(dx, dy);
    if (mag > 4 * dpr) {
      const ux = dx / mag, uy = dy / mag, sz = 7 * dpr;
      ctx.fillStyle = col; ctx.beginPath();
      ctx.moveTo(vx + ux * 2 * dpr, vy + uy * 2 * dpr);
      ctx.lineTo(vx - ux * sz - uy * sz * 0.55, vy - uy * sz + ux * sz * 0.55);
      ctx.lineTo(vx - ux * sz + uy * sz * 0.55, vy - uy * sz - ux * sz * 0.55);
      ctx.closePath(); ctx.fill();
    } else {
      ctx.fillStyle = col; ctx.beginPath(); ctx.arc(vx, vy, 3.8 * dpr, 0, Math.PI * 2); ctx.fill();
    }
  }
  ctx.fillStyle = col; ctx.textAlign = 'center'; ctx.font = `700 ${Math.round(9.5 * dpr)}px ui-monospace, monospace`; ctx.fillText(label, cx, 13 * dpr);
}

function drawAttitude(last) {
  const { ctx, w, h, dpr } = resizeCanvas($('attCanvas'));
  ctx.clearRect(0, 0, w, h);
  if (!last) return;
  const pad = 10 * dpr, cw = (w - pad * 3) / 2;
  const bar = (x, y, txt, r, col) => {
    ctx.fillStyle = '#eaf2fc'; ctx.font = `${Math.round(9.5 * dpr)}px ui-monospace, monospace`; ctx.fillText(txt, x, y + 10 * dpr);
    ctx.fillStyle = '#182234'; ctx.fillRect(x, y + 14 * dpr, cw, 6 * dpr);
    ctx.fillStyle = col; ctx.fillRect(x, y + 14 * dpr, cw * Math.max(0, Math.min(1, r)), 6 * dpr);
  };
  bar(pad, 6 * dpr, `||omega|| ${(last.rl_omega_norm || 0).toFixed(2)}/5.50`, (last.rl_omega_norm || 0) / 5.5, '#00e5ff');
  bar(pad * 2 + cw, 6 * dpr, `ROLL wx ${(last.rl_air_wx || 0).toFixed(2)}`, Math.abs(last.rl_air_wx || 0) / 5.5, '#10b981');
  bar(pad, 36 * dpr, `PITCH wy ${(last.rl_air_wy || 0).toFixed(2)} (${(last.rl_pitch_angle_deg || 0).toFixed(0)}°)`, Math.abs(last.rl_air_wy || 0) / 5.5, '#ffb020');
  bar(pad * 2 + cw, 36 * dpr, `YAW wz ${(last.rl_air_wz || 0).toFixed(2)} | Z=${(last.rl_pos_z || 0).toFixed(0)}`, Math.abs(last.rl_air_wz || 0) / 5.5, '#a855f7');
}

function drawDt() {
  const { ctx, w, h, dpr } = resizeCanvas($('dtCanvas'));
  ctx.clearRect(0, 0, w, h);
  const top = 20 * dpr, bot = 10 * dpr, ph = h - top - bot, x0 = 32 * dpr, pw = w - x0 - 8 * dpr;
  for (let g = 0; g <= 3; g++) {
    const gy = top + (ph * g) / 3;
    ctx.strokeStyle = '#182234'; ctx.lineWidth = dpr; ctx.beginPath(); ctx.moveTo(x0, gy); ctx.lineTo(w - 8 * dpr, gy); ctx.stroke();
    ctx.fillStyle = '#ffb020'; ctx.font = `${Math.round(9 * dpr)}px ui-monospace, monospace`; ctx.fillText(String(12 - g * 4), 6 * dpr, gy + 3 * dpr);
  }
  ctx.fillStyle = '#8696ae'; ctx.font = `700 ${Math.round(10 * dpr)}px ui-monospace, monospace`;
  ctx.fillText('AMBER: dt ms [FIXED 0..12]   |   CYAN: d(steer)/dt [FIXED -25..+25 1/s]', x0 + 4 * dpr, 13 * dpr);
  if (dtHist.length < 2) return;
  ctx.strokeStyle = '#ffb020'; ctx.lineWidth = 2 * dpr; ctx.beginPath();
  dtHist.forEach((v, i) => { const x = x0 + (i / (dtHist.length - 1)) * pw, y = top + ph * (1 - Math.max(0, Math.min(1, v / 12))); i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); });
  ctx.stroke();
  ctx.strokeStyle = '#00e5ff'; ctx.lineWidth = 1.8 * dpr; ctx.beginPath();
  d1Hist.forEach((v, i) => { const x = x0 + (i / (d1Hist.length - 1)) * pw, y = top + ph * 0.5 - Math.max(-1, Math.min(1, v / 25)) * (ph * 0.45); i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); });
  ctx.stroke();
}

function syncControls(st, syncSliders) {
  const cfg = st.config || {};
  activeMode = st.mode || 'live'; activeFam = cfg.family || 'speed_exp'; activeMv = st.maneuver || 'speedflip';
  setActivePill($('modePills'), 'data-mode', activeMode);
  setActivePill($('curvePills'), 'data-fam', activeFam);
  setActivePill($('simPills'), 'data-mv', activeMv);
  $('simGroup').style.display = activeMode === 'sim' ? 'block' : 'none';
  updateFormula(activeFam);
  if (syncSliders && !draggingSlider) {
    if (typeof cfg.deadzone === 'number') { $('deadzone').value = cfg.deadzone; $('dzVal').textContent = cfg.deadzone.toFixed(2); }
    const ev = (activeFam === 'power' || activeFam === 's_curve') ? cfg.exponent : cfg.exp_k;
    if (typeof ev === 'number') { $('expSlider').value = ev; $('expVal').textContent = ev.toFixed(2); }
    if (typeof cfg.speed_coupling === 'number') { $('speed_coupling').value = cfg.speed_coupling; $('spdKVal').textContent = cfg.speed_coupling.toFixed(2); }
    if (typeof st.tau_ms === 'number') { $('tau_ms').value = Math.round(st.tau_ms); $('tauVal').textContent = `${Math.round(st.tau_ms)} ms`; }
  }
}

function render(st) {
  latestState = st;
  syncControls(st, !draggingSlider);

  const on = st.engine_enabled !== false;
  $('engineBtn').textContent = on ? 'ENGINE: ACTIVE' : 'ENGINE: PAUSED';
  $('engineBtn').className = on ? 'act green' : 'act red';
  $('liveDot').style.background = on ? '#10b981' : '#ffb020';

  const ta = st.tainput || {};
  if (ta.exists) {
    $('taBadge').textContent = 'TAInput.ini // SYNCED'; $('taBadge').style.color = '#10b981';
    $('taDetail').textContent = `DZ=${ta.gamepad_deadzone ?? '-'} DDZ=${ta.dodge_deadzone ?? '-'} Steer=${ta.steering_sensitivity ?? '-'} Air=${ta.aerial_sensitivity ?? '-'}`;
  } else {
    $('taBadge').textContent = 'TAInput.ini // NOT FOUND'; $('taBadge').style.color = '#ffb020';
    $('taDetail').textContent = 'Read-only watch active';
  }
  const rep = st.replays || {}, lat = rep.latest;
  $('repBadge').textContent = `REPLAYS // ${rep.action || 'move'} (${rep.moved_count || 0}/${rep.parsed_count || 0})`;
  $('repDetail').textContent = lat ? `${lat.map_name || '?'} ${lat.team0_score}-${lat.team1_score} [${lat.player_name || '?'}]` : 'Ready: Demos -> replays/archive';

  // Operational summary cards
  const hw = st.hardware || {}, xi = hw.xinput || {}, kb = hw.kbm || {}, rl = st.rl_status || {};
  $('rlBadge').textContent = rl.running_hint ? (rl.match_state || 'ONLINE') : 'WAITING';
  $('rlBadge').style.color = rl.running_hint ? '#10b981' : '#ffb020';
  $('hwStatusBox').innerHTML = `XInput: <b>${xi.connected ? 'slot ' + xi.active_slot : 'disconnected'}</b> | KBM Gate: <b>${kb.focus_gate ? (kb.rl_focused ? 'RL FOCUSED' : 'GATED') : 'OPEN'}</b><br>Map: <b>${rl.map_name || 'Unknown'}</b> | Match: <b>${rl.match_state || 'WAITING'}</b><br>Server: <b>${rl.server_region || '-'} ${rl.server_name || rl.server_endpoint || ''}</b>`;

  const dl = st.data_layers || {}, tr = dl.trunk_bridge || {};
  const last = st.stats && st.stats.last;
  $('dbBadge').textContent = tr.healthy !== false ? '4-LAYER OK' : 'WARN';
  $('dbBadge').style.color = tr.healthy !== false ? '#10b981' : '#ef4444';
  $('dbStatusBox').innerHTML = `L1 RAM: <b>${(dl.l1_hot_ram && dl.l1_hot_ram.depth) || 0}</b> | L2 JSONL: <b>${(dl.l2_raw_jsonl && dl.l2_raw_jsonl.records_written) || 0}</b><br>L3 SQLite: <b>${(dl.l3_sqlite_wal && dl.l3_sqlite_wal.rows_samples) || 0}</b> | L4 Agg: <b>${(dl.l4_analytics && dl.l4_analytics.sample_count) || 0}</b><br>alpha: <b>${last ? (last.ema_alpha ?? 1).toFixed(3) : '1.000'}</b> | pull: <b>${last ? (last.point_pull_delta ?? 0).toFixed(4) : '0.0000'}</b>`;

  const ml = st.ml_advisor || {}, sv = ml.skill_verification || {}, mb = ml.mapping_blocks || {}, az = ml.arena_zone || {};
  $('mlBadge').textContent = `${sv.verified_count || 0}/${sv.total_skills || 5} VERIFIED`;
  $('mlBadge').style.color = (sv.verified_count || 0) > 0 ? '#10b981' : '#00e5ff';
  $('mlStatusBox').innerHTML = `Pred: <b>${ml.predicted_maneuver || 'idle'}</b> (${Math.round((ml.confidence || 0) * 100)}%) | Consist: <b>${ml.consistency_score ?? 100}%</b><br>Zone: <b>${az.current || 'MIDFIELD'}</b> | Blocks: <b>${mb.total_blocks || 0}</b><br>Rec: <b>DZ ${ml.recommended_deadzone ?? '-'} k ${ml.recommended_exp_k ?? '-'} kv ${ml.recommended_speed_coupling ?? '-'}</b>`;

  const rec = st.recorder || {};
  isRecording = !!rec.recording;
  $('recBtn').textContent = isRecording ? `STOP REC (${rec.ticks_recorded || 0})` : 'REC ACTIONS';
  $('recBtn').className = isRecording ? 'act amber' : 'act red';

  const diag = st.diagnostics || {};
  $('consoleMeta').textContent = `MISTAKES ${diag.total_mistakes || 0} | CONE ${diag.cone_hits || 0}/${diag.cone_misses || 0} | REC ${isRecording ? 'ON' : 'OFF'}`;
  $('consoleMeta').style.color = (diag.total_mistakes || 0) > 0 ? '#ef4444' : '#10b981';
  if (Array.isArray(diag.events)) {
    for (const ev of diag.events) {
      if ((ev.seq || 0) > lastDiagSeq) {
        lastDiagSeq = ev.seq;
        const fix = ev.fix ? ` -> FIX: ${ev.fix}` : '';
        appendConsole(ev.level || 'SYS', `[${ev.ts || '--'}] ${ev.level || 'SYS'} ${ev.code || ''}: ${ev.message || ''}${fix}`);
      }
    }
  }

  if (last) {
    dtHist.push(last.dt_ms); if (dtHist.length > 140) dtHist.shift();
    d1Hist.push(last.d_steer_dt); if (d1Hist.length > 140) d1Hist.shift();
    polarTrail.push([last.smooth_steer || 0, last.smooth_pitch || 0]); if (polarTrail.length > 16) polarTrail.shift();
    const bc = st.broadcast || {};
    $('topKpi').textContent = `${on ? (st.stats.effective_hz || 0).toFixed(0) + ' Hz' : 'PAUSED'}  |  dt ${last.dt_ms.toFixed(2)} ms  |  jit ${(st.stats.jitter_us || 0).toFixed(0)} us  |  SSE ${bc.active_clients || 0}`;
    const tag = last.rl_flip_cancel ? 'FLIP-CANCEL' : (last.rl_dodge_active ? 'DODGE' : (last.rl_grounded ? 'GROUND' : `AIR Z=${(last.rl_pos_z || 0).toFixed(0)}`));
    const col = last.rl_flip_cancel ? '#10b981' : (last.rl_dodge_active ? '#ffb020' : (last.rl_grounded ? '#10b981' : '#00e5ff'));
    $('curveBadge').textContent = `k_eff=${(last.effective_exp_k || 0).toFixed(2)} | v=${last.speed_uu.toFixed(0)} uu/s`;
    $('physBadge').textContent = tag; $('physBadge').style.color = col;
    $('footStrip').textContent = `SRC ${last.source_name || '-'}  |  Accel ${(last.rl_throttle_accel || 0).toFixed(0)} uu/s²  |  Drag ${(last.drag_force_n || 0).toFixed(1)} N  |  Map ${rl.map_name || 'Unknown'}  |  Zone ${az.current || 'MIDFIELD'}  |  LUT ${st.lut?.checksum_short || '-'}`;
    $('hudMain').textContent = `WEB  ${last.source_name || '-'} | ${activeFam} (k=${(last.effective_exp_k || 0).toFixed(2)}) | ${last.speed_uu.toFixed(0)} uu/s | BOOST ${(last.rl_boost_amount ?? 100).toFixed(0)}% | ${last.dt_ms.toFixed(2)}ms`;
    $('hudBoost').style.width = `${Math.max(0, Math.min(100, last.rl_boost_amount ?? 100))}%`;
    $('hudState').textContent = tag; $('hudState').style.color = col;
  }
  if (viewMode !== 'console') {
    drawCurve(st, last); drawGauge(last); drawPolar(last); drawAttitude(last); drawDt();
  }
}

function appendConsole(level, text) {
  const log = $('consoleLog');
  const div = document.createElement('div');
  div.className = `console-line lv-${level}`;
  div.textContent = text;
  log.appendChild(div);
  while (log.children.length > 100) log.removeChild(log.firstChild);
  log.scrollTop = log.scrollHeight;
}

async function runConsoleCommand(raw) {
  const line = (raw || '').trim();
  if (!line) return;
  appendConsole('CMD', `> ${line}`);
  const parts = line.split(/\\s+/);
  const cmd = parts[0].toLowerCase(), arg = (parts[1] || '').toLowerCase();
  if (cmd === 'help') {
    appendConsole('SYS', 'help | layers | db | rules | ml | verify | blocks | rlstatus | algo | focus rl|any | inject <kind|off> | mistakes | rec start|stop | luajit | mode <m> | curve <c> | dz|k|kv|tau <v> | engine on|off | export | scan | refill | status | clear');
  } else if (cmd === 'clear') {
    await postJson('/api/diagnostics/clear', {}); $('consoleLog').innerHTML = ''; lastDiagSeq = 0; appendConsole('SYS', 'Console cleared.');
  } else if (cmd === 'layers' || cmd === 'db') {
    const r = await fetch('/api/data-layers').then(x => x.ok ? x.json() : null);
    if (r) appendConsole('SYS', `Trunk=${r.trunk_bridge?.dispatched_ticks} healthy=${r.trunk_bridge?.healthy} | L1=${r.l1_hot_ram?.depth} L2=${r.l2_raw_jsonl?.records_written} L3=${r.l3_sqlite_wal?.rows_samples} L4=${r.l4_analytics?.sample_count}`);
  } else if (cmd === 'rules') {
    const r = await fetch('/api/rules').then(x => x.ok ? x.json() : null);
    if (r) appendConsole('SYS', `Compliant=${r.compliant} lowLat=${r.rules?.low_latency_game_mode} kbmGate=${r.rules?.kbm_focus_gate} maxSSE=${r.rules?.max_sse_clients} errs=${r.recoveries} emaMs=${r.tick_cost_ema_ms}`);
  } else if (cmd === 'ml') {
    const r = await fetch('/api/ml-advisor').then(x => x.ok ? x.json() : null);
    if (r) appendConsole('GOOD', `Pred=${r.predicted_maneuver} (${Math.round((r.confidence || 0) * 100)}%) | Consist=${r.consistency_score}% | Rec DZ=${r.recommended_deadzone} k=${r.recommended_exp_k} kv=${r.recommended_speed_coupling} | ${r.recommendation_reason}`);
  } else if (cmd === 'verify') {
    const r = await fetch('/api/ml-advisor').then(x => x.ok ? x.json() : null);
    const sv = (r && r.skill_verification && r.skill_verification.skills) || {};
    Object.keys(sv).forEach(k => {
      const s = sv[k];
      appendConsole(s.verified ? 'GOOD' : (s.status === 'BLOCKED' ? 'MISTAKE' : 'SYS'), `${k}: ${s.status} score=${s.score} ticks=${s.ticks} maxMag=${s.max_smooth_mag} cone=${s.cone_hits}`);
    });
  } else if (cmd === 'blocks') {
    const r = await fetch('/api/ml-advisor').then(x => x.ok ? x.json() : null);
    if (r) appendConsole('SYS', `Zone=${r.arena_zone?.current} | Active=${JSON.stringify(r.mapping_blocks?.active)} | Counts=${JSON.stringify(r.mapping_blocks?.counts)}`);
  } else if (cmd === 'rlstatus') {
    const r = await fetch('/api/rl-status').then(x => x.ok ? x.json() : null);
    if (r) appendConsole('SYS', `RL running=${r.running_hint} match=${r.match_state} map=${r.map_name} srv=${r.server_region} ${r.server_name} ${r.server_endpoint} age=${r.log_age_s}s`);
  } else if (cmd === 'algo') {
    const r = await fetch('/api/algorithms').then(x => x.ok ? x.json() : null);
    if (r) appendConsole('SYS', `Grade=${r.stability_grade} jitMs=${r.cache_buffer?.jitter_ms} spikesSuppressed=${r.ingress?.spikes_suppressed} udpPass=${r.egress?.udp?.passed_count}`);
  } else if (cmd === 'focus') {
    const gate = arg !== 'any';
    await postJson('/api/rules', { kbm_focus_gate: gate });
    appendConsole('GOOD', `KBM RL focus gate -> ${gate ? 'ON (RL only)' : 'OFF (any window)'}`);
  } else if (cmd === 'inject') {
    const kind = (arg === 'off' || !arg) ? 'none' : arg;
    const r = await postJson('/api/inject-signal', { kind, amplitude: 0.35, duration_s: 3.0 });
    appendConsole(r ? 'SYS' : 'WARN', r ? `Signal injector (SIM-ONLY): kind=${r.kind} mode=${r.active_mode}` : 'Invalid signal kind');
  } else if (cmd === 'mistakes') {
    const d = (latestState && latestState.diagnostics) || {};
    const c = d.mistake_counts || {};
    const keys = Object.keys(c);
    appendConsole(d.total_mistakes > 0 ? 'MISTAKE' : 'GOOD', `Mistakes=${d.total_mistakes || 0} | Cone=${d.cone_hits || 0}/${d.cone_misses || 0} | ${keys.length ? keys.map(k => `${k}:${c[k]}`).join(', ') : 'none'}`);
  } else if (cmd === 'rec' && (arg === 'start' || arg === 'on')) {
    await postJson('/api/record', { recording: true });
  } else if (cmd === 'rec' && (arg === 'stop' || arg === 'off')) {
    await postJson('/api/record', { recording: false });
  } else if (cmd === 'luajit') {
    const r = await postJson('/api/luajit-console', {});
    appendConsole(r && r.launched ? 'GOOD' : 'WARN', r ? (r.launched ? `Launched ${r.command}` : `${r.reason} | Run: ${r.command}`) : 'Request failed');
  } else if (cmd === 'mode' && arg) {
    await postJson('/api/config', { mode: arg });
  } else if (cmd === 'curve' && arg) {
    await postJson('/api/config', { family: arg });
  } else if (cmd === 'dz' && !isNaN(parseFloat(arg))) {
    await postJson('/api/config', { deadzone: parseFloat(arg) });
  } else if (cmd === 'k' && !isNaN(parseFloat(arg))) {
    await postJson('/api/config', { exp_k: parseFloat(arg) });
  } else if (cmd === 'kv' && !isNaN(parseFloat(arg))) {
    await postJson('/api/config', { speed_coupling: parseFloat(arg) });
  } else if (cmd === 'tau' && !isNaN(parseFloat(arg))) {
    await postJson('/api/config', { tau_ms: parseFloat(arg) });
  } else if (cmd === 'engine' && (arg === 'on' || arg === 'off')) {
    await postJson('/api/engine', { enabled: arg === 'on' });
  } else if (cmd === 'export') {
    const d = await postJson('/api/export-lut', {});
    if (d) appendConsole('GOOD', `Exported LUT ${d.checksum_short} (.json .hpp .rs .lua + TAInput_sync_snippet.ini)`);
  } else if (cmd === 'scan') {
    const d = await postJson('/api/replays/scan', {});
    if (d) appendConsole('SYS', `Replays parsed=${d.replays?.parsed_count || 0}`);
  } else if (cmd === 'refill') {
    await postJson('/api/config', { refill_boost: true }); appendConsole('GOOD', 'Boost tank refilled.');
  } else if (cmd === 'status') {
    const s = latestState || {};
    appendConsole('SYS', `v${s.version || '?'} | mode=${s.mode} | curve=${s.config?.family} | hz=${(s.stats?.effective_hz || 0).toFixed(0)} | rec=${isRecording ? 'ON' : 'OFF'}`);
  } else {
    appendConsole('WARN', `Unknown command '${cmd}'. Type 'help'.`);
  }
}

async function postJson(url, body) {
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  return res.ok ? await res.json() : null;
}

$('viewPills').addEventListener('click', (e) => { const v = e.target.getAttribute('data-view'); if (v) setViewMode(v); });
$('chartsWinBtn').addEventListener('click', () => window.open('/?view=charts', '_blank'));
$('modePills').addEventListener('click', (e) => {
  const m = e.target.getAttribute('data-mode'); if (!m) return;
  activeMode = m; setActivePill($('modePills'), 'data-mode', m);
  $('simGroup').style.display = m === 'sim' ? 'block' : 'none'; postJson('/api/config', { mode: m });
});
$('simPills').addEventListener('click', (e) => {
  const mv = e.target.getAttribute('data-mv'); if (!mv) return;
  setActivePill($('simPills'), 'data-mv', mv); postJson('/api/config', { maneuver: mv });
});
$('curvePills').addEventListener('click', (e) => {
  const f = e.target.getAttribute('data-fam'); if (!f) return;
  activeFam = f; setActivePill($('curvePills'), 'data-fam', f); updateFormula(f); postJson('/api/config', { family: f });
});

['deadzone', 'expSlider', 'speed_coupling', 'tau_ms'].forEach(id => {
  const el = $(id);
  el.addEventListener('pointerdown', () => { draggingSlider = true; });
  el.addEventListener('pointerup', () => { draggingSlider = false; });
  el.addEventListener('change', () => { draggingSlider = false; });
});
$('deadzone').addEventListener('input', (e) => { $('dzVal').textContent = parseFloat(e.target.value).toFixed(2); scheduleConfigPatch({ deadzone: parseFloat(e.target.value) }); });
$('expSlider').addEventListener('input', (e) => {
  const v = parseFloat(e.target.value); $('expVal').textContent = v.toFixed(2);
  const patch = {}; patch[(activeFam === 'power' || activeFam === 's_curve') ? 'exponent' : 'exp_k'] = v; scheduleConfigPatch(patch);
});
$('speed_coupling').addEventListener('input', (e) => { $('spdKVal').textContent = parseFloat(e.target.value).toFixed(2); scheduleConfigPatch({ speed_coupling: parseFloat(e.target.value) }); });
$('tau_ms').addEventListener('input', (e) => { $('tauVal').textContent = `${e.target.value} ms`; scheduleConfigPatch({ tau_ms: parseFloat(e.target.value) }); });
$('engineBtn').addEventListener('click', async () => { const d = await postJson('/api/engine', { enabled: latestState ? latestState.engine_enabled === false : false }); if (d) render(d); });
$('exportBtn').addEventListener('click', async () => { const d = await postJson('/api/export-lut', {}); if (d) $('status').textContent = `EXPORTED ${d.checksum_short}`; });
$('scanBtn').addEventListener('click', async () => { const d = await postJson('/api/replays/scan', {}); if (d) $('status').textContent = `REPLAYS ${d.replays?.parsed_count || 0}`; });
$('refillBtn').addEventListener('click', () => postJson('/api/config', { refill_boost: true }));
$('recBtn').addEventListener('click', () => postJson('/api/record', { recording: !isRecording }));
$('luajitBtn').addEventListener('click', async () => {
  const r = await postJson('/api/luajit-console', {});
  appendConsole(r && r.launched ? 'GOOD' : 'WARN', r ? (r.launched ? `Launched ${r.command}` : `${r.reason} | Run: ${r.command}`) : 'LuaJIT launch failed');
});
$('verifyBtn').addEventListener('click', () => runConsoleCommand('verify'));
$('mistakesBtn').addEventListener('click', () => runConsoleCommand('mistakes'));
$('clearConsoleBtn').addEventListener('click', () => runConsoleCommand('clear'));
$('consoleInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { const v = e.target.value; e.target.value = ''; runConsoleCommand(v); }
});
$('compactBtn').addEventListener('click', () => $('shell').classList.add('compact'));
$('expandBtn').addEventListener('click', () => $('shell').classList.remove('compact'));

document.addEventListener('visibilitychange', async () => {
  if (document.visibilityState === 'visible') {
    try { const r = await fetch('/api/state', { cache: 'no-store' }); if (r.ok) { const st = await r.json(); syncControls(st, true); render(st); } } catch (_) {}
  }
});

setViewMode(viewMode);
const es = new EventSource('/api/stream');
es.onopen = () => { $('status').textContent = 'LIVE SSE'; $('status').style.color = '#10b981'; };
es.onmessage = (ev) => { try { render(JSON.parse(ev.data)); } catch (_) {} };
es.onerror = () => { $('status').textContent = 'RECONNECT'; $('status').style.color = '#ffb020'; };
</script>
</body>
</html>
"""

WEB_SCOPE_HTML_BYTES = WEB_SCOPE_HTML.encode("utf-8")


class WebScopeServer:
    """Thread-safe localhost HTTP/SSE server with shared single-snapshot cache and port fallback."""

    def __init__(
        self,
        get_state: Callable[[], dict],
        apply_config: Callable[[dict], dict],
        export_lut: Callable[[], dict],
        set_engine_enabled: Callable[[bool], dict] | None = None,
        get_replays: Callable[[], dict] | None = None,
        scan_replays: Callable[[], dict] | None = None,
        set_recording: Callable[[bool], dict] | None = None,
        launch_luajit_console: Callable[[], dict] | None = None,
        clear_diagnostics: Callable[[], dict] | None = None,
        get_data_layers: Callable[[], dict] | None = None,
        get_rules: Callable[[], dict] | None = None,
        update_rules: Callable[[dict], dict] | None = None,
        get_ml_advisor: Callable[[], dict] | None = None,
        get_rl_status: Callable[[], dict] | None = None,
        get_algorithms: Callable[[], dict] | None = None,
        get_bindings: Callable[[], dict] | None = None,
        update_bindings: Callable[[dict], dict] | None = None,
        configure_injection: Callable[[dict], dict] | None = None,
        host: str = "127.0.0.1",
        port: int = 8765,
        stream_interval_s: float = 0.04,
        max_sse_clients: int = 8,
    ) -> None:
        self._get_state = get_state
        self._apply_config = apply_config
        self._export_lut = export_lut
        self._set_engine_enabled = set_engine_enabled
        self._get_replays = get_replays
        self._scan_replays = scan_replays
        self._set_recording = set_recording
        self._launch_luajit_console = launch_luajit_console
        self._clear_diagnostics = clear_diagnostics
        self._get_data_layers = get_data_layers
        self._get_rules = get_rules
        self._update_rules = update_rules
        self._get_ml_advisor = get_ml_advisor
        self._get_rl_status = get_rl_status
        self._get_algorithms = get_algorithms
        self._get_bindings = get_bindings
        self._update_bindings = update_bindings
        self._configure_injection = configure_injection
        self._host = host
        self._port = int(port)
        self._stream_interval_s = max(0.02, float(stream_interval_s))
        self._max_sse_clients = max(1, int(max_sse_clients))

        self._cache_lock = threading.Lock()
        self._cached_frame_bytes = b""
        self._cached_at_s = 0.0
        self._cache_ttl_s = max(0.015, min(0.032, self._stream_interval_s * 0.6))
        self._snapshot_builds = 0
        self._cache_hits = 0
        self._active_sse_clients = 0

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

    def set_max_sse_clients(self, max_clients: int) -> None:
        with self._cache_lock:
            self._max_sse_clients = max(1, min(32, int(max_clients)))

    def status(self) -> dict:
        with self._cache_lock:
            return {
                "url": self.url,
                "port": self.port,
                "active_clients": self._active_sse_clients,
                "max_sse_clients": self._max_sse_clients,
                "snapshot_builds": self._snapshot_builds,
                "cache_hits": self._cache_hits,
            }

    def _get_shared_sse_frame(self) -> bytes:
        now = time.monotonic()
        with self._cache_lock:
            if self._cached_frame_bytes and (now - self._cached_at_s) < self._cache_ttl_s:
                self._cache_hits += 1
                return self._cached_frame_bytes
        snap = json.dumps(self._get_state(), separators=(",", ":"))
        frame = f"data: {snap}\n\n".encode("utf-8")
        with self._cache_lock:
            self._cached_frame_bytes = frame
            self._cached_at_s = time.monotonic()
            self._snapshot_builds += 1
        return frame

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

            def _read_json_obj(self, max_len: int = 65536) -> dict | None:
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._send_json({"error": "Invalid Content-Length"}, status=400)
                    return None
                if length < 0 or length > max_len:
                    self._send_json({"error": "Payload too large"}, status=413)
                    return None
                body = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    payload = json.loads(body.decode("utf-8"))
                    if not isinstance(payload, dict):
                        raise ValueError("JSON body must be an object")
                    return payload
                except (ValueError, TypeError, json.JSONDecodeError) as exc:
                    self._send_json({"error": str(exc)}, status=400)
                    return None

            def do_GET(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path == "/":
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(WEB_SCOPE_HTML_BYTES)))
                    self.end_headers()
                    self.wfile.write(WEB_SCOPE_HTML_BYTES)
                    return

                if path == "/api/state":
                    self._send_json(parent._get_state())
                    return

                if path == "/api/replays":
                    self._send_json(
                        parent._get_replays()
                        if parent._get_replays is not None
                        else parent._get_state().get("replays", {})
                    )
                    return

                if path == "/api/data-layers":
                    self._send_json(
                        parent._get_data_layers()
                        if parent._get_data_layers is not None
                        else parent._get_state().get("data_layers", {})
                    )
                    return

                if path == "/api/rules":
                    self._send_json(
                        parent._get_rules()
                        if parent._get_rules is not None
                        else parent._get_state().get("rules", {})
                    )
                    return

                if path == "/api/ml-advisor":
                    self._send_json(
                        parent._get_ml_advisor()
                        if parent._get_ml_advisor is not None
                        else parent._get_state().get("ml_advisor", {})
                    )
                    return

                if path == "/api/rl-status":
                    self._send_json(
                        parent._get_rl_status()
                        if parent._get_rl_status is not None
                        else parent._get_state().get("rl_status", {})
                    )
                    return

                if path == "/api/algorithms":
                    self._send_json(
                        parent._get_algorithms()
                        if parent._get_algorithms is not None
                        else parent._get_state().get("algorithms", {})
                    )
                    return

                if path == "/api/bindings":
                    self._send_json(
                        parent._get_bindings()
                        if parent._get_bindings is not None
                        else parent._get_state().get("bindings", {})
                    )
                    return

                if path == "/api/stream":
                    with parent._cache_lock:
                        if parent._active_sse_clients >= parent._max_sse_clients:
                            full = True
                        else:
                            parent._active_sse_clients += 1
                            full = False
                    if full:
                        self._send_json({"error": "Max SSE clients reached"}, status=429)
                        return

                    try:
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("Connection", "close")
                        self.end_headers()
                        while not parent._stop_event.is_set():
                            frame = parent._get_shared_sse_frame()
                            self.wfile.write(frame)
                            self.wfile.flush()
                            parent._stop_event.wait(parent._stream_interval_s)
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    finally:
                        with parent._cache_lock:
                            parent._active_sse_clients = max(0, parent._active_sse_clients - 1)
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

                if path == "/api/luajit-console":
                    # Strictly ignore request body: launches hardcoded script only (zero user args)
                    if parent._launch_luajit_console is not None:
                        self._send_json(parent._launch_luajit_console())
                    else:
                        self._send_json(
                            {
                                "launched": False,
                                "runtime": None,
                                "command": "luajit lua/rl_console_monitor.lua --live",
                                "reason": "LuaJIT console launcher not attached",
                            }
                        )
                    return

                if path == "/api/diagnostics/clear":
                    if parent._clear_diagnostics is not None:
                        self._send_json(parent._clear_diagnostics())
                    else:
                        self._send_json({"total_mistakes": 0, "events": []})
                    return

                if path == "/api/record":
                    payload = self._read_json_obj(4096)
                    if payload is None:
                        return
                    if not isinstance(payload.get("recording"), bool):
                        self._send_json({"error": "JSON body must include boolean 'recording'"}, status=400)
                        return
                    result = (
                        parent._set_recording(payload["recording"])
                        if parent._set_recording is not None
                        else {"state_ok": False, "recording_status": {"recording": False}}
                    )
                    self._send_json(result)
                    return

                if path == "/api/engine":
                    payload = self._read_json_obj(4096)
                    if payload is None:
                        return
                    if "enabled" not in payload:
                        self._send_json({"error": "JSON body must include boolean 'enabled'"}, status=400)
                        return
                    enabled = bool(payload["enabled"])
                    result = (
                        parent._set_engine_enabled(enabled)
                        if parent._set_engine_enabled is not None
                        else parent._apply_config({"engine_enabled": enabled})
                    )
                    self._send_json(result)
                    return

                if path == "/api/rules":
                    payload = self._read_json_obj(4096)
                    if payload is None:
                        return
                    result = (
                        parent._update_rules(payload)
                        if parent._update_rules is not None
                        else parent._get_state().get("rules", {})
                    )
                    self._send_json(result)
                    return

                if path == "/api/bindings":
                    payload = self._read_json_obj(4096)
                    if payload is None:
                        return
                    try:
                        result = (
                            parent._update_bindings(payload)
                            if parent._update_bindings is not None
                            else parent._get_state().get("bindings", {})
                        )
                        self._send_json(result)
                    except (ValueError, TypeError) as exc:
                        self._send_json({"error": str(exc)}, status=400)
                    return

                if path == "/api/inject-signal":
                    payload = self._read_json_obj(4096)
                    if payload is None:
                        return
                    try:
                        result = (
                            parent._configure_injection(payload)
                            if parent._configure_injection is not None
                            else {"kind": "none", "sim_only": True}
                        )
                        self._send_json(result)
                    except (ValueError, TypeError) as exc:
                        self._send_json({"error": str(exc)}, status=400)
                    return

                if path == "/api/config":
                    patch = self._read_json_obj(65536)
                    if patch is None:
                        return
                    try:
                        self._send_json(parent._apply_config(patch))
                    except (ValueError, TypeError) as exc:
                        self._send_json({"error": str(exc)}, status=400)
                    return

                self._send_json({"error": "Not found"}, status=404)

        class _Server(ThreadingHTTPServer):
            allow_reuse_address = False
            daemon_threads = True

        self._stop_event.clear()
        if self._port == 0:
            self._httpd = _Server((self._host, 0), Handler)
        else:
            last_exc: OSError | None = None
            bound = None
            for offset in range(16):
                try:
                    bound = _Server((self._host, self._port + offset), Handler)
                    break
                except OSError as exc:
                    last_exc = exc
            if bound is None:
                raise last_exc if last_exc is not None else OSError(f"Could not bind port {self._port}..{self._port + 15}")
            self._httpd = bound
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
