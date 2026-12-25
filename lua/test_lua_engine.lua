-- Comprehensive pure Lua test, parity & 20,000-tick benchmark suite for RL Delta-Curve Lab v2.2.1.

local function script_dir()
    local info = debug.getinfo(1, "S")
    local src = (info and info.source) or ""
    if src:sub(1, 1) == "@" then
        return src:sub(2):match("^(.*[/\\])") or "./"
    end
    return "./"
end

local bridge = assert(loadfile(script_dir() .. "newton_curve_bridge.lua"))()
local curves = bridge.curves
local rl_physics = bridge.rl_physics
local delta_engine = bridge.delta_engine
local tainput = bridge.tainput

local function assert_near(a, b, tol, label)
    local diff = math.abs(a - b)
    if diff > tol then
        error(string.format("FAIL [%s]: got=%.15g expected=%.15g diff=%.3e > tol=%.3e", label, a, b, diff, tol))
    end
end

-- 1. All 7 curve families: odd symmetry, deadzone, bounds, 4096-LUT error
for _, fam in ipairs(curves.VALID_CURVE_FAMILIES) do
    local cfg = curves.default_config({ family = fam, deadzone = 0.05, exponent = 1.35, exp_k = 2.5, speed_coupling = 2.5 })
    assert_near(curves.evaluate_curve_1d(0.0, cfg), 0.0, 1e-12, fam .. "_zero")
    assert_near(curves.evaluate_curve_1d(0.049, cfg), 0.0, 1e-12, fam .. "_dz")
    assert_near(curves.evaluate_curve_1d(1.0, cfg), 1.0, 1e-9, fam .. "_one")
    assert_near(curves.evaluate_curve_1d(0.6, cfg), -curves.evaluate_curve_1d(-0.6, cfg), 1e-9, fam .. "_odd")
    local lut = curves.compile_lut(cfg, 4096)
    if lut.max_abs_error >= 1e-4 then
        error("FAIL LUT error too high for " .. fam .. ": " .. tostring(lut.max_abs_error))
    end
end

-- 2. Exponential smooth k -> 0 limit & speed coupling
assert_near(curves.eval_exponential(0.5, 0.0), 0.5, 1e-12, "exp_k0")
assert_near(curves.eval_exponential(0.5, 1e-8), 0.5, 1e-6, "exp_ktaylor")
local exp_val = curves.eval_exponential(0.5, 2.5)
local speed_exp_val = curves.eval_speed_exp(0.5, 1800.0, 2.5, 2.5, 2300.0)
local newton_xs = { 0.0, 0.25, 0.5, 0.75, 1.0 }
local newton_ys = { 0.0, 0.14, 0.36, 0.66, 1.0 }
local newton_coeffs = curves.divided_differences(newton_xs, newton_ys)
local newton_val = curves.eval_newton_poly(0.63, newton_xs, newton_coeffs)

-- 3. Canonical RL physics & exact dt-invariance across 60 / 120 / 240 / 1000 Hz
local p = rl_physics.default_params()
assert_near(p.gravity_z, -650.0, 1e-12, "gravity_z")
local thr0 = rl_physics.rl_throttle_accel(0.0, 1.0, false, false, p)
local thr1400 = rl_physics.rl_throttle_accel(1400.0, 1.0, false, false, p)
local thr1410 = rl_physics.rl_throttle_accel(1410.0, 1.0, false, false, p)
local thr_boost = rl_physics.rl_throttle_accel(1500.0, 1.0, true, false, p)
assert_near(thr0, 1600.0, 1e-6, "thr0")
assert_near(thr1400, 160.0, 1e-6, "thr1400")
assert_near(thr1410, 0.0, 1e-6, "thr1410")
assert_near(thr_boost, 991.6667, 1e-4, "thr_boost")

local total_t = 0.15
local tr, dr = p.air_torque[1], p.air_damping[1]
local expected_w = (tr / dr) * (1.0 - math.exp(-dr * total_t))
for _, hz in ipairs({ 60, 120, 240, 1000 }) do
    local w = 0.0
    local dt = total_t / hz
    for _ = 1, hz do
        w = rl_physics.exact_linear_damped_step(w, tr, dr, dt)
    end
    assert_near(w, expected_w, 1e-10, "air_dt_inv_" .. hz)
end

local air_res = rl_physics.step_rl_air_control({ wx = 0.5, wy = -0.3, wz = 0.2 }, { roll = 0.8, pitch = 0.6, steer = -0.4 }, p, 0.05)

-- 4. Boost economy (3.0s depletion + supersonic waste + 0 cutoff)
local reng = rl_physics.RLPhysicsEngine.new(p)
local last_b
for _ = 1, 360 do
    last_b = reng:step({ steer = 0.0, pitch = 0.0, roll = 0.0, speed_uu = 2300.0, throttle = 1.0, boost = true }, 1.0 / 120.0)
