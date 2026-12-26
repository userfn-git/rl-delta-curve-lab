-- Pure portable Lua 5.1 / LuaJIT / 5.4 unified DeltaCurveEngine integrating curves, 4096-LUT,
-- exact dt-invariant exponential smoothing, derivatives, RK2 planar pose, RL physics & Newton-Euler.

local function script_dir()
    local info = debug.getinfo(1, "S")
    local src = (info and info.source) or ""
    if src:sub(1, 1) == "@" then
        return src:sub(2):match("^(.*[/\\])") or "./"
    end
    return "./"
end

local DIR = script_dir()
local function load_sibling(name)
    local chunk, err = loadfile(DIR .. name .. ".lua")
    if chunk then return chunk() end
    return require(name)
end

local curves = load_sibling("rl_curves")
local rl_physics = load_sibling("rl_physics")
local clamp = curves.clamp
local abs = math.abs
local exp = math.exp
local sin = math.sin
local cos = math.cos
local max = math.max
local deg = math.deg
local pi = math.pi

local M = {}

local function gyro_cross(wx, wy, wz, ix, iy, iz)
    return
        wy * (iz * wz) - wz * (iy * wy),
        wz * (ix * wx) - wx * (iz * wz),
        wx * (iy * wy) - wy * (ix * wx)
end

function M.default_newton_params()
    return {
        mass = 180.0,
        inertia = { 55.0, 75.0, 85.0 },
        torque_gain = { 380.0, 180.0, 460.0 },
        damping = { 12.0, 10.0, 12.0 },
        max_omega = 5.5,
        side_slip_scale = 0.18,
        air_density = 1.225,
        drag_coeff = 0.32,
        frontal_area = 2.1,
        rolling_coeff = 0.015,
        gravity = 9.80665,
        unit_scale = 0.01,
    }
end

function M.drag_force(v_si, rho, cd, area)
    return 0.5 * rho * cd * area * v_si * abs(v_si)
end

function M.drag_power(v_si, rho, cd, area)
    local av = abs(v_si)
    return 0.5 * rho * cd * area * av * av * av
end

function M.step_newton_euler(state, input, params, dt, out)
    if dt <= 0.0 then return state end
    local ix, iy, iz = params.inertia[1], params.inertia[2], params.inertia[3]
    local gx, gy, gz = params.torque_gain[1], params.torque_gain[2], params.torque_gain[3]
    local zx, zy, zz = params.damping[1], params.damping[2], params.damping[3]
    local lim = params.max_omega

    local u_roll, u_pitch, u_steer = input.roll or 0.0, input.pitch or 0.0, input.steer or 0.0
    local v_si = (input.speed or 0.0) * (params.unit_scale or 1.0)
    local f_drive = input.force_net or 0.0

    local tx, ty, tz = gx * u_roll, gy * u_pitch, gz * u_steer
    local wx0, wy0, wz0 = state.wx or 0.0, state.wy or 0.0, state.wz or 0.0
    local cx1, cy1, cz1 = gyro_cross(wx0, wy0, wz0, ix, iy, iz)
    local k1x, k1y, k1z = (tx - cx1) / ix, (ty - cy1) / iy, (tz - cz1) / iz

    local h = 0.5 * dt
    local cx2, cy2, cz2 = gyro_cross(wx0 + h * k1x, wy0 + h * k1y, wz0 + h * k1z, ix, iy, iz)
    local k2x, k2y, k2z = (tx - cx2) / ix, (ty - cy2) / iy, (tz - cz2) / iz

    local wx = (u_roll ~= 0.0) and clamp(wx0 + dt * k2x, -lim, lim) or clamp(wx0 * exp(-zx * dt), -lim, lim)
    local wy = (u_pitch ~= 0.0) and clamp(wy0 + dt * k2y, -lim, lim) or clamp(wy0 * exp(-zy * dt), -lim, lim)
    local wz = (u_steer ~= 0.0) and clamp(wz0 + dt * k2z, -lim, lim) or clamp(wz0 * exp(-zz * dt), -lim, lim)

    local drag_k = 0.5 * (params.air_density or 0.0) * (params.drag_coeff or 0.0) * (params.frontal_area or 0.0)
    local drag_f = drag_k * v_si * abs(v_si)
    local drag_p = abs(drag_f * v_si)
    local sign_v = (v_si > 0.0) and 1.0 or ((v_si < 0.0) and -1.0 or 0.0)
    local roll_f = (params.rolling_coeff or 0.0) * params.mass * (params.gravity or 0.0) * sign_v
    local net_f = f_drive - drag_f - roll_f
    local v_side = abs(v_si * wz * (params.side_slip_scale or 0.0))
    local denom = v_side + abs(v_si)
    local slip_ratio = (denom > 0.0) and (v_side / denom) or 0.0
    local linear_p = net_f * v_si
    local rot_p = (tx * wx) + (ty * wy) + (tz * wz)

    local res = out or {}
    res.wx = wx; res.wy = wy; res.wz = wz
    res.tau_x = tx; res.tau_y = ty; res.tau_z = tz
    res.gyro_x = cx1; res.gyro_y = cy1; res.gyro_z = cz1
    res.linear_momentum = params.mass * v_si
    res.lateral_speed = v_side
    res.slip_ratio = slip_ratio
    res.mechanical_power = linear_p + rot_p
    res.drag_force_n = drag_f
    res.rolling_force_n = roll_f
    res.net_force_n = net_f
    res.accel_linear = net_f / params.mass
    res.drag_power_w = drag_p
    res.linear_power_w = linear_p
    res.rotational_power_w = rot_p
    return res
