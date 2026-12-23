-- sf6ai_recorder.lua —— 逐帧记录器 v1
--
-- 每个逻辑帧写一行 CSV，所有数值都是游戏里的原始整数（定点数不换算）。
-- 只读：钩子只在游戏函数返回后读状态，不改参数、不改返回值、不写游戏状态。
--
-- 什么时候录：只要对局逻辑在跑就录（训练模式、本地对战、回放都算），不需要按键。
--   新的一场开始（RoundNo 为 0 且 fight_st 进入 0 或 1）时自动换一个新文件。
--   暂停时逻辑帧不跑，自然不产生行。回放 2x / 4x 时每个逻辑帧仍然各有一行。
-- 同一个 (RoundNo, stage_timer) 可能出现多次（回放里倒退时游戏会重算），以最后一次为准。
--
-- 外部控制（给 Python 用，不需要键盘）：
--   reframework/data/sf6ai/cmd.json    {"seq": 递增整数, "cmd": "cut" | "on" | "off"}
--   reframework/data/sf6ai/status.json 每秒更新一次的当前状态
-- F10：开 / 关录制。
--
-- 输出：reframework/data/sf6ai/rec_<时间戳>_<序号>.csv 和同名 .meta.json
--
-- 字段名来自 2026-12-12 的探测结果（Steam build 25071972）。游戏更新后如果读不到：
--   某一列坏了 -> meta.json 的 bad_columns；整帧读不到 -> status.json 的 last_error。
-- 修复时改下面的 HOOK 和三张表。

local OUT_DIR = "sf6ai/"
local SCHEMA_VERSION = 2   -- 2：加了 mComboCount / mComboDamage
local VK_F10 = 0x79
local FLUSH_EVERY = 1      -- 每行都落盘：Python 端的 bot 靠读这个文件拿实时状态（tools/live.py）
local CHARGE_SLOTS = 4     -- 本田有 4 个蓄力槽；其他角色可能不同
local SELFCHECK_FRAMES = 600

-- 每个逻辑帧恰好调用一次的函数（2026-12-13 用 sf6ai_hookprobe.lua 在 1x/2x/4x/暂停下验证）
local HOOK_TYPE, HOOK_METHOD = "app.BattleFlow", "UpdateFrameEnd"

-- { 列名, 来源对象, 字段路径 }
-- 全局来源：game = gBattle.Game，round = gBattle.Round，chronos = gBattle.Chronos
local GLOBAL_COLS = {
    { "stage_timer",   "game",    "stage_timer" },   -- 回合内的逻辑帧号，每回合从 0 开始
    { "fight_st",      "game",    "fight_st" },      -- 0/1 初始化 2 入场演出 3 开场 4 对打 5 KO 6 回合结束 7 整场结束
    { "RoundNo",       "round",   "RoundNo" },
    { "play_timer",    "round",   "play_timer" },
    { "play_timer_ms", "round",   "play_timer_ms" },
    { "system_stop",   "chronos", "system_stop" },
    { "slow_count",    "chronos", "slow_count" },
    { "world_timer",   "chronos", "world_timer" },
    { "WorldElapsed",  "chronos", "WorldElapsed" },
}

