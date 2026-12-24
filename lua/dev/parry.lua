-- parry.lua —— 开发模块：对手出招时替我方防守：拉防打底，知道时机的招卡精防，被投时拆投。由 tools/parry.py 加载。
--
-- 每个逻辑帧结束时看一次对手；要按的键在下一帧写进我方的输入（方向和中拳中脚由这里决定，其余键照常）。
-- 都用游戏自己的数据（2026-12-13 探测，Steam build 25071972）：
--   拉防：      对手这一招从头到尾按住防御方向。不知道第几帧打到的招只拉防，不按斗气防御
--               （按住蓝防的话，对手没打到或者出投，我方都会吃亏）。
--   精防：      对手动作的 action.ActionFrame.MainFrame = 第几帧开始有攻击判定，招一开始就能读到。
--               卡在它前 lead 帧加按中拳 + 中脚。会移动的招实际打到得更晚，用上次实际打到的帧修正（记在表里）。
--   按哪个方向：打击框的 GuardBit：7 站蹲都能防，6 必须蹲防（下段），5 必须站防（中段技 / 跳攻击）。
--               打击框只在打到的那一帧才出现，所以是"见过一次后记住"。
--               没见过的招：只拉防时，对手在空中按"后"，在地面按"后下"（地面的中段技第一次会挨打）；
--               按斗气防御时按"后"（精防要按对高度，按错只出蓝防）。
--   该不该防：  离对手不超过 range，或者我方的 guard_pose_req 不为 0（游戏认为这招威胁到我）。
--   拆投：      对手的投起手是动作 715..717，抓到后变成 720..729。抓到的下一帧起连按轻拳 + 轻脚。
--               拆成功时我方动作是 320。对手出投期间不按斗气防御（斗气防御中被投拆不了）。
--               动作号来自录像里双方的投（本田和对手都是这几个号），拆投的两个例子都是抓到后 5~7 帧按的。
-- 记住的东西存在 parry_table.json，按对手角色 ID 和动作 ID 分开，下次加载还在。
--
-- 多段招和飞行道具：
--   一招里打到我两次以上，记为多段（表里 multi），并记下每一下打到我的帧（表里 hits，对手这一招的第几帧）。
--   下次遇到：每一下都单独卡精防——打到之后松开，下一下的前 lead 帧再按。两下之间不到 3 帧来不及松开再按，就按住不放（蓝防）。
--   精防多段招之后不抢招。没记过每一下的帧时，第一下之后按住斗气防御把后面几段防掉（顺便把帧记下来）。
--   精防后抢招时，中拳还没出手就被同一招打中，也记为多段。
--   打到我的那一帧对手身上没有打击框，说明打到我的是飞行道具（表里 proj）：对手收招还长才反打（proj_turn）。
--   飞行道具第几帧打到我取决于距离，所以记的是（出招时的距离, 出招后第几帧打到）这样的样本（表里 shots），
--   估的时候在距离相邻的两个样本之间插值（拉希德的龙卷风 1210：距离 250 以内都是第 129 帧，更远才随距离变晚，
--   一条直线拟合不了）；比所有样本都远或都近时用最近的两个样本外推，只有一个样本时距离差 5 以内才用。
--   帧数从对手出招那一帧起按逻辑帧数，
--   对手的动作结束后这一招也不算完，等到估计的帧过了 20 帧才结束。多段的飞行道具和多段招一样一下一下学。
--   对手的动作结束后，只要我方的 guard_pose_req 还不为 0（游戏认为还有东西威胁到我），就继续按上一招最后按的键。
--   对手没在出招时出现威胁（远处放的飞行道具飞到跟前），只拉防（后下），不卡精防：不知道它第几帧到。
--
-- 精防后抢招还要看距离：离对手超过 cfg.combo.range（起手招够得到的距离）就不抢。
-- 精防成功后的连招（cfg.combo，可以没有）：精防那一帧起松开防御，替我方按起手招（连按，直到起手招出来），
-- 然后和 assist.lua 一样看起手招打中 / 被防 / 挥空，放对应的录好的片段。这段时间我方的输入完全由这里决定。
-- 精防的动作号：486 / 487（按后）、488（按后下）。特征是我方停顿 1 帧、对手不停顿；蓝防 484 / 485 是双方一起停顿。
-- 488 在画面上确认过是精防（2026-12-13），486 / 487 是按同样的特征推断的。
--
-- 压起身（要有 cfg.combo）：对手倒地后的起身动作是 340 / 341 / 344，固定从第 30 帧起能动
-- （2026-12-14 挖了 4 份录像里的 169 次倒地：起身后有按键的，下一个动作都正好在起身动作的第 30 帧出现；不按键就播到 42 帧）。
-- 所以一看到起身动作就知道对手哪一帧能动。每次起身按 cfg.oki 里的权重随机选一种（见下面的 OKI 表）：
--   mp    中拳正好在对手能动的第一帧打到；之后和精防后的连招一样看结果放片段
--   throw 普通投；grab 指令投：抓到的那一帧对准对手能被投的第一帧
--   wait  什么都不做，对手起身出无敌技就照平时那样防 / 精防
-- 我方能动、够得到、时间来得及才做；来不及就当成 wait。cfg.oki_aim 可以把"对准第几帧"改掉（自测扫描用）。
-- 倒地的那一段长短不一（10 / 29 / 30 帧都见过），不用它算时间。
-- 自测（cfg.demo）：双方都站着不动满 90 帧，所选玩家自己起一套连招。
--
-- 差合（cfg.whiff）：对手的招挥空、还没收完时出重拳；重拳来不及或够不着就用蹲中拳；都不行就不出。
--   每一招自己学，存在 parry_table.json：
--     act_end 最后一帧有打击框是第几帧，free 第几帧能动（引擎里的 margin_start_frame）——挥空一次就记下，所以每招第一次只看不打；
--     pun.hp / pun.cmp = { hit = 打中过的最远距离, miss = 打空过的最近距离 }（按下时的距离）；
--     late：打过去被防住了，说明能动得比 free 早，往前扣几帧。
--   动作号中途变了但帧数接着数的（603 第 12 帧 -> 604 第 13 帧，926 -> 941）算同一招。
--   重拳确反康停 25 帧。147 以内能直接取消接连招；再远用裸绿冲（要 1 格斗气）：200 以内 > 站重拳，200 以外 > 站中拳，都接相扑步 > 上掀，然后接收尾表。
--
-- 立回（cfg.neutral，数据在 data/neutral.json）：对手没出招、没有别的事要做时才轮到它；差合、压起身、防守都排在它前面。
--   走一小段（往前为主，随机长短）抽一次签：继续走、后撤、蹲一下，够得到就出一招，远处偶尔绿冲中拳。
--   正负帧不用表：对手的防御 / 受击计时器（guard_time / damage_time）数到 0 就能动，我能动的那一刻看它还剩几帧（已经到 0 就看过去了几帧）。
--   绿冲加的帧、确反康、不同角色都直接算在里面（实测：站中拳被防 +1，绿冲中拳被防 +5，蹲中拳被防 -3）。
--   出哪一招看帧数：我早 adv 帧能动，只出"对手马上按它最快、又够得到我的招也抢不过"的招（见 neu_fast）；没有就先退一步。
--   防住对手的招之后也一样（neu_turn）：对手还剩几帧 = 它这一招的 margin_start_frame 减现在的帧数，我的防御计时器剩 1 帧时决定。
--     对手来不及防就确反（挑伤害最高的），来得及就出它抢不过的招，都没有就往前压；吃亏就继续防。
--     实测重头锤被防我 +3、距离 157：出站轻拳（4 帧，对手能动后第 1 帧就打到）。
--   近身学 8 级电脑（2026-12-22 录像：它单下被防后大多不停手）：被防后有 block_hands 的机会取消出轻百裂；
--   不占优势时也有 steal 的机会照样抢着出，不是每次都后撤。
--   对手被打远了倒地（240 以外）、没有相扑魂：单独搓下下脚攒一个（52 帧能动，头锤收尾后只比对手晚约 10 帧，离得远）。
--   指令投抓到后离 286，压不到起身：有 hyakkan 的机会蓄着跳过去重百贯落（对手能动后约 38 帧落下，蹲防挡不住）。
--   对手在空中：只拉后（对空是下一步的事）。对手倒地：走近，好接着压起身。
--
-- 防守的选择：每一招抽一次签，精防 / 蓝防 / 普通防御。概率见 data/tuning.json（cfg.tune），对手老出同一招就会涨。
--
-- 相扑步抛起之后的后续（cfg.enders，来自 data/enders.json；2026-12-22 逐条让 1P 打过）：
--   连招里打出 966（相扑步的第二下，把人抛起来）的那一帧，不管前面是哪一套，都改放从 966 第 0 帧录起的后续
--   （966 固定 52 帧，之后才能接下一招，所以同一段按键接在哪套后面都对得上）。选法见 pick_ender。
--   强化（下下脚的 974 ~ 977）存着的时候站重拳是动作 606，用掉（强化百裂 925 / 926）以后变回 605。
--
-- 只在 confirmBattleInput 之后写所选玩家的输入，对手的状态只读。
-- 安全：靠心跳（parry_alive.json，tools/parry.py 每 0.5 秒更新）。
--
-- 输入：reframework/data/sf6ai/dev/parry_cfg.json
-- 输出：reframework/data/sf6ai/dev/parry_log.csv（对手每出一招写一行）
--       reframework/data/sf6ai/dev/parry_combo_log.csv（精防后的连招每次写一行）
local DIR = "sf6ai/dev/"
local ALIVE_SECONDS = 3
local PARRY = 32 | 256    -- 中拳 + 中脚
local BLUE_LEAD = 6       -- 蓝防提前几帧按：早于精防的 2 帧就行。按住每帧约扣 120 斗气，按得越久越容易被投
local PROJ_WAIT = 60      -- 飞行道具的最后一下过去多少帧才算这一招结束（JP 的 1211 每 37 帧打一下，对手的动作早就结束了）
local TECH = 16 | 128     -- 轻拳 + 轻脚
local TECH_FRAMES = 14    -- 被抓到后连按多少帧（按 2 帧松 1 帧）
local TECH_DONE = 320     -- 拆投成功时我方的动作
local BACK, DOWN = 8, 2   -- 归一化方向：8 后，2 下
local UP = 1
local REACH_MARGIN = 30   -- 打击招：出招时的距离比它打到过我的最远距离还远这么多，就认为够不着，不按斗气防御
local PERFECT = { [486] = true, [487] = true, [488] = true }
local STARTER_TRIES = 120 -- 精防后最多连按多少帧起手招，还不出来就放弃（精防后有 60 帧时间停顿，停顿里按键不被读取）
local TAIL_FRAMES = 60    -- 片段放完后至少再看多少帧
local WAKE = { [340] = true, [341] = true, [344] = true }   -- 起身动作
local WAKE_FREE = 30      -- 起身动作从第几帧起能动
local OKI_DELAY = 1       -- 决定按键到起手招出现的帧数：下一帧写进输入，动作当帧就出现；再加 contact_at 帧打到
                          -- （第一版写的 3，实测 16 次中拳都早出 2 帧，靠判定持续的第 3 帧才打到；2026-12-14）
-- 压起身的选择。lead = 从决定开始按到生效（打到 / 抓到）的帧数；aim = 想在对手能动后第几帧生效；
-- late = 来不及时最多晚几帧还做；range = 开始按的时候离对手不超过多远；seq = 逐帧按键；hit = 抓到后我方的动作范围。
-- 实测 2026-12-14（tools/reach.py 的框架，对站着的本田）：
--   中拳：对手起身连按轻拳，中拳在它能动后第 0 / 2 / 3 帧打到都赢，第 4 帧打到被轻拳抢。
--   普通投：按下的下一帧出 715，再过 4 帧变 720（抓到）；距离 90~128 都抓到，再远没试。
--           对手能动的第 0 帧抓不到（起身有 1 帧投无敌）：对准第 0 / 1 帧都是第 1 帧抓到，对准第 2 帧是第 2 帧抓到。
--   指令投 63214+重脚：重脚按下的那一帧出 993，再过 5 帧变 994（抓到）；出 993 时距离 138 以内抓到，154 抓不到。
--           方向每个按 1 帧就行（前、下前、下、下后各 1 帧，第 5 帧后+重脚）。更短的 3214 也行；214 站着时行、
--           绿冲里不认（出的是站重脚）；624、34、把重脚按在下后上都不行。为了稳定用完整的 63214。
--           和普通投一样，对手能动的第 0 帧抓不到，最早第 1 帧。
local OKI = {
    mp    = { aim = 0, late = 2 },                 -- lead、range 在读完配置后填
    throw = { seq = { 144, 144, 144 }, lead = 5, aim = 1, late = 1, range = 125, hit = { 720, 729 } },
    grab  = { seq = { 4, 6, 2, 10, 520, 512, 512 }, lead = 10, aim = 1, late = 1,
              range = 135, hit = { 994, 994 } },
    low   = { aim = 0, late = 2, range = 123 },    -- 蹲中脚打下段：123 以内后面的轻拳、中拳特殊技都够得到，135 不行；lead 读完配置后填
    wait  = {},
}
-- 对手迸放（动作 855，所有角色都是这个号；第 25 帧打到，第 62 帧收完，带霸体）怎么应对。
-- lead = 从决定到生效动作出现的帧数；last = 生效动作最晚在迸放第几帧出现；w = 权重 { 平时, 背后是版边 }；super = 要几格 SA 槽。
-- 实测 2026-12-22（2P 出迸放，1P 第 N 帧应对）：反迸 2~25 都赢、26 输；指令投 9~19、普通投 8~20 都抓到（霸体防不住投），260 以内开始都行；
-- SA1 14~23、SA2 18、SA3 20 都打破霸体；原地跳 3~17 都躲过，20 被打中。
local IMPACT, IMPACT_FROM, IMPACT_RANGE = 855, nil, 300      -- 动作号；最早第几帧应对（tune.impact_react，留出反应时间，之后到最晚之间随机；那时还动不了，就一能动马上出）；超过这个距离够不着，不管
-- 能反迸就反迸（偶尔跳）：斗气多于一格、没虚损，而且吸收那一下（实测掉 400 血）打不死我。做不到才用其余的（用户定的策略）。
local IMPACT_OPTS = {
    di    = { lead = 1, last = 24, w = { 0, 0 }, seq = { 576, 576, 576 } },
    grab  = { lead = 5, last = 19, w = { 2, 3 } },
    throw = { lead = 1, last = 20, w = { 1, 1 } },
    sa1   = { lead = 7, last = 23, w = { 0.5, 1.5 }, super = 1, seq = { 2, 6, 4, 2, 6, 4, 68, 68, 68, 68 } },
    sa2   = { lead = 6, last = 18, w = { 0.3, 1 }, super = 2, charge = 45, seq = { 4, 4, 8, 8, 4, 260, 260, 260, 260 } },
    sa3   = { lead = 7, last = 20, w = { 0.3, 1 }, super = 3, seq = { 2, 10, 8, 2, 10, 8, 72, 72, 72, 72 } },
    jump  = { lead = 1, last = 17, w = { 1, 2 } },
    guard = { lead = 0, last = 99, w = { 1.5, 0 } },         -- 版边不能防：平时会撞墙，虚损会晕
}
-- 对空。实测 2026-12-22（2P 本田前跳，起跳动作出现后第 44 帧落地，最快的跳重脚第 36 帧打到）：
--   站重拳第 27~29 帧出都赢（第 8~9 帧后打到，那时对手高 112~127），25 以前够不着反被打；头顶到 160 远都打得到。
--   重头锤（拉后蓄力，前和重拳同一帧按，当帧出现）第 24~31 帧出都赢，33 被打；起跳距离 180 以内会从底下钻过去。
-- 不按帧数认，按"出拳打到时对手会在哪"认（每帧照它现在的速度往下推），别的角色跳得不一样也能用。
local AA_HP = { lead = 9, top = 130, low = 90, near = 0, far = 160, seq = { 64, 64, 64, 64 } }    -- lead 帧后打到时对手的高度、水平距离范围
local AA_HEAD = { first = 18, last = 13, near = 38, seq = { 68, 68, 68, 68 } } -- 离落地还有 first~last 帧时按；near：落地前 8 帧时至少离这么远
local LAUNCH = 966         -- 相扑步的第二下：把人抛起来
local CORNER = 290        -- 抛起时对手离背后的版边不超过这么多：算版边（头锤会把人带到版边，倒地后还在跟前）
local HEAD_FAR = 190      -- 地面上的强化百裂之后，对手比这个远就用中头锤：版中会被推到 216，重头锤打空、中头锤打中；184 以内重的打得到
local HEAD_AT = 95        -- 接头锤那段按键里，从第几帧起的重拳是头锤（之前的是百裂）
local POWER_HANDS = 926   -- 强化百裂；在 phands_head 里从第 52 帧开始
local CHARGE_TAIL = 45    -- 下下脚 52 帧能动，要赶在那之前把控制交回去，好接着压起身或者防
local STAGE = 765         -- 场地边界的 x（两边对称，录像里到过的最远处）
local DASH_DAMAGE = 400   -- 不打折时 965 / 966 每一下的伤害；实际掉的血和它一比就知道连招现在打几折
local AIR_WAIT = 90       -- 精防了要等落地的招（升龙、旋风腿）：最多等这么多帧让对手落地
local TAIL_MAX = 300      -- 连段数还没归零（最后一招还在打）就继续等，最多等到这么多帧