end

local Engine = {}
Engine.__index = Engine

local function make_no_dz_config(cfg)
    return curves.default_config({
        family = cfg.family,
        deadzone = 0.0,
        dodge_deadzone = cfg.dodge_deadzone,
        deadzone_shape = cfg.deadzone_shape,
        exponent = cfg.exponent,
        s_blend = cfg.s_blend,
        dual_knee_x = cfg.dual_knee_x,
        dual_knee_y = cfg.dual_knee_y,
        dual_inner_exp = cfg.dual_inner_exp,
        dual_outer_exp = cfg.dual_outer_exp,
        bezier_p1 = cfg.bezier_p1,
        bezier_p2 = cfg.bezier_p2,
        newton_knots = cfg.newton_knots,
        exp_k = cfg.exp_k,
        speed_coupling = cfg.speed_coupling,
        reference_speed_uu = cfg.reference_speed_uu,
        sensitivity = cfg.sensitivity,
    })
end

function Engine.new(opts)
    opts = opts or {}
    local self = setmetatable({}, Engine)
    self.config = curves.default_config(opts.config)
    self._no_dz_config = make_no_dz_config(self.config)
    self.tau_s = max(0.0, opts.tau_s or 0.0)
    self.use_lut = opts.use_lut and true or false
    self.newton_params = opts.newton_params or M.default_newton_params()
    self.rl_engine = rl_physics.RLPhysicsEngine.new(opts.rl_params)
    self.lut = curves.compile_lut(self.config, opts.lut_size or 4096)
    self._rl_in = {}
    self._ne_in = {}
    self._ne_buf = { wx = 0.0, wy = 0.0, wz = 0.0 }
    self._out = {}
    self:reset_state()
    return self
end

function Engine:reset_state()
    self._tick_index = 0
    self._prev_steer = 0.0
    self._prev_pitch = 0.0
    self._prev_roll = 0.0
    self._prev_d_steer_dt = 0.0
    self._prev_speed_uu = 0.0
    self._heading_rad = 0.0
    self._pos_x_uu = 0.0
    self._pos_y_uu = 0.0
    local ns = self._ne_buf or {}
    ns.wx = 0.0; ns.wy = 0.0; ns.wz = 0.0
    self._ne_buf = ns
    self._newton_state = ns
    self.rl_engine:reset()
end

