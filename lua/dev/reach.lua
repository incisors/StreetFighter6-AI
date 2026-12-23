-- reach.lua —— 开发模块：量 1P 的起手招离多远打得到、打中后能不能取消。由 tools/reach.py 加载。
--
-- 2P 要站着不动。每一次：1P 自己走到指定距离 -> 站定 -> 按一遍 cfg 里给的按键（起手招 + 取消用的必杀指令）
-- -> 看起手招第几帧打到、取消的招出没出来 -> 等双方都站好，换下一个距离。
-- 走位：比目标近就后退到比目标远一点，再往前走到不比目标远为止（所以实际距离比目标小 0~1 帧的步子，日志里记的是实际距离）。
-- 背靠版边退不动时，先顶着对手往前走一段，腾出地方再退。
--
-- 会写游戏状态的只有 confirmBattleInput 之后的 set_InputNew32（同 assist.lua）。
-- 安全：靠心跳（reach_alive.json，tools/reach.py 每 0.5 秒更新）。
--
-- 试连招：某一次带 clip（逐帧按键，第 0 帧 = 起手招打中的那一帧）时，起手招一打中就接着放它，和 parry.lua 精防后放片段是同一个放法。
-- 试被防之后的后续：某一次带 p2（起手招打到之前替 2P 按住的键，归一化方向，比如 10 = 蹲防）时，起手招被防也算"打到"，同样接着放 clip。
-- 试差合：某一次带 p2_seq（替 2P 逐帧按的键，和 seq 同时开始，归一化方向）时，2P 自己出一招挥空，1P 的 seq 前面垫几个 0 就是晚几帧出手。
-- 日志最后两列是打到的那一帧我方的停顿帧数和 2P 上一帧的动作：重拳普通打中停 13 帧，确反康 25 帧。
--
-- 输入：reframework/data/sf6ai/dev/reach_cfg.json
--       { cancel_action = 取消出来的动作, trials = { { action = 起手动作, target = 距离, seq = 逐帧按键, clip = 可以没有, p2 = 可以没有, p2_seq = 可以没有 }, ... } }
-- 输出：reframework/data/sf6ai/dev/reach_log.csv（每次一行；全部做完后写一行 done）
local DIR = "sf6ai/dev/"
local ALIVE_SECONDS = 3
local FWD, BACK = 4, 8    -- 归一化方向：4 前，8 后
local IDLE = 1            -- 站着不动的动作号
-- 1P 能直接出招的动作：20 以下是站 / 蹲 / 走。松开方向后是 11（往前走的收脚，实测持续 60 多帧才回到 1），
-- 第一版要求必须是 1，结果一直不出招、退回去重新走位，原地来回抖（2026-12-14）。
local function free(a) return a < 20 or (a >= 510 and a <= 521) end    -- 510~521：虚损时的站 / 蹲 / 走
local OVERSHOOT = 6       -- 后退时退到比目标远这么多，再往前走回来
local STUCK = 30          -- 后退这么多帧距离没变大：背后是版边
local SHOVE = 90          -- 退不动时顶着对手往前走多少帧
local SETTLE = 10         -- 走到位后站多少帧再出招
local WATCH = 50          -- 按键放完后再看多少帧
local CLIP_TAIL = 90      -- 片段放完后再看多少帧（最后一招还在打）
local REST = 15           -- 双方都站好这么多帧才开始下一次
local GIVE_UP = 1500      -- 一次里走位超过这么多帧就放弃

local cfg = json.load_file(DIR .. "reach_cfg.json")
if not cfg then error("cannot read " .. DIR .. "reach_cfg.json") end
local function int(v) return math.tointeger(v) or math.floor(v) end
local cancel_action = int(cfg.cancel_action)
local trials = cfg.trials
for _, tr in ipairs(trials) do
    tr.action, tr.target = int(tr.action), int(tr.target)
    for i, v in ipairs(tr.seq) do tr.seq[i] = int(v) end
    for i, v in ipairs(tr.clip or {}) do tr.clip[i] = int(v) end
    if tr.p2 then tr.p2 = int(tr.p2) end
    for i, v in ipairs(tr.p2_seq or {}) do tr.p2_seq[i] = int(v) end
end

local gBattle = sdk.find_type_definition("gBattle")
local f_input, f_player, f_team = gBattle:get_field("Input"), gBattle:get_field("Player"), gBattle:get_field("Team")

local log = io.open(DIR .. "reach_log.csv", "w")
log:write("action,target,dist,hit_frame,hit_dist,cancel,actions,combo,stop,opp_before\n")
log:flush()

local prev = nil
local p1_bits = nil       -- 下一帧写进 1P 输入的按键；nil 表示不写
local p2_bits = nil       -- 下一帧写进 2P 输入的按键；nil 表示不写
local idx = 1             -- 第几次
local st, t = "rest", 0   -- 阶段，这个阶段过了几帧
local moved = 0           -- 这一次走位一共用了几帧
local far = false         -- 这一次已经退到比目标远过了
local best, stuck = 0, 0  -- 后退时到过的最远距离，多少帧没再变远
local run = nil           -- 出招阶段的记录
local last_alive = 0
local render = 0

local function next_trial(line)
    if line then
        log:write(line .. "\n")
        log:flush()
    end
    idx = idx + 1
    st, t = "rest", 0
    if not trials[idx] then
        log:write("done\n")
        log:flush()
    end
end

