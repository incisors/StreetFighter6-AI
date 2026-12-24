-- Inputs are read-only: the script publishes buttons to pad_out.txt and a virtual gamepad presses them.
local slot = cfg.player - 1
local function obj(fields)
    function fields:get_field(name)
        assert(self[name] ~= nil, "unknown field " .. name)
        return self[name]
    end
    function fields:get_data() return self end
    return fields
end

local function fighter()
    local mp = obj{frame=obj{v=0}, margin_start_frame=obj{v=65536},
                   action=obj{ActionFrame=obj{MainFrame=6}}}
    return obj{mActionId=1, vital_new=10500, heal_new=10500, focus_new=60000, guard_pose_req=0, pose_st=0,
        incapacitated=false, counter_fw_flag=false, damage_time=0, guard_time=0, hit_stop=0, muteki_time=0, catch_muteki=0,
        pos=obj{x=obj{v=0}, y=obj{v=0}}, speed=obj{y=obj{v=0}}, mp=mp,
        mpActParam=obj{ActionPart=obj{_Engine=obj{mParam=mp}},
                       Collision=obj{Infos=obj{_items={}, _size=0}}}}
end
me, opp = fighter(), fighter()
function strike(guard)
    local infos = opp.mpActParam.Collision.Infos
    local box = obj{TypeFlag=1, GuardBit=guard}
    function box:get_type_definition() return {get_full_name=function() return "nAction.AtckInfo" end} end
    infos._items = {get_element=function() return box end}
    infos._size = guard and 1 or 0
end
opponent_type = obj{mValue=22}
opp.pos.x.v = 180 * 65536
team = obj{mSuperGauge=10000, mComboCount=0}
input = obj{InputSide=0}
function input:call(method, value)
    assert(method == "get_InputNew32", "the script must not write game input: " .. method)
    return self.now or 0
end
opp_input = {}
function opp_input:call(method)
    assert(method == "get_InputNew32", "unexpected opponent input access: " .. method)
    return 0
end
local infos = {get_element=function(_, i)
    assert(i == 0 or i == 1)
    return i == slot and input or opp_input
end}
local function single(index, value)
    return {get_element=function(_, i)
        assert(i == index, "wrong slot: " .. i .. ", expected " .. index)
        return value
    end}
end
game, clock = obj{stage_timer=0, fight_st=4}, obj{world_timer=0}
local battle = obj{
    Player=obj{mcPlayer={get_element=function(_,i) return i == slot and me or opp end},
               mPlayerType=single(1-slot, opponent_type)},
    Team=obj{mcTeam=single(slot, team)}, Game=game, Chronos=clock,
    Input=obj{StorageData=obj{Info=infos}}
}
sdk = {find_type_definition=function() return battle end}
local queue = {}                       -- the gamepad arrives cfg.lag frames late
io.open = function(path)
    local pad = path:match("pad_out.txt$")
    return {seek=function() end, flush=function() end, close=function() end, write=function(_, text)
        if pad then
            local tick, bits, ok, again = text:match("^(%d+) (%d+) (%d) (%d+)\n$")
            assert(tick == again)
            queue[#queue + 1] = {math.tointeger(tonumber(bits)), ok == "1"}
        elseif path:match("parry_log.csv$") then
            last_log = text
        elseif path:match("parry_combo_log.csv$") then
            combo_log = text
        end
    end}
end
now = 10000
os.time = function() return now end
learned = {}
json = {dump_file=function(path, data)
    if path:match("parry_table.json$") then saved = data end
end, load_file=function(path)
    if path:match("parry_table.json$") then return learned end
    if path:match("parry_cfg.json$") then return cfg end
    if path:match("parry_alive.json$") then return {t=10000} end
end}
function step()
    mod.hooks["app.BattleFlow::UpdateFrameEnd"].post()
    mod.hooks["app.FBattleInput::confirmBattleInput"].post()
    published, allowed = queue[#queue][1], queue[#queue][2]
    local late = queue[#queue - cfg.lag]
    input.now = late and late[1] or 0
    return input.now                   -- the buttons the game reads on the next frame
end
