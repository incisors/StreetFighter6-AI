-- Only the network flag may be read from the opponent's input slot.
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
    return obj{mActionId=1, vital_new=10500, focus_new=60000, guard_pose_req=0, pose_st=0,
        incapacitated=false, counter_fw_flag=false, damage_time=0, guard_time=0, hit_stop=0,
        pos=obj{x=obj{v=0}, y=obj{v=0}}, speed=obj{y=obj{v=0}}, mp=mp,
        mpActParam=obj{ActionPart=obj{_Engine=obj{mParam=mp}},
                       Collision=obj{Infos=obj{_items={}, _size=0}}}}
end
me, opp = fighter(), fighter()
opp.pos.x.v = 180 * 65536
team = obj{mSuperGauge=10000, mComboCount=0}
input = obj{InputSide=0, raw=2048+16, network=false}
function input:call(method, value)
    if method == "get_IsNetwork" then return self.network end
    if method == "get_InputNew32" then return self.raw end
    assert(method == "set_InputNew32" and self.written == nil)
    self.written = value
end
opp_input = {network=false}
function opp_input:call(method)
    assert(method == "get_IsNetwork", "unexpected opponent input access: " .. method)
    return self.network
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
game, clock = obj{stage_timer=0}, obj{world_timer=0}
local battle = obj{
    Player=obj{mcPlayer={get_element=function(_,i) return i == slot and me or opp end},
               mPlayerType=single(1-slot, obj{mValue=22})},
    Team=obj{mcTeam=single(slot, team)}, Game=game, Chronos=clock,
    Input=obj{StorageData=obj{Info=infos}}
}
sdk = {find_type_definition=function() return battle end}
io.open = function() return {write=function() end, flush=function() end, close=function() end} end
now = 10000
os.time = function() return now end
json = {dump_file=function() end, load_file=function(path)
    if path:match("parry_cfg.json$") then return cfg end
    if path:match("parry_alive.json$") then return {t=10000} end
end}
function step()
    input.written = nil
    mod.hooks["app.BattleFlow::UpdateFrameEnd"].post()
    mod.hooks["app.FBattleInput::confirmBattleInput"].post()
    return input.written
end
