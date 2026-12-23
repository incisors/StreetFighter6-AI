-- sf6ai_dev.lua —— 开发用热加载器
--
-- 目的：换实验脚本时不用再点 Reset Scripts。记录器不走这里，它是独立的 autorun 脚本。
--
-- 用法（由 tools/dev_run.py 完成）：
--   1. 把模块源码放到 reframework/data/sf6ai/dev/<名字>.lua
--   2. 写 reframework/data/sf6ai/dev/control.json：{"version": 递增整数, "file": "<名字>.lua"}
--      file 为空字符串表示只卸载当前模块。
--   3. 加载结果写在 reframework/data/sf6ai/dev/result.json
-- 游戏启动时不会自动加载任何模块，只有 version 变化才加载。
--
-- 模块是一段返回 table 的 Lua 代码，字段都可选：
--   on_frame()            每个渲染帧调用
--   on_unload()           被替换或脚本重置时调用，用来关文件
--   hooks = { ["类型名::方法名"] = { pre = function(args) end, post = function(retval) end } }
-- 钩子一旦装上就拆不掉，所以加载器对每个方法只装一次，回调时转发给当前模块；
-- 模块被换掉后，旧钩子变成空转。

local DIR = "sf6ai/dev/"

local state = {
    version = nil, file = nil, mod = nil, ok = nil, error = nil,
    runtime_errors = 0, last_runtime_error = nil, dirty = false,
}
local installed = {}

local function report()
    local hooks = {}
    for key in pairs(installed) do hooks[#hooks + 1] = key end
    json.dump_file(DIR .. "result.json", {
        version = state.version, file = state.file, ok = state.ok, error = state.error,
        runtime_errors = state.runtime_errors, last_runtime_error = state.last_runtime_error,
        hooks = hooks, os_time = os.time(),
    })
    state.dirty = false
end

-- 安全地调用模块里的函数；出错只计数，不影响游戏。
local function guard(fn, ...)
    local ok, result = pcall(fn, ...)
    if ok then return result end
    state.runtime_errors = state.runtime_errors + 1
    state.last_runtime_error = tostring(result)
    state.dirty = true
    return nil
end

local function install_hook(key)
    if installed[key] then return end
    local type_name, method_name = key:match("^(.-)::(.+)$")
    if not type_name then error("hook key must look like Type::Method, got " .. key) end
    local td = sdk.find_type_definition(type_name)
    if not td then error("type not found: " .. type_name) end
    local method = td:get_method(method_name)
    if not method then error("method not found: " .. key) end
    sdk.hook(method,
        function(args)
            local h = state.mod and state.mod.hooks and state.mod.hooks[key]
            if h and h.pre then return guard(h.pre, args) end
        end,
        function(retval)
            local h = state.mod and state.mod.hooks and state.mod.hooks[key]
            if h and h.post then
                local result = guard(h.post, retval)
                if result ~= nil then return result end
            end
            return retval
        end)
    installed[key] = true
end

local function unload()
    if state.mod and state.mod.on_unload then guard(state.mod.on_unload) end
    state.mod = nil
end

local function load_module(file)
    local src = fs.read(DIR .. file)
    if not src or src == "" then error("cannot read " .. DIR .. file) end
    local chunk, err = load(src, "@" .. file)
    if not chunk then error(err) end
    local mod = chunk()
    if type(mod) ~= "table" then error("module must return a table") end
    for key in pairs(mod.hooks or {}) do install_hook(key) end
    state.mod = mod
end

local function poll()
    local c = json.load_file(DIR .. "control.json")
    if not c or c.version == state.version then return end
    state.version, state.file = c.version, c.file
    state.runtime_errors, state.last_runtime_error = 0, nil
    unload()
    if c.file and c.file ~= "" then
        local ok, err = pcall(load_module, c.file)
        state.ok, state.error = ok, (not ok) and tostring(err) or nil
    else
        state.ok, state.error = true, nil
    end
    report()
end

-- 加载器启动时已经存在的 control.json 不执行
do
    local c = json.load_file(DIR .. "control.json")
    state.version = c and c.version or nil
end

local frame = 0
re.on_frame(function()
    frame = frame + 1
    if frame % 30 == 0 then pcall(poll) end
    if state.mod and state.mod.on_frame then guard(state.mod.on_frame) end
    if state.dirty and frame % 60 == 0 then pcall(report) end
end)

re.on_script_reset(unload)
