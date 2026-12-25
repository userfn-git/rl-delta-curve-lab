-- Pure portable Lua 5.1 / LuaJIT / 5.4 canonical Rocket League vehicle physics solver.
-- Zero FFI, zero OS hooks, zero input injection: 1-to-1 parity with rl_curve_lab/rl_physics.py.

local M = {}

local abs = math.abs
local sqrt = math.sqrt
local exp = math.exp
local sin = math.sin
local cos = math.cos
local min = math.min
local max = math.max
local pi = math.pi

local function clamp(v, lo, hi)
    if v < lo then return lo end
    if v > hi then return hi end
    return v
end

function M.default_params(overrides)
    local p = {
        max_speed_uu = 2300.0,
        supersonic_speed_uu = 2200.0,
        supersonic_waste_uu = 2295.0,
        throttle_top_speed_uu = 1410.0,
        throttle_knee_speed_uu = 1400.0,
        throttle_accel_0 = 1600.0,
        throttle_accel_knee = 160.0,

        boost_accel = 991.6667,
        boost_max_amount = 100.0,
        boost_start_amount = 100.0,
        boost_burn_rate_per_s = 100.0 / 3.0,
        infinite_boost = false,

        brake_decel = 3500.0,
        coast_decel = 525.0,

        -- Canonical UE3 DefaultGravityZ = -650.0 uu/s^2
        gravity_z = -650.0,
        jump_impulse_z = 291.6667,
        jump_hold_accel_z = 1458.3333,
        jump_hold_max_s = 0.2,
        second_jump_impulse_z = 291.6667,

        dodge_window_s = 1.25,
        dodge_impulse = 500.0,
        dodge_torque_s = 0.65,
        dodge_pitch_torque = 18.0,
        dodge_roll_torque = 24.0,
        dodge_stick_threshold = 0.50,
        flip_cancel_threshold = 0.75,

        -- (Roll, Pitch, Yaw) air control torques (rad/s^2) and damping rates (1/s)
        air_torque = { 38.34, 12.15, 9.11 },
        air_damping = { 4.47, 2.79, 1.88 },
        max_omega = 5.5,
    }
    if overrides then
        for k, v in pairs(overrides) do
            p[k] = v
        end
    end
    return p
end

function M.rl_throttle_accel(speed_uu, throttle, boost, brake, params)
    local p = params or M.default_params()
    local v = speed_uu or 0.0
    local av = math.abs(v)
    local thr = clamp(throttle or 0.0, -1.0, 1.0)
    local sign_v = (v > 1e-6) and 1.0 or ((v < -1e-6) and -1.0 or 0.0)

    local accel = 0.0
    if brake or (thr ~= 0.0 and sign_v ~= 0.0 and (thr * sign_v < 0.0)) then
        if sign_v ~= 0.0 then
            accel = -p.brake_decel * sign_v
        else
            accel = thr * p.throttle_accel_0
        end
    elseif math.abs(thr) < 1e-6 and not boost then
        accel = -p.coast_decel * sign_v
    else
        local drive_dir = (boost and math.abs(thr) < 1e-6) and 1.0 or ((thr >= 0.0) and 1.0 or -1.0)
        local mag = boost and 1.0 or math.abs(thr)
        local curve_a = 0.0
        if av <= p.throttle_knee_speed_uu then
            local t = (p.throttle_knee_speed_uu > 0.0) and (av / p.throttle_knee_speed_uu) or 0.0
            curve_a = p.throttle_accel_0 + t * (p.throttle_accel_knee - p.throttle_accel_0)
        elseif av < p.throttle_top_speed_uu then
            local span = p.throttle_top_speed_uu - p.throttle_knee_speed_uu
            local t = (span > 0.0) and ((av - p.throttle_knee_speed_uu) / span) or 1.0
            curve_a = p.throttle_accel_knee * (1.0 - t)
        end
        accel = drive_dir * mag * curve_a
    end

    if boost and v < p.max_speed_uu then
        accel = accel + p.boost_accel
    end
    return accel
end

