-- sf6ai_probe.lua —— 只读探测脚本
--
-- 目的：不猜字段名。把 gBattle 下面实际存在的对象、字段、类型、当前值全部导出来。
-- 行为：只用反射读字段，不调用任何游戏方法，不写任何游戏状态。
-- 输出：<游戏目录>/reframework/data/sf6ai/
--   probe_boot.json     脚本加载时写一次：REFramework 版本 + gBattle 的静态字段表
--   probe_snap_<n>.json 按 F9（或 REFramework 菜单里的按钮）时写一次：对象树快照
--
-- 快照结构：
--   root.<字段名>  从 gBattle 每个静态字段出发的对象树（广度优先，有深度和节点数上限）
--   types.<类型名> 该类型的字段表（名字、类型、是否静态）和方法签名
--   节点里的特殊键：$type 类型名；$ref 该对象在别处已导出（给出路径）；
--                   $cut 因上限被截断；$len/$items 数组长度和前几个元素

local OUT_DIR = "sf6ai/"
local ROOT_TYPE = "gBattle"
local MAX_DEPTH = 7       -- gBattle.Player.mcPlayer[0].pos.x.v 需要 5 层对象
local MAX_ARRAY = 8       -- 每个数组只导出前几个元素
local MAX_NODES = 60000   -- 对象节点总数上限
local MAX_METHODS = 400   -- 每个类型最多记录的方法数
local VK_F9 = 0x78

