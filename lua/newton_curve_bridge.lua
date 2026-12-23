-- Pure portable Lua 5.4 / LuaJIT mathematical module for RL Delta-Curve Lab
-- Zero FFI, zero OS hooks, zero input injection: purely symbolic math & LUT sampling.

local M = {}

local function clamp(v, lo, hi)
    if v < lo then return lo end
    if v > hi then return hi end
    return v
end

-- Quadratic aerodynamic drag force: F_drag = 0.5 * rho * C_d * A * v * |v|
function M.drag_force(v_si, rho, cd, area)
    return 0.5 * rho * cd * area * v_si * math.abs(v_si)
end

-- Cubic aerodynamic drag power loss: P_drag = 0.5 * rho * C_d * A * |v|^3
function M.drag_power(v_si, rho, cd, area)
    local av = math.abs(v_si)
    return 0.5 * rho * cd * area * av * av * av
end

-- Equilibrium terminal velocity where F_drag(v_t) = F_drive
function M.terminal_velocity(f_drive, rho, cd, area)
    local denom = rho * cd * area
    if f_drive < 0.0 or denom <= 0.0 then
        error("f_drive must be >= 0 and rho * cd * area must be > 0")
    end
    return math.sqrt((2.0 * f_drive) / denom)
end

-- Compute Newton divided-difference coefficients:
--   a[j] = f[x_1, ..., x_j] (1-indexed in Lua)
function M.divided_differences(xs, ys)
    local n = #xs
    local table_d = {}
    for i = 1, n do
        table_d[i] = ys[i]
    end
    for j = 2, n do
        for i = n, j, -1 do
            local denom = xs[i] - xs[i - j + 1]
            table_d[i] = (table_d[i] - table_d[i - 1]) / denom
        end
    end
    return table_d
end

-- Evaluate N(x) = sum_{j=1..n} a[j] * prod_{i=1..j-1} (x - xs[i]) via Horner form
function M.eval_newton_poly(x, xs, coeffs)
    local n = #coeffs
    if n == 0 then return 0.0 end
    local acc = coeffs[n]
    for i = n - 1, 1, -1 do
        acc = acc * (x - xs[i]) + coeffs[i]
    end
    return acc
end

local function gyro_cross(wx, wy, wz, ix, iy, iz)
    return
        wy * (iz * wz) - wz * (iy * wy),
        wz * (ix * wx) - wx * (iz * wz),
        wx * (iy * wy) - wy * (ix * wx)
end

