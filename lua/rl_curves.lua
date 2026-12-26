-- Pure portable Lua 5.1 / LuaJIT / 5.4 response curves, 2D deadzones, 4096-LUT & RL kinematics.
-- Zero FFI, zero OS hooks, zero input injection: strictly mathematical parity with rl_curve_lab/curves.py.

local M = {}

local abs = math.abs
local sqrt = math.sqrt
local exp = math.exp
local min = math.min
local max = math.max
local floor = math.floor
local deg = math.deg
local atan2_fn = math.atan2 or math.atan

M.VALID_CURVE_FAMILIES = {
    "power",
    "s_curve",
    "dual_zone",
    "cubic_bezier",
    "newton_poly",
    "exponential",
    "speed_exp",
}

M.RL_CURVATURE_KNOTS = {
    { 0.0, 0.00690 },
    { 500.0, 0.00398 },
    { 1000.0, 0.00235 },
    { 1500.0, 0.001375 },
    { 1750.0, 0.00110 },
    { 2300.0, 0.00088 },
}

local function clamp(v, lo, hi)
    if v < lo then return lo end
    if v > hi then return hi end
    return v
end

local function copysign(mag, sgn)
    if sgn < 0.0 then return -mag end
    return mag
end

M.clamp = clamp

function M.default_config(overrides)
    local cfg = {
        family = "power",
        deadzone = 0.05,
        dodge_deadzone = 0.50,
        deadzone_shape = "cross",
        exponent = 1.35,
        s_blend = 0.65,
        dual_knee_x = 0.45,
        dual_knee_y = 0.25,
        dual_inner_exp = 1.2,
        dual_outer_exp = 1.6,
        bezier_p1 = { 0.35, 0.10 },
        bezier_p2 = { 0.75, 0.90 },
        newton_knots = {
            { 0.0, 0.0 },
            { 0.25, 0.14 },
            { 0.50, 0.36 },
            { 0.75, 0.66 },
            { 1.0, 1.0 },
        },
        exp_k = 2.5,
        speed_coupling = 2.5,
        reference_speed_uu = 1410.0,
        sensitivity = 1.0,
    }
    if overrides then
        for k, v in pairs(overrides) do
            cfg[k] = v
        end
    end
    cfg.deadzone = clamp(cfg.deadzone, 0.0, 0.9)
    cfg.dodge_deadzone = clamp(cfg.dodge_deadzone, 0.1, 0.99)
    cfg.exponent = clamp(cfg.exponent, 0.25, 4.0)
    cfg.s_blend = clamp(cfg.s_blend, 0.0, 1.0)
    cfg.dual_knee_x = clamp(cfg.dual_knee_x, 0.05, 0.95)
    cfg.dual_knee_y = clamp(cfg.dual_knee_y, 0.01, 0.95)
    cfg.dual_inner_exp = clamp(cfg.dual_inner_exp, 0.25, 4.0)
    cfg.dual_outer_exp = clamp(cfg.dual_outer_exp, 0.25, 4.0)
    cfg.exp_k = clamp(cfg.exp_k, -8.0, 8.0)
    cfg.speed_coupling = clamp(cfg.speed_coupling, -6.0, 6.0)
    cfg.reference_speed_uu = clamp(cfg.reference_speed_uu, 0.0, 2300.0)
    cfg.sensitivity = clamp(cfg.sensitivity, 0.1, 10.0)
    return cfg
end

function M.apply_deadzone_1d(x, deadzone)
    local xc = clamp(x, -1.0, 1.0)
    local d = clamp(deadzone, 0.0, 0.9)
    local ax = abs(xc)
    if ax <= d then return 0.0 end
    return copysign((ax - d) / (1.0 - d), xc)
end

function M.apply_deadzone_2d(x, y, deadzone, shape)
    local xc = clamp(x, -1.0, 1.0)
    local yc = clamp(y, -1.0, 1.0)
    local d = clamp(deadzone, 0.0, 0.9)
    if shape == "circle" then
        local mag = sqrt(xc * xc + yc * yc)
        if mag <= d then return 0.0, 0.0 end
        local scaled = min(1.0, (mag - d) / (1.0 - d))
        local factor = scaled / mag
        return clamp(xc * factor, -1.0, 1.0), clamp(yc * factor, -1.0, 1.0)
    end
    return M.apply_deadzone_1d(xc, d), M.apply_deadzone_1d(yc, d)
end