local function frame_end()
    local players = f_player:get_data(nil):get_field("mcPlayer")
    local p1, p2 = players:get_element(0), players:get_element(1)
    local cur = {
        me = p1:get_field("mActionId"), opp = p2:get_field("mActionId"),
        opp_dmg = p2:get_field("damage_time"), opp_vital = p2:get_field("vital_new"), opp_grd = p2:get_field("guard_time"),
        my_stop = p1:get_field("hit_stop"),
        dist = math.abs(p1:get_field("pos"):get_field("x"):get_field("v") - p2:get_field("pos"):get_field("x"):get_field("v")) // 65536,
    }
    local was = prev
    prev = cur
    p1_bits, p2_bits = nil, nil
    local tr = trials[idx]
    if not was or not tr then return end
    t = t + 1
    p1_bits = 0

    if st == "rest" then
        if not free(cur.me) or cur.opp ~= IDLE or cur.opp_dmg > 0 then t = 0 end
        if t >= REST then st, t, moved, far, best, stuck = "move", 0, 0, false, 0, 0 end
    elseif st == "move" then
        moved = moved + 1
        if moved > GIVE_UP then
            next_trial(string.format("%d,%d,%d,unreachable,,,,,,", tr.action, tr.target, cur.dist))
        elseif not far and cur.dist < tr.target + OVERSHOOT then
            p1_bits = BACK
            if cur.dist > best then best, stuck = cur.dist, 0 else stuck = stuck + 1 end
            if stuck >= STUCK then st, t, best, stuck = "shove", 0, 0, 0 end
        elseif cur.dist > tr.target then
            far = true
            p1_bits = FWD
        else
            st, t = "settle", 0
        end
    elseif st == "shove" then
        moved = moved + 1
        p1_bits = FWD
        if t >= SHOVE then st, t = "move", 0 end
    elseif st == "settle" then
        if t >= SETTLE then
            if free(cur.me) and cur.opp == IDLE then
                st, t = "play", 0
                run = { dist = cur.dist, actions = {}, combo = 0 }
            else
                st, t = "rest", 0                  -- 2P 动了：重新来
            end
        end
    end
    if st ~= "play" then return end

    -- 出招：t = 0 的这一帧决定片段的第 1 帧
    p1_bits = tr.seq[t + 1] or 0
    p2_bits = not run.hit_frame and tr.p2 or nil   -- 只按到起手招打到为止，之后 2P 交还给玩家
    if tr.p2_seq then p2_bits = tr.p2_seq[t + 1] end
    if cur.me ~= was.me then run.actions[#run.actions + 1] = cur.me end
    if cur.me == 606 then cur.me = 605 end         -- 存着相扑魂时站重拳是 606，当成 605
    if was.me == 606 then was.me = 605 end
    if cur.me == tr.action then
        run.since = (was.me == tr.action) and run.since + 1 or 0     -- 起手招进行到第几帧（出现的那一帧是 0）
        if not run.hit_frame and (cur.opp_dmg > was.opp_dmg or cur.opp_vital < was.opp_vital
                                  or (tr.p2 and cur.opp_grd > was.opp_grd)) then
            run.hit_frame, run.hit_dist = run.since, cur.dist
            run.stop, run.opp = cur.my_stop, was.opp
        end
    end
    if cur.me == cancel_action then run.cancel = true end
    if tr.clip then
        local combo = f_team:get_data(nil):get_field("mcTeam"):get_element(0):get_field("mComboCount")
        if combo > run.combo then run.combo = combo end
        -- 打中的那一帧是片段的第 0 帧，下一帧按第 1 帧（Lua 下标 2）
        if run.k then run.k = run.k + 1 elseif run.hit_frame then run.k = 1 end
        if run.k then p1_bits = tr.clip[run.k + 1] or 0 end
    end
    if t >= #tr.seq + WATCH and (not run.k or run.k >= #tr.clip + CLIP_TAIL) then
        next_trial(string.format("%d,%d,%d,%s,%s,%s,%s,%d,%s,%s", tr.action, tr.target, run.dist,
            run.since and tostring(run.hit_frame or "miss") or "no_starter", tostring(run.hit_dist or ""),
            run.cancel and "1" or "0", table.concat(run.actions, ">"), run.combo,
            tostring(run.stop or ""), tostring(run.opp or "")))
    end
end

return {
    hooks = {
        ["app.BattleFlow::UpdateFrameEnd"] = { post = function(retval) frame_end() end },
        ["app.FBattleInput::confirmBattleInput"] = { post = function(retval)
            if not p1_bits or os.time() - last_alive > ALIVE_SECONDS then return end
            local infos = f_input:get_data(nil):get_field("StorageData"):get_field("Info")
            local i1, i2 = infos:get_element(0), infos:get_element(1)
            if i1:call("get_IsNetwork") or i2:call("get_IsNetwork") then return end   -- 任一方联网时不写入按键
            local function raw(bits, info)             -- 在左侧：前 = 屏幕右（原始输入的 8）
                if info:get_field("InputSide") == 0 then bits = (bits & ~12) | ((bits & 4) << 1) | ((bits & 8) >> 1) end
                return bits
            end
            i1:call("set_InputNew32", (i1:call("get_InputNew32") & ~1023) | raw(p1_bits, i1))
            if p2_bits then i2:call("set_InputNew32", (i2:call("get_InputNew32") & ~1023) | raw(p2_bits, i2)) end
        end },
    },
    on_frame = function()
        render = render + 1
        if render % 15 ~= 0 then return end
        local a = json.load_file(DIR .. "reach_alive.json")   -- 正好撞上写入时读不到，沿用上一次的值
        if a and a.t then last_alive = a.t end
    end,
    on_unload = function() log:close() end,
}
