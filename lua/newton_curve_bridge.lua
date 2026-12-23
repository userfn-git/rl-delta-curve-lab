-- Pure portable Lua 5.4 / LuaJIT mathematical module for RL Delta-Curve Lab
-- Zero FFI, zero OS hooks, zero input injection: purely symbolic math & LUT sampling.

local M = {}

local function clamp(v, lo, hi)
    if v < lo then return lo end
    if v > hi then return hi end
    return v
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

-- Advance symbolic 3D Newton-Euler rigid-body dynamics over step dt:
--   tau = G * u
--   I * d(omega)/dt = tau - omega x (I * omega)     (RK2 midpoint when axis torque != 0)
--   omega_i <- omega_i * exp(-zeta_i * dt)          (exact dt-invariant damping when u_i == 0)
function M.step_newton_euler(state, input, params, dt)
    if dt <= 0.0 then return state end

    local ix, iy, iz = params.inertia[1], params.inertia[2], params.inertia[3]
    local gx, gy, gz = params.torque_gain[1], params.torque_gain[2], params.torque_gain[3]
    local zx, zy, zz = params.damping[1], params.damping[2], params.damping[3]
    local lim = params.max_omega

    local u_roll = input.roll or 0.0
    local u_pitch = input.pitch or 0.0
    local u_steer = input.steer or 0.0
    local v = input.speed or 0.0
    local f_net = input.force_net or 0.0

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

    local v_side = math.abs(v * wz * params.side_slip_scale)
    local denom = v_side + math.abs(v)
    local slip_ratio = (denom > 0.0) and (v_side / denom) or 0.0
    local power = f_net * v + (tx * wx) + (ty * wy) + (tz * wz)

    return {
        wx = wx, wy = wy, wz = wz,
        tau_x = tx, tau_y = ty, tau_z = tz,
        gyro_x = cx1, gyro_y = cy1, gyro_z = cz1,
        linear_momentum = params.mass * v,
        lateral_speed = v_side,
        slip_ratio = slip_ratio,
        mechanical_power = power,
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

return M