function M.eval_exponential(a, k)
    local ac = clamp(a, 0.0, 1.0)
    if ac <= 0.0 then return 0.0 end
    if ac >= 1.0 then return 1.0 end
    local kf = clamp(k, -8.0, 8.0)
    if abs(kf) < 1e-6 then
        return clamp(ac * (1.0 + 0.5 * kf * (ac - 1.0)), 0.0, 1.0)
    end
    return clamp((exp(kf * ac) - 1.0) / (exp(kf) - 1.0), 0.0, 1.0)
end

function M.effective_speed_exp_k(speed_uu, k_base, k_speed, max_speed_uu)
    local vmax = (max_speed_uu and max_speed_uu > 0.0) and max_speed_uu or 2300.0
    local ratio = clamp(speed_uu / vmax, 0.0, 1.0)
    return clamp(k_base + k_speed * ratio, -8.0, 8.0)
end

function M.eval_speed_exp(a, speed_uu, k_base, k_speed, max_speed_uu)
    return M.eval_exponential(a, M.effective_speed_exp_k(speed_uu, k_base, k_speed, max_speed_uu))
end

local function cubic_bezier_1d(t, p1, p2)
    local u = 1.0 - t
    return 3.0 * u * u * t * p1 + 3.0 * u * t * t * p2 + t * t * t
end

function M.eval_bezier_y_for_x(a, p1, p2)
    local target = clamp(a, 0.0, 1.0)
    if target <= 0.0 then return 0.0 end
    if target >= 1.0 then return 1.0 end
    local p1x, p1y = clamp(p1[1], 0.0, 1.0), clamp(p1[2], 0.0, 1.0)
    local p2x, p2y = clamp(p2[1], 0.0, 1.0), clamp(p2[2], 0.0, 1.0)
    local lo, hi, mid = 0.0, 1.0, 0.5
    for _ = 1, 28 do
        mid = 0.5 * (lo + hi)
        if cubic_bezier_1d(mid, p1x, p2x) < target then
            lo = mid
        else
            hi = mid
        end
    end
    return clamp(cubic_bezier_1d(mid, p1y, p2y), 0.0, 1.0)
end

-- Newton divided differences (1-indexed Lua arrays)
function M.divided_differences(xs, ys)
    local n = #xs
    if n == 0 or n ~= #ys then
        error("xs and ys must be non-empty arrays of equal length")
    end
    local coeffs = {}
    for i = 1, n do coeffs[i] = ys[i] end
    for j = 2, n do
        for i = n, j, -1 do
            local denom = xs[i] - xs[i - j + 1]
            if denom == 0.0 then error("xs nodes must be distinct") end
            coeffs[i] = (coeffs[i] - coeffs[i - 1]) / denom
        end
    end
    return coeffs
end

function M.eval_newton_poly(x, xs, coeffs)
    local n = #coeffs
    if n == 0 or #xs < n then
        error("xs length must be >= coeffs length and non-empty")
    end
    local acc = coeffs[n]
    for i = n - 1, 1, -1 do
        acc = acc * (x - xs[i]) + coeffs[i]
    end
    return acc
end

local function eval_normalized_magnitude(a, cfg, speed_uu)
    local ac = clamp(a, 0.0, 1.0)
    if ac <= 0.0 then return 0.0 end
    if ac >= 1.0 then return 1.0 end
    local fam = cfg.family

    if fam == "power" then
        return clamp(ac ^ cfg.exponent, 0.0, 1.0)
    elseif fam == "s_curve" then
        local base = ac ^ cfg.exponent
        local smooth = base * base * (3.0 - 2.0 * base)
        return clamp((1.0 - cfg.s_blend) * base + cfg.s_blend * smooth, 0.0, 1.0)
    elseif fam == "dual_zone" then
        local kx, ky = cfg.dual_knee_x, cfg.dual_knee_y
        if ac <= kx then
            return clamp(ky * ((ac / kx) ^ cfg.dual_inner_exp), 0.0, 1.0)
        end
        local span = (ac - kx) / (1.0 - kx)
        return clamp(ky + (1.0 - ky) * (span ^ cfg.dual_outer_exp), 0.0, 1.0)
    elseif fam == "newton_poly" then
        local xs, ys = {}, {}
        for i = 1, #cfg.newton_knots do
            xs[i] = cfg.newton_knots[i][1]
            ys[i] = cfg.newton_knots[i][2]
        end
        local coeffs = M.divided_differences(xs, ys)
        return clamp(M.eval_newton_poly(ac, xs, coeffs), 0.0, 1.0)
    elseif fam == "exponential" then
        return M.eval_exponential(ac, cfg.exp_k)
    elseif fam == "speed_exp" then
        local v = (speed_uu == nil) and cfg.reference_speed_uu or speed_uu
        return M.eval_speed_exp(ac, v, cfg.exp_k, cfg.speed_coupling)
    else
        return M.eval_bezier_y_for_x(ac, cfg.bezier_p1, cfg.bezier_p2)
    end