function M.exact_linear_damped_step(w0, drive_accel, damping_rate, dt_s)
    if dt_s <= 0.0 then return w0 end
    local d = math.max(0.0, damping_rate)
    if d <= 1e-12 then return w0 + drive_accel * dt_s end
    local decay = math.exp(-d * dt_s)
    return w0 * decay + (drive_accel / d) * (1.0 - decay)
end

function M.clamp_spherical_omega(wx, wy, wz, max_omega)
    local lim = math.max(0.0, max_omega)
    local norm = math.sqrt(wx * wx + wy * wy + wz * wz)
    if norm <= lim or norm <= 0.0 then
        return wx, wy, wz
    end
    local s = lim / norm
    return wx * s, wy * s, wz * s
end

function M.step_rl_air_control(state, input, params, dt)
    local p = params or M.default_params()
    local tr, tp, ty = p.air_torque[1], p.air_torque[2], p.air_torque[3]
    local dr, dp, dy = p.air_damping[1], p.air_damping[2], p.air_damping[3]
    local lim = p.max_omega or 5.5

    local u_roll = clamp(input.roll or 0.0, -1.0, 1.0)
    local u_pitch = clamp(input.pitch or 0.0, -1.0, 1.0)
    local u_steer = clamp(input.steer or 0.0, -1.0, 1.0)

    local eff_dp = dp * (1.0 - math.min(1.0, math.abs(u_pitch)))
    local eff_dy = dy * (1.0 - math.min(1.0, math.abs(u_steer)))

    local wx = M.exact_linear_damped_step(state.wx or 0.0, tr * u_roll, dr, dt)
    local wy = M.exact_linear_damped_step(state.wy or 0.0, tp * u_pitch, eff_dp, dt)
    local wz = M.exact_linear_damped_step(state.wz or 0.0, ty * u_steer, eff_dy, dt)

    wx, wy, wz = M.clamp_spherical_omega(wx, wy, wz, lim)
    local norm = math.sqrt(wx * wx + wy * wy + wz * wz)
    return { wx = wx, wy = wy, wz = wz, omega_norm = norm, effective_air_damp_pitch = eff_dp, effective_air_damp_yaw = eff_dy }
end

local Engine = {}
Engine.__index = Engine

function Engine.new(params)
    local self = setmetatable({}, Engine)
    self.params = params or M.default_params()
    self:reset(self.params.boost_start_amount)
    return self
end

function Engine:reset(boost_amount)
    local p = self.params
    local b = (boost_amount == nil) and p.boost_start_amount or boost_amount
    self._prev_jump = false
    self._prev_dodge = false
    self._air_timer_s = 0.0
    self._dodge_pitch_sign = 0.0
    self._dodge_roll_sign = 0.0
    self._dodge_remaining_s = 0.0
    self._boost_wasted = 0.0
    self.state = {
        speed_uu = 0.0,
        throttle_accel = 0.0,
        boost_amount = clamp(b, 0.0, p.boost_max_amount),
        boost_active = false,
        boost_wasted_at_supersonic = 0.0,
        wx = 0.0,
        wy = 0.0,
        wz = 0.0,
        omega_norm = 0.0,
        pitch_angle_rad = 0.0,
        pos_z_uu = 0.0,
        vel_z_uu = 0.0,
        grounded = true,
        jumps_used = 0,
        jump_hold_s = 0.0,
        dodge_active = false,
        dodge_remaining_s = 0.0,
        dodge_impulse_uu = 0.0,
        flip_cancel_active = false,
        effective_air_damp_pitch = 0.0,
        effective_air_damp_yaw = 0.0,
    }
end

function Engine:refill_boost(amount)
    local target = (amount == nil) and self.params.boost_max_amount or amount
    self.state.boost_amount = clamp(target, 0.0, self.params.boost_max_amount)
end

