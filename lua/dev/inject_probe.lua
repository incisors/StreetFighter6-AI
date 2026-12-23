-- inject_probe.lua —— 开发模块：试两种"往 1P 输入里加一个轻拳"的写法，看哪种会被游戏当成真的按键。
-- 只在训练模式里用；每种写法各试 3 次，每次 4 帧，然后自己停下。
--   写法 A：updateLocalPad 之后，把轻拳加进 Info[0].LocalPadNew
--   写法 B：confirmBattleInput 之后，用 set_InputNew32 把轻拳加进 Info[0] 的最终输入
-- 输出：reframework/data/sf6ai/dev/inject_probe.csv
local LP = 16
local gBattle = sdk.find_type_definition("gBattle")
local f_input, f_game = gBattle:get_field("Input"), gBattle:get_field("Game")
local file = io.open("sf6ai/dev/inject_probe.csv", "w")
file:write("seq,where,n,stage_timer,method,before,after\n")
local n, seq, method = 0, 0, 0
local calls = { localpad = 0, confirm = 0 }

local function info0()
    return f_input:get_data(nil):get_field("StorageData"):get_field("Info"):get_element(0)
end
local function log(where, before, after)
    seq = seq + 1
    file:write(string.format("%d,%s,%d,%s,%d,%s,%s\n", seq, where, n,
        tostring(f_game:get_data(nil):get_field("stage_timer")), method, tostring(before), tostring(after)))
    file:flush()
end

return {
    hooks = {
        ["app.FBattleInput::updateLocalPad"] = { post = function(retval)
            calls.localpad = calls.localpad + 1
            n = n + 1
            local phase, o = math.floor(n / 120), n % 120
            method = 0
            if phase >= 1 and phase <= 6 and o >= 60 and o < 64 then method = (phase % 2 == 1) and 1 or 2 end
            if method == 1 then
                local info = info0()
                local before = info:get_field("LocalPadNew")
                info:set_field("LocalPadNew", before | LP)
                log("A", before, info:get_field("LocalPadNew"))
            end
            if n == 120 * 7 then log("done", calls.localpad, calls.confirm) end
        end },
        ["app.FBattleInput::confirmBattleInput"] = { post = function(retval)
            calls.confirm = calls.confirm + 1
            if method ~= 0 then
                local info = info0()
                local before = info:call("get_InputNew32")
                if method == 2 then info:call("set_InputNew32", before | LP) end
                log(method == 2 and "B" or "A_seen_at_confirm", before, info:call("get_InputNew32"))
            end
        end },
    },
    on_unload = function() file:close() end,
}
