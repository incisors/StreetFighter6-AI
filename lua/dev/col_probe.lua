-- col_probe.lua —— 开发模块：只读。对手出招期间，每个逻辑帧把它的碰撞框信息和 1P 的防御相关字段写出来，
-- 用来找"这一招是上段 / 中段 / 下段"和"这一招够不够得到我"在内存里的位置。
-- 输出：reframework/data/sf6ai/dev/col_probe.csv
local gBattle = sdk.find_type_definition("gBattle")
local f_player, f_game = gBattle:get_field("Player"), gBattle:get_field("Game")
local file = io.open("sf6ai/dev/col_probe.csv", "w")
file:write("stage_timer|p2_act|p2_frame|dist|p1_act|p1_guard|what|detail\n")
local field_cache = {}

local function fields_of(obj)
    local td = obj:get_type_definition()
    local name = td:get_full_name()
    local c = field_cache[name]
    if not c then
        c = { name = name, list = {} }
        for _, f in ipairs(td:get_fields()) do
            if not f:is_static() then c.list[#c.list + 1] = f:get_name() end
        end
        field_cache[name] = c
    end
    return c
end

-- 把一个对象的字段展开成 "名字=值" 的文本；嵌套对象最多展开 depth 层
local function flat(obj, depth, prefix, out)
    local c = fields_of(obj)
    for _, name in ipairs(c.list) do
        local ok, v = pcall(obj.get_field, obj, name)
        if ok then
            local t = type(v)
            if t == "number" or t == "boolean" or t == "string" then
                out[#out + 1] = prefix .. name .. "=" .. tostring(v)
            elseif t == "userdata" and depth > 0 then
                pcall(flat, v, depth - 1, prefix .. name .. ".", out)
            end
        end
    end
    return c.name
end

local function list_items(list)
    local size = list:get_field("_size")
    local items = list:get_field("_items")
    local out = {}
    for i = 0, size - 1 do out[#out + 1] = items:get_element(i) end
    return out
end

local function frame_end()
    local players = f_player:get_data(nil):get_field("mcPlayer")
    local p1, p2 = players:get_element(0), players:get_element(1)
    local act = p2:get_field("mActionId")
    if act < 600 then return end
    local param = p2:get_field("mpActParam")
    local frame = param:get_field("ActionPart"):get_field("_Engine"):get_field("mParam"):get_field("frame"):get_field("v") // 65536
    local dist = math.abs(p1:get_field("pos"):get_field("x"):get_field("v") - p2:get_field("pos"):get_field("x"):get_field("v")) // 65536
    local guard = string.format("pose_req=%s st=%s sw=%s time=%s", tostring(p1:get_field("guard_pose_req")),
        tostring(p1:get_field("guard_st")), tostring(p1:get_field("pl_sw_guard")), tostring(p1:get_field("guard_time")))
    local head = string.format("%s|%d|%d|%d|%d|%s|", tostring(f_game:get_data(nil):get_field("stage_timer")),
        act, frame, dist, p1:get_field("mActionId"), guard)

    local col = param:get_field("Collision")
    local hb = col:get_field("HitBox")
    local ids = {}
    for _, name in ipairs(fields_of(hb).list) do
        local ok, lst = pcall(hb.get_field, hb, name)
        if ok and type(lst) == "userdata" then
            local ok2, items = pcall(list_items, lst)
            if ok2 and #items > 0 then
                local vals = {}
                for i, v in ipairs(items) do vals[i] = tostring(v) end
                ids[#ids + 1] = name .. "=[" .. table.concat(vals, " ") .. "]"
            end
        end
    end
    file:write(head, "ids|", table.concat(ids, " "), "\n")
    local ok, infos = pcall(function() return list_items(col:get_field("Infos")) end)
    if ok then
        for i, info in ipairs(infos) do
            local out = {}
            local tname = flat(info, 2, "", out)
            file:write(head, "info", tostring(i - 1), "|", tname, " ", table.concat(out, " "), "\n")
        end
    else
        file:write(head, "infos_error|", tostring(infos), "\n")
    end
    file:flush()
end

return {
    hooks = { ["app.BattleFlow::UpdateFrameEnd"] = { post = function(retval) frame_end() end } },
    on_unload = function() file:close() end,
}
