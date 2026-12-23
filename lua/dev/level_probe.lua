-- level_probe.lua —— 开发模块：替 1P（本田）依次出一组段位已知的招，逐帧记下攻击框里的 GuardBit 等字段，
-- 以及 2P 身上的 guard_pose_req，用来对上"下段 / 中段 / 上段（必须站防）"在内存里的数值。
-- 会写 1P 的输入（同 assist.lua 的写法），只在训练模式里用；整组招出完就自己停。
-- 前提：木桩站立、不防御。每招之前如果离木桩太远，会先替 1P 往前走。
-- 输出：reframework/data/sf6ai/dev/level_probe.csv，最后一行是 done。
local SLOT = 240          -- 每一招占多少个逻辑帧
local START = 110         -- 每个时段的第几帧开始按
local NEAR = 100          -- 开始按之前，离木桩不超过这么远
-- 输入用归一化写法：1 上 2 下 4 前 8 后 16 轻拳 32 中拳 64 重拳 128 轻脚 256 中脚 512 重脚；{按键, 帧数}
local TESTS = {
    { "5LP", { { 16, 3 } } },
    { "5MP", { { 32, 3 } } },
    { "5HP", { { 64, 3 } } },
    { "5HK", { { 512, 3 } } },
    { "2LP", { { 2, 6 }, { 2 | 16, 3 }, { 2, 10 } } },
    { "2LK", { { 2, 6 }, { 2 | 128, 3 }, { 2, 10 } } },
    { "2MK", { { 2, 6 }, { 2 | 256, 3 }, { 2, 10 } } },
    { "2HK", { { 2, 6 }, { 2 | 512, 3 }, { 2, 10 } } },
    { "3HK", { { 6, 6 }, { 6 | 512, 3 } } },
    { "6HK", { { 4, 2 }, { 4 | 512, 3 } } },
    { "8 jHP", { { 1, 4 }, { 0, 26 }, { 64, 3 } } },
    { "8 jHK", { { 1, 4 }, { 0, 26 }, { 512, 3 } } },
    { "8 jLK", { { 1, 4 }, { 0, 26 }, { 128, 3 } } },
}
local gBattle = sdk.find_type_definition("gBattle")
local f_input, f_player = gBattle:get_field("Input"), gBattle:get_field("Player")
local file = io.open("sf6ai/dev/level_probe.csv", "w")
file:write("test,t,p1_act,frame,main_frame,dist,p2_act,p2_pose_req,p2_dmg_time,boxes\n")
file:flush()

local expanded = {}
for i, t in ipairs(TESTS) do
    local seq = {}
    for _, step in ipairs(t[2]) do
        for _ = 1, step[2] do seq[#seq + 1] = step[1] end
    end
    expanded[i] = seq
end

local tick, next_bits, done = 0, nil, false

local function frame_end()
    if done then return end
    tick = tick + 1
    local slot, t = tick // SLOT + 1, tick % SLOT
    local test = TESTS[slot]
    next_bits = nil
    if not test then
        done = true
        file:write("done\n")
        file:flush()
        return
    end
    local players = f_player:get_data(nil):get_field("mcPlayer")
    local p1, p2 = players:get_element(0), players:get_element(1)
    local act = p1:get_field("mActionId")
    local dist = math.abs(p1:get_field("pos"):get_field("x"):get_field("v") - p2:get_field("pos"):get_field("x"):get_field("v")) // 65536
    if t < START - 10 then
        if dist > NEAR and act <= 18 then next_bits = 4 end      -- 往前走
    elseif t >= START then
        next_bits = expanded[slot][t - START + 1]
    end
    if t < START then return end

    local param = p1:get_field("mpActParam")
    local mp = param:get_field("ActionPart"):get_field("_Engine"):get_field("mParam")
    local boxes = {}
    local infos = param:get_field("Collision"):get_field("Infos")
    local items, size = infos:get_field("_items"), infos:get_field("_size")
    for i = 0, size - 1 do
        local info = items:get_element(i)
        if info:get_type_definition():get_full_name() == "nAction.AtckInfo" then
            local pos = info:get_field("HitPos")
            boxes[#boxes + 1] = string.format("no=%s type=%s pose=%s guard=%s cond=%s pos=%s/%s",
                tostring(info:get_field("HitNo")), tostring(info:get_field("TypeFlag")), tostring(info:get_field("PoseBit")),
                tostring(info:get_field("GuardBit")), tostring(info:get_field("CondFlag")),
                tostring(pos:get_field("x")), tostring(pos:get_field("y")))
        end
    end
    if #boxes == 0 and act <= 41 then return end       -- 没出招、也没有攻击框的帧不写
    file:write(string.format("%s,%d,%d,%d,%s,%d,%d,%s,%s,%s\n", test[1], t - START, act,
        mp:get_field("frame"):get_field("v") // 65536,
        tostring(mp:get_field("action"):get_field("ActionFrame"):get_field("MainFrame")), dist,
        p2:get_field("mActionId"), tostring(p2:get_field("guard_pose_req")), tostring(p2:get_field("damage_time")),
        table.concat(boxes, " ; ")))
    file:flush()
end

return {
    hooks = {
        ["app.BattleFlow::UpdateFrameEnd"] = { post = function(retval) frame_end() end },
        ["app.FBattleInput::confirmBattleInput"] = { post = function(retval)
            if not next_bits or done then return end
            local infos = f_input:get_data(nil):get_field("StorageData"):get_field("Info")
            local info = infos:get_element(0)
            if info:call("get_IsNetwork") or infos:get_element(1):call("get_IsNetwork") then return end   -- 任一方联网时不写入按键
            local bits = next_bits
            if info:get_field("InputSide") == 0 then     -- 1P 在左侧：前 = 屏幕右（原始输入的 8）
                bits = (bits & ~12) | ((bits & 4) << 1) | ((bits & 8) >> 1)
            end
            info:call("set_InputNew32", (info:call("get_InputNew32") & ~1023) | bits)
        end },
    },
    on_unload = function() file:close() end,
}
