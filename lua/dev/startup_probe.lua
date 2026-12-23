-- startup_probe.lua —— 开发模块：只读。对手每出一招，记下这一招的静态数据里写的几个帧数，
-- 以及它实际在第几帧碰到 1P，用来验证"招一开始就能读出第几帧打到"。
-- 对手不出招时也能验证：把 ATTACKER 改成 0，脚本会替 1P 依次按轻拳、中拳、重拳、重脚各一次（共 8 秒），
-- 看 1P 的招打到 2P 的帧数。这时会写 1P 的输入，只在训练模式里用。
-- 输出：reframework/data/sf6ai/dev/startup_probe.csv
local ATTACKER = 0      -- 0 = 看 1P 打 2P（并替 1P 按键），1 = 看 2P 打 1P（只读）
local PRESSES = { 16, 32, 64, 512 }
local f_input = sdk.find_type_definition("gBattle"):get_field("Input")
local tick, press_bits = 0, nil
local gBattle = sdk.find_type_definition("gBattle")
local f_player = gBattle:get_field("Player")
local file = io.open("sf6ai/dev/startup_probe.csv", "w")
file:write("act,MainFrame,FollowFrame,MarginFrame,total,contact_frame,contact_rows,dist,pose_req_first_row\n")
local prev, cur_atk = nil, nil

local function flush_atk()
    if not cur_atk then return end
    file:write(string.format("%d,%s,%s,%s,%s,%s,%s,%d,%s\n", cur_atk.id, tostring(cur_atk.main), tostring(cur_atk.follow),
        tostring(cur_atk.margin), tostring(cur_atk.total), tostring(cur_atk.contact_frame), tostring(cur_atk.contact_rows),
        cur_atk.dist, tostring(cur_atk.req_row)))
    file:flush()
    cur_atk = nil
end

local function frame_end()
    local players = f_player:get_data(nil):get_field("mcPlayer")
    local p1, p2 = players:get_element(1 - ATTACKER), players:get_element(ATTACKER)   -- p2 = 出招的一方
    tick = tick + 1
    local slot = tick // 120 + 1
    press_bits = (ATTACKER == 0 and PRESSES[slot] and tick % 120 >= 60 and tick % 120 < 63) and PRESSES[slot] or nil
    local mp = p2:get_field("mpActParam"):get_field("ActionPart"):get_field("_Engine"):get_field("mParam")
    local cur = { opp = p2:get_field("mActionId"), dmg = p1:get_field("damage_time"), grd = p1:get_field("guard_time"),
                  stop = p1:get_field("hit_stop"), frame = mp:get_field("frame"):get_field("v") // 65536 }
    local was = prev
    prev = cur
    if not was then return end
    if cur.opp ~= was.opp then
        flush_atk()
        if cur.opp >= 600 then
            local action = mp:get_field("action")
            local af = action:get_field("ActionFrame")
            cur_atk = { id = cur.opp, rows = 0, main = af:get_field("MainFrame"), follow = af:get_field("FollowFrame"),
                margin = af:get_field("MarginFrame"), total = action:get_field("Frame"),
                dist = math.abs(p1:get_field("pos"):get_field("x"):get_field("v") - p2:get_field("pos"):get_field("x"):get_field("v")) // 65536 }
        end
    elseif cur_atk then
        cur_atk.rows = cur_atk.rows + 1
    end
    if not cur_atk then return end
    if not cur_atk.req_row and p1:get_field("guard_pose_req") ~= 0 then cur_atk.req_row = cur_atk.rows end
    if not cur_atk.contact_frame and (cur.dmg > was.dmg or cur.grd > was.grd or cur.stop > was.stop) then
        cur_atk.contact_frame, cur_atk.contact_rows = cur.frame, cur_atk.rows
    end
end

return {
    hooks = {
        ["app.BattleFlow::UpdateFrameEnd"] = { post = function(retval) frame_end() end },
        ["app.FBattleInput::confirmBattleInput"] = { post = function(retval)
            if not press_bits then return end
            local info = f_input:get_data(nil):get_field("StorageData"):get_field("Info"):get_element(0)
            info:call("set_InputNew32", info:call("get_InputNew32") | press_bits)
        end },
    },
    on_unload = function() flush_atk(); file:close() end,
}
