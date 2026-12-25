-- Standalone LuaJIT / Lua 5.4 Mistake & Scoped RL Action Console (v2.2.1).
-- Zero PowerShell, zero FFI, zero OS hooks, zero arbitrary keystroke logging.
-- Usage:
--   luajit lua/rl_console_monitor.lua --live [telemetry_jsonl]
--   luajit lua/rl_console_monitor.lua --analyze [path_to_jsonl_or_lua]
--   luajit lua/rl_console_monitor.lua --self-test

local function script_dir()
    local info = debug.getinfo(1, "S")
    local src = (info and info.source) or ""
    if src:sub(1, 1) == "@" then
        return src:sub(2):match("^(.*[/\\])") or "./"
    end
    return "./"
end

local DIR = script_dir()
local ROOT = DIR .. "../"
local diag = assert(loadfile(DIR .. "rl_diagnostics.lua"))()
local bridge = assert(loadfile(DIR .. "newton_curve_bridge.lua"))()

local C_RESET = "\27[0m"
local C_RED = "\27[1;31m"
local C_AMBER = "\27[1;33m"
local C_GREEN = "\27[1;32m"
local C_CYAN = "\27[1;36m"
local C_VIOLET = "\27[1;35m"
local C_DIM = "\27[0;37m"

local function color_for(level)
    if level == "MISTAKE" then return C_RED end
    if level == "WARN" then return C_AMBER end
    if level == "GOOD" then return C_GREEN end
    if level == "ACTION" then return C_CYAN end
    return C_VIOLET
end

local function brief_pause(seconds)
    local target = os.clock() + seconds
    while os.clock() < target do
        -- lightweight portable wait without OS FFI or shell spawn
    end
end

local function print_banner(mode_label)
    print(C_CYAN .. "=== RL Delta-Curve Lab v" .. bridge.VERSION .. " | LuaJIT Console (" .. mode_label .. ") ===" .. C_RESET)
    print(C_DIM .. "Passive read-only telemetry monitor (scoped RL actions only, zero hooks)." .. C_RESET)
end

local function print_summary(sum, label)
    print("")
    print(C_CYAN .. "--- Summary: " .. label .. " ---" .. C_RESET)
    print(string.format("Ticks: %d | dt avg: %.3f ms | dt max: %.3f ms", sum.ticks, sum.dt_avg_ms, sum.dt_max_ms))
    print(string.format("Mistakes: %d | Good: %d | Boost wasted peak: %.2f", sum.total_mistakes, sum.good_events, sum.boost_wasted_max))
    print(string.format("Speedflip Cone: %d hits / %d misses (%.1f%%)", sum.cone_hits, sum.cone_misses, sum.cone_hit_rate_pct))
    print(C_AMBER .. "Breakdown:" .. C_RESET)
    for k, v in pairs(sum.counts) do
        if v > 0 then
            print(string.format("  %-24s : %d", k, v))
        end
    end
    print(C_GREEN .. "Tuning tips:" .. C_RESET)
    if sum.counts.SUPERSONIC_BOOST_WASTE > 0 then
        print("  - Release Boost once speed >= 2200 uu/s to save boost tank.")
    end
    if sum.counts.FRICTION_BLEED > 0 then
        print("  - Ease steer or tap powerslide above 2200 uu/s to avoid friction bleed.")
    end
    if sum.counts.SPEEDFLIP_CONE_MISS > 0 then
        print("  - Aim diagonal flip stick between 30 and 42 degrees from forward.")
    end
    if sum.counts.JITTER_SPIKE > 0 then
        print("  - Reduce background CPU spikes or lower engine Hz.")
    end
    if sum.total_mistakes == 0 then
        print("  - Clean session: zero execution mistakes detected.")
    end
end

local function run_self_test()
    local a = diag.new_analyzer({ target_hz = 240 })
    -- 1. Supersonic boost waste (>= 0.15s held at 2300 uu/s)
    for _ = 1, 20 do
        a:step({ dt_ms = 10.0, speed_uu = 2300.0, boost = true, rl_boost_amount = 80.0, rl_boost_wasted = 6.0 })
    end
    -- 2. Friction bleed
    a:step({ dt_ms = 4.0, speed_uu = 2280.0, raw_steer = 0.95, friction_bleed = true })
    -- 3. Speedflip cone miss (15 deg diagonal outside 30..42 deg cone)
    a:step({ dt_ms = 4.0, speed_uu = 1500.0, smooth_steer = 0.25, smooth_pitch = 0.95, dodge = true, speedflip_in_cone = false, speedflip_angle_deg = 15.0 })
    -- 4. Flip cancel OK
    a:step({ dt_ms = 4.0, speed_uu = 1600.0, rl_flip_cancel = true })

    local s = a:summary()
    if s.counts.SUPERSONIC_BOOST_WASTE < 1 then error("FAIL: SUPERSONIC_BOOST_WASTE missing") end
    if s.counts.FRICTION_BLEED < 1 then error("FAIL: FRICTION_BLEED missing") end
    if s.counts.SPEEDFLIP_CONE_MISS < 1 then error("FAIL: SPEEDFLIP_CONE_MISS missing") end
    if s.counts.FLIP_CANCEL_OK < 1 then error("FAIL: FLIP_CANCEL_OK missing") end
    print("LUA_CONSOLE_SELF_TEST_OK")
    print(string.format("MISTAKES=%d GOOD=%d", s.total_mistakes, s.good_events))