function Engine:step(input, dt_s)
    local dt = clamp(dt_s or (1.0 / 240.0), 1e-6, 0.25)
    local p = self.params
    local st = self.state

    local u_steer = clamp(input.steer or 0.0, -1.0, 1.0)
    local u_pitch = clamp(input.pitch or 0.0, -1.0, 1.0)
    local u_roll = clamp(input.roll or 0.0, -1.0, 1.0)
    local throttle = (input.throttle == nil) and 1.0 or input.throttle
    local boost = input.boost and true or false
    local brake = input.brake and true or false
    local jump = input.jump and true or false
    local dodge = input.dodge and true or false
    local airborne = input.airborne and true or false
    local integrate_speed = input.integrate_speed and true or false

    -- Boost economy with 1e-6 float-dust cutoff
    local boost_amount = st.boost_amount
    local boost_active = false
    local consumed = 0.0
    if boost and (p.infinite_boost or boost_amount > 1e-6) then
        boost_active = true
        local burn = p.boost_burn_rate_per_s * dt
        if p.infinite_boost then
            consumed = burn
        else
            consumed = math.min(boost_amount, burn)
            boost_amount = math.max(0.0, boost_amount - consumed)
            if boost_amount < 1e-6 then
                boost_amount = 0.0
            end
        end
    end

    local cur_speed = integrate_speed and st.speed_uu or clamp(input.speed_uu or 0.0, 0.0, p.max_speed_uu)
    if boost_active and cur_speed >= p.supersonic_waste_uu then
        self._boost_wasted = self._boost_wasted + consumed
    end

    local accel = M.rl_throttle_accel(cur_speed, throttle, boost_active, brake, p)

    -- Jump / Fast-Aerial / Dodge / Flip-Cancel kinematics
    local jump_rising = jump and not self._prev_jump
    local dodge_rising = dodge and not self._prev_dodge
    self._prev_jump = jump
    self._prev_dodge = dodge

    local pos_z = st.pos_z_uu
    local vel_z = st.vel_z_uu
    local grounded = st.grounded
    local jumps_used = st.jumps_used
    local jump_hold_s = st.jump_hold_s
    local pitch_angle = st.pitch_angle_rad
    local dodge_impulse_uu = 0.0

    if airborne and grounded and pos_z <= 0.0 and not jump_rising then
        grounded = false
    end

    if grounded and jump_rising then
        grounded = false
        vel_z = vel_z + p.jump_impulse_z
        jumps_used = 1
        jump_hold_s = 0.0
        self._air_timer_s = 0.0
    elseif not grounded then
        self._air_timer_s = self._air_timer_s + dt
        if jump and jumps_used == 1 and jump_hold_s < p.jump_hold_max_s then
            local hold_dt = math.min(dt, p.jump_hold_max_s - jump_hold_s)
            vel_z = vel_z + p.jump_hold_accel_z * hold_dt
            jump_hold_s = jump_hold_s + hold_dt
        end

        local stick_mag = math.sqrt(u_steer * u_steer + u_pitch * u_pitch)
        local want_air_action = (jump_rising and jumps_used < 2 and self._air_timer_s <= p.dodge_window_s)
            or (dodge_rising and self._dodge_remaining_s <= 0.0)
        if want_air_action then
            if dodge_rising or stick_mag >= p.dodge_stick_threshold then
                self._dodge_remaining_s = p.dodge_torque_s
                self._dodge_pitch_sign = (u_pitch > 0.1) and 1.0 or ((u_pitch < -0.1) and -1.0 or 0.0)
                self._dodge_roll_sign = (u_steer > 0.1) and 1.0 or ((u_steer < -0.1) and -1.0 or 0.0)
                if self._dodge_pitch_sign == 0.0 and self._dodge_roll_sign == 0.0 then
                    self._dodge_pitch_sign = 1.0
                end
                local speed_factor = math.max(0.0, 1.0 - (cur_speed / p.max_speed_uu))
                dodge_impulse_uu = p.dodge_impulse * (0.35 + 0.65 * speed_factor)
                vel_z = math.max(vel_z, 0.0)
                jumps_used = 2
            else
                vel_z = vel_z + p.second_jump_impulse_z
                jumps_used = 2
            end
        end
    end

    local tr, tp, ty = p.air_torque[1], p.air_torque[2], p.air_torque[3]
    local dr, dp, dy = p.air_damping[1], p.air_damping[2], p.air_damping[3]
    local eff_dp = dp * (1.0 - math.min(1.0, math.abs(u_pitch)))
    local eff_dy = dy * (1.0 - math.min(1.0, math.abs(u_steer)))

    local drive_r = tr * u_roll
    local drive_p = tp * u_pitch
    local drive_y = ty * u_steer

    local dodge_active = self._dodge_remaining_s > 0.0
    if dodge_active then
        drive_r = drive_r + p.dodge_roll_torque * self._dodge_roll_sign
        drive_p = drive_p + p.dodge_pitch_torque * self._dodge_pitch_sign
        self._dodge_remaining_s = math.max(0.0, self._dodge_remaining_s - dt)
    end

    local wx = M.exact_linear_damped_step(st.wx, drive_r, dr, dt)
    local wy = M.exact_linear_damped_step(st.wy, drive_p, eff_dp, dt)
    local wz = M.exact_linear_damped_step(st.wz, drive_y, eff_dy, dt)

    local flip_cancel_active = false
    if dodge_active and self._dodge_pitch_sign ~= 0.0 and (u_pitch * self._dodge_pitch_sign) < 0.0 and math.abs(u_pitch) >= p.flip_cancel_threshold then
        flip_cancel_active = true
        wy = 0.0
    end

    wx, wy, wz = M.clamp_spherical_omega(wx, wy, wz, p.max_omega)
    local omega_norm = math.sqrt(wx * wx + wy * wy + wz * wz)

    if not grounded then
        pitch_angle = clamp(pitch_angle + wy * dt, -0.5 * math.pi, 0.5 * math.pi)
        local az = p.gravity_z + (boost_active and (p.boost_accel * math.sin(pitch_angle)) or 0.0)
        vel_z = vel_z + az * dt
        pos_z = pos_z + vel_z * dt
        if pos_z <= 0.0 and not airborne then
            pos_z = 0.0
            vel_z = 0.0
            grounded = true
            jumps_used = 0
            jump_hold_s = 0.0
            pitch_angle = 0.0
            self._air_timer_s = 0.0
            self._dodge_remaining_s = 0.0
            self._dodge_pitch_sign = 0.0
            self._dodge_roll_sign = 0.0
        elseif pos_z < 0.0 then
            pos_z = 0.0
            vel_z = math.max(0.0, vel_z)
        end
    else
        pos_z = 0.0
        vel_z = 0.0
        pitch_angle = 0.0
    end

    local next_speed = cur_speed
    if integrate_speed then
        local horiz_accel = accel
        if not grounded then
            horiz_accel = boost_active and (p.boost_accel * math.cos(pitch_angle)) or 0.0
        end
        next_speed = clamp(cur_speed + horiz_accel * dt + dodge_impulse_uu, 0.0, p.max_speed_uu)
        if grounded and math.abs(throttle) < 1e-6 and not boost_active and next_speed < 4.0 then
            next_speed = 0.0
        end
    end

    self.state = {
        speed_uu = next_speed,
        throttle_accel = accel,
        boost_amount = boost_amount,
        boost_active = boost_active,
        boost_wasted_at_supersonic = self._boost_wasted,
        wx = wx,
        wy = wy,
        wz = wz,
        omega_norm = omega_norm,
        pitch_angle_rad = pitch_angle,
        pos_z_uu = pos_z,
        vel_z_uu = vel_z,
        grounded = grounded,
        jumps_used = jumps_used,
        jump_hold_s = jump_hold_s,
        dodge_active = self._dodge_remaining_s > 0.0,
        dodge_remaining_s = self._dodge_remaining_s,
        dodge_impulse_uu = dodge_impulse_uu,
        flip_cancel_active = flip_cancel_active,
        effective_air_damp_pitch = eff_dp,
        effective_air_damp_yaw = eff_dy,
    }
    return self.state
end

M.RLPhysicsEngine = Engine
return M