end

function M.evaluate_curve_1d(raw_x, cfg, speed_uu)
    local dz = M.apply_deadzone_1d(raw_x, cfg.deadzone)
    if dz == 0.0 then return 0.0 end
    local mag = eval_normalized_magnitude(abs(dz), cfg, speed_uu)
    return clamp(copysign(mag * cfg.sensitivity, dz), -1.0, 1.0)
end

function M.evaluate_stick_2d(raw_x, raw_y, cfg, speed_uu)
    local dx, dy = M.apply_deadzone_2d(raw_x, raw_y, cfg.deadzone, cfg.deadzone_shape)
    local cx = (dx == 0.0) and 0.0 or clamp(copysign(eval_normalized_magnitude(abs(dx), cfg, speed_uu) * cfg.sensitivity, dx), -1.0, 1.0)
    local cy = (dy == 0.0) and 0.0 or clamp(copysign(eval_normalized_magnitude(abs(dy), cfg, speed_uu) * cfg.sensitivity, dy), -1.0, 1.0)
    return cx, cy
end

function M.sample_lut(lut, x)
    local n = #lut
    if n == 0 then return 0.0 end
    if n == 1 then return lut[1] end
    if x <= -1.0 then return lut[1] end
    if x >= 1.0 then return lut[n] end
    local pos = ((x + 1.0) * 0.5) * (n - 1) + 1.0
    local idx = floor(pos)
    local frac = pos - idx
    local v0 = lut[idx]
    local v1 = lut[idx + 1]
    return v0 + frac * (v1 - v0)
end

function M.compile_lut(cfg, size)
    local n = size or 4096
    local values = {}
    local denom = n - 1
    for i = 0, denom do
        local x = -1.0 + (2.0 * i) / denom
        values[i + 1] = M.evaluate_curve_1d(x, cfg)
    end
    local max_err = 0.0
    for i = 0, denom - 1 do
        local xm = -1.0 + (2.0 * (i + 0.5)) / denom
        local exact = M.evaluate_curve_1d(xm, cfg)
        local approx = M.sample_lut(values, xm)
        local err = abs(exact - approx)
        if err > max_err then max_err = err end
    end
    return {
        size = n,
        family = cfg.family,
        values = values,
        max_abs_error = max_err,
    }
end

function M.steering_curvature(speed_uu)
    local v = clamp(speed_uu, 0.0, 2300.0)
    local knots = M.RL_CURVATURE_KNOTS
    for i = 1, #knots - 1 do
        local v0, k0 = knots[i][1], knots[i][2]
        local v1, k1 = knots[i + 1][1], knots[i + 1][2]
        if v <= v1 then
            local t = (v - v0) / (v1 - v0)
            return k0 + t * (k1 - k0)
        end
    end
    return knots[#knots][2]
end

function M.turning_radius_uu(speed_uu)
    return 1.0 / M.steering_curvature(speed_uu)
end

function M.supersonic_ratio(speed_uu)
    return clamp((speed_uu - 2200.0) / 100.0, 0.0, 1.0)
end

function M.torque_leakage_pct(steer, pitch, roll)
    local planar = sqrt(steer * steer + pitch * pitch)
    local abs_roll = abs(roll)
    local denom = planar + abs_roll
    if denom <= 0.0 then return 0.0 end
    return (abs_roll / denom) * 100.0
end

function M.speedflip_cone_values(steer, pitch, dodge_deadzone)
    local mag = sqrt(steer * steer + pitch * pitch)
    local angle_deg = (mag > 1e-9) and abs(deg(atan2_fn(steer, pitch))) or 0.0
    local in_cone = (mag >= dodge_deadzone) and (angle_deg >= 30.0) and (angle_deg <= 42.0)
    return angle_deg, in_cone, mag
end

function M.speedflip_cone_status(steer, pitch, dodge_deadzone)
    local angle_deg, in_cone, mag = M.speedflip_cone_values(steer, pitch, dodge_deadzone)
    return {
        angle_deg = angle_deg,
        magnitude = mag,
        in_cone = in_cone,
    }
end

return M
