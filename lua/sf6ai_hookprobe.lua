-- sf6ai_hookprobe.lua —— 找"每个逻辑帧恰好调用一次"的游戏函数
--
-- 背景：re.on_frame 是渲染帧。回放 2x / 4x 时每个渲染帧跑 2 / 4 个逻辑帧，
-- 用 on_frame 记录会漏帧。所以要把记录器挂到某个每逻辑帧调用一次的函数上。
--
-- 做法：给下面的候选函数都装上钩子，只计数、不改任何东西。
-- F8 开始 / 停止。每个渲染帧写一行：这一帧里每个候选被调用了几次（_calls），
-- 以及调用结束时看到的 stage_timer 变了几次（_ticks）。
-- 理想的挂载点：1x 时 calls=1 ticks=1，4x 时 calls=4 ticks=4，暂停时 ticks=0。
--
-- 输出：<游戏目录>/reframework/data/sf6ai/hook_<时间戳>.csv 和 .meta.json

local OUT_DIR = "sf6ai/"
local VK_F8 = 0x77

-- 候选函数，名字来自 2026-12-12 探测到的方法表
local CANDIDATES = {
    { "app.BattleFlow", "Update" },
    { "app.BattleFlow", "PreUpdateFrame" },
    { "app.BattleFlow", "UpdateFrameBegin" },
    { "app.BattleFlow", "UpdateFrameMain" },
    { "app.BattleFlow", "UpdateFrameEnd" },
    { "app.BattleFlow", "PostUpdateFrame" },
    { "app.FBattleInput", "Update" },
    { "app.FBattleInput", "updateBattleInput" },
    { "app.BattleMove", "Update" },
    { "app.BattleRollback", "Update" },
}

local gBattle = sdk.find_type_definition("gBattle")
local game_field = gBattle:get_field("Game")
local function stage_timer()
    return game_field:get_data(nil):get_field("stage_timer")
end

local hooks, missing = {}, {}
for _, c in ipairs(CANDIDATES) do
    local label = c[1]:gsub("^app%.", "") .. "." .. c[2]
    local ok, err = pcall(function()
        local method = sdk.find_type_definition(c[1]):get_method(c[2])
        if not method then error("method not found") end
        local h = { label = label, calls = 0, ticks = 0, last = nil }
        sdk.hook(method,
            function(args) end,
            function(retval)
                h.calls = h.calls + 1
                local ok2, t = pcall(stage_timer)
                if ok2 and t ~= h.last then
                    h.ticks = h.ticks + 1
                    h.last = t
                end
                return retval
            end)
        hooks[#hooks + 1] = h
    end)
    if not ok then missing[#missing + 1] = label .. ": " .. tostring(err) end
end

local rec = nil
local status = "press F8 to start hook probe (" .. #hooks .. " hooks, " .. #missing .. " missing)"
local status_until = os.clock() + 10
local prev_down = false

local function start()
    local base = OUT_DIR .. "hook_" .. os.time()
    local names = { "n", "t_ms", "stage_timer" }
    for _, h in ipairs(hooks) do
        names[#names + 1] = h.label .. "_calls"
        names[#names + 1] = h.label .. "_ticks"
        h.calls, h.ticks = 0, 0
    end
    rec = { base = base, rows = 0, t0 = os.clock(), lines = { table.concat(names, ",") } }
    json.dump_file(base .. ".meta.json", { hooks = names, missing = missing, finished = false })
end

local function stop()
    local f = io.open(rec.base .. ".csv", "w")
    f:write(table.concat(rec.lines, "\n"), "\n")
    f:close()
    json.dump_file(rec.base .. ".meta.json", { missing = missing, rows = rec.rows, finished = true })
    status = "saved " .. rec.rows .. " rows -> " .. rec.base .. ".csv"
    status_until = os.clock() + 8
    rec = nil
end

re.on_frame(function()
    local down = reframework:is_key_down(VK_F8)
    if down and not prev_down then
        if rec then stop() else start() end
    end
    prev_down = down

    if rec then
        local ok, t = pcall(stage_timer)
        local cells = { tostring(rec.rows), string.format("%.1f", (os.clock() - rec.t0) * 1000), ok and tostring(t) or "" }
        for _, h in ipairs(hooks) do
            cells[#cells + 1] = tostring(h.calls)
            cells[#cells + 1] = tostring(h.ticks)
            h.calls, h.ticks = 0, 0
        end
        rec.rows = rec.rows + 1
        rec.lines[rec.rows + 1] = table.concat(cells, ",")
        draw.text("[sf6ai] HOOK PROBE " .. rec.rows, 20, 50, 0xFF00FF00)
    elseif os.clock() < status_until then
        draw.text("[sf6ai] " .. status, 20, 50, 0xFF00FFFF)
    end
end)

re.on_script_reset(function()
    if rec then stop() end
end)