-- Advance symbolic 3D Newton-Euler + aerodynamic drag/power dynamics over step dt:
--   tau = G * u
--   I * d(omega)/dt = tau - omega x (I * omega)     (RK2 midpoint when axis torque != 0)
--   omega_i <- omega_i * exp(-zeta_i * dt)          (exact dt-invariant damping when u_i == 0)
--   F_net = F_drive - F_drag - F_roll
--   P_total = F_net * v_si + tau . omega
function M.step_newton_euler(state, input, params, dt)
    if dt <= 0.0 then return state end

    local ix, iy, iz = params.inertia[1], params.inertia[2], params.inertia[3]
    local gx, gy, gz = params.torque_gain[1], params.torque_gain[2], params.torque_gain[3]
    local zx, zy, zz = params.damping[1], params.damping[2], params.damping[3]
    local lim = params.max_omega

    local rho = params.air_density or 0.0
    local cd = params.drag_coeff or 0.0
    local area = params.frontal_area or 0.0
    local mu_r = params.rolling_coeff or 0.0
    local g = params.gravity or 0.0
    local unit_scale = params.unit_scale or 1.0

    local u_roll = input.roll or 0.0
    local u_pitch = input.pitch or 0.0
    local u_steer = input.steer or 0.0
    local v_si = (input.speed or 0.0) * unit_scale
    local f_drive = input.force_net or 0.0

    local tx = gx * u_roll
    local ty = gy * u_pitch
    local tz = gz * u_steer

    local wx0, wy0, wz0 = state.wx or 0.0, state.wy or 0.0, state.wz or 0.0
    local cx1, cy1, cz1 = gyro_cross(wx0, wy0, wz0, ix, iy, iz)
    local k1x, k1y, k1z = (tx - cx1) / ix, (ty - cy1) / iy, (tz - cz1) / iz

    local h = 0.5 * dt
    local cx2, cy2, cz2 = gyro_cross(wx0 + h * k1x, wy0 + h * k1y, wz0 + h * k1z, ix, iy, iz)
    local k2x, k2y, k2z = (tx - cx2) / ix, (ty - cy2) / iy, (tz - cz2) / iz

    local wx = (u_roll ~= 0.0) and clamp(wx0 + dt * k2x, -lim, lim) or clamp(wx0 * math.exp(-zx * dt), -lim, lim)
    local wy = (u_pitch ~= 0.0) and clamp(wy0 + dt * k2y, -lim, lim) or clamp(wy0 * math.exp(-zy * dt), -lim, lim)
    local wz = (u_steer ~= 0.0) and clamp(wz0 + dt * k2z, -lim, lim) or clamp(wz0 * math.exp(-zz * dt), -lim, lim)

    local drag_f = M.drag_force(v_si, rho, cd, area)
    local drag_p = M.drag_power(v_si, rho, cd, area)
    local sign_v = (v_si > 0.0) and 1.0 or ((v_si < 0.0) and -1.0 or 0.0)
    local roll_f = mu_r * params.mass * g * sign_v
    local net_f = f_drive - drag_f - roll_f
    local accel_lin = net_f / params.mass

    local v_side = math.abs(v_si * wz * params.side_slip_scale)
    local denom = v_side + math.abs(v_si)
    local slip_ratio = (denom > 0.0) and (v_side / denom) or 0.0
    local linear_p = net_f * v_si
    local rot_p = (tx * wx) + (ty * wy) + (tz * wz)
    local total_p = linear_p + rot_p

    return {
        wx = wx, wy = wy, wz = wz,
        tau_x = tx, tau_y = ty, tau_z = tz,
        gyro_x = cx1, gyro_y = cy1, gyro_z = cz1,
        linear_momentum = params.mass * v_si,
        lateral_speed = v_side,
        slip_ratio = slip_ratio,
        mechanical_power = total_p,
        drag_force_n = drag_f,
        rolling_force_n = roll_f,
        net_force_n = net_f,
        accel_linear = accel_lin,
        drag_power_w = drag_p,
        linear_power_w = linear_p,
        rotational_power_w = rot_p,
    }
end

-- Linearly sample a 1-indexed uniform [-1, +1] LUT table (matches exports/curve_lut_4096.lua)
function M.sample_lut(lut, x)
    local n = #lut
    if n == 0 then return 0.0 end
    if n == 1 then return lut[1] end
    if x <= -1.0 then return lut[1] end
    if x >= 1.0 then return lut[n] end
    local pos = ((x + 1.0) * 0.5) * (n - 1) + 1.0
    local idx = math.floor(pos)
    local frac = pos - idx
    local v0 = lut[idx]
    local v1 = lut[idx + 1]
    return v0 + frac * (v1 - v0)
end

-- Normalized exponential response curve: (exp(k*a) - 1) / (exp(k) - 1) with smooth k -> 0 limit
function M.eval_exponential(a, k)
    local ac = clamp(a, 0.0, 1.0)
    if ac <= 0.0 then return 0.0 end
    if ac >= 1.0 then return 1.0 end
    local kf = clamp(k, -8.0, 8.0)
    if math.abs(kf) < 1e-6 then
        return clamp(ac * (1.0 + 0.5 * kf * (ac - 1.0)), 0.0, 1.0)
    end
    return clamp((math.exp(kf * ac) - 1.0) / (math.exp(kf) - 1.0), 0.0, 1.0)
end

