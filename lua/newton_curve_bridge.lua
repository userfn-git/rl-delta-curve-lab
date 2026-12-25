-- Pure portable Lua 5.1 / LuaJIT / 5.4 facade for RL Delta-Curve Lab v2.2.1.
-- Zero FFI, zero OS hooks, zero input injection: purely symbolic math, RL physics, diagnostics & LUT sampling.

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
    local chunk = loadfile(DIR .. name .. ".lua")
    if chunk then return chunk() end
    return require(name)
end

local curves = load_sibling("rl_curves")
local rl_physics = load_sibling("rl_physics")
local delta_engine = load_sibling("rl_delta_engine")
local tainput = load_sibling("tainput_parser")
local diagnostics = load_sibling("rl_diagnostics")

local M = {
    VERSION = "2.2.1",
    curves = curves,
    rl_physics = rl_physics,
    delta_engine = delta_engine,
    tainput = tainput,
    diagnostics = diagnostics,
}

-- Preserve all v1.x / v2.0 top-level symbolic math exports
M.drag_force = delta_engine.drag_force
M.drag_power = delta_engine.drag_power

function M.terminal_velocity(f_drive, rho, cd, area)
    local denom = rho * cd * area
    if f_drive < 0.0 or denom <= 0.0 then
        error("f_drive must be >= 0 and rho * cd * area must be > 0")
    end
    return math.sqrt((2.0 * f_drive) / denom)
end

M.divided_differences = curves.divided_differences
M.eval_newton_poly = curves.eval_newton_poly
M.step_newton_euler = delta_engine.step_newton_euler
M.sample_lut = curves.sample_lut
M.eval_exponential = curves.eval_exponential
M.eval_speed_exp = curves.eval_speed_exp
M.rl_throttle_accel = rl_physics.rl_throttle_accel
M.step_rl_air_control = rl_physics.step_rl_air_control

return M