function Engine:update_config(patch)
    if not patch then return self.lut end
    if patch.tau_s ~= nil then
        self.tau_s = clamp(patch.tau_s, 0.0, 1.0)
    elseif patch.tau_ms ~= nil then
        self.tau_s = clamp(patch.tau_ms / 1000.0, 0.0, 1.0)
    end
    if patch.use_lut ~= nil then
        self.use_lut = patch.use_lut and true or false
    end
    local merged = {}
    for k, v in pairs(self.config) do merged[k] = v end
    local dirty = false
    for k, v in pairs(patch) do
        if k ~= "tau_s" and k ~= "tau_ms" and k ~= "use_lut" and merged[k] ~= nil then
            merged[k] = v
            dirty = true
        end
    end
    if dirty then
        self.config = curves.default_config(merged)
        self._no_dz_config = make_no_dz_config(self.config)
        self.lut = curves.compile_lut(self.config, self.lut.size)
    end
    return self.lut
end

function Engine:step(sample, dt_s)
    local dt = clamp(dt_s or (1.0 / 240.0), 1e-6, 0.25)
    local cfg = self.config
    local integrate_speed = sample.integrate_speed and true or false
    local v_eval = integrate_speed and self.rl_engine.state.speed_uu or clamp(sample.speed_uu or 0.0, 0.0, 2300.0)
    local rx, ry, rr = sample.steer or 0.0, sample.pitch or 0.0, sample.roll or 0.0

    local c_steer, c_pitch, c_roll
    if self.use_lut and cfg.family ~= "speed_exp" then
        if cfg.deadzone_shape == "circle" then
            local dx, dy = curves.apply_deadzone_2d(rx, ry, cfg.deadzone, "circle")
            c_steer, c_pitch = curves.evaluate_stick_2d(dx, dy, self._no_dz_config, v_eval)
        else
            c_steer = curves.sample_lut(self.lut.values, rx)
            c_pitch = curves.sample_lut(self.lut.values, ry)
        end
        c_roll = curves.sample_lut(self.lut.values, rr)
    else
        c_steer, c_pitch = curves.evaluate_stick_2d(rx, ry, cfg, v_eval)
        c_roll = curves.evaluate_curve_1d(rr, cfg, v_eval)
    end

    local alpha = (self.tau_s <= 0.0) and 1.0 or (1.0 - exp(-dt / self.tau_s))
    local s_steer = self._prev_steer + alpha * (c_steer - self._prev_steer)
    local s_pitch = self._prev_pitch + alpha * (c_pitch - self._prev_pitch)
    local s_roll = self._prev_roll + alpha * (c_roll - self._prev_roll)

    local d_steer_dt = (s_steer - self._prev_steer) / dt
    local d_pitch_dt = (s_pitch - self._prev_pitch) / dt
    local d2_steer_dt2 = (d_steer_dt - self._prev_d_steer_dt) / dt

    local rli = self._rl_in
    rli.steer = s_steer
    rli.pitch = s_pitch
    rli.roll = s_roll
    rli.speed_uu = v_eval
    rli.throttle = (sample.throttle == nil) and 1.0 or sample.throttle
    rli.boost = sample.boost
    rli.brake = sample.brake
    rli.jump = sample.jump
    rli.dodge = sample.dodge
    rli.airborne = sample.airborne
    rli.integrate_speed = integrate_speed
    local rl_st = self.rl_engine:step(rli, dt)

    local v = clamp(rl_st.speed_uu, 0.0, 2300.0)
    local kappa = curves.steering_curvature(v)
    local radius = 1.0 / kappa
    local yaw_rate = v * kappa * s_steer
    local mid_h = self._heading_rad + 0.5 * yaw_rate * dt
    self._pos_x_uu = self._pos_x_uu + v * cos(mid_h) * dt
    self._pos_y_uu = self._pos_y_uu + v * sin(mid_h) * dt
    self._heading_rad = ((self._heading_rad + yaw_rate * dt + pi) % (2.0 * pi)) - pi

    local force_net = self.newton_params.mass * (((v - self._prev_speed_uu) * self.newton_params.unit_scale) / dt)
    self._prev_speed_uu = v
    local nei = self._ne_in
    nei.steer = s_steer; nei.pitch = s_pitch; nei.roll = s_roll
    nei.speed = v; nei.force_net = force_net
    local ne = M.step_newton_euler(self._newton_state, nei, self.newton_params, dt, self._ne_buf)
    self._newton_state = ne

    local eff_k = 0.0
    if cfg.family == "exponential" then
        eff_k = cfg.exp_k
    elseif cfg.family == "speed_exp" then
        eff_k = curves.effective_speed_exp_k(v, cfg.exp_k, cfg.speed_coupling)
    end

    local sup = curves.supersonic_ratio(v)
    local cone_deg, cone_in = curves.speedflip_cone_values(s_steer, s_pitch, cfg.dodge_deadzone)

    self._prev_steer = s_steer
    self._prev_pitch = s_pitch
    self._prev_roll = s_roll
    self._prev_d_steer_dt = d_steer_dt
    self._tick_index = self._tick_index + 1

    local o = self._out
    o.tick_index = self._tick_index
    o.dt_s = dt
    o.dt_ms = dt * 1000.0
    o.smooth_steer = s_steer
    o.smooth_pitch = s_pitch
    o.smooth_roll = s_roll
    o.d_steer_dt = d_steer_dt
    o.d2_steer_dt2 = d2_steer_dt2
    o.d_pitch_dt = d_pitch_dt
    o.speed_uu = v
    o.turn_radius_uu = radius
    o.supersonic_ratio = sup
    o.friction_bleed = (abs(s_steer) > 0.8) and (sup > 0.5)
    o.torque_leakage_pct = curves.torque_leakage_pct(s_steer, s_pitch, s_roll)
    o.speedflip_angle_deg = cone_deg
    o.speedflip_in_cone = cone_in
    o.effective_exp_k = eff_k
    o.drag_force_n = ne.drag_force_n
    o.drag_power_w = ne.drag_power_w
    o.newton_power_w = ne.mechanical_power
    o.rl_throttle_accel = rl_st.throttle_accel
    o.rl_boost_amount = rl_st.boost_amount
    o.rl_boost_active = rl_st.boost_active
    o.rl_boost_wasted = rl_st.boost_wasted_at_supersonic
    o.rl_air_wx = rl_st.wx
    o.rl_air_wy = rl_st.wy
    o.rl_air_wz = rl_st.wz
    o.rl_omega_norm = rl_st.omega_norm
    o.rl_pitch_angle_deg = deg(rl_st.pitch_angle_rad)
    o.rl_pos_z = rl_st.pos_z_uu
    o.rl_vel_z = rl_st.vel_z_uu
    o.rl_grounded = rl_st.grounded
    o.rl_dodge_active = rl_st.dodge_active
    o.rl_flip_cancel = rl_st.flip_cancel_active
    return o