-- Speed-coupled dynamic exponential curve f(a, v)
function M.eval_speed_exp(a, speed_uu, k_base, k_speed, max_speed_uu)
    local vmax = (max_speed_uu and max_speed_uu > 0.0) and max_speed_uu or 2300.0
    local ratio = clamp(speed_uu / vmax, 0.0, 1.0)
    local k_eff = clamp(k_base + k_speed * ratio, -8.0, 8.0)
    return M.eval_exponential(a, k_eff)
end

-- Canonical Rocket League piecewise ground throttle/boost/brake/coast acceleration (uu/s^2)
function M.rl_throttle_accel(speed_uu, throttle, boost, brake, params)
    local max_s = params.max_speed_uu or 2300.0
    local top_s = params.throttle_top_speed_uu or 1410.0
    local knee_s = params.throttle_knee_speed_uu or 1400.0
    local a0 = params.throttle_accel_0 or 1600.0
    local ak = params.throttle_accel_knee or 160.0
    local b_accel = params.boost_accel or 991.6667
    local brk = params.brake_decel or 3500.0
    local cst = params.coast_decel or 525.0

    local av = math.abs(speed_uu)
    local thr = clamp(throttle or 0.0, -1.0, 1.0)
    local sign_v = (speed_uu > 1e-6) and 1.0 or ((speed_uu < -1e-6) and -1.0 or 0.0)
    local accel = 0.0
    if brake or (thr ~= 0.0 and sign_v ~= 0.0 and (thr * sign_v < 0.0)) then
        accel = (sign_v ~= 0.0) and (-brk * sign_v) or (thr * a0)
    elseif math.abs(thr) < 1e-6 and not boost then
        accel = -cst * sign_v
    else
        local drive_dir = (boost and math.abs(thr) < 1e-6) and 1.0 or ((thr >= 0.0) and 1.0 or -1.0)
        local mag = boost and 1.0 or math.abs(thr)
        local curve_a = 0.0
        if av <= knee_s then
            local t = (knee_s > 0.0) and (av / knee_s) or 0.0
            curve_a = a0 + t * (ak - a0)
        elseif av < top_s then
            local t = (av - knee_s) / (top_s - knee_s)
            curve_a = ak * (1.0 - t)
        end
        accel = drive_dir * mag * curve_a
    end
    if boost and speed_uu < max_s then
        accel = accel + b_accel
    end
    return accel
end

local function exact_linear_damped_step(w0, drive_a, damp, dt)
    if dt <= 0.0 then return w0 end
    if damp <= 1e-12 then return w0 + drive_a * dt end
    local decay = math.exp(-damp * dt)
    return w0 * decay + (drive_a / damp) * (1.0 - decay)
end

-- Exact dt-invariant RL air control step with asymmetric (1 - |u|) Pitch/Yaw damping & spherical 5.5 cap
function M.step_rl_air_control(state, input, params, dt)
    local tr = params.air_torque[1]
    local tp = params.air_torque[2]
    local ty = params.air_torque[3]
    local dr = params.air_damping[1]
    local dp = params.air_damping[2]
    local dy = params.air_damping[3]
    local lim = params.max_omega or 5.5

    local u_roll = clamp(input.roll or 0.0, -1.0, 1.0)
    local u_pitch = clamp(input.pitch or 0.0, -1.0, 1.0)
    local u_steer = clamp(input.steer or 0.0, -1.0, 1.0)

    local eff_dp = dp * (1.0 - math.min(1.0, math.abs(u_pitch)))
    local eff_dy = dy * (1.0 - math.min(1.0, math.abs(u_steer)))

    local wx = exact_linear_damped_step(state.wx or 0.0, tr * u_roll, dr, dt)
    local wy = exact_linear_damped_step(state.wy or 0.0, tp * u_pitch, eff_dp, dt)
    local wz = exact_linear_damped_step(state.wz or 0.0, ty * u_steer, eff_dy, dt)

    local norm = math.sqrt(wx * wx + wy * wy + wz * wz)
    if norm > lim and norm > 0.0 then
        local s = lim / norm
        wx, wy, wz = wx * s, wy * s, wz * s
        norm = lim
    end
    return { wx = wx, wy = wy, wz = wz, omega_norm = norm }
end

return M
