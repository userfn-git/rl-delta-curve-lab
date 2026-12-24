-- Pure portable Lua 5.1 / LuaJIT / 5.4 Rocket League mistake analyzer and flat JSON parser.
-- Zero FFI, zero OS hooks, zero keylogging: analyzes ONLY scoped RL telemetry metrics.

local M = {}

local function num(v, fallback)
    local n = tonumber(v)
    if n == nil then return fallback end
    return n
end

local function bool(v)
    return v == true
end

function M.parse_flat_json(line)
    if type(line) ~= "string" then return nil end
    local obj = {}
    for key, raw_str in line:gmatch('"([A-Za-z0-9_]+)"%s*:%s*"([^"]*)"') do
        obj[key] = raw_str
    end
    for key, raw_num in line:gmatch('"([A-Za-z0-9_]+)"%s*:%s*(-?%d+%.?%d*[eE]?[+-]?%d*)') do
        local n = tonumber(raw_num)
        if n ~= nil then obj[key] = n end
    end
    for key, raw_bool in line:gmatch('"([A-Za-z0-9_]+)"%s*:%s*(true)') do
        obj[key] = true
    end
    for key, raw_bool in line:gmatch('"([A-Za-z0-9_]+)"%s*:%s*(false)') do
        obj[key] = false
    end
    return obj
end

