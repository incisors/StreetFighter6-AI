-- assist.lua —— 开发模块：连招练习助手的游戏内部分（由 tools/assist.py run 加载，Ctrl+C 时卸载）
--
-- 你自己出起手招；这里每个逻辑帧看一次结果（打中 / 被防 / 挥空），然后把录好的后续按键
-- 逐帧写进 1P 的最终输入。播放期间 1P 的方向和攻击键完全由片段决定，你手上按的不算。
--
-- 会写游戏状态的只有一处：confirmBattleInput 之后调用 Info[0]:set_InputNew32。
-- （2026-12-13 实测：在这里写入的按键游戏当帧就认；写 LocalPadNew 不起作用。）
--
-- 安全：tools/assist.py 每 0.5 秒更新一次 assist_alive.json；超过 3 秒没更新，这里就不再写任何按键。
-- 所以 Python 那边一停（Ctrl+C、关终端、崩溃），这个模块就等于关了。
--
-- 输入：reframework/data/sf6ai/dev/assist_clips.json（由 assist.py 生成，片段已展开成逐帧数组）
-- 输出：reframework/data/sf6ai/dev/assist_log.csv（每触发一次写一行）
local DIR = "sf6ai/dev/"
local TAIL_FRAMES = 60    -- 片段放完后至少再看多少帧
local TAIL_MAX = 300      -- 连段数还没归零（最后一招还在打）就继续等，最多等到这么多帧
local ALIVE_SECONDS = 3

local cfg = json.load_file(DIR .. "assist_clips.json")
if not cfg then error("cannot read " .. DIR .. "assist_clips.json") end
local function int(v) return math.tointeger(v) or math.floor(v) end
local starter, whiff_margin = int(cfg.starter), int(cfg.whiff_margin)
local contact_at = cfg.contact_at and int(cfg.contact_at) or nil
local clips = {}
for name, frames in pairs(cfg.clips) do
    local clip = {}
    for i, v in ipairs(frames) do clip[i] = int(v) end
    clips[name] = clip
end

local gBattle = sdk.find_type_definition("gBattle")
local f_input, f_player = gBattle:get_field("Input"), gBattle:get_field("Player")
local f_team, f_game = gBattle:get_field("Team"), gBattle:get_field("Game")

local log = io.open(DIR .. "assist_log.csv", "w")
log:write("stage_timer,result,actions,combo\n")
log:flush()

local prev = nil          -- 上一帧的 { act, dmg, grd }
local since = nil         -- 起手招开始后过了几帧；nil 表示不在起手招里
local play = nil          -- 正在放的片段
local next_bits = nil     -- 下一帧要写进 1P 输入的按键（归一化：4 前 8 后）；nil 表示不写
local last_alive = 0
local idle, demo_left = 0, 0   -- 只在 cfg.demo 时用：1P 站着不动满 90 帧，就替你按 4 帧中拳（自测用）
local render = 0

-- 归一化输入（4 前 8 后）-> 游戏的原始输入（4 屏幕左 8 屏幕右）。side 0 = 1P 在左侧，前 = 右。
local function to_raw(bits, side)
    if side == 0 then
        bits = (bits & ~12) | ((bits & 4) << 1) | ((bits & 8) >> 1)
    end
    return bits
end

local function finish()
    log:write(string.format("%s,%s,%s,%d\n", tostring(f_game:get_data(nil):get_field("stage_timer")),
        play.result, table.concat(play.actions, ">"), play.combo))
    log:flush()
    play = nil
end

-- 每个逻辑帧结束时调用一次。
local function frame_end()
    local players = f_player:get_data(nil):get_field("mcPlayer")
    local p1, p2 = players:get_element(0), players:get_element(1)
    local cur = { act = p1:get_field("mActionId"), dmg = p2:get_field("damage_time"), grd = p2:get_field("guard_time") }
    local was = prev
    prev = cur
    if not was then return end

    if play then
        if cur.act ~= was.act and cur.act >= 480 then play.actions[#play.actions + 1] = cur.act end
        local combo = f_team:get_data(nil):get_field("mcTeam"):get_element(0):get_field("mComboCount")
        if combo > play.combo then play.combo = combo end
        play.offset = play.offset + 1          -- 下一帧是片段的第 offset 帧（结果那一帧是第 0 帧）
        next_bits = play.clip[play.offset + 1]
        local tail = play.offset - #play.clip
        if not next_bits and tail >= TAIL_FRAMES and (combo == 0 or tail >= TAIL_MAX) then finish() end
        return
    end

    if cfg.demo then
        idle = cur.act <= 18 and idle + 1 or 0
        if idle == 90 then demo_left = 4 end
        next_bits = demo_left > 0 and 32 or nil
        demo_left = demo_left - 1
    end

    if cur.act == starter and was.act ~= starter then
        since = 0
    elseif since then
        since = since + 1
    end
    if not since then return end
    -- 受击 / 防御硬直的计时器平时只会往下数；变大说明这一帧新挨了一下
    local result = nil
    if cur.dmg > was.dmg then
        result = "hit"
    elseif cur.grd > was.grd then
        result = "block"
    elseif contact_at and since >= contact_at + whiff_margin then
        result = "whiff"
    end
    if result or cur.act ~= starter then since = nil end
    if result and clips[result] and os.time() - last_alive <= ALIVE_SECONDS then
        play = { result = result, clip = clips[result], offset = 1, actions = { cur.act }, combo = 0 }
        next_bits = play.clip[2]
    end
end

return {
    hooks = {
        ["app.BattleFlow::UpdateFrameEnd"] = { post = function(retval) frame_end() end },
        ["app.FBattleInput::confirmBattleInput"] = { post = function(retval)
            if not next_bits or os.time() - last_alive > ALIVE_SECONDS then return end
            local infos = f_input:get_data(nil):get_field("StorageData"):get_field("Info")
            local info = infos:get_element(0)
            if info:call("get_IsNetwork") or infos:get_element(1):call("get_IsNetwork") then return end   -- 任一方联网时不写入按键
            local cur = info:call("get_InputNew32")
            info:call("set_InputNew32", (cur & ~1023) | to_raw(next_bits, info:get_field("InputSide")))
        end },
    },
    on_frame = function()
        render = render + 1
        if render % 15 ~= 0 then return end
        local a = json.load_file(DIR .. "assist_alive.json")   -- 正好撞上写入时读不到，沿用上一次的值
        if a and a.t then last_alive = a.t end
        if os.time() - last_alive > ALIVE_SECONDS then play, next_bits = nil, nil end
    end,
    on_unload = function() log:close() end,
}