end

local function run_analyze(target_path)
    print_banner("ANALYZE")
    local chosen = target_path
    if not chosen or chosen == "" then
        local lua_export = ROOT .. "exports/latest_session_luajit.lua"
        local loader = loadfile(lua_export)
        if loader then
            local ok, tbl = pcall(loader)
            if ok and type(tbl) == "table" then
                print(C_VIOLET .. "Loaded export: " .. lua_export .. " (session " .. tostring(tbl.session_id) .. ")" .. C_RESET)
                print(string.format("Recorded ticks: %d | Mistakes: %d | Cone: %d/%d", tbl.ticks or 0, tbl.mistakes or 0, tbl.cone_hits or 0, tbl.cone_misses or 0))
                if tbl.jsonl_path and tbl.jsonl_path ~= "" then
                    chosen = tbl.jsonl_path
                end
            end
        end
    end
    if not chosen or chosen == "" then
        chosen = ROOT .. "logs/delta_telemetry.jsonl"
    end
    if chosen:sub(-4) == ".lua" then
        local chunk, err = loadfile(chosen)
        if not chunk then
            print(C_RED .. "Failed to load Lua report: " .. tostring(err) .. C_RESET)
            os.exit(1)
        end
        local tbl = chunk()
        print(string.format("Session %s | ticks=%d mistakes=%d cone=%d/%d", tostring(tbl.session_id), tbl.ticks or 0, tbl.mistakes or 0, tbl.cone_hits or 0, tbl.cone_misses or 0))
        if type(tbl.recent_events) == "table" then
            for _, ev in ipairs(tbl.recent_events) do
                print(color_for(ev.level) .. string.format("[%s] %-7s %s - %s", ev.ts or "--", ev.level or "", ev.code or "", ev.message or "") .. C_RESET)
            end
        end
        return
    end
    local sum, err = diag.analyze_jsonl_file(chosen, { target_hz = 240 })
    if not sum then
        print(C_AMBER .. "No telemetry file yet at " .. tostring(chosen) .. " (" .. tostring(err) .. ")" .. C_RESET)
        return
    end
    print_summary(sum, chosen)
end

local function run_live(jsonl_path)
    local path = (jsonl_path and jsonl_path ~= "") and jsonl_path or (ROOT .. "logs/delta_telemetry.jsonl")
    print_banner("LIVE TAIL")
    print(C_DIM .. "Tailing: " .. path .. "  (Ctrl+C to stop)" .. C_RESET)
    local analyzer = diag.new_analyzer({ target_hz = 240 })
    local offset = 0
    local init_fh = io.open(path, "r")
    if init_fh then
        offset = init_fh:seek("end") or 0
        init_fh:close()
    end
    local last_status = os.clock()
    while true do
        local fh = io.open(path, "r")
        if fh then
            local end_pos = fh:seek("end") or 0
            if end_pos < offset then
                offset = 0
                print(C_VIOLET .. "[SYS] Telemetry log rotated -> reset offset" .. C_RESET)
            end
            if end_pos > offset then
                fh:seek("set", offset)
                for line in fh:lines() do
                    local obj = diag.parse_flat_json(line)
                    if obj ~= nil then
                        local evs = analyzer:step(obj)
                        for _, ev in ipairs(evs) do
                            local suffix = ""
                            if ev.fix and ev.fix ~= "" then
                                suffix = " -> FIX: " .. ev.fix
                            end
                            print(color_for(ev.level) .. string.format("[%s] %-7s %-22s %s%s", os.date("%H:%M:%S"), ev.level, ev.code, ev.message, suffix) .. C_RESET)
                        end
                    end
                end
                offset = fh:seek() or end_pos
            end
            fh:close()
        end
        local now = os.clock()
        if (now - last_status) >= 5.0 then
            last_status = now
            local s = analyzer:summary()
            print(C_DIM .. string.format("[STATUS] ticks=%d | mistakes=%d | boost_wasted=%.1f | cone=%d/%d | dt_max=%.2fms", s.ticks, s.total_mistakes, s.boost_wasted_max, s.cone_hits, s.cone_misses, s.dt_max_ms) .. C_RESET)
        end
        if io.stdout then io.stdout:flush() end
        brief_pause(0.08)
    end
end

local cmd = (arg and arg[1]) or "--live"
if cmd == "--self-test" then
    run_self_test()
elseif cmd == "--analyze" then
    run_analyze(arg and arg[2])
else
    run_live(arg and arg[2])
end