-- 每个玩家的来源：
--   p    = gBattle.Player.mcPlayer[i]
--   team = gBattle.Team.mcTeam[i]
--   inp  = gBattle.Input.StorageData.Info[i]
--   act  = p.mpActParam.ActionPart._Engine.mParam
local PLAYER_COLS = {
    { "vital_new",     "p",    "vital_new" },
    { "heal_new",      "p",    "heal_new" },
    { "focus_new",     "p",    "focus_new" },
    { "focus_wait",    "p",    "focus_wait" },
    { "mSuperGauge",   "team", "mSuperGauge" },
    { "mComboCount",   "team", "mComboCount" },    -- 这一方当前连击的段数（游戏自己的计数）
    { "mComboDamage",  "team", "mComboDamage" },   -- 这一方当前连击的累计伤害
    { "pos_x",         "p",    "pos.x.v" },
    { "pos_y",         "p",    "pos.y.v" },
    { "speed_x",       "p",    "speed.x.v" },
    { "speed_y",       "p",    "speed.y.v" },
    { "BitValue",      "p",    "BitValue" },
    { "pose_st",       "p",    "pose_st" },
    { "act_st",        "p",    "act_st" },
    { "mActionId",     "p",    "mActionId" },
    { "eng_id",        "act",  "id" },
    { "eng_frame",     "act",  "frame.v" },
    { "eng_frame_num", "act",  "frame_num.v" },
    { "eng_margin",    "act",  "margin_start_frame.v" },
    { "hit_stop",      "p",    "hit_stop" },
    { "damage_time",   "p",    "damage_time" },
    { "guard_time",    "p",    "guard_time" },
    { "muteki_time",   "p",    "muteki_time" },
    { "catch_muteki",  "p",    "catch_muteki" },
    { "combo_dm_air",  "p",    "combo_dm_air" },
    { "pl_input_new",  "p",    "pl_input_new" },   -- 角色最近一次处理的输入；被时停时会停住
    { "pl_sw_new",     "p",    "pl_sw_new" },      -- 同上，方向已按朝向归一化（4 前 8 后）
    { "InputNew",      "inp",  "_InputNew.u32" },  -- 每帧的原始输入，标签用这一列
    { "InputSide",     "inp",  "InputSide" },      -- 0 在左侧，1 在右侧
}

-- 每行开头的记录器自身信息
local PREFIX_COLS = { "tick", "render", "os_time", "t_ms" }

-- ---------- 读取 ----------

local gBattle = sdk.find_type_definition("gBattle")
local root_fields = {}
local function root(name)
    local f = root_fields[name]
    if not f then
        f = gBattle:get_field(name)
        root_fields[name] = f
    end
    return f:get_data(nil)
end