function M.new_analyzer(opts)
    local cfg = opts or {}
    local target_hz = num(cfg.target_hz, 240)
    if target_hz < 10 then target_hz = 10 end
    local jitter_thresh = math.max(6.0, 1.8 * (1000.0 / target_hz))

    local self = {
        target_hz = target_hz,
        jitter_thresh = jitter_thresh,
        ticks = 0,
        dt_sum = 0.0,
        dt_max = 0.0,
        boost_wasted_max = 0.0,
        total_mistakes = 0,
        good_events = 0,
        cone_hits = 0,
        cone_misses = 0,
        counts = {
            SUPERSONIC_BOOST_WASTE = 0,
            FRICTION_BLEED = 0,
            SPEEDFLIP_CONE_MISS = 0,
            SPEEDFLIP_CONE_HIT = 0,
            FLIP_CANCEL_OK = 0,
            JITTER_SPIKE = 0,
            OMEGA_SATURATION = 0,
        },
        prev_jump = false,
        prev_dodge = false,
        prev_boost = false,
        prev_flip_cancel = false,
        supersonic_boost_s = 0.0,
        elapsed_s = 0.0,
        last_emit_s = {},
    }

    local function cooldown_ok(code, cooldown_s)
        local prev = self.last_emit_s[code]
        if prev ~= nil and (self.elapsed_s - prev) < cooldown_s then
            return false
        end
        self.last_emit_s[code] = self.elapsed_s
        return true
    end

    local function push_event(list, level, code, message, fix)
        list[#list + 1] = {
            level = level,
            code = code,
            message = message,
            fix = fix or "",
        }
        if self.counts[code] ~= nil then
            self.counts[code] = self.counts[code] + 1
        end
        if level == "MISTAKE" then
            self.total_mistakes = self.total_mistakes + 1
        elseif level == "GOOD" then
            self.good_events = self.good_events + 1
        end
    end

    function self:step(sample)
        local events = {}
        local dt_ms = num(sample.dt_ms, 4.1667)
        local dt_s = dt_ms / 1000.0
        if dt_s < 0.0 then dt_s = 0.0 end
        if dt_s > 0.25 then dt_s = 0.25 end

        self.ticks = self.ticks + 1
        self.elapsed_s = self.elapsed_s + dt_s
        self.dt_sum = self.dt_sum + dt_ms
        if dt_ms > self.dt_max then self.dt_max = dt_ms end

        local speed = num(sample.speed_uu, 0.0)
        local raw_steer = num(sample.raw_steer, num(sample.steer, 0.0))
        local smooth_steer = num(sample.smooth_steer, raw_steer)
        local smooth_pitch = num(sample.smooth_pitch, num(sample.pitch, 0.0))
        local boost_amt = num(sample.rl_boost_amount, num(sample.boost_amt, 100.0))
        local boost_wasted = num(sample.rl_boost_wasted, num(sample.boost_wasted, 0.0))
        if boost_wasted > self.boost_wasted_max then self.boost_wasted_max = boost_wasted end

        local boost_on = bool(sample.boost) or bool(sample.rl_boost_active)
        local jump_on = bool(sample.jump)
        local dodge_on = bool(sample.dodge) or bool(sample.rl_dodge_active)
        local flip_cancel = bool(sample.rl_flip_cancel) or bool(sample.flip_cancel)
        local bleed = bool(sample.friction_bleed)
        local in_cone = bool(sample.speedflip_in_cone) or bool(sample.in_cone)
        local cone_deg = num(sample.speedflip_angle_deg, num(sample.cone_deg, 0.0))
        local omega_norm = num(sample.rl_omega_norm, num(sample.omega_norm, 0.0))
        local mag = math.sqrt(smooth_steer * smooth_steer + smooth_pitch * smooth_pitch)

        if jump_on and not self.prev_jump then
            push_event(events, "ACTION", "RL_JUMP", string.format("JUMP v=%.0f boost=%.0f%%", speed, boost_amt), "")
        end

        if boost_on and not self.prev_boost then
            push_event(events, "ACTION", "RL_BOOST", string.format("BOOST ON v=%.0f tank=%.0f%%", speed, boost_amt), "")
        end

        if dodge_on and not self.prev_dodge then
            push_event(events, "ACTION", "RL_DODGE", string.format("DODGE angle=%.1f deg mag=%.2f", cone_deg, mag), "")
            if mag >= 0.35 then
                if in_cone then
                    self.cone_hits = self.cone_hits + 1
                    push_event(events, "GOOD", "SPEEDFLIP_CONE_HIT", string.format("Speedflip cone HIT (%.1f deg)", cone_deg), "Target 30..42 deg locked")
                elseif math.abs(smooth_pitch) > 0.25 and math.abs(smooth_steer) > 0.10 then
                    self.cone_misses = self.cone_misses + 1
                    push_event(events, "MISTAKE", "SPEEDFLIP_CONE_MISS", string.format("Speedflip cone MISS (%.1f deg)", cone_deg), "Aim diagonal 30..42 deg from forward")
                end
            end
        end

        if flip_cancel and not self.prev_flip_cancel then
            push_event(events, "GOOD", "FLIP_CANCEL_OK", "Flip-cancel locked (wy=0.00)", "Clean cancel")
        end

        if speed >= 2200.0 and boost_on and boost_amt > 0.000001 then
            self.supersonic_boost_s = self.supersonic_boost_s + dt_s
            if self.supersonic_boost_s >= 0.15 and cooldown_ok("SUPERSONIC_BOOST_WASTE", 0.6) then
                push_event(events, "MISTAKE", "SUPERSONIC_BOOST_WASTE", string.format("Boost held at supersonic (v=%.0f, wasted=%.1f)", speed, boost_wasted), "Release Boost at >=2200 uu/s")
            end
        else
            self.supersonic_boost_s = 0.0
        end

        if bleed and cooldown_ok("FRICTION_BLEED", 0.6) then
            push_event(events, "MISTAKE", "FRICTION_BLEED", string.format("Friction bleed (v=%.0f, |steer|=%.0f%%)", speed, math.abs(raw_steer) * 100.0), "Ease steer or tap powerslide")
        end

        if dt_ms > self.jitter_thresh and cooldown_ok("JITTER_SPIKE", 0.6) then
            push_event(events, "WARN", "JITTER_SPIKE", string.format("Jitter spike (dt=%.2f ms > %.2f ms)", dt_ms, self.jitter_thresh), "Check CPU load or lower Hz")
        end

        if omega_norm >= 5.48 and cooldown_ok("OMEGA_SATURATION", 1.5) then
            push_event(events, "WARN", "OMEGA_SATURATION", string.format("Omega cap reached (%.2f/5.50 rad/s)", omega_norm), "Air torque saturated")
        end

        self.prev_jump = jump_on
        self.prev_dodge = dodge_on
        self.prev_boost = boost_on
        self.prev_flip_cancel = flip_cancel
        return events
    end

    function self:summary()
        local avg_dt = 0.0
        if self.ticks > 0 then avg_dt = self.dt_sum / self.ticks end
        local attempts = self.cone_hits + self.cone_misses
        local cone_pct = 0.0
        if attempts > 0 then cone_pct = (self.cone_hits * 100.0) / attempts end
        return {
            ticks = self.ticks,
            dt_avg_ms = avg_dt,
            dt_max_ms = self.dt_max,
            boost_wasted_max = self.boost_wasted_max,
            total_mistakes = self.total_mistakes,
            good_events = self.good_events,
            cone_hits = self.cone_hits,
            cone_misses = self.cone_misses,
            cone_hit_rate_pct = cone_pct,
            counts = self.counts,
        }
    end

    return self
end

function M.analyze_jsonl_file(path, opts)
    local fh, err = io.open(path, "r")
    if not fh then
        return nil, err
    end
    local analyzer = M.new_analyzer(opts)
    for line in fh:lines() do
        if #line > 2 then
            local obj = M.parse_flat_json(line)
            if obj ~= nil then
                analyzer:step(obj)
            end
        end
    end
    fh:close()
    return analyzer:summary(), nil
end

return M
