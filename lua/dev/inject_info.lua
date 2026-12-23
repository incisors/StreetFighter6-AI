-- inject_info.lua —— 开发模块：只读。把输入相关的类型信息写出来，用来找"往 1P 输入里加按键"的位置。
-- 输出：reframework/data/sf6ai/dev/inject_info.json
local out = {}
local function describe_type(t)
    local d = { name = t:get_full_name(), value_type = t:is_value_type(), fields = {}, methods = {} }
    for _, f in ipairs(t:get_fields()) do
        local ok, off = pcall(function() return f:get_offset_from_base() end)
        d.fields[#d.fields + 1] = { name = f:get_name(), type = f:get_type():get_full_name(),
            static = f:is_static(), offset = ok and off or nil }
    end
    for _, m in ipairs(t:get_methods()) do
        local params = {}
        for _, p in ipairs(m:get_param_types()) do params[#params + 1] = p:get_full_name() end
        d.methods[#d.methods + 1] = m:get_name() .. "(" .. table.concat(params, ", ") .. ") -> " .. m:get_return_type():get_full_name()
    end
    return d
end

local ok, err = pcall(function()
    local gBattle = sdk.find_type_definition("gBattle")
    local input = gBattle:get_field("Input"):get_data(nil)
    local storage = input:get_field("StorageData")
    local info = storage:get_field("Info"):get_element(0)
    local pad = storage:get_field("Pad"):get_element(0)
    out.input = describe_type(input:get_type_definition())
    out.storage = describe_type(storage:get_type_definition())
    out.info = describe_type(info:get_type_definition())
    out.pad = describe_type(pad:get_type_definition())
    local inew = info:get_field("_InputNew")
    out.inputnew_luatype = type(inew)
    out.inputnew = describe_type(inew:get_type_definition())
    out.info_luatype = type(info)
    out.info_tostring = tostring(info)
end)
out.ok, out.err = ok, tostring(err)
json.dump_file("sf6ai/dev/inject_info.json", out)
return {}
