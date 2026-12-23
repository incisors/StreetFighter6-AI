-- pad_watch.lua —— 开发模块：看手柄输入走到了游戏的哪一层
--
-- 每个渲染帧读一次 gBattle.Input.StorageData 里的设备层（Pad[k]）和玩家层（Info[k]），
-- 只在某个值变化时写一行。配合 Python 按虚拟手柄，就能看出：
--   游戏有没有读到这个设备（Pad[k].RawPadNew 变不变），以及它有没有被分给某个玩家（Info[k]）。
-- 只读。输出：reframework/data/sf6ai/dev/pad_watch.csv

local gBattle = sdk.find_type_definition("gBattle")
local f_input = gBattle:get_field("Input")
local f_game = gBattle:get_field("Game")

local file = io.open("sf6ai/dev/pad_watch.csv", "w")
file:write("os_time,t_ms,stage_timer,what,value\n")
file:flush()

local INFO_FIELDS = { "PadID", "InputType", "LocalPadNew", "DummyPadNew", "CopyInputNew" }
local last = {}

local function sample()
    local storage = f_input:get_data(nil):get_field("StorageData")
    local pads, infos = storage:get_field("Pad"), storage:get_field("Info")
    local vals = {}
    for k = 0, 3 do
        local pad = pads:get_element(k)
        vals["pad" .. k .. "_RawPadNew"] = pad:get_field("RawPadNew")
        vals["pad" .. k .. "_Disable"] = tostring(pad:get_field("Disable"))
    end
    for k = 0, 1 do
        local info = infos:get_element(k)
        for _, name in ipairs(INFO_FIELDS) do
            vals["info" .. k .. "_" .. name] = info:get_field(name)
        end
        vals["info" .. k .. "_InputNew"] = info:get_field("_InputNew"):get_field("u32")
    end

    local wrote = false
    local prefix = nil
    for name, v in pairs(vals) do
        if last[name] ~= v then
            last[name] = v
            prefix = prefix or string.format("%d,%.1f,%s,", os.time(), os.clock() * 1000,
                tostring(f_game:get_data(nil):get_field("stage_timer")))
            file:write(prefix, name, ",", tostring(v), "\n")
            wrote = true
        end
    end
    if wrote then file:flush() end
end

return {
    on_frame = sample,
    on_unload = function() file:close() end,
}