local function to_list(x)
    local out = {}
    if x then
        for _, v in pairs(x) do out[#out + 1] = v end
    end
    return out
end

local function try(fn, ...)
    local ok, res = pcall(fn, ...)
    if ok then return res end
    return nil
end

-- 不确定 REFramework 的沙箱里 os 库是否可用，所以不直接依赖它。
local function now() return try(function() return os.time() end) end
local function clock() return try(function() return os.clock() end) or 0 end

local function td_name(td)
    return td and try(function() return td:get_full_name() end) or "?"
end

local function method_sig(m)
    local params = {}
    for _, p in ipairs(to_list(try(function() return m:get_param_types() end))) do
        params[#params + 1] = td_name(p)
    end
    local ret = td_name(try(function() return m:get_return_type() end))
    local name = try(function() return m:get_name() end) or "?"
    local static = try(function() return m:is_static() end) and "static " or ""
    return static .. ret .. " " .. name .. "(" .. table.concat(params, ", ") .. ")"
end

-- 沿继承链收集一个类型的字段表，并顺手记下方法签名。结果直接可以写进 JSON。
local function build_type_info(td, name)
    local info = { fields = {}, is_array = name:sub(-2) == "[]" }
    local seen = {}
    local t, level = td, 0
    while t and level < 12 do
        local tname = td_name(t)
        if level == 1 then info.parent = tname end
        for _, f in ipairs(to_list(try(function() return t:get_fields() end))) do
            local fname = try(function() return f:get_name() end)
            if fname and not seen[fname] then
                seen[fname] = true
                info.fields[#info.fields + 1] = {
                    name = fname,
                    type = td_name(try(function() return f:get_type() end)),
                    static = try(function() return f:is_static() end) or false,
                    decl = (tname ~= name) and tname or nil,
                }
            end
        end
        t = try(function() return t:get_parent_type() end)
        level = level + 1
    end
    if not info.is_array and not name:find("^System%.") then
        local list = {}
        for _, m in ipairs(to_list(try(function() return td:get_methods() end))) do
            if #list >= MAX_METHODS then break end
            list[#list + 1] = method_sig(m)
        end
        info.methods = list
    end
    return info
end

local function snapshot()
    local types, seen_addr, queue = {}, {}, {}
    local head, tail, nodes, truncated = 1, 0, 0, false

    local function type_info(td, name)
        local info = types[name]
        if not info then
            info = build_type_info(td, name)
            types[name] = info
        end
        return info
    end

    -- 把一个 Lua 值变成可写进 JSON 的值；对象类的值排进队列，稍后展开。
    local function wrap(v, depth, path)
        local tv = type(v)
        if tv == "nil" then return "<null>" end
        if tv == "number" then
            if v ~= v then return "<nan>" end
            return v
        end
        if tv == "boolean" or tv == "string" then return v end
        if tv ~= "userdata" then return "<" .. tv .. ">" end

        local td = try(function() return v:get_type_definition() end)
        if not td then return "<userdata " .. tostring(v) .. ">" end
        local name = td_name(td)
        local node = { ["$type"] = name }

        local addr = try(function() return v:get_address() end)
        if addr then
            if seen_addr[addr] then
                node["$ref"] = seen_addr[addr]
                return node
            end
            seen_addr[addr] = path
        end

        if depth > MAX_DEPTH or nodes >= MAX_NODES then
            node["$cut"] = true
            truncated = true
            return node
        end
        nodes = nodes + 1
        tail = tail + 1
        queue[tail] = { v = v, node = node, depth = depth, path = path, td = td, name = name }
        return node
    end

    local function expand(item)
        local v, node = item.v, item.node
        local info = type_info(item.td, item.name)
        if info.is_array then
            local n = try(function() return v:get_size() end)
            node["$len"] = n or "<err>"
            local items = {}
            for i = 0, math.min(n or 0, MAX_ARRAY) - 1 do
                local ok, e = pcall(function() return v:get_element(i) end)
                if ok then
                    items[#items + 1] = wrap(e, item.depth + 1, item.path .. "[" .. i .. "]")
                else
                    items[#items + 1] = "<err: " .. tostring(e) .. ">"
                end
            end
            node["$items"] = items
            return
        end
        for _, f in ipairs(info.fields) do
            if not f.static then
                local ok, val = pcall(function() return v:get_field(f.name) end)
                -- 不能写成 ok and wrap(...) or err：字段值为 false 时会被当成读取失败
                if ok then
                    node[f.name] = wrap(val, item.depth + 1, item.path .. "." .. f.name)
                else
                    node[f.name] = "<err: " .. tostring(val) .. ">"
                end
            end
        end
    end

    local root = {}
    local root_td = sdk.find_type_definition(ROOT_TYPE)
    if not root_td then error("type not found: " .. ROOT_TYPE) end
    for _, f in ipairs(to_list(root_td:get_fields())) do
        if try(function() return f:is_static() end) then
            local fname = f:get_name()
            local ok, val = pcall(function() return f:get_data(nil) end)
            if ok then
                root[fname] = wrap(val, 0, fname)
            else
                root[fname] = "<err: " .. tostring(val) .. ">"
            end
        end
    end
    while head <= tail do
        local item = queue[head]
        queue[head] = nil
        head = head + 1
        expand(item)
    end

    return { root = root, types = types, nodes = nodes, truncated = truncated }
end

-- ---------- 加载时：确认 REFramework 能在这个游戏版本上工作 ----------

local function write_boot()
    local boot = {
        ref_commit = try(function() return reframework:get_commit_hash() end),
        ref_build_date = try(function() return reframework:get_build_date() end),
        ref_game = try(function() return reframework:get_game_name() end),
        tdb_version = try(function() return sdk.get_tdb_version() end),
        os_time = now(),
        root_type = ROOT_TYPE,
        root_found = false,
        static_fields = {},
    }
    local td = sdk.find_type_definition(ROOT_TYPE)
    if td then
        boot.root_found = true
        for _, f in ipairs(to_list(td:get_fields())) do
            boot.static_fields[#boot.static_fields + 1] = {
                name = try(function() return f:get_name() end) or "?",
                type = td_name(try(function() return f:get_type() end)),
                static = try(function() return f:is_static() end) or false,
            }
        end
    end
    json.dump_file(OUT_DIR .. "probe_boot.json", boot)
end

local boot_ok, boot_err = pcall(write_boot)

-- ---------- 运行时：F9 或菜单按钮触发快照 ----------

local want, prev_down, count = false, false, 0
local status = boot_ok and "boot ok, press F9 in training mode" or ("boot error: " .. tostring(boot_err))
local status_until = 0

local function run_snapshot()
    count = count + 1
    local file = OUT_DIR .. "probe_snap_" .. count .. ".json"
    local ok, res = pcall(snapshot)
    if ok then
        res.index = count
        res.os_time = now()
        local wrote = json.dump_file(file, res, -1)
        status = string.format("snapshot %d: %d nodes%s -> %s (%s)", count, res.nodes,
            res.truncated and " [truncated]" or "", file, wrote and "written" or "WRITE FAILED")
    else
        status = "snapshot " .. count .. " error: " .. tostring(res)
    end
    log.info("[sf6ai_probe] " .. status)
    status_until = clock() + 5
end

re.on_frame(function()
    local down = reframework:is_key_down(VK_F9)
    if down and not prev_down then want = true end
    prev_down = down
    if want then
        want = false
        run_snapshot()
    end
    if clock() < status_until then
        draw.text("[sf6ai_probe] " .. status, 20, 20, 0xFF00FFFF)
    end
end)

re.on_draw_ui(function()
    if imgui.tree_node("SF6AI Probe") then
        if imgui.button("Snapshot (F9)") then want = true end
        imgui.text(status)
        imgui.tree_pop()
    end
end)