local function split_path(s)
    local parts = {}
    for part in s:gmatch("[^.]+") do parts[#parts + 1] = part end
    return parts
end

local function read_path(obj, parts)
    for i = 1, #parts do obj = obj:get_field(parts[i]) end
    return obj
end

-- 展开成一张平的列表：{ name = 列名, src = 来源, player = nil/0/1, parts = 路径 }
local columns, column_names = {}, {}
for _, name in ipairs(PREFIX_COLS) do column_names[#column_names + 1] = name end
for _, c in ipairs(GLOBAL_COLS) do
    columns[#columns + 1] = { name = c[1], src = c[2], parts = split_path(c[3]) }
end
for i = 0, 1 do
    local prefix = "p" .. (i + 1) .. "_"
    for _, c in ipairs(PLAYER_COLS) do
        columns[#columns + 1] = { name = prefix .. c[1], src = c[2], player = i, parts = split_path(c[3]) }
    end
    for k = 0, CHARGE_SLOTS - 1 do
        columns[#columns + 1] = { name = prefix .. "charge" .. k, src = "chg", player = i, slot = k }
    end
end
for _, col in ipairs(columns) do column_names[#column_names + 1] = col.name end

-- 每帧取一次各来源对象。
local function build_ctx()
    local ctx = { game = root("Game"), round = root("Round"), chronos = root("Chronos") }
    local players = root("Player"):get_field("mcPlayer")
    local teams = root("Team"):get_field("mcTeam")
    local infos = root("Input"):get_field("StorageData"):get_field("Info")
    local engines = root("Command"):get_field("StorageData"):get_field("UserEngines")
    for i = 0, 1 do
        local p = players:get_element(i)
        ctx[i] = {
            p = p,
            team = teams:get_element(i),
            inp = infos:get_element(i),
            act = p:get_field("mpActParam"):get_field("ActionPart"):get_field("_Engine"):get_field("mParam"),
            chg = engines:get_element(i):get_field("m_charge_infos"),
        }
    end
    return ctx
end

local function read_column(ctx, col)
    local src = col.player and ctx[col.player][col.src] or ctx[col.src]
    if col.slot then
        -- 蓄力信息是个字典；_entries 的前 _count 项是有效项
        if col.slot >= src:get_field("_count") then return "" end
        return src:get_field("_entries"):get_element(col.slot):get_field("value"):get_field("charge_frame")
    end
    return read_path(src, col.parts)
end

local function fmt(v)
    if v == true then return "1" end
    if v == false then return "0" end
    if v == nil then return "" end
    return tostring(v)
end

-- 读出所有状态列，拼成一行里"状态部分"的文本。
local function read_state(ctx)
    local cells = {}
    for i, col in ipairs(columns) do
        local ok, v = pcall(read_column, ctx, col)
        cells[i] = ok and fmt(v) or ""
    end
    return table.concat(cells, ",")
end

-- ---------- 状态 ----------

local enabled = true
local rec = nil            -- 当前打开的文件；nil 表示没有
local want_cut = false
local render = 0           -- 渲染帧计数
local ticks_total = 0      -- 逻辑帧计数（脚本加载以来）
local ticks_this_render = 0
local last_fight_st = nil
local last_state = nil     -- 最近一个逻辑帧的状态文本，自检用
local file_seq = 0
local load_stamp = os.time()
local stats = { ctx_fail = 0, last_error = nil, hook_ok = false, hook_error = nil, files = 0 }

local function file_flush()
    if rec.n > 0 then
        rec.file:write(table.concat(rec.lines, "\n"), "\n")
        rec.file:flush()
        rec.lines, rec.n = {}, 0
    end
end

local function file_close(reason)
    if not rec then return end
    file_flush()
    rec.file:close()
    local m = rec.meta
    m.finished = true
    m.close_reason = reason
    m.rows = rec.rows
    m.cost_ms_avg = rec.rows > 0 and (rec.cost_sum / rec.rows * 1000) or 0
    m.cost_ms_max = rec.cost_max * 1000
    m.selfcheck_same = rec.check_same
    m.selfcheck_diff = rec.check_diff
    m.selfcheck_diff_columns = rec.check_diff_cols
    json.dump_file(rec.base .. ".meta.json", m)
    log.info("[sf6ai_recorder] closed " .. rec.base .. " (" .. reason .. ", " .. rec.rows .. " rows)")
    rec = nil
end

local function file_open(ctx)
    file_seq = file_seq + 1
    local base = string.format("%srec_%d_%03d", OUT_DIR, load_stamp, file_seq)
    local file = io.open(base .. ".csv", "w")
    if not file then error("cannot open " .. base .. ".csv") end

    local bad = {}
    for _, col in ipairs(columns) do
        local ok, err = pcall(read_column, ctx, col)
        if not ok then bad[#bad + 1] = col.name .. ": " .. tostring(err) end
    end
    local chars = {}
    pcall(function()
        local types = root("Player"):get_field("mPlayerType")
        for i = 0, 1 do chars[i + 1] = types:get_element(i):get_field("mValue") end
    end)

    rec = {
        base = base, file = file, lines = { table.concat(column_names, ",") }, n = 1,
        rows = 0, cost_sum = 0, cost_max = 0, last_render = render, saw_end = false,
        check_left = SELFCHECK_FRAMES, check_same = 0, check_diff = 0, check_diff_cols = {},
        meta = {
            schema_version = SCHEMA_VERSION,
            os_time = os.time(),
            columns = column_names,
            bad_columns = bad,
            character_ids = chars,
            hook = HOOK_TYPE .. "." .. HOOK_METHOD,
            ref_commit = reframework:get_commit_hash(),
            tdb_version = sdk.get_tdb_version(),
            finished = false,
        },
    }
    stats.files = stats.files + 1
    json.dump_file(base .. ".meta.json", rec.meta)
end

-- 每个逻辑帧调用一次。
local function on_tick()
    ticks_total = ticks_total + 1
    ticks_this_render = ticks_this_render + 1
    if not enabled then return end

    local t = os.clock()
    local ctx = build_ctx()
    local fight_st = ctx.game:get_field("fight_st")
    local round_no = ctx.round:get_field("RoundNo")

    -- 一场开头的 fight_st 依次是 0（2 帧）、1、2、3、4；从别的状态进入 0 或 1 才算新的一场
    local starting = fight_st == 0 or fight_st == 1
    local was_starting = last_fight_st == 0 or last_fight_st == 1
    local new_match = starting and not was_starting and round_no == 0
    if rec and (new_match or want_cut) then
        file_close(want_cut and "cut" or "new_match")
    end
    want_cut = false
    last_fight_st = fight_st
    if not rec then file_open(ctx) end

    last_state = read_state(ctx)
    rec.n = rec.n + 1
    rec.lines[rec.n] = string.format("%d,%d,%d,%.1f,", rec.rows, render, os.time(), t * 1000) .. last_state
    rec.rows = rec.rows + 1
    rec.last_render = render
    if fight_st == 7 then rec.saw_end = true end
    if rec.n >= FLUSH_EVERY then file_flush() end

    local cost = os.clock() - t
    rec.cost_sum = rec.cost_sum + cost
    if cost > rec.cost_max then rec.cost_max = cost end
end

-- 自检：1x 时，渲染帧上读到的状态应该和刚才逻辑帧结束时读到的完全一样。
local function selfcheck()
    rec.check_left = rec.check_left - 1
    local ok, now = pcall(function() return read_state(build_ctx()) end)
    if not ok then return end
    if now == last_state then
        rec.check_same = rec.check_same + 1
        return
    end
    rec.check_diff = rec.check_diff + 1
    local a, b = {}, {}
    for cell in (last_state .. ","):gmatch("([^,]*),") do a[#a + 1] = cell end
    for cell in (now .. ","):gmatch("([^,]*),") do b[#b + 1] = cell end
    for i, col in ipairs(columns) do
        if a[i] ~= b[i] then rec.check_diff_cols[col.name] = (rec.check_diff_cols[col.name] or 0) + 1 end
    end
end

-- ---------- 钩子 ----------

do
    local ok, err = pcall(function()
        local method = sdk.find_type_definition(HOOK_TYPE):get_method(HOOK_METHOD)
        if not method then error("method not found") end
        sdk.hook(method,
            function(args) end,
            function(retval)
                local ok2, err2 = pcall(on_tick)
                if not ok2 then
                    stats.ctx_fail = stats.ctx_fail + 1
                    stats.last_error = tostring(err2)
                end
                return retval
            end)
    end)
    stats.hook_ok, stats.hook_error = ok, (not ok) and tostring(err) or nil
end

-- ---------- 外部控制 ----------

local last_seq = nil
do
    local c = json.load_file(OUT_DIR .. "cmd.json")
    last_seq = c and c.seq or nil  -- 脚本加载前就存在的命令不执行
end

local function poll_cmd()
    local c = json.load_file(OUT_DIR .. "cmd.json")
    if not c or c.seq == last_seq then return end
    last_seq = c.seq
    if c.cmd == "cut" then
        want_cut = true
        if rec then file_close("cut") end
    elseif c.cmd == "off" then
        enabled = false
        file_close("off")
    elseif c.cmd == "on" then
        enabled = true
    end
end

local function write_status()
    local s = {
        os_time = os.time(), enabled = enabled, render = render, ticks_total = ticks_total,
        hook_ok = stats.hook_ok, hook_error = stats.hook_error,
        ctx_fail = stats.ctx_fail, last_error = stats.last_error,
        files = stats.files, last_seq = last_seq, fight_st = last_fight_st,
        recording = rec and rec.base or nil, rows = rec and rec.rows or nil,
        bad_columns = rec and #rec.meta.bad_columns or nil,
        selfcheck_same = rec and rec.check_same or nil, selfcheck_diff = rec and rec.check_diff or nil,
        lua_load = type(load), lua_require = type(require), lua_dofile = type(dofile),
    }
    json.dump_file(OUT_DIR .. "status.json", s)
end

local prev_down = false

re.on_frame(function()
    render = render + 1

    local down = reframework:is_key_down(VK_F10)
    if down and not prev_down then
        enabled = not enabled
        if not enabled then file_close("off") end
    end
    prev_down = down

    if rec then
        if rec.check_left > 0 and ticks_this_render == 1 then pcall(selfcheck) end
        local idle = render - rec.last_render
        if idle == 30 then pcall(file_flush) end                     -- 暂停时把缓冲落盘
        if idle > 300 and rec.saw_end then file_close("match_end") end
    end
    ticks_this_render = 0

    if render % 30 == 0 then pcall(poll_cmd) end
    if render % 60 == 0 then pcall(write_status) end

    if not stats.hook_ok then
        draw.text("[sf6ai] recorder hook FAILED: " .. tostring(stats.hook_error), 20, 20, 0xFF0000FF)
    elseif not enabled then
        draw.text("[sf6ai] recorder off (F10)", 20, 20, 0xFF00FFFF)
    elseif rec and render - rec.last_render < 30 then
        draw.text("[sf6ai] REC " .. rec.rows, 20, 20, 0xFF0000FF)
    end
end)

re.on_script_reset(function() file_close("script_reset") end)
