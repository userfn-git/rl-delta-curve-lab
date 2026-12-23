-- Pure portable Lua 5.1 / LuaJIT / 5.4 strictly read-only TAInput.ini parser.
-- Never writes to Rocket League config files. Zero FFI, zero OS hooks.

local M = {}

local function trim(s)
    return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

local function strip_quotes(s)
    local t = trim(s)
    return (t:gsub('^"', ""):gsub('"$', ""))
end

local function parse_bool(raw)
    local low = strip_quotes(raw):lower()
    if low == "true" or low == "1" or low == "yes" then return true end
    if low == "false" or low == "0" or low == "no" then return false end
    return nil
end

local function record_binding(target, action, key)
    local list = target[action]
    if not list then
        list = {}
        target[action] = list
    end
    for i = 1, #list do
        if list[i] == key then return end
    end
    list[#list + 1] = key
end

function M.parse_text(text, source_path)
    local prof = {
        source_path = source_path or "",
        exists = true,
        gamepad_deadzone = nil,
        dodge_deadzone = nil,
        steering_sensitivity = nil,
        aerial_sensitivity = nil,
        keyboard_input_accel_s = nil,
        keyboard_aerial_safety = nil,
        axis_deadzones = {},
        axis_speeds = {},
        pc_bindings = {},
        gamepad_bindings = {},
    }

    local section = ""
    for raw_line in (text .. "\n"):gmatch("([^\r\n]*)\r?\n") do
        local line = trim(raw_line)
        if line ~= "" and not line:match("^[;#]") and not line:match("^//") then
            local sec = line:match("^%[(.-)%]$")
            if sec then
                section = trim(sec):lower()
            else
                local k, v = line:match("^([A-Za-z0-9_]+)%s*=%s*(.+)$")
                if k and v then
                    local low_k = k:lower()
                    if section == "tagame.playerinput_ta" or section == "engine.playerinput" or section == "" then
                        if low_k == "gamepaddeadzone" then
                            prof.gamepad_deadzone = tonumber(strip_quotes(v))
                        elseif low_k == "dodgeinputthreshold" or low_k == "gamepaddodgedeadzone" then
                            prof.dodge_deadzone = tonumber(strip_quotes(v))
                        elseif low_k == "steeringsensitivity" then
                            prof.steering_sensitivity = tonumber(strip_quotes(v))
                        elseif low_k == "aerialsensitivity" then
                            prof.aerial_sensitivity = tonumber(strip_quotes(v))
                        elseif low_k == "keyboardinputaccelerationtime" then
                            prof.keyboard_input_accel_s = tonumber(strip_quotes(v))
                        elseif low_k == "keyboardaerialsafety" then
                            local bv = parse_bool(v)
                            if bv ~= nil then prof.keyboard_aerial_safety = bv end
                        end
                    end
                    if low_k == "pcbindings" or low_k == "gamepadbindings" or low_k == "bindings" then
                        local act = v:match('Action%s*=%s*"([^"]+)"')
                        local key = v:match('Key%s*=%s*"([^"]+)"')
                        local dz = v:match("DeadZone%s*=%s*([-+]?[0-9]*%.?[0-9]+)")
                        local spd = v:match("Speed%s*=%s*([-+]?[0-9]*%.?[0-9]+)") or v:match("Scale%s*=%s*([-+]?[0-9]*%.?[0-9]+)")
                        local cmd = v:match('Command%s*=%s*"([^"]+)"')
                        if act and key then
                            if low_k == "pcbindings" then
                                record_binding(prof.pc_bindings, act, key)
                            elseif low_k == "gamepadbindings" then
                                record_binding(prof.gamepad_bindings, act, key)
                            elseif key:sub(1, 10) == "XboxTypeS_" then
                                record_binding(prof.gamepad_bindings, act, key)
                            else
                                record_binding(prof.pc_bindings, act, key)
                            end
                            if dz then prof.axis_deadzones[act] = tonumber(dz) end
                            if spd then prof.axis_speeds[act] = tonumber(spd) end
                        elseif cmd and dz then
                            prof.axis_deadzones[cmd] = tonumber(dz)
                        end
                    end
                end
            end
        end
    end
    return prof
end

function M.parse_file(path)
    local fh = io.open(path, "r")
    if not fh then
        return { source_path = path, exists = false, pc_bindings = {}, gamepad_bindings = {}, axis_deadzones = {}, axis_speeds = {} }
    end
    local text = fh:read("*a")
    fh:close()
    return M.parse_text(text, path)
end

function M.to_curve_patch(profile)
    local patch = {}
    if not profile or not profile.exists then return patch end
    if profile.gamepad_deadzone ~= nil then patch.deadzone = profile.gamepad_deadzone end
    if profile.dodge_deadzone ~= nil then patch.dodge_deadzone = profile.dodge_deadzone end
    if profile.steering_sensitivity ~= nil then patch.sensitivity = profile.steering_sensitivity end
    if profile.keyboard_input_accel_s ~= nil then patch.tau_ms = math.max(0.0, profile.keyboard_input_accel_s * 1000.0) end
    return patch
end

return M