local cfg = json.load_file(DIR .. "parry_cfg.json")
if not cfg then error("cannot read " .. DIR .. "parry_cfg.json") end
-- 玩家编号固定为 1P 或 2P，左右换边只影响方向换算。
if cfg.player ~= 1 and cfg.player ~= 2 then error("parry_cfg.player must be 1 or 2") end
local my_slot = math.tointeger(cfg.player) - 1
local opp_slot = 1 - my_slot
local function int(v) return math.tointeger(v) or math.floor(v) end
local tune = cfg.tune                                -- 所有概率（%）和门槛，说明见 data/tuning.json
for k, v in pairs(tune) do tune[k] = int(v) end
local function roll(pct) return math.random() * 100 < pct end
IMPACT_FROM = tune.impact_react
-- 站 / 蹲 / 走，随时能出招的动作。虚损时换成另一套：510 站、512 / 513 蹲、516 / 518 前走、519 / 521 后走（2026-12-22 实测）
local function is_free(a) return a < 20 or (a >= 510 and a <= 521) end
local function is_hands(a) return a >= 919 and a <= 921 end     -- 百裂
local dry = cfg.dry                    -- 不花斗气的后续：dry[起手动作] = { { max, weight, keys }, ... }（见 data/neutral.json）
for _, list in pairs(dry) do
    for _, o in ipairs(list) do
        for i, v in ipairs(o.keys) do o.keys[i] = int(v) end
    end
end
local attack_min, range, lead = int(cfg.attack_min), int(cfg.range), int(cfg.lead)
local lead_next = int(cfg.lead_next)   -- 多段招里离上一下不到 4 帧的那一下，提前几帧按
local blue_only = cfg.blue and true or false                    -- true：不卡时机，对手一动就按住
local keep_dist = cfg.keep_dist and int(cfg.keep_dist) or nil   -- 自测用：对手没出招时，离得比这个远就替我方往前走
local oki_w = cfg.oki                                           -- 压起身：{ mp = 权重, throw = , grab = , wait = }；nil = 不压
local oki_aim = cfg.oki_aim and int(cfg.oki_aim) or nil         -- 压起身：自测扫描用，覆盖 OKI 表里的 aim

local enders = cfg.enders or {}
for _, e in ipairs(enders) do
    e.damage, e.super, e.drive = int(e.damage), int(e.super), int(e.drive)
    e.wall = e.wall and int(e.wall) or nil
    for i, v in ipairs(e.keys) do e.keys[i] = int(v) end
end
local demo_vital = cfg.demo_vital and int(cfg.demo_vital) or nil   -- 自测用：选后续时当作对手只剩这么多血

local combo_cfg = cfg.combo
if combo_cfg then
    for _, k in ipairs({ "whiff_margin", "range", "hp_range", "air_hp_bits", "jump_hp_lead" }) do
        combo_cfg[k] = int(combo_cfg[k])
    end
    -- 起手招：mp 一定有，hp 可以没有。各自 { action, bits, contact_at, clips = { hit / block / whiff = 逐帧按键 },
    --                                          stops = { hit / block = 录的时候结果那一帧我方的停顿帧数，可以没有 } }
    for _, key in ipairs({ "mp", "hp", "low" }) do
        local s = combo_cfg[key]
        if s then
            s.action, s.bits, s.contact_at = int(s.action), int(s.bits), int(s.contact_at)
            for _, clip in pairs(s.clips) do
                for i, v in ipairs(clip) do clip[i] = int(v) end
            end
            for k, v in pairs(s.stops) do s.stops[k] = int(v) end
        end
    end
end

if combo_cfg then OKI.mp.lead, OKI.mp.range = OKI_DELAY + combo_cfg.mp.contact_at, combo_cfg.range end
if combo_cfg and combo_cfg.low then OKI.low.lead = OKI_DELAY + combo_cfg.low.contact_at end
math.randomseed(os.time())
local HP_CANCEL = 147     -- 站重拳打中后能取消的最远距离
local FAR_HP = 200        -- 确反康后裸绿冲：这么远以内接站重拳（punish_hp），再远接站中拳（punish_mp）；重拳离对手 147 以外取消不出相扑步
-- 差合用的招。near / far：从决定按到打中的帧数（重拳近处第 8~9 帧、远处第 10~11 帧打到，再加按键的 1 帧）；max：没试过的招先按这个距离试
for _, k in ipairs({ "block_hk", "block_hp" }) do
    for i, v in ipairs(combo_cfg and combo_cfg.mp[k] or {}) do combo_cfg.mp[k][i] = int(v) end
    if k == "block_hp" and combo_cfg and combo_cfg.mp[k] then combo_cfg.mp[k].need = 42 end      -- 重拳 > 头锤最多攒到 42 帧，等满 50 就取消不出来（实测 42 帧 8/8 都出）
end
local PUNISH = {}
if cfg.whiff and combo_cfg and combo_cfg.hp then
    for i, v in ipairs(combo_cfg.hp.punish_hp or {}) do combo_cfg.hp.punish_hp[i] = int(v) end
    for i, v in ipairs(combo_cfg.hp.punish_mp or {}) do combo_cfg.hp.punish_mp[i] = int(v) end
    PUNISH = { { key = "hp", s = combo_cfg.hp, near = 10, far = 12, max = 282 },
               { key = "cmp", s = { action = 619, bits = 34, contact_at = 7, clips = {}, stops = {} }, near = 8, far = 8, max = 224 } }