end
assert_near(last_b.boost_amount, 0.0, 1e-4, "boost_empty")
local b_after = reng:step({ steer = 0.0, pitch = 0.0, roll = 0.0, speed_uu = 2300.0, throttle = 1.0, boost = true }, 1.0 / 120.0)
if b_after.boost_active then error("FAIL: boost remained active after depletion") end

-- 5. Fast-Aerial lift + Flip Cancel
reng:reset(100.0)
local s1 = reng:step({ steer = 0.0, pitch = 0.0, roll = 0.0, speed_uu = 1000.0, jump = true }, 0.01)
if s1.grounded or s1.vel_z_uu <= 280.0 then error("FAIL: jump lift failed") end
reng:reset(100.0)
reng:step({ steer = 0.6, pitch = 0.8, roll = 0.5, speed_uu = 1400.0, jump = true }, 0.01)
reng:step({ steer = 0.6, pitch = 0.8, roll = 0.5, speed_uu = 1400.0, jump = false }, 0.01)
reng:step({ steer = 0.6, pitch = 0.8, roll = 0.5, speed_uu = 1400.0, jump = true, dodge = true }, 0.01)
local sc = reng:step({ steer = 0.2, pitch = -0.95, roll = 0.8, speed_uu = 1600.0, jump = false, dodge = false }, 0.01)
if not sc.flip_cancel_active or sc.wy ~= 0.0 then error("FAIL: flip cancel failed") end

-- 6. TAInput.ini pure Lua parser
local ini = table.concat({
    "[TAGame.PlayerInput_TA]",
    "GamepadDeadzone=0.07",
    "DodgeInputThreshold=0.60",
    "SteeringSensitivity=1.40",
    "AerialSensitivity=1.25",
    "KeyboardInputAccelerationTime=0.00",
    "KeyboardAerialSafety=False",
    'PCBindings=( Action="Boost", Key="LeftMouseButton" )',
}, "\n")
local prof = tainput.parse_text(ini, "mem.ini")
assert_near(prof.gamepad_deadzone, 0.07, 1e-12, "ini_dz")
assert_near(prof.dodge_deadzone, 0.60, 1e-12, "ini_ddz")
local patch = tainput.to_curve_patch(prof)
assert_near(patch.deadzone, 0.07, 1e-12, "patch_dz")
if prof.pc_bindings.Boost[1] ~= "LeftMouseButton" then error("FAIL: TAInput binding parse") end

-- 7. DeltaCurveEngine end-to-end 20,000-tick benchmark (Direct speed_exp & 4096-LUT)
local bench_direct = delta_engine.benchmark(20000, "speed_exp", false)
local bench_lut = delta_engine.benchmark(20000, "exponential", true)

-- 8. Diagnostics parity test (supersonic waste, friction bleed, cone miss, flip cancel)
local da = bridge.diagnostics.new_analyzer({ target_hz = 240 })
for _ = 1, 20 do
    da:step({ dt_ms = 10.0, speed_uu = 2300.0, boost = true, rl_boost_amount = 80.0, rl_boost_wasted = 6.0 })
end
da:step({ dt_ms = 4.0, speed_uu = 2280.0, raw_steer = 0.95, friction_bleed = true })
da:step({ dt_ms = 4.0, speed_uu = 1500.0, smooth_steer = 0.25, smooth_pitch = 0.95, dodge = true, speedflip_in_cone = false, speedflip_angle_deg = 15.0 })
da:step({ dt_ms = 4.0, speed_uu = 1600.0, rl_flip_cancel = true })
local dsum = da:summary()
if dsum.counts.SUPERSONIC_BOOST_WASTE < 1 then error("FAIL: diag supersonic waste") end
if dsum.counts.FRICTION_BLEED < 1 then error("FAIL: diag friction bleed") end
if dsum.counts.SPEEDFLIP_CONE_MISS < 1 then error("FAIL: diag cone miss") end
if dsum.counts.FLIP_CANCEL_OK < 1 then error("FAIL: diag flip cancel") end

print("LUA_TESTS_OK")
print(string.format(
    'PARITY_JSON:{"version":"%s","exp_val":%.15f,"speed_exp_val":%.15f,"newton_val":%.15f,"thr0":%.6f,"thr1400":%.6f,"thr_boost":%.6f,"air_wx":%.15f,"air_wy":%.15f,"air_wz":%.15f,"boost_wasted":%.10f,"flip_cancel":%s,"bench_direct_us":%.3f,"bench_direct_hz":%.0f,"bench_lut_us":%.3f,"bench_lut_hz":%.0f}',
    bridge.VERSION,
    exp_val,
    speed_exp_val,
    newton_val,
    thr0,
    thr1400,
    thr_boost,
    air_res.wx,
    air_res.wy,
    air_res.wz,
    last_b.boost_wasted_at_supersonic,
    sc.flip_cancel_active and "true" or "false",
    bench_direct.us_per_tick,
    bench_direct.max_hz,
    bench_lut.us_per_tick,
    bench_lut.max_hz
))