end

function M.benchmark(ticks, family, use_lut)
    local n = ticks or 20000
    local eng = Engine.new({
        config = { family = family or "speed_exp", deadzone = 0.05, exp_k = 2.5, speed_coupling = 2.5 },
        tau_s = 0.0,
        use_lut = use_lut,
    })
    local dt = 1.0 / 240.0
    local acc = 0.0
    local t0 = os.clock()
    for i = 0, n - 1 do
        local phase = (i % 480) / 480.0
        local rx = sin(phase * 2.0 * pi)
        local ry = cos(phase * 2.0 * pi)
        local tel = eng:step({
            steer = rx,
            pitch = ry,
            roll = 0.35 * rx,
            speed_uu = 1200.0 + 1000.0 * phase,
            throttle = 1.0,
            boost = (phase > 0.3 and phase < 0.7),
            jump = (i % 480 == 60),
            airborne = (phase > 0.15 and phase < 0.65),
            integrate_speed = false,
        }, dt)
        acc = acc + tel.rl_omega_norm + tel.drag_force_n + tel.effective_exp_k
    end
    local elapsed_s = max(1e-9, os.clock() - t0)
    local us_per_tick = (elapsed_s * 1e6) / n
    return {
        ticks = n,
        elapsed_s = elapsed_s,
        us_per_tick = us_per_tick,
        max_hz = 1e6 / us_per_tick,
        checksum = acc,
    }
end

M.DeltaCurveEngine = Engine
return M