end
-- 绿冲下中脚从按键开始的整串：离 240 以内冲 9 帧就出脚，再远每 7 多冲 1 帧（实测 180~320 打中时都离 90~116）
local function low_pre(d)
    local k = {}
    local function add(v, n) for _ = 1, n do k[#k + 1] = v end end
    add(0, 3) add(4, 2) add(0, 2) add(PARRY | 4, 6) add(0, 3) add(10, 9 + math.max(0, math.ceil((d - 240) / 7))) add(266, 4)
    return k
end
-- 立回。neu：dir / left 这一段往哪走、还剩几帧；t / move 上一次打到对手的时刻和招，fresh = 还没算过正负帧，stun = 对手最后一次还在硬直里的时刻
local neutral, neu = cfg.neutral, { dir = 0, left = 0, hold = 0, charged = 0, t = 0, stun = 0, down = 0, down_t = 0, jump_t = -9999, jumped = 0 }
if neutral then
    local function ints(k) for i, v in ipairs(k or {}) do k[i] = int(v) end return k end
    for _, o in ipairs(neutral.pokes) do
        for _, k in ipairs({ "action", "bits", "contact", "min", "max", "damage" }) do o[k] = int(o[k]) end
        o.s = { action = o.action, bits = o.bits, contact_at = o.contact, clips = { hit = ints(o.hit), block = ints(o.block) }, stops = {} }
        if o.action == 615 then o.s.bits, o.s.hold = o.bits | BACK, BACK | DOWN end      -- 蹲轻拳：从头到尾按住后下，后面的百贯落 / 头锤才有蓄力
        for _, k in ipairs({ "hit", "smash", "smash3", "head", "head3" }) do      -- 蹲轻拳这几套蓄力只能凑到 42~49 帧（41 以上必出），等满 50 就取消不出来
            if o.action == 615 and o[k] then ints(o[k]).need = 42 end
        end
    end
    -- 只用来确反的重拳：近的直接取消，远的绿冲（同差合）
    neutral.punish = { { s = combo_cfg.hp, contact = 9, min = 0, max = 140, damage = 2820 },
                       { s = combo_cfg.hp, contact = 11, min = HP_CANCEL + 1, max = 240, damage = 2400, drive = 10000 } }
    for _, o in ipairs(neutral.pokes) do neutral.punish[#neutral.punish + 1] = o end
    neutral.stomp.min, neutral.hyakkan.frame = int(neutral.stomp.min), int(neutral.hyakkan.frame)
    ints(neutral.stomp.inputs) ints(neutral.hyakkan.inputs)
    local d = neutral.drive_rush
    d.min, d.max, d.drive = int(d.min), int(d.max), int(d.drive)
    d.pre = ints(d.inputs)
    d.s = { action = 603, bits = 0, contact_at = 9, clips = { hit = ints(d.hit), block = ints(d.block), block_low = ints(d.block_low) }, stops = {} }
    -- 绿冲下中脚：打中第 31 帧能动，接站重拳（第 40 帧打中，对手第 41 帧能动），后面就是站重拳那一套。被防我早 2 帧。
    -- 站重拳要在 147 以内才能取消，所以远处起手要多冲一会儿再出脚（low_pre）；还是打远了就接站中拳 > 重百裂（far）
    local l = neutral.drive_rush_low
    l.min, l.max, l.drive, l.own = int(l.min), int(l.max), int(l.drive), true
    local hit = ints(l.hit)
    for _, v in ipairs(combo_cfg.hp.clips.hit) do hit[#hit + 1] = v end
    l.s = { action = 633, bits = 0, contact_at = 8, clips = { hit = hit, far = ints(l.far) }, stops = { hit = 11 } }
end

local gBattle = sdk.find_type_definition("gBattle")
local f_input, f_player, f_game = gBattle:get_field("Input"), gBattle:get_field("Player"), gBattle:get_field("Game")
local f_chronos = gBattle:get_field("Chronos")
local f_team = gBattle:get_field("Team")

local function opponent_type()
    return f_player:get_data(nil):get_field("mPlayerType"):get_element(opp_slot):get_field("mValue")
end

local function my_team()
    return f_team:get_data(nil):get_field("mcTeam"):get_element(my_slot)
end

local log = io.open(DIR .. "parry_log.csv", "w")
log:write("stage_timer,opp_action,main,known_contact,known_guard,contact_at,guard_seen,press_at,dir,me_before,outcome,my_actions,dist,multi,hits,each,proj,pred,rate\n")
log:flush()
local combo_log = io.open(DIR .. "parry_combo_log.csv", "w")
combo_log:write("stage_timer,result,starter_after,actions,combo,starter,dist,ender\n")
combo_log:flush()

-- 记住的表：table[角色 ID 字符串][动作 ID 字符串] = { contact = 实际打到的帧, guard = GuardBit }
local learned = json.load_file(DIR .. "parry_table.json") or {}
local function entry_of(char, action, create)
    local c = learned[tostring(char)]
    if not c then
        if not create then return nil end
        c = {}
        learned[tostring(char)] = c
    end
    local e = c[tostring(action)]
    if not e and create then
        e = {}
        c[tostring(action)] = e
    end
    return e
end

-- 记一个飞行道具样本：出招时距离 dist，出招后第 t 帧打到我
local function add_shot(char, id, dist, t)
    local e = entry_of(char, id, true)
    e.proj = true
    e.shots = e.shots or {}
    for i = #e.shots, 1, -1 do                     -- 同一个距离只留最新的
        if math.abs(e.shots[i].d - dist) <= 2 then table.remove(e.shots, i) end
    end
    e.shots[#e.shots + 1] = { d = dist, t = t }
    if #e.shots > 16 then table.remove(e.shots, 1) end
    if not e.reach or dist > e.reach then e.reach = dist end
    json.dump_file(DIR .. "parry_table.json", learned)
end

-- 按距离估飞行道具出招后第几帧打到我；估不了返回 nil
local function predict(e, dist)
    if not e.shots or #e.shots == 0 then return nil end
    local s = {}
    for i, v in ipairs(e.shots) do s[i] = v end
    table.sort(s, function(a, b) return a.d < b.d end)
    -- 3 个以上样本、打到的帧都一样：这一招跟距离无关（实测 JP 的 1211：直接出现在我脚下，距离 351..490 都是第 153 帧）
    local lo, hi = s[1].t, s[1].t
    for _, v in ipairs(s) do lo, hi = math.min(lo, v.t), math.max(hi, v.t) end
    if #s >= 3 and hi - lo <= 1 then return hi end
    local i = 1                                   -- s[i] 是距离不小于 dist 的第一个样本
    while i <= #s and s[i].d < dist do i = i + 1 end
    local a, b                                     -- 用哪两个样本连线
    if i > 1 and i <= #s then a, b = s[i - 1], s[i]
    elseif #s >= 2 and i == 1 then a, b = s[1], s[2]
    elseif #s >= 2 then a, b = s[#s - 1], s[#s] end
    if a and b.d - a.d >= 10 then
        return a.t + (b.t - a.t) * (dist - a.d) / (b.d - a.d)
    end
    local near = s[math.min(i, #s)]                -- 连不了线：距离差不多的样本直接用
    if i > 1 and (i > #s or dist - s[i - 1].d < near.d - dist) then near = s[i - 1] end
    if math.abs(near.d - dist) <= 5 then return near.t end
    return nil
end

local prev = nil
local tick = 0            -- 逻辑帧计数
local shot_src = nil      -- 对手最近出的一招（动作已经结束后才打到我的飞行道具，算在它头上）
local atk = nil           -- 对手当前这一招
local next_bits = nil     -- 下一帧要写进我方输入的按键（归一化）；nil 表示不写
local pends = {}          -- 还在路上的飞行道具：对手放完又出了新招，剩下几下在这里单独卡
local frozen = false      -- 这一帧世界是不是冻结着
local pend_bits = nil     -- 为了它们下一帧要按的键；有的话盖过 next_bits
local input_mask = 15     -- 写的时候覆盖我方输入的哪些位：15 = 只管方向，1023 = 方向和攻击键全管（连招时）
local combo = nil         -- 精防后正在打的连招
local opp_strike = false  -- 对手当前这个动作里出现过打击框
local last_opp = nil      -- 对手的上一个动作：{ id, strike }
local idle = 0            -- 自测：双方连续站着不动的帧数
local oki = nil           -- 对手这一次起身：{ T = 它能动的那一帧, opt = 选的哪一种, done = 已经试过了 }
local launched, last_timer = false, 0   -- 这一回合抛起过没有；上一帧的回合计时（变小了就是新回合）
local stock = false       -- 我方有没有存着强化
local wh = nil            -- 对手当前这一招，差合用：{ id, act, free, strike, touched, tried }
local okiplay = nil       -- 正在按投 / 指令投：{ opt, k, actions, T, dist }
local evade = nil         -- 正在跳起来躲指令投：{ phase = "jump" / "air" / "land", t, actions }
local impact = nil        -- 对手这一次迸放：{ opt = 选的应对, at = 生效动作想在第几帧出现, done = 已经出手了 }
local impactplay = nil    -- 正在按反迸 / SA / 对空：{ opt, seq, k, actions, at, dist }
local aa = nil            -- 对手这一次跳：{ go = 要不要对空, at = 重头锤想在离落地几帧时按, done }
local recent = {}         -- 对手最近出的几招（角色:动作），数同一招重复了几次
local last_alive, render = 0, 0

local function finish(a)
    a = a or atk
    -- 多段：记下这次每一下打到我的帧，总是用最新的一次。
    -- 每一下第几帧打到取决于我方当时的状态（实测春丽 1215：按住防是 95/98/101/104…；第一下精防后松开，98 那一下碰不到我，
    -- 下一下变成 102）。所以要用"上次按这个打法实际打到的帧"，一次次修正：每次能多对上一下。
    -- 离得远时第一下打不到（本田的百贯落：188 以外第 10 帧那下常常碰不到，只有第 38 帧落下来的那下）：记下从多远起会这样
    if a.contacts and a.contacts[1] then
        local e = entry_of(a.char, a.first_id, true)
        if e.hits and #e.hits >= 2 and not e.proj then
            if math.abs(a.contacts[1] - e.hits[2]) <= 2 and a.contacts[1] - e.hits[1] >= 8 then
                e.skip = math.min(e.skip or 9999, a.dist)
            elseif e.skip and math.abs(a.contacts[1] - e.hits[1]) <= 2 and a.dist > e.skip + 15 then e.skip = a.dist end
        end
    end
    -- 只在这次不比记着的那次差时才更新（比的是开头连续精防了几下），免得一次状态不对的尝试（比如开头我方还在硬直里）
    -- 把已经学好的帧冲掉。连续 3 次都更差，说明记着的不适用了（比如距离变了），就换成最新的。
    if a.contacts and #a.contacts >= 2 then
        local e = entry_of(a.char, a.first_id, true)
        local p = #((a.each or ""):match("^P*"))
        if a.cut and e.hits and #a.contacts < #e.hits then
            -- 后面几下还没打完，对手就出了新招（JP 的 1211 放完能接着动）：这次只看到开头几下，不拿它冲掉记着的
        elseif not e.hits or p >= (e.lead_p or 0) or (e.miss or 0) >= 2 then
            e.hits, e.lead_p, e.miss = a.contacts, p, 0
        else
            e.miss = (e.miss or 0) + 1
        end
        json.dump_file(DIR .. "parry_table.json", learned)
    end
    log:write(string.format("%s,%d,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%d,%s,%d,%s,%s,%s,%s\n", tostring(f_game:get_data(nil):get_field("stage_timer")),
        a.first_id, tostring(a.main), tostring(a.known_contact), tostring(a.known_guard), tostring(a.contact_at),
        tostring(a.guard_seen), tostring(a.press_at), tostring(a.dir), tostring(a.me_before), a.outcome or "none",
        table.concat(a.my_actions, ">"), a.dist, tostring(a.multi), a.hits, a.each or "", tostring(a.proj),
        tostring(a.proj and a.plan and a.plan[1] or nil), tostring(a.rate)))
    log:flush()
    if a == atk then atk = nil end
end

local function combo_end(result)
    combo_log:write(string.format("%s,%s,%s,%s,%d,%s,%s,%s\n", tostring(f_game:get_data(nil):get_field("stage_timer")),
        result, tostring(combo.starter_after), table.concat(combo.actions, ">"), combo.hits,
        tostring(combo.s and combo.s.action), tostring(combo.dist), tostring(combo.ender)))
    combo_log:flush()
    combo = nil
end

-- 抛起之后接哪一种。先挑出现在做得到的：SA 槽、斗气够（drive 是至少要有的量，绿冲取消不够 3 格会虚损），强化对得上，
-- 对手离背后的版边不超过 wall（有的后续只有版边接得上：百裂会把人推远，版中 SA1 打空）。
--   能打死：用 SA 槽最少的，一样多就用斗气最少的（为了打死可以虚损），再一样就用表里靠前的（百贯落在头锤前面）。
--   打不死：SA 不用。没有相扑魂、对手血量不少于 charge_vital、斗气 1 格以上（正好 1 格会虚损）时，有 charge 的机会攒一个：
--   裸绿冲中拳 > 派生（670）> 派生打中时按下+重脚，直接转成下下脚（976 / 977）。我早 13 帧能动，能接着压起身；
--   单独搓下下脚（974 / 975）要等派生收完，反而对手早 6 帧；
--   否则版中用表里第一个（百贯落，打完离对手 114，能接着压起身；头锤打完离 319），版边用不花资源里伤害最高的。
-- 伤害是不打折时量的（近处重拳起手，后续 8 折）。965 那一下的折扣 q 是 1 时后续就是 8 折，否则比 q 再少约 1 折。
local function pick_ender(cur, drop, first)       -- 精防后的连招也走这里：绿冲收尾只在能打死时才会选到
    local q = drop / DASH_DAMAGE
    local scale = q > 0.95 and 1 or math.max(q - 0.1, 0.1) / 0.8
    local vital = demo_vital or cur.opp_vital
    local wall = cur.opp_x > cur.me_x and STAGE - cur.opp_x or STAGE + cur.opp_x
    local best, charge, corner = nil, nil, enders[1]
    for _, e in ipairs(enders) do
        if not e.ground and cur.super >= e.super * 10000 and cur.drive >= e.drive and (e.stock == nil or e.stock == stock) and wall <= (e.wall or 9999) then
            if cfg.ender == e.name then return e, false end          -- 自测：指定一种
            if e.charge then charge = e
            elseif drop + e.damage * scale >= vital
                and (not best or e.super < best.super or (e.super == best.super and e.drive < best.drive)) then best = e end
            if e.super == 0 and e.drive == 0 and e.damage > corner.damage then corner = e end
        end
    end
    if best then return best, true end
    if charge and vital >= tune.charge_vital and roll(first and tune.charge_first or tune.charge) then return charge, false end
    return wall <= CORNER and corner or enders[1], false
end

-- 起手招出来了没有：存着强化时站重拳是 606、蹲中脚是 634
local STOCK_ACTION = { [605] = 606, [633] = 634 }
local function is_starter(a, s) return a == s.action or a == STOCK_ACTION[s.action] end

-- 精防之后每帧调用：先连按起手招，起手招出来后等结果，再放片段。
-- 不花斗气的后续，在够得到的里面按权重抽一个
local function dry_pick(action, dist)
    local total, list = 0, {}
    for _, o in ipairs(dry[tostring(action)] or {}) do
        if dist <= o.max and stock and o.hands then return o.keys end      -- 有相扑魂：强化百裂后面还能接
        if dist <= o.max then total = total + o.weight list[#list + 1] = o end
    end
    local r = math.random() * total
    for _, o in ipairs(list) do
        r = r - o.weight
        if r <= 0 then return o.keys end
    end
    return nil
end

-- 远处的重拳打中后接什么：只有确反康才有得接。有斗气就裸绿冲，没有就直接相扑步 / 头锤
local function far_hp_clip(cur, c)
    if not cur.punish then return nil end
    if cur.drive >= 10000 then return c.dist <= FAR_HP and c.s.punish_hp or c.s.punish_mp end
    return dry_pick(605, cur.dist)
end

-- 百贯落要先按住下、头锤要先按住后。游戏最少约 40 帧（录像：41 帧以上都出，39 帧以下全变成跳），这里要求 tune.charge_need（用户定的 50）。
-- 片段里第一次按上之前一共按住了几帧下；片段一开头就按着的话，加上之前已经按住的。没有按上的片段算够
local function charged(clip)
    for i, v in ipairs(clip) do
        if v & UP ~= 0 then
            local j, n = i - 1, 0
            while j > 0 and clip[j] & DOWN == 0 and i - j <= 3 do j = j - 1 end
            while j > 0 and clip[j] & DOWN ~= 0 do j, n = j - 1, n + 1 end
            return n + (j == 0 and neu.down or 0) >= (clip.need or tune.charge_need)
        elseif clip.need and v & 14 == 4 then                              -- 蹲轻拳 > 头锤：到按前为止一共拉了几帧后
            return i - 1 + neu.hold >= clip.need
        end
    end
    return true
end

-- 片段的下一帧要出百贯落 / 头锤了：能出返回 "ok"，再按几帧就够返回 "wait"，出不来返回 "no"（不是这两招也是 "ok"）
local CHARGE_WAIT = 8
local GRAB_AT = 31         -- 站中拳被防的片段（assist_clips.json 603.block）里，63214 的第一个方向是第几帧
local function charge_check(c, cur)
    local need = c.clip.need or tune.charge_need
    local bits, held = next_bits, nil
    if bits & UP ~= 0 and not neu.up then
        if cur.me >= 600 and cur.me < 700 and not c.conn then return "no" end      -- 前面那一拳打空了，取消不出来，按上就是跳
        held = tick - neu.down_t <= 10 and neu.down or 0
        if held < need and neu.down_t < tick then return "no" end      -- 已经松开了，补不了
    elseif bits & 14 == 4 and neu.hold > 0 then                                    -- 后松开、按前：后面几帧有拳就是头锤
        for i = 1, 5 do
            local v = c.clip[c.offset + i]
            if v and v & 14 == 4 and v & 112 ~= 0 then held = neu.hold break end
        end
    end
    if not held or held >= need then return "ok" end
    return need - held <= CHARGE_WAIT and "wait" or "no"
end

local function combo_step(cur, was)
    local c = combo
    input_mask = 1023
    if cur.me ~= was.me then c.actions[#c.actions + 1] = cur.me end
    -- 中拳还没打到人，我先被打中了。被打飞的命中受击计时器不变，要看体力（实测 22 号角色的 1027：
    -- 第一下精防后第二下把我打飞，之前没认出来，连招只记成"中拳打空"，这一招也一直没被标成多段）
    -- 等对手落地时我是拉着后的，被防住的一下也算被打断。
    if not c.clip and (cur.dmg > was.dmg or cur.vital < was.vital or cur.grd > was.grd) then
        -- 躲指令投落地后 / 压起身 / 自测起手时被打：没有"刚才精防的那一招"可记
        if c.jump or c.kind then combo_end((c.jump and "jump" or c.kind) .. "_hurt") return end
        local same = cur.opp == c.id               -- 还是刚才精防的那一招
        local e = entry_of(c.char, c.id, true)
        local result = "stuffed"
        if same and not c.multi then
            e.multi, result = true, "stuffed_multi"            -- 单段招其实是多段：下次一下一下记
        elseif same then
            e.hits, e.lead_p, result = nil, nil, "stuffed_more" -- 记着的几下不全，后面还有：忘掉，下次只防着重新记全
        elseif c.multi then
            e.chain, result = true, "stuffed_chain"            -- 这一招后面还连着别的招（1027 接 1028）：它之后不抢
        end
        json.dump_file(DIR .. "parry_table.json", learned)
        combo_end(result)
        return
    end
    local hits = my_team():get_field("mComboCount")
    if hits > c.hits then c.hits = hits end
    if cur.me ~= was.me then c.conn = false end                                    -- 现在这一下打到人没有
    if cur.opp_vital < was.opp_vital or cur.opp_dmg > was.opp_dmg or cur.opp_grd > was.opp_grd then c.conn = true end

    if c.clip and cur.opp_vital < was.opp_vital then c.drop = was.opp_vital - cur.opp_vital end   -- 最近一下的伤害
    if c.clip and cur.me == LAUNCH and was.me ~= LAUNCH and hits > 0 and c.drop then
        local e, kill = pick_ender(cur, c.drop, not launched)
        launched = true
        if e then c.clip, c.offset, c.hold, c.tail, c.ender = e.keys, 0, nil, e.charge and CHARGE_TAIL, e.name .. (kill and "!" or "") end
    end
    -- 强化百裂打中了，不管前面是哪一套（抛起后的由 pick_ender 排好了，不动它）：
    -- 对手浮空（中拳 TC 之后）接头锤；在地面接蹲轻拳两次 > 百贯落（我早 4 帧，头锤来不及；反过来浮空时蹲轻拳打空。2026-12-22 用户示范 + 实测）
    if c.clip and not c.ender and cur.me == POWER_HANDS and was.me ~= POWER_HANDS and hits > 0 then
        for _, e in ipairs(enders) do
            if e.name == "phands_head" and cur.opp_air then
                c.clip, c.offset, c.hold, c.ender, c.ground = { table.unpack(e.keys, 53) }, 0, nil, e.name, true
            elseif e.ground and not cur.opp_air then
                c.clip, c.offset, c.hold, c.ender = e.keys, 0, nil, e.name
            end
        end
    end
    if c.clip then
        if c.hold and c.hold > 0 and c.offset >= c.hold_at then
            c.hold = c.hold - 1                    -- 停顿比录的时候长：录的停顿结束的那一帧多按住这么多帧
        else
            c.offset = c.offset + 1                -- 下一帧是片段的第 offset 帧（结果那一帧是第 0 帧）
        end
        next_bits = c.clip[c.offset + 1]
        -- 中拳被防 > 绿冲 > 指令投：对手防御硬直剩 8 帧时开始搓，正好它能动就抓到（录像 31 次全中）。
        -- 对手虚损时硬直多 4 帧，照原来的时机搓会抓空（剩 12 帧那次没抓到）：等到剩 8 帧再搓
        if c.clip == combo_cfg.mp.clips.block and c.offset == GRAB_AT and cur.opp_grd > 8 then
            c.offset = c.offset - 1
            next_bits = 0
        end
        local ok = next_bits and charge_check(c, cur) or "ok"
        if ok == "wait" then
            c.offset = c.offset - 1
            next_bits = BACK | (neu.down_t == tick and DOWN or 0)
        elseif ok == "no" then
            combo_end(c.result .. "_nocharge")
            next_bits = BACK | DOWN
            return
        end
        if c.ground and next_bits and c.offset >= HEAD_AT and next_bits & 64 ~= 0 then
            if c.mid_head == nil then c.mid_head = cur.dist > HEAD_FAR end      -- 第一次按的时候定下来
            if c.mid_head then next_bits = next_bits & ~64 | 32 end
        end
        local tail = c.offset - #c.clip
        -- 百裂打完我早 8 帧能动（对手还在硬直里，连段数没归零）：能动了就交回去，来得及再连一下
        local hands_done = c.kind == "neu" and is_hands(cur.me) and cur.ready
        -- 片段放完、我能动、对手已经倒地或者站好了：马上交回去接着压，不等 TAIL_FRAMES（头锤收尾后白站过 85 帧）
        if not next_bits and tail >= 1 and is_free(cur.me) and not cur.me_air and (cur.opp < 20 or cur.opp >= 300 and cur.opp < 480) then
            combo_end(c.result)
            return
        end
        if not next_bits and tail >= (c.tail or TAIL_FRAMES) and (hits == 0 or tail >= TAIL_MAX or hands_done) then combo_end(c.result) end
        return
    end
    if not c.since then
        -- 同一招接着再出时动作号不变：还是上一次没收完的那一下就不算（帧数比我开始按的时间还长），不然一直不按键，空站十几帧
        if c.s and is_starter(cur.me, c.s) and cur.me_frame <= c.t then
            c.since, c.starter_after = 0, c.starter_after or c.t
        else
            -- 精防之后对手要飞起来再落地的招（升龙、旋风腿）：立刻出中拳只会打空，拉着后等它落地再出，落地后收招很长。
            -- 实测 22 号角色的升龙 964：第 5 帧精防时人还在地上，第 7 帧起飞，第 52 帧落地，落地后还有 23 帧收招。
            -- 哪些招要等是学来的（c.land，见下面中拳打空的地方）。其它的招立刻出中拳：精防跳入攻击后等落地就慢了，
            -- 对手落地的收招很短（实测 3~4 帧就落地，中拳第 9 帧才打到），用户确认跳入攻击必须立刻出。
            -- 世界冻结的那 60 帧不算在等的时间里。
            local waiting = c.land and not c.landed and (c.wait or 0) < AIR_WAIT
            if waiting then
                if cur.opp_air then c.air = true
                elseif c.air then c.landed, waiting = true, false end   -- 见过它在空中，现在落地了
            end
            if waiting then
                if not frozen then c.wait = (c.wait or 0) + 1 end
                next_bits = BACK
                return
            end
            -- 起手招在开始按的这一刻按距离定：站重拳只有近的时候打中才能取消接连招，远了改用站中拳。
            -- 实测 2026-12-14（tools/reach.py，对站着的本田）：站重拳距离 147 以内第 9 帧打到、能取消，
            -- 150 以上第 10 / 11 帧才打到、取消不出来，206 以上打不到；站中拳 220 以内打得到（都能取消），221 以上打不到。
            -- 对手在空中（跳入攻击）时用中拳：它落地后多半防得住，被防的后续只给中拳录了。
            if not c.s then
                local near = combo_cfg.hp and cur.dist <= combo_cfg.hp_range and not cur.opp_air
                c.s, c.dist = near and combo_cfg.hp or combo_cfg.mp, cur.dist
            end
            c.t = c.t + 1
            if cur.me == 501 then c.rush = true end
            if c.pre and c.t == 7 and cur.me == 1 then combo = nil return end      -- 回合刚开始的几帧游戏不收方向："前"没按进去，再按下去只会出斗气防御
            if c.pre and c.t > 22 and not c.rush then combo_end("neu_no_starter") return end     -- 绿冲没出来（按中拳前还没进 501）：不往下按，免得裸出中拳
            if c.pre and c.t <= #c.pre + 10 then next_bits = c.pre[c.t] or 0 return end      -- 绿冲中拳：整串照按
            if c.t > ((c.kind == "whiff" or c.kind == "neu") and 8 or STARTER_TRIES) then combo_end((c.kind and c.kind .. "_" or "") .. "no_starter") return end
            -- 先松开一帧再按（中拳在精防时就按着，不松开不算新按下），之后按 2 帧松 1 帧
            next_bits = c.t % 3 == 1 and (c.s.hold or 0) or c.s.bits
            return
        end
    else
        c.since = c.since + 1
    end
    if c.s and c.s.hold then next_bits = c.s.hold end
    if c.pre then next_bits = BACK end              -- 等结果时也拉着后：被防后要接头锤，蓄力不能断
    local result = nil
    if cur.opp_dmg > was.opp_dmg then result = "hit"
    elseif cur.opp_grd > was.opp_grd then result = "block"
    elseif c.since >= c.s.contact_at + ((c.kind == "whiff" or c.kind == "neu") and 4 or combo_cfg.whiff_margin) or not is_starter(cur.me, c.s) then result = "whiff" end
    if not result then return end
    if c.wake then c.starter_after = tick - c.wake end   -- 压起身：日志里记对手能动后第几帧打到（0 = 第一帧）
    -- 中拳打空时对手在空中，而且精防的是必杀技（动作号 900 以上；跳入的普通技不算）：记下这一招精防后要等落地
    if result == "whiff" and cur.opp_air and c.id and c.id >= 900 and not c.land then
        entry_of(c.char, c.id, true).land = true
        json.dump_file(DIR .. "parry_table.json", learned)
        combo_end("whiff_air")
        return
    end
    local clip, stop = c.s.clips[result], c.s.stops[result]
    if c.kind == "whiff" then
        local e = entry_of(c.char, c.wid, true)
        e.pun = e.pun or {}
        local p = e.pun[c.key] or {}
        e.pun[c.key] = p
        if result == "hit" then
            p.hit = math.max(p.hit or 0, c.dist)
            if p.miss and p.miss <= c.dist then p.miss = nil end
            if c.key == "hp" and c.dist > HP_CANCEL then
                clip, stop = far_hp_clip(cur, c), nil
            elseif c.key == "cmp" then
                clip, stop = dry_pick(619, cur.dist), nil
            end
        elseif result == "whiff" then
            p.miss = math.min(p.miss or 999, c.dist)
            if p.hit and p.hit >= p.miss then p.hit = nil end
        else
            e.late = (e.late or 0) + 2
        end
        json.dump_file(DIR .. "parry_table.json", learned)
    end
    if c.kind == "neu" and result == "block" and not c.pre and not cur.opp_low and not roll(tune.block_hands) then clip = nil end
    if c.kind == "neu" and result == "hit" and c.poke.own then                        -- 绿冲下中脚：有没有相扑魂都是自己这一套
        if cur.dist > 125 then clip = c.s.clips.far end
    elseif c.kind == "neu" and result == "hit" and c.poke.drc and cur.drive >= tune.drc_drive and not stock then
        clip, stop = combo_cfg.mp.clips.hit, combo_cfg.mp.stops.hit
    elseif result == "hit" and c.s ~= combo_cfg.hp and (cur.drive < tune.drc_drive or (not c.kind and not c.jump) or (stock and c.kind) or (c.kind == "neu" and c.poke.drc)) and dry[tostring(c.s.action)] then
        clip, stop = dry_pick(c.s.action, cur.dist), nil                          -- 虚损、精防之后（伤害打折，不值得花 3 格绿冲取消）、有相扑魂，或者斗气不够绿冲取消
    elseif result == "block" and cur.drive < tune.drc_drive and c.kind ~= "neu" then
        clip = nil                                                                -- 斗气不够（或虚损），中拳被防后的绿冲指令投用不了：把控制交回去，按实时正负帧接着打
    elseif c.kind == "neu" and result == "block" and cur.opp_low then
        clip = c.s.clips.block_low or (roll(tune.block_hands) and clip or nil)         -- 蹲着防：站重脚第二下会从头上过去，换站重拳（中间有空隙：赢站轻拳，输给一点不慢的蹲轻拳）
    end
    if c.kind == "neu" and c.s == combo_cfg.hp and c.dist > HP_CANCEL then             -- 防住后的远距离确反
        clip, stop = result == "hit" and far_hp_clip(cur, c) or nil, nil
    end
    -- 立回的中拳被防：先抽要不要花 3 格绿冲，抽中了就和压起身的中拳用同一套（下面接着抽指令投还是打击）
    if c.kind == "neu" and result == "block" and c.poke.name == "mp" and cur.drive >= tune.drc_drive and roll(tune.neu_drc) then
        clip, stop = combo_cfg.mp.clips.block, combo_cfg.mp.stops.block
    end
    -- 中拳被防 > 绿冲：指令投怕跳，和重脚两段 > 头锤（重脚第 37 帧打到，对手第 39 帧才能动，跳不掉）换着来
    if result == "block" and clip and clip == combo_cfg.mp.clips.block and combo_cfg.mp.block_hk
        and not roll(neu.jumped == 0 and tune.drc_grab or neu.jumped == 1 and tune.drc_grab_jump1 or tune.drc_grab_jump2) then
        clip, stop = cur.opp_low and combo_cfg.mp.block_hp or combo_cfg.mp.block_hk, nil
    end
    -- 蹲轻拳被防：再一下蹲轻拳，取消百贯落或头锤（打中的话 hit 里本来就是蹲轻拳 > 百贯落）
    if c.kind == "neu" and result == "block" and c.poke.smash and roll(tune.clp_smash) then
        local k = roll(tune.clp_head) and "head" or "smash"                       -- 蓄力不够就多打一下蹲轻拳
        local o = charged(c.poke[k]) and c.poke[k] or c.dist <= 90 and charged(c.poke[k .. "3"]) and c.poke[k .. "3"]
        if o then clip, stop = o, nil end
    end
    if clip and not charged(clip) then                                                 -- 蹲轻拳起手，下没蓄够：改接轻百裂
        for _, o in ipairs(neutral and neutral.pokes or {}) do
            if o.name == "clp_far" and c.poke and c.poke.name == "clp" then clip, stop = o.s.clips.hit, nil end
        end
    end
    if c.jump then result = c.jump .. (result == "hit" and "" or "_" .. result) end   -- 躲指令投之后的：日志里带上空中重拳的结果
    if c.kind then result = c.kind .. "_" .. result end                               -- 压起身 / 自测起手
    if not clip then combo_end(result .. "_no_clip") return end
    c.result, c.clip, c.offset = result, clip, 1
    if c.kind == "neu" then c.tail = 1 end                                            -- 放完就把控制交回去，好防
    -- 起手招打中时双方的停顿可能比录的时候长，后面整套跟着晚，片段照原来的钟放就对不上了。
    -- 实测 2026-12-14：站重拳普通打中停 13 帧（录的），精防后是确反康，停 25 帧；晚的 12 帧让最后的
    -- "上前+重脚"早按了 11 帧，蓄力跳压（948）变成了普通前跳（34 > 37 > 40）。站中拳两种情况都是 11 帧。
    -- 停顿里按的取消指令游戏会留到停顿结束，所以只要在录的停顿结束的地方多等上差的这几帧。
    if stop and cur.my_stop > stop then c.hold_at, c.hold = stop, cur.my_stop - stop end
    next_bits = clip[2]
end

-- 对手这一帧的打击框里的 GuardBit（没有打击框返回 nil）。威胁框（TypeFlag 0）不算。
local function strike_guard(param)
    local infos = param:get_field("Collision"):get_field("Infos")
    local items, size = infos:get_field("_items"), infos:get_field("_size")
    for i = 0, size - 1 do
        local info = items:get_element(i)
        if info:get_type_definition():get_full_name() == "nAction.AtckInfo" and info:get_field("TypeFlag") ~= 0 then
            return info:get_field("GuardBit")
        end
    end
    return nil
end

-- 对手这一帧身上的攻击框：有没有打击框；有没有"抓住之后的伤害框"。
-- 后者的样子是实测出来的（2026-12-14，探测记录里 5 个例子全一样，别的框没有这样的）：
--   AtckInfo，TypeFlag == 0、GuardBit == 0、HitID == 65535。出现在抓住之后的投掷动画里：
--   22 号角色的 1088（空中投 1087 抓住后）、1232（CA 1231 抓住后）；20 号角色的 984 / 994 / 999（指令投 983 / 993 / 998 抓住后）。
-- 投技本身出手那几帧的框没找到（普通投 715、1087、983 身上什么都没有），所以只能等被抓住一次之后才认得出。
local function scan_boxes(param)
    local infos = param:get_field("Collision"):get_field("Infos")
    local items, size = infos:get_field("_items"), infos:get_field("_size")
    local strike, lock = false, false
    for i = 0, size - 1 do
        local info = items:get_element(i)
        if info:get_type_definition():get_full_name() == "nAction.AtckInfo" then
            if info:get_field("TypeFlag") ~= 0 then strike = true
            elseif info:get_field("GuardBit") == 0 and info:get_field("HitID") == 65535 then lock = true end
        end
    end
    return strike, lock
end

local rev, rev_go = nil, false       -- 凹无敌，见 rev_step
-- 差合：每帧看对手这一招的打击框。挥空的招结束时记下打击框最后一帧和能动的帧。
local function whiff_end()
    if wh and wh.act and not wh.touched and not wh.tried then
        local e = entry_of(wh.char, wh.id, true)
        local last = math.max(e.act_end or 0, wh.act)
        if e.act_end ~= last or e.free ~= wh.free then
            e.act_end, e.free = last, wh.free
            json.dump_file(DIR .. "parry_table.json", learned)
        end
    end
    wh = nil
end

local function whiff_track(cur, was, param, mp)
    if cur.opp < attack_min or (cur.opp >= 715 and cur.opp <= 729) then whiff_end() return end
    local moved = cur.opp ~= was.opp
    if not wh or cur.frame < was.frame or (moved and cur.frame ~= was.frame + 1) then
        whiff_end()
        wh = { id = cur.opp, char = opponent_type() }
    end
    local ok, g = pcall(strike_guard, param)
    wh.strike = ok and g ~= nil
    if wh.strike then wh.act = cur.frame end
    wh.free = mp:get_field("margin_start_frame"):get_field("v") // 65536
    if cur.dmg > was.dmg or cur.vital < was.vital or cur.grd > was.grd or cur.my_stop > was.my_stop then wh.touched = true end
end

-- 现在能不能差合、用哪一拳。能动的动作：20 以下，以及没被打到时的防御架势（150~179）
local function whiff_pick(cur)
    if rev then return nil end
    if not wh or wh.touched or wh.tried or wh.strike or cur.opp_air or #pends > 0 then return nil end
    if cur.grd > 0 or cur.dmg > 0 or cur.my_stop > 0 or not (is_free(cur.me) or (cur.me >= 150 and cur.me <= 179)) then return nil end
    local e = entry_of(wh.char, wh.id, false)
    if not e or not e.act_end or e.proj or cur.frame <= e.act_end then return nil end
    local left = e.free - (e.late or 0) - 1 - cur.frame
    for _, o in ipairs(PUNISH) do
        local p = e.pun and e.pun[o.key] or {}
        local reach = cur.dist <= (p.hit or 0) or (cur.dist <= o.max and cur.dist < (p.miss or 999))
        if reach and left >= (cur.dist <= HP_CANCEL and o.near or o.far) then return o end
    end
    return nil
end

-- 压起身选哪一种：在距离够得到的几种里按权重随机
local function oki_pick(dist)
    local total, names = 0, {}
    for name, w in pairs(oki_w) do
        local o = OKI[name]
        if o and w > 0 and (not o.range or (o.lead and dist <= o.range)) then
            total = total + w
            names[#names + 1] = name
        end
    end
    table.sort(names)
    local r = math.random() * total
    for _, name in ipairs(names) do
        r = r - oki_w[name]
        if r <= 0 then return name end
    end
    return "wait"
end

-- 压起身的投 / 指令投：照 seq 按完，看我方有没有进入抓到的动作。
local function oki_step(cur, was)
    local o, def = okiplay, OKI[okiplay.opt]
    input_mask = 1023
    o.k = o.k + 1
    if o.k > 1 and cur.me ~= was.me then o.actions[#o.actions + 1] = cur.me end
    local result = nil
    if cur.dmg > was.dmg or cur.vital < was.vital then result = "hurt"
    elseif cur.me >= def.hit[1] and cur.me <= def.hit[2] then result = "hit"
    elseif o.k > #def.seq + 2 and (is_free(cur.me) or o.k > #def.seq + 90) then result = "miss" end
    if result then
        combo_log:write(string.format("%s,%s_%s_%s,%d,%s,0,nil,%d\n", tostring(f_game:get_data(nil):get_field("stage_timer")),
            o.kind or "oki", o.opt, result, tick - o.T, table.concat(o.actions, ">"), o.dist))
        combo_log:flush()
        okiplay = nil
        return
    end
    next_bits = def.seq[o.k] or 0
end

-- 对手马上按的话，最快第几帧能打到我。先按本田量的（蹲轻拳 133 以内，站轻拳 176，蹲中拳 192，再远是中拳），
-- 再看学来的表：这个角色有更快、又从这么远打到过我的普通技，就用那个，所以越打越准
local function neu_fast(d)
    local f = d <= 133 and 3 or d <= 176 and 4 or d <= 192 and 7 or 9
    local char = opponent_type()
    for id, e in pairs(learned[tostring(char)] or {}) do
        if tonumber(id) < 700 and e.contact and e.reach and e.reach >= d and not e.proj and e.contact < f then f = math.max(int(e.contact), 3) end
    end
    return f
end

-- 出一招。adv 不是 nil：上一招刚结束，我早 adv 帧能动。做了返回 true
local JUMPY = 480          -- 对手跳过之后这么多帧（8 秒）里不出贴身指令投
local function neu_attack(cur, adv, steal, sure)          -- sure：只出确反，没有就不出
    local total, list = 0, {}
    if adv and adv > 0 then                        -- 对手能动之前就打得到：确反 / 硬连，挑伤害最高的
        local best
        local e = entry_of(opponent_type(), cur.opp, false)
        local far = e and e.proj and cur.dist > 205                   -- 发波的人收招时身子靠后：205 以外重拳够不着（216~239 全挥空）
        for _, o in ipairs(neutral.punish) do
            if not (far and o.s == combo_cfg.hp) and o.contact < adv and cur.dist >= o.min and cur.dist <= o.max and cur.drive >= (o.drive or 0)
                and (not best or o.damage > best.damage) then best = o end
        end
        if best then
            neu.left = 0
            combo = { t = 1, actions = {}, hits = 0, kind = "neu", s = best.s, poke = best, dist = cur.dist }
            combo_step(cur, cur)
            return true
        end
    end
    if sure then return false end
    for _, o in ipairs(neutral.pokes) do
        if cur.dist >= o.min and cur.dist <= o.max and (not adv or steal or o.contact - adv < neu_fast(cur.dist)) then
            total = total + o.weight
            list[#list + 1] = o
        end
    end
    if not adv or adv >= 0 or steal then           -- 贴近了站着不动的人：也会投
        -- 投占 neu_throw %、指令投占 neu_grab %，其余是拳脚。没有拳脚可出时那一份就是不出招
        local base = (total > 0 and total or 1) / (100 - tune.neu_throw - tune.neu_grab)
        if total == 0 then total = 1 list[1] = {weight = 1, none = true} end
        for _, k in ipairs({ "throw", "grab" }) do
            -- 对手刚跳过：贴身的指令投多半被跳掉，抓空要硬直 50 多帧
            if cur.dist <= OKI[k].range - 10 and not (k == "grab" and tick - neu.jump_t < JUMPY) then
                local w = base * tune["neu_" .. k]
                total = total + w
                list[#list + 1] = { weight = w, grab = k }
            end
        end
    end
    local r, pick = math.random() * total, nil
    for _, o in ipairs(list) do
        r = r - o.weight
        if r <= 0 then pick = o break end
    end
    if not pick or pick.none then return false end
    neu.left = 0
    if pick.grab then
        okiplay = { opt = pick.grab, k = 0, actions = {}, T = tick, dist = cur.dist, kind = "neu" }
        oki_step(cur, cur)
        return true
    end
    combo = { t = 1, actions = {}, hits = 0, kind = "neu", s = pick.s, poke = pick, dist = cur.dist }
    combo_step(cur, cur)
    return true
end

-- 刚防住对手一下、下一帧我就能动：看对手还剩几帧。main = 对手现在这个动作第几帧开始有判定。出招了返回 true
local function neu_turn(cur, main)
    if rev or cur.grd ~= 1 or cur.my_stop > 0 then return false end
    neu.left = 0                                   -- 硬直一完就重新决定，不接着走之前那一段
    if cur.opp_air then return false end
    -- 对手已经能动了（比如跳入被我防住、落了地）：吃亏，但也有机会抢一下
    if cur.opp < 600 or (cur.opp >= 650 and cur.opp <= 659) then return roll(tune.fight_back) and neu_attack(cur, -1, true) end
    -- 对手还有下一下要来：取消成了新的一招还没打到，或者多段招没打完
    if main and main > cur.frame then return false end
    if cur.opp ~= neu.by and main and main > 0 and main ~= neu.by_main then return false end
    local e = entry_of(opponent_type(), cur.opp, false)
    if e and e.multi and (not e.hits or e.hits[#e.hits] > cur.frame) then return false end
    local adv = cur.opp_margin - cur.frame - 1
    combo_log:write(string.format("%s,neu_turn,%d,,0,%d,%d,nil\n", tostring(f_game:get_data(nil):get_field("stage_timer")), adv, neu.by, cur.dist))
    combo_log:flush()
    if adv < 0 then return roll(tune.fight_back) and neu_attack(cur, adv, true) end
    if neu_attack(cur, adv) then return true end
    neu.dir, neu.left = 4, math.random(10, 18)     -- 占优势但没有抢得过又够得到的招：往前压
    return false
end

-- 防住飞行道具之后，对手收招还长就过去打它。精防飞行道具对手不停顿，我固定第 11 帧能动（录像里 60 次都是 11 / 13）；
-- 蓝防和普通防御要等硬直完。对手剩余 = 收招帧 - 当前帧。出手了返回 true，由调用的人结束 atk。
--   近处：重拳 / 中拳等（neu_attack 里的确反表）；240 以外：蓄好力出重头锤，出来后 20 帧（250）~ 31 帧（480）打到；
--   没蓄力、剩得很长（基本只有超必杀）：裸绿冲中拳，从开始按到打到 39 帧
local PROJ_FREE = 11
-- 精防波动后绿冲中拳。绿冲头 10 帧对手冻住，按对手的钟从精防到打到只要 31 帧左右；豪鬼 17~24 帧能动，马上再发波也要 8 帧起手，
-- 所以正好打在他起手上（2026-12-23 实测 244~306 全中）。绿冲要在精防硬直结束前按、按住不放，晚了会先出一段防御收招，慢 7 帧，撞上波；
-- 第一下前之前要松开方向（从后下直接推前不算）。
local PROJ_RUSH = { near = 200, far = 325, pre = {} }
for _, v in ipairs({ { 0, 2 }, { 4, 2 }, { 0, 2 }, { 292, 10 }, { 8, 8 }, { 40, 4 } }) do for _ = 1, v[2] do PROJ_RUSH.pre[#PROJ_RUSH.pre + 1] = v[1] end end
local function proj_turn(cur)
    local since = tick - atk.t0 - atk.contacts[#atk.contacts]
    local wait = atk.each:sub(-1) == "P" and PROJ_FREE - since or 0       -- 我还有几帧能动
    if wait <= 0 and not is_free(cur.me) then
        if since > 40 then atk.turned = true end
        return false
    end
    wait = math.max(wait, 0)
    local left, d = cur.opp_margin - cur.frame - 1, cur.dist              -- 从现在起对手还剩几帧
    if d > 240 and wait <= 1 and neu.hold >= tune.charge_need and left > 1 + math.ceil(20 + math.max(d - 250, 0) * 0.047) then
        combo = { actions = {}, hits = 0, kind = "neu", clip = { 8, 68, 68, 68, 68 }, offset = 0, tail = 1, result = "neu_proj_head", dist = d }
        combo_step(cur, cur)
        return true
    end
    local dr = neutral.drive_rush
    if atk.each:sub(-1) == "P" and wait == 7 and d > PROJ_RUSH.near and d <= PROJ_RUSH.far and cur.drive >= 20000 and roll(tune.proj_rush) then
        combo = { t = 0, actions = {}, hits = 0, kind = "neu", s = dr.s, poke = dr, pre = PROJ_RUSH.pre, dist = d }
        combo_step(cur, cur)
        return true
    end
    if d > 200 and d <= dr.max and wait <= 7 and cur.drive >= 20000 and left > 39 then
        combo = { t = 0, actions = {}, hits = 0, kind = "neu", s = dr.s, poke = dr, pre = dr.pre, dist = d }
        combo_step(cur, cur)
        return true
    end
    if wait > 0 then return false end
    atk.turned = true
    return left > 0 and neu_attack(cur, left)
end

-- 我现在能不能出招：站 / 蹲 / 走、没被打到的防御架势，或者自己这一招到了能动的帧
local function can_act(cur)
    if cur.dmg > 0 or cur.grd > 0 or cur.my_stop > 0 or cur.me_air then return false end
    return is_free(cur.me) or (cur.me >= 150 and cur.me <= 179) or ((cur.me >= 600 and cur.me < 800 or is_hands(cur.me)) and cur.ready)
end

-- 对手在空中：几帧后落地、落在我前面多远（负的 = 跳过头了）。算不出来返回 nil
local function landing(cur, was)
    if not was.opp_air then return nil end
    local side, vx = cur.opp_x > cur.me_x and 1 or -1, cur.opp_x - was.opp_x
    local y, vy, g, n = cur.opp_y, cur.opp_vy, was.opp_vy - cur.opp_vy, 0
    if g <= 0 then return nil end
    while y > 0 and n < 60 do vy = vy - g; y = y + vy; n = n + 1 end
    return n, (cur.opp_x + vx * n - cur.me_x) * side
end

-- 对手在出招，但现在打不到我，就不用干站着拉防（用户：不能愣在原地）。游戏提示有威胁（guard_pose_req）时一律防。
-- 返回 "free" 照常出招；"walk" 只走位；nil 要防
local PROJ_NEAR = 16       -- 飞行道具离打到还有这么多帧以内就停下来防
local function opening(cur, now, threat)
    if rev then return nil end
    if threat or atk.tail or atk.throw or not can_act(cur) then return nil end
    local e, plan = entry_of(atk.char, atk.first_id, false), atk.plan
    if atk.proj then
        if #atk.contacts >= (plan and #plan or 1) then return "free" end             -- 都防完了
        if not plan then return nil end
        if now > plan[#plan] + 10 then return "free" end                             -- 没打到我，过去了
        local h = plan[#atk.contacts + 1]
        return h - now > PROJ_NEAR and predict(e, atk.dist - 30) and "walk" or nil    -- 走近了还估得准才走
    end
    if wh and wh.strike then return nil end
    if e and (e.grab or (e.multi and not e.hits)) then return nil end
    local last = e and (e.hits and e.hits[#e.hits] or e.contact) or (atk.main and atk.main > 0 and atk.main) or nil
    if not last or now > last + 3 then return cur.opp_air and "walk" or "free" end   -- 没有判定的动作（架势、收招），或者该打到的那几下过去了
    if e and e.reach and cur.dist > e.reach + REACH_MARGIN then return "walk" end     -- 够不着
    return nil
end

-- 还在路上的飞行道具，最近的一下还有几帧打到
local function pend_gap()
    local gap = 999
    for _, p in ipairs(pends) do
        local now, last = tick - p.t0, p.contacts[#p.contacts] or -1
        for _, h in ipairs(p.plan) do
            if h > last and h >= now - 3 then gap = math.min(gap, h - now) break end
        end
    end
    return gap
end

-- walk = true：只走位，不出招
local LAND_CLP = 100       -- 对手落在离我这么近以内：蹲轻拳够得到
local function neu_step(cur, was, walk)
    if rev then return end
    if cur.dmg > 0 or cur.grd > 0 or cur.my_stop > 0 or cur.me_air then return end
    -- 指令投抓到了：抓到的那一刻决定要不要百贯落，要的话整段按住下蓄力
    if cur.me == 994 then
        if was.me ~= 994 or neu.hyk == nil then neu.hyk = roll(tune.hyakkan) end
        if neu.hyk then
            next_bits = DOWN
            if cur.me_frame >= neutral.hyakkan.frame then
                neu.hyk = nil
                combo = { actions = {}, hits = 0, kind = "neu", clip = neutral.hyakkan.inputs, offset = 0, tail = 30, result = "neu_hyakkan", dist = cur.dist }
                combo_step(cur, cur)
            end
        end
        return
    end
    neu.hyk = nil
    if not can_act(cur) then return end
    if cur.opp_air and cur.opp_dmg == 0 then
        local n, gap = landing(cur, was)
        if n and math.abs(gap) <= 230 then
            neu.left = 0
            -- 等的时候也不干站着：落点就在身边（前后都算）就按住后下，边等边攒百贯落；远就走到落点跟前。它一按空中攻击，下一帧就改站防
            local near = gap >= -LAND_CLP and gap <= LAND_CLP
            if near or aa and aa.go and not aa.done and neu.hold + n - AA_HEAD.last >= tune.charge_need then next_bits = BACK | DOWN
            else next_bits = gap > 100 and n > 10 and not (neu.hold >= 30 or tick <= neu.charged) and 4 or BACK end
            -- 对手没按空中攻击：卡它落地。中拳落地后 2~3 帧打到，投 / 指令投落地后第 1 帧抓；这么晚了它再按空中攻击也来不及
            if not neu.land then
                local r = math.random() * 100
                for _, k in ipairs({ "clp", "hit", "throw", "grab" }) do
                    r = r - tune["land_" .. k]
                    if r < 0 then neu.land = k == "hit" and "mp" or k break end
                end
                neu.land = neu.land or "guard"
            end
            -- 从头顶跳到我身后：投和中拳对不准，一律蹲轻拳
            if near and n <= 3 and (neu.land == "clp" or gap < 0 and neu.land ~= "guard" and neu.land ~= "done") then
                neu.land = "done"
                for _, k in ipairs(neutral.pokes) do
                    if k.name == "clp" then
                        combo = { t = 1, actions = {}, hits = 0, kind = "neu", s = k.s, poke = k, dist = cur.dist }
                        combo_step(cur, cur)
                        return
                    end
                end
            end
            local o = OKI[neu.land]
            if o and o.seq and n <= o.lead - 1 and n >= o.lead - 3 and neu.land ~= "done" then
                if gap >= 0 and gap <= o.range - 10 then
                    okiplay = { opt = neu.land, k = 0, actions = {}, T = tick, dist = cur.dist, kind = "neu" }
                    neu.land = "done"
                    oki_step(cur, cur)
                    return
                end
                neu.land = "mp"                                          -- 落点太远抓不到：改中拳
            end
            if neu.land == "mp" and n <= 7 and n >= 3 and gap >= 0 and gap <= 195 then
                neu.land = "done"
                for _, k in ipairs(neutral.pokes) do
                    if k.name == "mp" then
                        combo = { t = 1, actions = {}, hits = 0, kind = "neu", s = k.s, poke = k, dist = cur.dist }
                        combo_step(cur, cur)
                        return
                    end
                end
            end
            return
        end
        walk = true                                                      -- 跳到够不着我的地方：接着走
    end
    if not cur.opp_air then neu.land = nil end
    if cur.opp >= 300 and cur.opp < 480 and cur.opp_dmg == 0 and cur.opp_grd == 0 then      -- 倒地 / 起身
        neu.left, neu.fresh = 0, false
        if not stock and cur.dist >= neutral.stomp.min and cur.opp_vital >= tune.charge_vital and not neu.drew
            and (not WAKE[cur.opp] or cur.frame <= 3) then
            neu.drew = true                                              -- 一次倒地只抽一次签
            if roll(tune.stomp) then
                combo = { actions = {}, hits = 0, kind = "neu", clip = neutral.stomp.inputs, offset = 0, tail = 1, result = "neu_stomp", dist = cur.dist }
                combo_step(cur, cur)
                return
            end
        end
        if cur.dist > 112 then next_bits = (neu.hold >= 30 or tick <= neu.charged) and 0 or 4 end
        return
    end
    neu.drew = false
    local adv = nil
    if neu.fresh and tick - neu.t <= 60 then
        local left = math.max(cur.opp_grd, cur.opp_dmg)
        adv = (left > 0 and left or neu.stun + 1 - tick) - 1               -- 现在决定的下一帧才出来，所以减 1
        combo_log:write(string.format("%s,neu_adv,%d,,0,%d,%d,nil\n", tostring(f_game:get_data(nil):get_field("stage_timer")), adv, neu.move, cur.dist))
        combo_log:flush()
    end
    neu.fresh = false
    if adv and not walk then
        if roll(tune.adv_attack) and neu_attack(cur, adv) then return end
        if roll(tune.steal) and neu_attack(cur, adv, true) then return end
        -- 没有抢得过的招：不吃亏就接着往前压，吃亏就退一步
        if adv >= 0 and roll(tune.adv_walk) then neu.dir, neu.left = 4, math.random(12, 22)
        else neu.dir, neu.left = BACK, math.random(10, 20) end
    end
    local d = cur.dist
    if neu.left <= 0 or (was.dist > 145 and d <= 145) then
        if not walk and d <= 200 and roll(d <= 150 and tune.attack_near or tune.attack_far) and neu_attack(cur) then return end
        local dr, low = neutral.drive_rush, neutral.drive_rush_low
        local far_ok, low_ok = d >= dr.min and d <= dr.max, d >= low.min and d <= low.max
        if not walk and (far_ok or low_ok) and cur.drive >= dr.drive and roll(tune.drive_rush) then
            if low_ok and (not far_ok or roll(tune.drive_rush_low)) then dr = low end
            combo = { t = 0, actions = {}, hits = 0, kind = "neu", s = dr.s, poke = dr, pre = dr.pre or low_pre(d), dist = d }
            combo_step(cur, cur)
            return
        end
        -- 走多少：远处基本往前，出招的距离里前后各半，贴身时偏后撤
        local fwd, back = 0.85, 0.05
        if d <= 130 then fwd, back = tune.walk_near / 100, tune.back_near / 100
        elseif d <= 215 then fwd, back = tune.walk_mid / 100, tune.back_mid / 100
        elseif d <= 300 then fwd, back = tune.walk_far / 100, tune.back_far / 100 end
        local r = math.random()
        if r < fwd then neu.dir, neu.left = 4, math.random(d <= 215 and 5 or 10, d <= 215 and 14 or 28)
        elseif r < fwd + back then neu.dir, neu.left = BACK, math.random(6, d <= 215 and 12 or 18)
        else neu.dir, neu.left = BACK | DOWN, math.random(4, 12) end
        -- 背后就是版边：不再退
        if neu.dir == BACK and STAGE - math.abs(cur.me_x) < 40 and (cur.me_x > 0) == (cur.me_x > cur.opp_x) then neu.dir = 4 end
    end
    neu.left = neu.left - 1
    next_bits = neu.dir
    if next_bits == 4 and (neu.hold >= 30 or tick <= neu.charged) then next_bits = 0 end
end

-- 凹无敌（用户 2026-12-23）：起身，或者防住之后我吃亏时，对手真的出招压过来、马上打到我，就用无敌技打回去；没看到出招绝不按。
-- 防御 / 起身的最后几帧动不了，先把方向搓完（seq），能动的那一帧看对手：打得中才按 btn，不然改防御，之后再等 REV_WINDOW 帧。
-- 录像：起身第一帧出 SA1，对压起身的中拳、普通投、指令投全打中（2000）；打空的都是对手没出招。
-- need：从决定按的那一帧起，对手至少还要这么多帧才能动，保证防不住（SA1 / 2 / 3 出来后对手走 6 / 11 / 8 帧就打到，
--   停顿不算；加强头锤近处 8 帧、216 远 14 帧）。跳入（安全跳）、飞行道具、SA、迸放都不凹。
-- 加强头锤只有打击霸体（花 2 格斗气）：不凹投，也不凹多段。
local REV = {
    { name = "revsa1", super = 1, seq = { 2, 6, 4, 2, 6, 4 }, btn = 68, need = 9, reach = 170, damage = 2000 },
    { name = "revsa3", super = 3, seq = { 2, 10, 8, 2, 10, 8 }, btn = 72, need = 11, reach = 200, damage = 4000 },
    { name = "revhead", super = 0, seq = {}, btn = 100, need = 14, reach = 170, damage = 0, armor = true },
}
local REV_WINDOW, REV_QUIET = 5, 14      -- 能动后再等几帧；搓过方向之后这么多帧不碰拳脚，不然会变成空放 SA

local function rev_pick(cur)
    if cur.super >= 30000 and cur.opp_vital > REV[1].damage and cur.opp_vital <= REV[2].damage then return REV[2] end     -- SA3 能打死
    if cur.super >= 10000 then return REV[1] end
    if cur.drive > 20000 and neu.hold >= tune.charge_need - 7 then return REV[3] end
end

local function rev_sure(cur, o)
    local a, f = cur.opp, cur.frame
    if cur.opp_air or cur.opp_dmg > 0 or cur.opp_grd > 0 or a < attack_min or a == IMPACT or a >= 1200 or (a >= 648 and a <= 659) then return false end
    if cur.opp_margin - f - 1 < o.need or cur.dist > o.reach then return false end
    local e = entry_of(opponent_type(), a, false)
    if (a >= 715 and a <= 717) or (e and e.grab) then return not o.armor and f <= 8 and cur.dist <= 140 end
    if a >= 718 and a <= 729 or e and (e.proj or (o.armor and e.multi)) then return false end
    local last = e and (e.hits and e.hits[#e.hits] or e.contact) or (cur.opp_main and cur.opp_main > 0 and cur.opp_main) or nil
    return last ~= nil and f <= last and not (e and e.reach and cur.dist > e.reach + 10)
end

-- 在 frame_end 之后调用：抽中了就改写这一帧的按键
local function rev_step(cur, was)
    if cur.me >= 200 and cur.me < 400 and not next_bits and not (combo or okiplay or evade or impactplay) then next_bits = BACK | DOWN end       -- 挨打、倒地时攒着后蓄力
    if combo or okiplay or evade or impactplay or cur.dmg > was.dmg or cur.vital < was.vital then rev, rev_go = nil, false return end
    if WAKE[cur.me] and not WAKE[was.me] then rev, rev_go = nil, roll(tune.rev_wake)
    elseif cur.grd > was.grd then rev, rev_go = nil, roll(tune.rev_press) end
    local left = WAKE[cur.me] and WAKE_FREE - cur.me_frame or cur.grd > 0 and cur.grd + cur.my_stop or 0       -- 还有几帧能动（1 = 下一帧）
    if rev_go and not rev and left >= 1 then
        local o = rev_pick(cur)
        if o and left <= #o.seq + 1 then
            rev_go = false
            -- 防住之后：对手比我晚能动（我占优势）就不用凹，照常确反
            -- 对手在空中（跳入、百贯落）本来就不凹：方向也别搓，搓了会松开蓝防（录像：连放百贯落时断了两次）
            local ahead = not WAKE[cur.me] and cur.opp == neu.by and cur.opp_margin - cur.frame - 1 >= left
            if left == #o.seq + 1 and not ahead and not cur.opp_air then rev = { o = o, k = 0, t = tick } end
        end
    end
    if not rev then return end
    local o = rev.o
    if atk and atk.grab then return end                                   -- 被投抓到了：照常拆投
    if rev.k < #o.seq then
        rev.k = rev.k + 1
        next_bits, input_mask = o.seq[rev.k], 1023
        return
    end
    rev.wait = (rev.wait or -1) + 1
    if rev.wait <= REV_WINDOW and left <= 1 and cur.grd <= 1 and rev_sure(cur, o) and (not o.armor or neu.hold >= tune.charge_need) then
        impactplay = { opt = o.name, seq = { o.btn, o.btn, o.btn, o.btn }, k = 1, actions = {}, at = rev.wait, dist = cur.dist }
        next_bits, input_mask, pend_bits, atk, rev = o.btn, 1023, nil, nil, nil
        return
    end
    next_bits, input_mask, pend_bits = next_bits and next_bits & 15 ~= 0 and next_bits & 15 or BACK | DOWN, 1023, nil
    if next_bits & BACK == 0 then next_bits = BACK | DOWN end
    if rev.wait > (o.armor and REV_WINDOW or REV_QUIET) then rev = nil end
end

-- 迸放的应对：抽一种现在还来得及的。f = 迸放第几帧
local function impact_pick(cur, f)
    local wall = STAGE - math.abs(cur.me_x) < 150 and (cur.me_x > 0) == (cur.me_x > cur.opp_x)
    if not cfg.impact and cur.drive > 10000 and cur.vital > tune.impact_vital and f + IMPACT_OPTS.di.lead <= IMPACT_OPTS.di.last then
        local name = f + IMPACT_OPTS.jump.lead <= IMPACT_OPTS.jump.last and roll(tune.impact_jump) and "jump" or "di"
        local o = IMPACT_OPTS[name]
        return name, math.random(math.min(math.max(IMPACT_FROM, f + o.lead), o.last), o.last)
    end
    local total, list = 0, {}
    for name, o in pairs(IMPACT_OPTS) do
        local ok = f + o.lead <= o.last and cur.super >= (o.super or 0) * 10000 and (not o.charge or neu.hold >= o.charge)
        if ok and (not cfg.impact or cfg.impact == name) then
            local w = cfg.impact and 1 or o.w[wall and 2 or 1]
            total = total + w
            list[#list + 1] = { name, w }
        end
    end
    table.sort(list, function(a, b) return a[1] < b[1] end)
    local r = math.random() * total
    for _, v in ipairs(list) do
        r = r - v[2]
        if r <= 0 and v[2] > 0 then
            local o = IMPACT_OPTS[v[1]]
            return v[1], v[1] ~= "guard" and math.random(math.min(math.max(IMPACT_FROM, f + o.lead), o.last), o.last) or 0
        end
    end
    return "guard", 0
end

-- 每帧调用。这一帧归它管就返回 true
local function impact_step(cur, was)
    if impactplay then
        local p = impactplay
        input_mask = 1023
        p.k = p.k + 1
        if cur.me ~= was.me then p.actions[#p.actions + 1] = cur.me end
        local result = cur.opp_vital < was.opp_vital and "win" or cur.me >= 200 and cur.me < 400 and not WAKE[cur.me] and "lose"
            or (p.k > 200 or p.k > #p.seq + 4 and is_free(cur.me)) and "none"
        if result then
            combo_log:write(string.format("%s,impact_%s_%s,%d,%s,0,nil,%d\n", tostring(f_game:get_data(nil):get_field("stage_timer")),
                p.opt, result, p.at, table.concat(p.actions, ">"), p.dist))
            combo_log:flush()
            impactplay = nil
        end
        next_bits = p.seq[p.k] or 0
        return true
    end
    -- 反迸赢了：对手软倒，站着的时间比我收招长 55 帧左右，接站重拳整套
    if cur.me == IMPACT + 1 and cur.opp == 276 and cur.ready then
        combo = { t = 1, actions = {}, hits = 0, kind = "crumple", s = combo_cfg.hp, dist = cur.dist }
        combo_step(cur, cur)
        return true
    end
    if cur.opp ~= IMPACT then impact = nil return false end
    if impact and impact.done or not combo_cfg then return false end
    local f = cur.frame
    if not impact then
        if cur.dist > IMPACT_RANGE then impact = { done = true } return false end
        impact = {}
        impact.opt, impact.at = impact_pick(cur, f)
    end
    if f + IMPACT_OPTS[impact.opt].lead > IMPACT_OPTS[impact.opt].last then impact.opt, impact.at = impact_pick(cur, f) end   -- 等到能动时已经来不及：换一种
    if impact.opt == "guard" then return false end
    local o = IMPACT_OPTS[impact.opt]
    if f + o.lead < impact.at then return false end
    -- 我还要几帧才能动：指令可以在硬直里先搓，只要最后那个键落在能动之后
    local left = 0
    if cur.dmg > 0 or cur.my_stop > 0 or cur.me_air then left = 99
    elseif cur.grd > 0 then left = cur.grd
    elseif not (cur.ready or (cur.me >= 100 and cur.me <= 179)) then left = 99 end
    if left >= o.lead then return false end
    if OKI[impact.opt] and cur.dist - 6 * o.lead > OKI[impact.opt].range then return false end      -- 投：他每帧冲过来约 6，等他进到抓得到的距离
    impact.done = true
    atk = nil
    combo_log:write(string.format("%s,impact_plan,%d,%s,0,nil,%d\n", tostring(f_game:get_data(nil):get_field("stage_timer")), f + o.lead, impact.opt, cur.dist))
    combo_log:flush()
    if o.seq then
        impactplay = { opt = impact.opt, seq = o.seq, k = 1, actions = {}, at = f + o.lead, dist = cur.dist }
        next_bits, input_mask = o.seq[1], 1023
    elseif impact.opt == "jump" then
        evade = { phase = "jump", t = 0, actions = {}, id = cur.opp }
        next_bits, input_mask = UP, 1023
    else
        okiplay = { opt = impact.opt, k = 0, actions = {}, T = tick, dist = cur.dist, kind = "impact" }
        oki_step(cur, cur)
    end
    return true
end

-- 对空。对手在普通的跳跃（36~38）或者空中普通技（648~659）里才算；这一帧出手了返回 true
local function aa_step(cur, was)
    if not cur.opp_air or cur.opp_dmg > 0 or not (cur.opp >= 36 and cur.opp <= 38 or cur.opp >= 648 and cur.opp <= 659) then
        if not cur.opp_air then aa = nil end
        return false
    end
    if not aa then aa = { go = roll(tune.anti_air), at = math.random(AA_HEAD.last + 1, AA_HEAD.first) } end
    if not aa.go or aa.done or not was.opp_air then return false end
    if cur.grd > 0 or cur.dmg > 0 or cur.my_stop > 0 or cur.me_air or not (cur.ready or (cur.me >= 100 and cur.me <= 179)) then return false end
    local side, vx = cur.opp_x > cur.me_x and 1 or -1, cur.opp_x - was.opp_x
    if vx * side >= 0 then return false end                          -- 不是朝我跳过来的
    -- 往下推：n = 还有几帧落地；hy = 重拳打到时的高度
    local y, vy, g, n, hy = cur.opp_y, cur.opp_vy, was.opp_vy - cur.opp_vy, 0, nil
    if g <= 0 then return false end
    while y > 0 and n < 60 do
        vy = vy - g; y = y + vy; n = n + 1
        if n == AA_HP.lead then hy = y // 65536 end
    end
    local gap = function(k) return (cur.opp_x + vx * k - cur.me_x) * side end      -- k 帧后对手在我前面多远（负的 = 跳过头了）
    local opt
    if neu.hold >= tune.charge_need and gap(n - 8) >= AA_HEAD.near then
        if n <= aa.at and n >= AA_HEAD.last then opt = "aahead" end
    elseif hy and hy <= AA_HP.top and hy >= AA_HP.low and vy < 0 and gap(AA_HP.lead) >= AA_HP.near and gap(AA_HP.lead) <= AA_HP.far then
        opt = "aahp"
    end
    if not opt then return false end
    aa.done, atk = true, nil
    impactplay = { opt = opt, seq = (opt == "aahp" and AA_HP or AA_HEAD).seq, k = 1, actions = {}, at = n, dist = cur.dist }
    next_bits, input_mask = impactplay.seq[1], 1023
    return true
end

local function evade_end(result)
    combo_log:write(string.format("%s,%s,%s,%s,%d\n", tostring(f_game:get_data(nil):get_field("stage_timer")),
        result, tostring(evade.hp_left), table.concat(evade.actions, ">"), 0))
    combo_log:flush()
    evade = nil
end

-- 躲指令投：原地上跳 -> 快落地时空中重拳 -> 落地后交给 combo_step（按距离选站重拳 / 站中拳，连按，看结果，放片段）。
local function evade_step(cur, was)
    local v = evade
    input_mask = 1023
    v.t = v.t + 1
    if cur.me ~= was.me then v.actions[#v.actions + 1] = cur.me end
    if cur.dmg > was.dmg or cur.vital < was.vital then evade_end("jump_hurt") return end   -- 没躲开，或者在空中被打了
    if v.phase == "jump" then
        if cur.me_air then
            v.phase = "air"
        elseif v.t > 12 then
            evade_end("jump_none")                 -- 没跳起来（我方当时动不了，或者已经被抓住了）
            return
        else
            next_bits = UP
            return
        end
    end
    if v.phase == "air" then
        if cur.opp_dmg > was.opp_dmg then v.air_hit = true end
        if cur.me_air then
            next_bits = 0
            if not v.hp and cur.me_vy < 0 then
                -- 还有几帧落地：照现在的高度、速度和每帧的减速往下推（实测跳跃是匀减速：y 每帧加 vy，vy 每帧减一个固定值）
                local y, vy, g, n = cur.me_y, cur.me_vy, was.me_vy - cur.me_vy, 0
                while g > 0 and y > 0 and n < 200 do vy = vy - g; y = y + vy; n = n + 1 end
                if g > 0 and n <= combo_cfg.jump_hp_lead then v.hp, v.hp_left = 0, n end
            end
            if v.hp and v.hp < 3 then
                v.hp = v.hp + 1
                next_bits = combo_cfg.air_hp_bits
            end
            if v.t > 150 then evade_end("jump_stuck") end
            return
        end
    end
    -- 落地了。t 从 1 起：空中的重拳早就松开了，不用先松一帧，落地第一帧就按
    combo = { t = 1, actions = v.actions, hits = 0, jump = v.air_hit and "jump_hit" or "jump_airwhiff", starter_after = v.hp_left }
    evade = nil
    combo_step(cur, cur)
end

-- 还在路上的飞行道具：各按各的计划卡，各记各的帧，不和对手当前这一招混在一起。
-- 实测 JP：917 出招后第 150 帧才从天上打下来，1211 的后两下在第 227、265 帧，而他第 50 / 199 帧就能动了；
-- 不分开的话，他一出新招剩下几下就没人管，打到我的那几下还会被记到新招头上（915 被记成了 hits = [29, 67]）。
-- 返回 true：这一帧打到我的那一下是它们当中的一个打的。
local function pend_step(cur, was, hurt, param)
    local touched = hurt or cur.grd > was.grd or cur.my_stop > was.my_stop
    if touched and #pends > 0 then
        -- 对手自己也停顿了、世界冻结了（精防打击招才有）、或者对手够得着而且身上正有打击框：是对手这一招打的，不是飞行道具
        -- （只看打击框不够：实测对手在 488 远处空挥 630，打击框正好和 918 的第 4 下同一帧，那一下被记到了 630 头上）
        local ok, g = pcall(strike_guard, param)
        if cur.opp_stop > was.opp_stop or frozen or (ok and g and cur.dist <= range) then touched = false end
    end
    local claimed = false
    for i = #pends, 1, -1 do
        local p = pends[i]
        local now = tick - p.t0
        local last = p.contacts[#p.contacts] or -1
        local target = nil                         -- 下一下：计划里还没打到、过去不超过 3 帧的第一个
        for _, h in ipairs(p.plan) do
            if h > last and h >= now - 3 and (last < 0 or h - last >= 3) then target = h break end
        end
        if touched and not claimed and target and math.abs(now - target) <= 3 then
            claimed = true
            local r = "G"
            if hurt then r = "H"
            elseif PERFECT[cur.me] and cur.grd <= was.grd then r = "P"
            elseif cur.me >= 480 and cur.me <= 489 then r = "B" end
            p.each = (p.each or "") .. r
            p.hits = p.hits + 1
            p.contacts[#p.contacts + 1] = now
            if not p.contact_at then
                p.contact_at = now
                p.outcome = r == "H" and "hit" or r == "G" and "guard" or ("parry:" .. cur.me)
            end
        elseif target and now + 1 >= target - (p.mode == "blue" and BLUE_LEAD or lead) then
            pend_bits = (p.mode == "guard" or cur.burn) and (BACK | DOWN) or (PARRY | BACK)   -- 没到时候不按，每一下都是新按下
        end
        if now > p.plan[#p.plan] + 10 then
            table.remove(pends, i)
            finish(p)
        end
    end
    return claimed
end

local function frame_end()
    local players = f_player:get_data(nil):get_field("mcPlayer")
    local fighter, opponent = players:get_element(my_slot), players:get_element(opp_slot)
    local param = opponent:get_field("mpActParam")
    local mp = param:get_field("ActionPart"):get_field("_Engine"):get_field("mParam")
    local my = fighter:get_field("mpActParam"):get_field("ActionPart"):get_field("_Engine"):get_field("mParam")
    local cur = {
        me = fighter:get_field("mActionId"), opp = opponent:get_field("mActionId"),
        dmg = fighter:get_field("damage_time"), grd = fighter:get_field("guard_time"),
        opp_dmg = opponent:get_field("damage_time"), opp_grd = opponent:get_field("guard_time"),
        my_stop = fighter:get_field("hit_stop"), opp_stop = opponent:get_field("hit_stop"),
        vital = fighter:get_field("vital_new"), opp_vital = opponent:get_field("vital_new"),
        me_x = fighter:get_field("pos"):get_field("x"):get_field("v") // 65536, opp_x = opponent:get_field("pos"):get_field("x"):get_field("v") // 65536,
        burn = fighter:get_field("incapacitated"),                       -- 虚损
        -- 斗气，一格 10000。虚损时这个数从 0 往回涨，但涨满之前一点都不能用，所以当成 0
        drive = fighter:get_field("incapacitated") and 0 or fighter:get_field("focus_new"),
        punish = opponent:get_field("counter_fw_flag"),                   -- 这一帧打中的是确反康（打康是 counter_dm_flag；都只在打中那一帧是 true）
        super = my_team():get_field("mSuperGauge"),   -- SA 槽，一格 10000
        opp_low = opponent:get_field("pose_st") == 1,
        opp_air = opponent:get_field("pose_st") == 2,                     -- pose_st：0 站，1 蹲，2 空中
        me_air = fighter:get_field("pose_st") == 2,
        -- 下一帧就能出招：站 / 蹲 / 走，或者这一招到了能动的帧（下下脚 52 帧就能动，但不按键的话动作号要挂到 135 帧）
        ready = is_free(fighter:get_field("mActionId"))
            or my:get_field("frame"):get_field("v") // 65536 + 1 >= my:get_field("margin_start_frame"):get_field("v") // 65536,
        opp_margin = mp:get_field("margin_start_frame"):get_field("v") // 65536,     -- 对手这一招第几帧能动
        me_frame = my:get_field("frame"):get_field("v") // 65536,
        opp_y = opponent:get_field("pos"):get_field("y"):get_field("v"), opp_vy = opponent:get_field("speed"):get_field("y"):get_field("v"),
        me_y = fighter:get_field("pos"):get_field("y"):get_field("v"), me_vy = fighter:get_field("speed"):get_field("y"):get_field("v"),
        frame = mp:get_field("frame"):get_field("v") // 65536,      -- 对手这一招进行到第几帧
        opp_main = mp:get_field("action"):get_field("ActionFrame"):get_field("MainFrame"),
        dist = math.abs(fighter:get_field("pos"):get_field("x"):get_field("v") - opponent:get_field("pos"):get_field("x"):get_field("v")) // 65536,
    }
    local was = prev
    prev = cur
    tick = tick + 1
    -- 拉后攒出了蓄力（防守也算）：松开后的几帧里要是往前走着出拳，拳会变成头锤。记到 charged 为止，neu_step 里先不往前
    if (next_bits or 0) & BACK ~= 0 then neu.hold = neu.hold + 1
    else
        if neu.hold >= 30 then neu.charged = tick + 10 end
        neu.hold = 0
    end
    if (next_bits or 0) & DOWN ~= 0 then neu.down, neu.down_t = (neu.down_t == tick - 1 and neu.down or 0) + 1, tick end     -- 连续按住下几帧、最后一帧是什么时候
    neu.up = (next_bits or 0) & UP ~= 0
    if cur.opp >= 36 and cur.opp <= 38 then neu.jump_t = tick end
    next_bits, input_mask, pend_bits = nil, 15, nil
    -- 世界冻结（精防打击招之后的 60 帧，world_timer 从 60 数到 1）：飞行道具也停着，按逻辑帧数的钟跟着停。
    -- 实测 JP 的 920：中途精防了他的 604，两下波从出招后第 110 / 140 帧变成第 170 / 200 帧，正好晚 60 帧。
    frozen = f_chronos:get_data(nil):get_field("world_timer") > 0
    if frozen then
        for _, p in ipairs(pends) do p.t0 = p.t0 + 1 end
        if atk and atk.t0 then atk.t0 = atk.t0 + 1 end
        if shot_src then shot_src.t0 = shot_src.t0 + 1 end
    end
    if not was then return end
    -- 虚损时防住必杀也掉血（削血）：防御动作里掉的血不算被打中
    if cur.burn and cur.me >= 100 and cur.me <= 179 and cur.dmg <= was.dmg then was.vital = cur.vital end
    if cur.opp_grd > 0 or cur.opp_dmg > 0 then neu.stun = tick end
    if cur.grd > was.grd then neu.by, neu.by_main = cur.opp, mp:get_field("action"):get_field("ActionFrame"):get_field("MainFrame") end
    if cur.opp_grd > was.opp_grd or cur.opp_dmg > was.opp_dmg then neu.t, neu.fresh, neu.move = tick, true, cur.me end
    if (cur.me >= 974 and cur.me <= 977) or cur.me == 606 then stock = true
    elseif (cur.me >= 924 and cur.me <= 926) or is_hands(cur.me) or cur.me == 605 then stock = false end     -- 强化百裂用掉了；出的是普通百裂说明本来就没有
    local timer = f_game:get_data(nil):get_field("stage_timer")
    if timer < last_timer then launched, neu.jumped = false, 0 end
    last_timer = timer
    -- 中拳被防 > 绿冲 > 指令投被跳掉：记一次，这一回合后面少用（drc_grab 那几档）。立回里片段放完就交回控制，所以不放在 combo_step 里
    if cur.me ~= 993 then neu.grab = nil
    elseif was.me ~= 993 and combo and combo.clip and combo.clip == combo_cfg.mp.clips.block then neu.grab = tick end
    if neu.grab and neu.jump_t >= neu.grab then neu.jumped, neu.grab = neu.jumped + 1, nil end
    if #PUNISH > 0 then whiff_track(cur, was, param, mp) end
    if okiplay then
        oki_step(cur, was)
        return
    end
    if evade then
        evade_step(cur, was)
        return
    end
    -- 绿冲中拳刚开始按、绿冲还没出来，对手出招了：不冲了，去防
    if combo and combo.pre and combo.t <= 7 and cur.opp >= attack_min and cur.opp ~= was.opp then combo = nil end
    if combo then
        combo_step(cur, was)
        return
    end
    if impact_step(cur, was) then return end
    if not rev and aa_step(cur, was) then return end
    local o = whiff_pick(cur)
    if o then
        wh.tried = true
        if atk then finish() end
        combo = { t = 1, actions = {}, hits = 0, kind = "whiff", s = o.s, key = o.key, dist = cur.dist,
                  char = wh.char, wid = wh.id, starter_after = wh.id }
        combo_step(cur, cur)
        return
    end
    if neutral and #pends == 0 and not (atk and atk.proj) and neu_turn(cur, mp:get_field("action"):get_field("ActionFrame"):get_field("MainFrame")) then
        if atk then finish() end
        return
    end
    -- 对手这一招已经收完、能动了（动作号还挂着，比如头锤被防后的 908 要挂 50 多帧）：不用再防它
    if neutral and atk and not atk.tail and not atk.proj and not atk.throw and cur.opp == was.opp and cur.opp_margin > 0
        and cur.frame + 1 >= cur.opp_margin and cur.grd == 0 and cur.dmg == 0 and not cur.opp_air and fighter:get_field("guard_pose_req") == 0 then
        finish()
    end
    -- 压起身：对手在起身动作里，第 T 帧能动。现在决定按的话，lead 帧后生效。
    -- wait = 还要等几帧再按；0 就是现在。已经来不及卡准但晚得不多（late 帧以内）也按，再晚就不压了。
    if oki_w and combo_cfg and WAKE[cur.opp] and not atk and #pends == 0 then
        local T = tick + WAKE_FREE - cur.frame
        -- 每次起身选一次：刚进起身动作，或者上一次记的已经过去了（连招放完才轮到这里时，起身早就开始了）
        if not oki or not WAKE[was.opp] or tick > oki.T + 5 then oki = { opt = oki_pick(cur.dist) } end
        oki.T = T
        local o = OKI[oki.opt]
        if o.lead and not oki.done and cur.ready and cur.dist <= o.range then
            local wait = (T - tick) + (oki_aim or o.aim) - o.lead
            if wait <= 0 then
                oki.done = true                    -- 一次起身只试一次；已经晚太多就不做了
                if wait >= -o.late and (oki.opt == "mp" or oki.opt == "low") then
                    combo = { t = 1, actions = {}, hits = 0, kind = "oki", s = combo_cfg[oki.opt], dist = cur.dist, wake = T }
                    combo_step(cur, cur)
                    return
                elseif wait >= -o.late then
                    okiplay = { opt = oki.opt, k = 0, actions = {}, T = T, dist = cur.dist }
                    oki_step(cur, cur)
                    return
                end
            end
        end
    end
    if cfg.demo and combo_cfg then
        idle = (is_free(cur.me) and cur.opp < 20 and not atk) and idle + 1 or 0
        if idle >= 90 and cur.dist <= combo_cfg.range then
            idle = 0
            combo = { t = 1, actions = {}, hits = 0, kind = "demo" }
            combo_step(cur, cur)
            return
        end
    end
    -- 认指令投：对手现在的动作里出现了"抓住之后的伤害框"，那它的上一个动作就是投。
    -- 上一个动作是必杀技（900 以上；普通投 715..717 归拆投管）而且自己没有打击框（有打击框的是打中后转演出的招，不是投），
    -- 就记成指令投，下次它一出手就跳。
    if cur.opp ~= was.opp then last_opp, opp_strike = { id = was.opp, strike = opp_strike }, false end
    if cur.opp >= attack_min then
        local ok, strike, lock = pcall(scan_boxes, param)
        if ok and strike then opp_strike = true end
        if ok and lock and last_opp and last_opp.id >= 900 and not last_opp.strike then
            local char = opponent_type()
            local e = entry_of(char, last_opp.id, true)
            if not e.grab then
                e.grab = true
                json.dump_file(DIR .. "parry_table.json", learned)
            end
        end
    end
    local threat = fighter:get_field("guard_pose_req") ~= 0
    -- 我这一帧挨打了。被打飞的那种命中，受击计时器和停顿可能都不变（实测 JP 的 961 第一下），只有体力掉了，所以体力下降也算
    -- （实测 10 个录像里体力下降 114 次，全部是受击动作，没有和其它信号错开一帧的）。
    local hurt = cur.dmg > was.dmg or cur.vital < was.vital
    if atk and atk.throw and not atk.grab and cur.opp >= 720 and cur.opp <= 729 then
        atk.grab, atk.id, atk.tech_t, atk.outcome = cur.opp, cur.opp, 0, "thrown"   -- 投抓到我了
    elseif cur.opp >= attack_min and (cur.opp ~= was.opp or cur.frame < was.frame) then   -- 对手开始了一招新的攻击
        -- （同一招紧接着再出一次，动作号不变，但帧数从头开始；不这样分开的话会被当成一招的第二段：
        --   实测 JP 连放两次 958，被记成了 hits = [21, 76]）
        if atk and atk.proj and atk.plan and atk.plan[#atk.plan] > tick - atk.t0 then
            atk.cut = true
            pends[#pends + 1] = atk                -- 飞行道具还有几下没到：留着单独卡
        elseif atk then
            atk.cut = atk.proj and not atk.tail
            finish()
        end
        local char = opponent_type()
        local e = entry_of(char, cur.opp, false)
        -- 上一个动作没有判定、没收完就变成了飞行道具：它是波的起手，记下最快几帧后出波（豪鬼 903 是 8，按住蓄力能拖到 49）
        if e and e.proj and was.opp >= 900 and was.opp ~= cur.opp and (was.opp_main or 0) <= 0 and was.frame + 2 < was.opp_margin then
            local b = entry_of(char, was.opp, true)
            if not b.shot or b.shot > was.frame + 1 then
                b.shot = was.frame + 1
                json.dump_file(DIR .. "parry_table.json", learned)
            end
        end
        -- 指令投：原地上跳躲开，然后空中重拳、落地站重拳接连招（要有录好的中拳连招才做）
        -- 不看距离：有的投会冲过来（实测 22 号角色的 CA 从 258 远处抓到过我），离得远时跳一下也没损失
        if e and e.grab and combo_cfg and not rev and roll(tune.jump_grab) then
            atk = nil
            evade = { phase = "jump", t = 0, actions = {}, id = cur.opp }
            next_bits, input_mask = UP, 1023
            return
        end
        local throw = cur.opp >= 715 and cur.opp <= 729
        local main = mp:get_field("action"):get_field("ActionFrame"):get_field("MainFrame")
        -- plan：这一招每一下打到我的帧。记过每一下的用记的；否则只有第一下（记过的，或者数据里的起始判定帧）。
        -- 飞行道具：第一下按距离估（估不了、或者比打到过的最远距离远得多，就没有 plan，只拉防），后面几下照记着的间隔往后排。
        local plan
        if e and e.proj then
            local pred = predict(e, cur.dist)
            if pred and cur.dist <= e.reach + 30 then
                -- 按下后的 2 帧内打到才是精防。取整时偏早一点，估计有零点几帧的误差也落在这 2 帧里
                local first = math.floor(pred + 0.75)
                plan = { first }
                for i = 2, e.hits and #e.hits or 1 do plan[i] = first + (e.hits[i] - e.hits[1]) end
            end
        else
            plan = e and e.hits
            if not plan then
                local first = (e and e.contact) or (main and main > 0 and main) or nil
                plan = first and { first } or nil
            end
            -- 够不着的招不卡：按空了会卡在斗气防御的收招里，下一招来了动不了
            -- （实测 22 号角色搓 CA 时先出的两下轻拳 600 / 601，在 180~250 的距离空挥，我按空后 CA 来时跳不起来）。
            -- 没打到过我的招不知道够不够得着，照旧卡。
            if e and e.reach and cur.dist > e.reach + REACH_MARGIN then plan = nil end
        end
        -- 跳入：打到的那一刻对手已经跳过我头顶、或者还差得远，就碰不到我，不按斗气防御（空按要硬直 33 帧）
        if plan and cur.opp_air and was.opp_air and cur.opp >= 648 and cur.opp <= 659 then
            local gap = (cur.opp_x + (cur.opp_x - was.opp_x) * (plan[1] - cur.frame) - cur.me_x) * (cur.opp_x > cur.me_x and 1 or -1)
            if gap < -20 or gap > 150 then plan = nil end
        end
        local trimmed = plan and #plan >= 2 and e and e.skip and cur.dist >= e.skip
        if trimmed then plan = { table.unpack(plan, 2) } end
        -- 精防率：基础值 + 最近几招里重复出这一招的次数 * step
        local rep, key = 0, char .. ":" .. cur.opp
        if not throw and (plan or e and e.proj) then
            for _, v in ipairs(recent) do if v == key then rep = rep + 1 end end
            recent[#recent + 1] = key
            if #recent > tune.repeat_window then table.remove(recent, 1) end
        end
        local air = cur.opp >= 648 and cur.opp <= 659
        local class = air and "air" or cur.opp >= 900 and "special" or "normal"
        local pr = math.min(tune["parry_" .. class] + rep * tune.parry_step, tune["parry_" .. class .. "_max"])
        if e and e.proj then pr = math.min(tune.parry_proj + rep * tune.parry_proj_step, tune.parry_proj_max) end
        if cur.opp >= 1200 and cur.opp < 1300 then pr = tune.parry_sa end      -- SA（包括放波的）
        local br = cur.drive < tune.blue_save and tune.blue_low or tune.blue
        br = math.max(br, math.min(br + rep * tune.blue_step, tune.blue_max))
        -- 跳入先抽过对空了，没抽中的才轮到这里：换算成占全部跳入的比例。抽中了对空就不按精防
        if air and aa and tune.anti_air < 100 then
            if aa.go and not aa.done then pr, br = 0, 0 else pr, br = pr * 100 / (100 - tune.anti_air), br * 100 / (100 - tune.anti_air) end
        end
        if cur.drive < 10000 then pr, br = 0, 0 end           -- 不够一格：按了会进虚损
        local r = math.random() * 100
        atk = { mode = r < pr and "parry" or r < pr + br and "blue" or "guard", trimmed = trimmed, tech = throw and roll(tune.tech), rate = math.floor(pr),
                id = cur.opp, first_id = cur.opp, throw = throw, t0 = tick, proj = e and e.proj,
                char = char, dist = cur.dist, my_actions = {}, hits = 0, contacts = not throw and {} or nil,
                main = main, plan = plan,
                known_contact = e and e.contact, known_guard = e and e.guard, multi = e and e.multi }
        -- 只记必杀技（动作号 900 以上；普通技是 6xx、7xx）：放完飞行道具再出普通技时，打到我的还是算在那个飞行道具头上
        if not throw and cur.opp >= 900 then shot_src = { char = char, id = cur.opp, dist = cur.dist, t0 = tick } end
    elseif atk and atk.tail then
        if not threat then finish() end            -- 威胁没了
    elseif atk and (atk.gone or cur.opp ~= atk.id) then
        -- 对手的动作结束了，飞行道具还没到（或者后面还有几下）：这一招先不算完，
        -- 等到估计的最后一下、实际打到的最后一下都过去 PROJ_WAIT 帧
        if atk.proj and tick - atk.t0 <= math.max(atk.plan and atk.plan[#atk.plan] or 0, atk.contacts[#atk.contacts] or 0) + PROJ_WAIT then
            atk.gone = true
        else
            if atk.grab and cur.me == TECH_DONE then atk.outcome = "tech" end
            local bits = atk.bits
            finish()                               -- 这一招结束了
            if threat then                         -- 但还有东西威胁到我（飞行道具还在飞、后面几段还没打完）：接着按
                atk = { tail = true, first_id = 0, bits = bits, dist = cur.dist, my_actions = {}, hits = 0 }
            end
        end
    end
    -- 放在上面那段之后：对手刚好在打到我的这一帧换了动作时，这一下也要算在刚留下来的那个飞行道具头上
    -- （实测 22 号角色的 918 在第 27 帧变成 919，同一帧第一下打到我，919 被记成了"第 0 帧打到的飞行道具"）。
    if pend_step(cur, was, hurt, param) then       -- 这一下不算在对手当前这招头上：下面当作这一帧没打到
        was.dmg, was.grd, was.my_stop, was.vital, was.opp_stop = cur.dmg, cur.grd, cur.my_stop, cur.vital, cur.opp_stop
        hurt = false
    end
    -- 对手没在出招却有威胁（比如远处放的飞行道具飞到跟前了）：拉防。
    -- 没有威胁提示就直接打到我的也算进来，为的是记样本（实测 JP 的 917：出招后第 150 帧从天上打下来，之前游戏不提示威胁）
    if not atk and (threat or hurt or cur.grd > was.grd) then
        atk = { tail = true, first_id = 0, dist = cur.dist, my_actions = {}, hits = 0 }
    end
    if not atk then
        if keep_dist and cur.dist > keep_dist and is_free(cur.me) then next_bits = 4 end   -- 往前走
        local gap = pend_gap()
        if neutral and gap > PROJ_NEAR then neu_step(cur, was, gap <= 45) end      -- 飞行道具还远：45 帧以上够出一招，不够就只走
        return
    end
    if cur.me ~= was.me then atk.my_actions[#atk.my_actions + 1] = cur.me end
    -- 这一招进行到第几帧。飞行道具从出招那一帧起按逻辑帧数（对手的动作可能已经结束了）
    local now = atk.proj and (tick - atk.t0) or cur.frame
    -- 飞行道具还在路上时我走动了：等于一开始就站在现在的位置，打到的帧按新距离重算
    if atk.proj and atk.plan and #atk.contacts == 0 and cur.me_x ~= was.me_x then
        atk.dist = atk.dist + (cur.me_x - was.me_x) * (cur.opp_x > cur.me_x and -1 or 1)
        local pred = predict(entry_of(atk.char, atk.first_id, true), atk.dist)
        local shift = pred and math.floor(pred + 0.75) - atk.plan[1] or 0
        for i = 1, #atk.plan do atk.plan[i] = atk.plan[i] + shift end
    end

    if atk.throw then
        if atk.grab and atk.tech and atk.tech_t < TECH_FRAMES then
            atk.tech_t = atk.tech_t + 1
            next_bits, input_mask = atk.tech_t % 3 == 0 and 0 or TECH, 1023
        end
        return
    end

    -- 这一帧新打到我一下。受击、防御的计时器变大；精防时这两个都不变，只有我方停顿从 0 变成 1。
    local touched = hurt or cur.grd > was.grd or cur.my_stop > was.my_stop
    if touched then
        atk.hits = atk.hits + 1
        -- 每一下的结果：H 被打中，P 精防，B 蓝防，G 普通防御
        -- （防御硬直里连着挨下一下时，防御计时器不一定变大，所以精防要看动作号，不能只看计时器没变）
        local r = "G"
        if hurt then r = "H"
        elseif PERFECT[cur.me] and cur.grd <= was.grd then r = "P"
        elseif cur.me >= 480 and cur.me <= 489 then r = "B" end
        atk.each = (atk.each or "") .. r
        if not atk.tail then
            atk.contacts[#atk.contacts + 1] = now
            if atk.hits == 2 and not atk.multi then                -- 一招打到我两次：多段
                atk.multi = true
                entry_of(atk.char, atk.id, true).multi = true
                json.dump_file(DIR .. "parry_table.json", learned)
            end
        end
    end
    if atk.tail then
        -- 对手没在出招时第一次打到我，而且对手身上没有打击框：是它最近那一招放的飞行道具，记一个样本
        if atk.hits > 0 and not atk.learned then
            atk.learned = true
            local ok, g = pcall(strike_guard, param)
            if ok and not g and shot_src and not shot_src.done and tick - shot_src.t0 <= 420 then
                shot_src.done = true
                add_shot(shot_src.char, shot_src.id, shot_src.dist, tick - shot_src.t0)
            end
        end
        if not atk.outcome and atk.hits > 0 then
            if cur.me >= 480 and cur.me <= 489 then atk.outcome = "parry:" .. cur.me
            elseif hurt then atk.outcome = "hit"
            else atk.outcome = "guard" end
        end
        next_bits = atk.bits or (BACK | DOWN)
        atk.dir = next_bits & 15
        if next_bits & PARRY ~= 0 then atk.press_at = 0 end
        return
    end

    -- 记下这一招的段位（打击框出现时）和实际打到我的帧（只记第一次）
    if not atk.guard_seen and not atk.gone then
        local ok, g = pcall(strike_guard, param)
        if ok and g then
            atk.guard_seen = g
            entry_of(atk.char, atk.id, true).guard = g
            json.dump_file(DIR .. "parry_table.json", learned)
        end
    end
    if not atk.contact_at and (hurt or cur.grd > was.grd or cur.my_stop > was.my_stop or cur.opp_stop > was.opp_stop) then
        atk.contact_at = now
        -- 480..489 是斗气防御的各个动作；防御硬直的计时器在斗气防御成功时也会涨，所以先看动作
        if cur.me >= 480 and cur.me <= 489 then atk.outcome = "parry:" .. cur.me
        elseif hurt then atk.outcome = "hit"
        else atk.outcome = "guard" end
        local e = entry_of(atk.char, atk.first_id, true)
        if e.contact ~= now then
            e.contact = now
            json.dump_file(DIR .. "parry_table.json", learned)
        end
        -- 打到我的时候对手身上没有打击框：飞行道具。记一个（距离, 帧）样本
        if shot_src and shot_src.t0 == atk.t0 then shot_src.done = true end
        if atk.proj or (not atk.guard_seen and atk.hits > 0) then
            atk.proj = true
            add_shot(atk.char, atk.first_id, atk.dist, tick - atk.t0)
        elseif not e.reach or atk.dist > e.reach then
            e.reach = atk.dist                     -- 打击招：记下出招时离多远还能打到我
            json.dump_file(DIR .. "parry_table.json", learned)
        end
        -- 精防后抢招：单段的打击招，而且起手招够得到。飞行道具不抢；多段招在下面，等每一下都精防完
        if combo_cfg and PERFECT[cur.me] and atk.guard_seen and not atk.multi and not atk.proj and cur.dist <= combo_cfg.range then
            combo = { t = 0, actions = {}, hits = 0, char = atk.char, id = atk.id, land = e.land }
            finish()
            combo_step(cur, cur)
            return
        end
    end
    -- 多段招：记着的每一下都精防了（一下不多一下不少），最后一下之后也抢招。
    -- 记的不全、或者这一招后面还连着别的招，抢了会被打断；combo_step 里会记下来，下次就不在这里抢了。
    if touched and combo_cfg and atk.multi and not atk.proj and atk.guard_seen and atk.plan and (#atk.plan >= 2 or atk.trimmed)
        and atk.each == string.rep("P", #atk.plan) and cur.dist <= combo_cfg.range
        and not entry_of(atk.char, atk.first_id, true).chain then
        combo = { t = 0, actions = {}, hits = 0, char = atk.char, id = atk.id, multi = true,
                  land = entry_of(atk.char, atk.first_id, true).land }
        finish()
        combo_step(cur, cur)
        return
    end

    if neutral and atk.proj and not atk.turned and not atk.gone and #pends == 0 and atk.outcome and #atk.contacts >= (atk.plan and #atk.plan or 1)
        and atk.each:sub(-1) ~= "H" and cur.grd == 0 and cur.dmg == 0 and (cur.my_stop == 0 or PERFECT[cur.me]) and not cur.opp_air and cur.opp >= attack_min and proj_turn(cur) then
        finish()
        return
    end

    local how = neutral and #pends == 0 and opening(cur, now, threat)
    -- 波的起手（豪鬼 903）没有判定，看着像空档，其实几帧后就变成波：来得及打断才打，不然准备防
    local shot = how == "free" and entry_of(atk.char, cur.opp, false)
    if shot and shot.shot and cur.frame < shot.shot then
        local left = shot.shot - cur.frame - 1
        if left > 0 and neu_attack(cur, left, nil, true) then finish() return end
        how = nil
    end
    if how then
        local left = cur.opp_margin - cur.frame - 1                      -- 对手收招还剩几帧：够打就直接打
        if how == "free" and cur.opp >= attack_min and left > 0 and not cur.opp_air and neu_attack(cur, left) then
            finish()
            return
        end
        neu_step(cur, was, how == "walk")
        return
    end

    -- 下一帧要不要按
    if cur.dist > range and not threat and not (atk.proj and atk.plan) then return end
    -- 下一下是第几帧：plan 里还没打到、也还没过去的第一个
    local last = atk.contacts[#atk.contacts] or -1
    local target = nil
    -- 离上一下不到 3 帧的那一下不去卡：来不及让游戏处理到松开，按了也只是蓝防。这段时间只拉防
    -- （实测春丽 1215：我方不在防御硬直里时，紧跟着的那一下有时根本碰不到我）。
    for _, h in ipairs(atk.plan or {}) do
        if h > last and h > now and (last < 0 or h - last >= 3) then target = h break end
    end
    local press
    if cur.burn or (atk.mode == "guard" and not blue_only) then
        press = false                              -- 虚损（按了会变成出招），或者这一招抽到普通防御
    elseif blue_only then
        press = true                               -- 不卡时机：一直按住
    elseif atk.mode == "blue" then
        -- 蓝防：快打到了才按，最后一下打到就松开。不知道第几帧打到、或者没打到，就不按（空按收招很长，会被投）
        local p = atk.plan
        press = p ~= nil and now + 1 >= p[1] - BLUE_LEAD and #atk.contacts < #p and now <= p[#p] + 2
    elseif not atk.plan then
        press = false                              -- 不知道第几帧打到：只拉防
    elseif target then
        -- 下一帧是对手这一招的第 frame+1 帧。没到时候就松开，这样每一下都是新按下。
        -- 上一下防住之后，要让游戏先处理到"松开"的一帧，再按才算新的一次斗气防御；防住后的第 1 帧我方还在停顿里，不算。
        -- 所以离上一下不到 4 帧时改用 lead_next（默认 0 = 打到的那一帧才按），否则游戏当成一直按着，只出蓝防
        -- （实测 2026-12-13：春丽 1215 间隔 3 帧，提前 1 帧按，后面全是蓝防）。
        local l = lead
        if #atk.contacts > 0 and target - last < 4 then l = lead_next end
        press = now + 1 >= target - l
    elseif #atk.contacts > 0 and (atk.multi or atk.proj) then
        press = false                              -- 多段招里没有可卡的下一下、飞行道具已经防住：松开，只拉防
    else
        press = atk.press_at ~= nil                -- 记过的那一下过了还没打到：按过斗气防御就按到这招结束，否则继续拉防
    end
    -- 方向。精防要按对高度：下段按后下，其余按后。按错高度只出蓝防
    -- （实测：站着防下段 640 -> 485 蓝防；蹲着防站蹲都能防的 608 / 667 / 617 -> 483 蓝防；按对了才是 486 / 487 / 488）。
    -- 所以不知道段位时：只拉防就按后下（地面招里下段防不住才挨打），要按斗气防御就按后（最坏是蓝防）。
    local guard = atk.known_guard or atk.guard_seen
    local dir = BACK
    if guard == 6 or (not guard and not press and not cur.opp_air) then dir = BACK | DOWN end
    next_bits = dir
    atk.dir = atk.dir or dir
    if press then
        next_bits = PARRY | dir
        if not atk.press_at then
            atk.press_at = now + 1
            atk.me_before = cur.me      -- 按下前一帧我在做什么（还在收招 / 硬直里的话，这次按键不会出斗气防御）
            atk.dir = dir
        end
    end
    atk.bits = next_bits
end

return {
    hooks = {
        ["app.BattleFlow::UpdateFrameEnd"] = { post = function(retval)
            local was = prev
            frame_end()
            if was and tune.rev_wake then rev_step(prev, was) end
            if pend_bits and input_mask == 15 then next_bits = pend_bits end   -- 拆投、连招时不抢
        end },
        ["app.FBattleInput::confirmBattleInput"] = { post = function(retval)
            if not next_bits or os.time() - last_alive > ALIVE_SECONDS then return end
            local infos = f_input:get_data(nil):get_field("StorageData"):get_field("Info")
            local info = infos:get_element(my_slot)
            local bits = next_bits
            if info:get_field("InputSide") == 0 then     -- 我方在左侧：前 = 屏幕右（原始输入的 8）
                bits = (bits & ~12) | ((bits & 4) << 1) | ((bits & 8) >> 1)
            end
            -- 平时方向由这里决定，攻击键是在你手上按的基础上加；连招时全部由这里决定
            info:call("set_InputNew32", (info:call("get_InputNew32") & ~input_mask) | bits)
        end },
    },
    on_frame = function()
        render = render + 1
        if render % 15 ~= 0 then return end
        local a = json.load_file(DIR .. "parry_alive.json")   -- 正好撞上写入时读不到，沿用上一次的值
        if a and a.t then last_alive = a.t end
        if os.time() - last_alive > ALIVE_SECONDS then combo = nil end
    end,
    on_unload = function() log:close() combo_log:close() end,
}
