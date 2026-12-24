"""自动防守的实验：对手出招时脚本替你拉防，知道时机的招卡精防，被投时拆投。用来测这套框架的反应有多准。

只在训练模式里用；Ctrl+C 退出（退出后游戏内的部分 3 秒内自动失效）。
    python tools/parry.py                 # 默认控制 1P
    python tools/parry.py --player 2      # 同一套逻辑控制 2P，对手的输入保持原样
    python tools/parry.py --lead 0        # 卡在打到的那一帧按
    python tools/parry.py --blue          # 蓝防：对手一动就按住，不卡时机
    python tools/parry.py --no-combo      # 只防，精防成功后不打连招

精防成功后默认接着打连招：脚本替你按起手招，再按它打中 / 被防的结果放录好的后续（data/assist_clips.json）。
起手招按距离选：离对手不超过 --hp-range 用站重拳（打中才能取消接连招），再远用站中拳，超过 --combo-range 不打。
这两个距离是 tools/reach.py 量出来的。

游戏内的部分是 lua/dev/parry.lua（时机、方向、范围怎么来的都写在那里）。它每招写一行日志，这里翻译成一句话。
每招的段位（下段要按后下）和会移动的招实际打到的帧，是见过一次后记住的，存在游戏目录的
reframework/data/sf6ai/dev/parry_table.json 里；所以同一招第一次可能方向不对或偏早，第二次起才准。
不知道第几帧打到的招（飞行道具、部分必杀）只拉防。对手出投时不按斗气防御，被抓到后连按轻拳 + 轻脚拆投。
"""
import argparse
import json
import os
from pathlib import Path
import time

from pad_send import PadSender
from audit_parry import apply_pending
from assist import BRANCH_NAMES, DEV_DIR, REPO_DIR, WHIFF_MARGIN, dev_run, load_clips, write_alive

STARTERS = {"mp": (603, 32, "站中拳"), "hp": (605, 64, "站重拳"), "low": (633, 2 | 256, "蹲中脚")}     # 精防后的起手招：动作、按键、名字
ENDERS_PATH = os.path.join(REPO_DIR, "data", "enders.json")   # 相扑步抛起之后的后续
TUNING_PATH = os.path.join(REPO_DIR, "data", "tuning.json")    # 所有概率
NEUTRAL_PATH = os.path.join(REPO_DIR, "data", "neutral.json")  # 立回出哪些招：帧数、距离、打中 / 被防后的按键
PAD_LAG = 2                         # 虚拟手柄按下到游戏读到，比"下一帧"多晚几帧（2026-12-23 实测，固定）
PAD_WAIT = 4                        # 手柄接上后等几秒再开始（实测游戏 2.4~3.4 秒后才读得到）
AIR_HP_BITS = 64                    # 躲指令投跳起来后在空中按的键：重拳

GUARD = {"7": "站蹲都能防", "6": "下段", "5": "必须站防"}
DIRS = {"8": "后", "10": "后下"}
PARRY_ACTIONS = {"483": "蓝防", "484": "蓝防", "485": "蓝防", "486": "精防", "487": "精防", "488": "精防"}


def describe(line):
    (_, opp, main, known_contact, known_guard, contact, guard_seen, press, direction, me_before,
     outcome, my_actions, dist, multi, hits, each, proj, pred, rate, *extra) = line.split(",")
    if opp == "0":
        kind, _, action = outcome.partition(":")
        result = {"none": "没再打到我", "hit": "被打中", "guard": "普通防御",
                  "parry": "斗气防御 " + PARRY_ACTIONS.get(action, "动作 " + action)}[kind]
        held = DIRS.get(direction, direction) + ("+中拳中脚" if press != "nil" else "")
        return f"  对手没在出招但仍有威胁：我按住{held}；{result}（打到 {hits} 次）"
    if 715 <= int(opp) <= 729:
        result = {"tech": "抓到我，拆投成功", "thrown": "抓到我，没拆掉", "none": "没抓到我"}[outcome]
        return f"对手出投（动作 {opp}，距离 {dist}）：{result}；我的动作 {my_actions or '-'}"
    text = f"对手动作 {opp}（距离 {dist}）"
    if proj == "true":
        text += "：飞行道具，" + (f"按距离估第 {pred} 帧打到" if pred != "nil" else "样本不够，估不出第几帧打到")
    else:
        text += f"：数据里第 {main} 帧有判定" if main not in ("nil", "-1") else "：数据里没有判定帧"
        if known_contact != "nil":
            text += f"，上次第 {known_contact} 帧打到"
    if guard_seen != "nil":
        text += f"，{GUARD.get(guard_seen, 'GuardBit ' + guard_seen)}"
    if multi == "true":
        text += "，多段"
    if rate not in ("nil", "0"):
        text += f"，精防率 {rate}%"
    if extra and extra[0] not in ("nil", ""):
        text += f"，这个距离段连续挥空 {extra[0]} 次，跳过蓝防" if press == "nil" else "，距离缩短，恢复蓝防"
    if len(extra) > 1 and extra[1] not in ("nil", ""):
        text += f"，接波随机提前 {extra[1]} 帧"
    if press != "nil":
        text += f"；我第 {press} 帧按{DIRS.get(direction, direction)}+中拳中脚（按之前我在动作 {me_before}）"
    elif direction != "nil":
        text += f"；我只拉防（{DIRS.get(direction, direction)}）"
    if outcome == "none":
        text += "；没打到我"
    else:
        kind, _, action = outcome.partition(":")
        result = {"hit": "被打中", "guard": "普通防御", "parry": "斗气防御 " + PARRY_ACTIONS.get(action, "动作 " + action)}[kind]
        text += f"；第 {contact} 帧打到，结果：{result}"
        if int(hits) > 1:
            names = [("P", "精防"), ("B", "蓝防"), ("G", "普通防御"), ("H", "被打中")]
            text += f"；共打到 {hits} 下：" + "、".join(f"{name} {each.count(c)}" for c, name in names if c in each) + f"（{each}）"
    return text + f"；我的动作 {my_actions or '-'}"


def load_enders():
    with open(ENDERS_PATH, encoding="utf-8") as f:
        return json.load(f)


def load_tuning():
    """可以调的参数，去掉分组和说明：{名字: 数值}。"""
    with open(TUNING_PATH, encoding="utf-8") as f:
        return {k: v[0] for group in json.load(f).values() for k, v in group.items()}


def load_neutral():
    """立回的出招表，按键展开成逐帧。"""
    with open(NEUTRAL_PATH, encoding="utf-8") as f:
        t = json.load(f)
    for o in t["pokes"] + [t["drive_rush"], t["drive_rush_low"], t["stomp"], t["hyakkan"]]:
        for k in ("inputs", "hit", "block", "far", "smash", "smash3", "head", "head3"):
            if o.get(k):
                o[k] = [v for v, n in o[k] for _ in range(n)]
    for route in t["light_routes"]:
        route["keys"] = [v for v, n in route.pop("inputs") for _ in range(n)]
        route["cancel"] = next(i for i, v in enumerate(route["keys"]) if v not in (10, 26))
    return {k: t[k] for k in ("pokes", "drive_rush", "drive_rush_low", "stomp", "hyakkan", "light_routes")}


def load_dry():
    """不花斗气的后续：{起手动作: [{max, weight, keys}]}。"""
    with open(NEUTRAL_PATH, encoding="utf-8") as f:
        t = json.load(f)["dry"]
    return {a: [{"max": o["max"], "weight": o["weight"], "hands": o.get("hands"), "route": o.get("route"),
                 "keys": [v for v, n in o["inputs"] for _ in range(n)]} for o in v]
            for a, v in t.items() if a != "source"}


def describe_combo(line):
    cols = line.split(",")
    _, result, starter_after, actions, hits, starter, dist, ender = cols[:8] + ["nil"] * (8 - len(cols))
    if result.startswith("drc_"):
        why = {"hit": "抓到", "jump": "被跳掉", "walk_miss": "后走躲开", "far": "疑似距离不够",
               "interrupted": "被打断", "early": "还在防御硬直", "immune": "对手无敌或免投",
               "attack": "对手出招", "unknown": "原因待确认"}
        return f"  绿冲指令投，中拳被防距离 {dist}，投起手距离 {starter_after}，{why[result[4:]]}"
    if result in ("neu_adv", "neu_turn", "pp_turn"):
        name = {"600": "站轻拳", "616": "蹲轻拳", "617": "蹲轻拳", "900": "轻头锤", "901": "中头锤","603": "站中拳", "604": "站中拳", "619": "蹲中拳", "620": "蹲中拳", "615": "蹲轻拳", "633": "蹲中脚", "634": "蹲中脚",
                "626": "蹲轻脚", "629": "蹲轻脚", "605": "站重拳", "606": "站重拳", "902": "头锤", "908": "头锤"}.get(starter, "动作 " + starter)
        if result == "pp_turn":
            choice = "继续防守" if starter == "0" else f"选{name}"
            return f"    精防动作 {actions}，距离 {dist}，预计优势 {int(starter_after):+d} 帧，{choice}"
        if result == "neu_turn":
            return f"    防住对手的{name}（距离 {dist}）：实时算出我 {int(starter_after):+d} 帧"
        return f"    {name}之后（距离 {dist}）：实时算出我 {int(starter_after):+d} 帧"
    names = {"di": "反迸", "grab": "指令投", "throw": "普通投", "sa1": "SA1", "sa2": "SA2", "sa3": "SA3", "jump": "原地跳"}
    if result == "impact_plan":
        return f"  对手迸放（距离 {dist}）：第 {starter_after} 帧用{names[actions]}应对（第 25 帧打到）"
    if result.startswith("impact_aa"):
        _, opt, what = result.split("_")
        return (f"  对空：{'站重拳' if opt == 'aahp' else '重头锤'}（对手离落地 {starter_after} 帧、距离 {dist} 时按），"
                + {"win": "打中", "lose": "被打中", "none": "没打中"}[what] + f"；我的动作 {actions or '-'}")
    if result.startswith("impact_rev"):
        _, opt, what = result.split("_")
        name = {"revsa1": "SA1", "revsa2": "SA2", "revsa3": "SA3 / CA", "revhead": "加强头锤"}[opt]
        return (f"  凹无敌：{name}（能动后第 {starter_after} 帧按，距离 {dist}），"
                + {"win": "打中", "lose": "被打中", "none": "没打中"}[what] + f"；我的动作 {actions or '-'}")
    if result.startswith("impact_"):
        _, opt, what = result.split("_")
        return f"    {names[opt]}：{ {'win': '赢了', 'lose': '被打中', 'none': '没有结果', 'hit': '抓到了', 'miss': '没抓到', 'hurt': '出手前被打中'}[what]}；我的动作 {actions or '-'}"
    if ender != "nil":
        label = next(e["label"] for e in load_enders() if e["name"] == ender.rstrip("!"))
        actions += "（后续：" + label.replace(" > ", "→") + ("，算出来能打死" if ender.endswith("!") else "") + "）"
    move = next((name for action, _, name in STARTERS.values() if str(action) == starter), {"619": "蹲中拳", "615": "蹲轻拳", "626": "蹲轻脚", "600": "站轻拳"}.get(starter, "起手招"))
    move_at = f"{move}（距离 {dist}）" if dist != "nil" else move
    if len(cols) > 8 and cols[8] not in ("", "nil"):
        route = {"link": "连轻拳", "palm": "推炮掌", "hands": "百裂", "drc": "单绿冲", "double": "双绿冲"}
        if cols[8].startswith(("two_", "three_")):
            route.update({r["name"]: r["label"] for r in load_neutral()["light_routes"]})
        move_at += f"（{route.get(cols[8], cols[8])}）"
    if result.endswith("_nocharge"):
        return f"  {move_at}：蓄力不够或者前一拳打空，没硬出百贯落 / 头锤；我的动作 {actions or '-'}"
    no_clip = result.endswith("_no_clip")
    result = result.replace("_no_clip", "")
    if result == "neu_stomp":
        return f"  立回：对手被打远了，攒相扑魂（距离 {dist}）；我的动作 {actions or '-'}"
    if result == "neu_hyakkan":
        return f"  立回：指令投后百贯落（距离 {dist}），" + (f"打中，{hits} 段" if hits != "0" else "没打中") + f"；我的动作 {actions or '-'}"
    if result.startswith("neu") and starter in ("603", "633") and "480" in actions.split(">")[:4]:
        move_at = f"绿冲{'中拳' if starter == '603' else '下中脚'}（距离 {dist}）"
    for opt, name in (("throw", "普通投"), ("grab", "指令投")):
        if result.startswith(f"armor_{opt}_"):
            what = {"hit": "抓到了", "miss": "没抓到", "hurt": "出手前被打中"}[result.split("_")[2]]
            return f"  对付霸体，距离 {dist} 用{name}，{what}，动作 {actions or '-'}"
        if result.startswith(f"neu_{opt}_"):
            what = {"hit": "抓到了", "miss": "没抓到", "hurt": "出手前被打中"}[result.split("_")[2]]
            return f"  立回：{name}（距离 {dist}），{what}；我的动作 {actions or '-'}"
        if result.startswith(f"oki_{opt}_"):
            what = {"hit": f"抓到了（对手能动后第 {starter_after} 帧）", "miss": "没抓到", "hurt": "出手前被打中"}[result.split("_")[2]]
            return f"  压起身：{name}（距离 {dist}），{what}；我的动作 {actions or '-'}"
    for kind, title in (("oki", "压起身"), ("demo", "自测起手"), ("whiff", "差合"), ("neu", "立回"), ("crumple", "反迸打软倒之后")):
        if result.startswith(kind + "_"):
            if kind == "whiff":
                title += f"（对手动作 {starter_after} 挥空）"
            result = result[len(kind) + 1:]
            if result == "hurt":
                return f"  {title}：出手前被打中；我的动作 {actions or '-'}"
            if result == "no_starter":
                return f"  {title}：{move_at}没出来；我的动作 {actions or '-'}"
            text = f"  {title}：{move_at}"
            if kind == "oki":
                text += f"，对手能动后第 {starter_after} 帧见结果（0 = 能动的第一帧）"
            text += "，" + BRANCH_NAMES.get(result, result)
            return text + ("，这种情况没录后续" if no_clip else f"；动作 {actions.replace('>', ' > ')}；{hits} 段")
    if result.startswith("jump"):
        if result in ("jump_hurt", "jump_none", "jump_stuck"):
            what = {"jump_hurt": "没躲开，或者在空中 / 落地后被打了", "jump_none": "没跳起来", "jump_stuck": "一直没落地"}[result]
            return f"  跳起来躲：{what}；我的动作 {actions or '-'}"
        air, _, ground = result[5:].partition("_")      # jump_hit / jump_airwhiff，后面可能跟 _block / _whiff
        what = f"空中重拳{'打中' if air == 'hit' else '没打中'}（离落地 {starter_after} 帧时按的），落地{move_at}{BRANCH_NAMES.get(ground or 'hit')}"
        return f"  跳起来躲：{what}，" + ("这种情况没录后续" if no_clip else f"{hits} 段") + f"；我的动作 {actions or '-'}"
    if result == "no_starter":
        return f"  精防后的连招：{move_at}没出来；我的动作 {actions or '-'}"
    if result.startswith("stuffed"):
        why = {"stuffed_multi": "同一招的后一段，这招记为多段，下次一下一下防",
               "stuffed_more": "这招记着的几下不全，下次重新记",
               "stuffed_chain": "这招后面还连着别的招，以后它之后不抢招"}.get(result, "对手的另一招")
        return f"  精防后的连招：{move}出手前被打中（{why}）；我的动作 {actions or '-'}"
    if result == "whiff_air":
        return f"  精防后的连招：{move_at}打空，对手在空中；这招记为要等落地，下次落地后再出招"
    text = f"  精防后的连招：精防后第 {starter_after} 帧出{move_at}（前 60 帧是时间停顿），{BRANCH_NAMES.get(result, result)}"
    if no_clip:
        return text + "，这种情况没录后续"
    return text + f"；动作 {actions.replace('>', ' > ')}；{hits} 段"


def starter_cfg(key):
    """一个起手招的配置：动作、按键、第几帧碰到、各种结果的逐帧按键。没录过返回 None。"""
    action, bits, _ = STARTERS[key]
    entry = load_clips().get(str(action))
    if not entry or entry.get("contact_at") is None:
        return None
    return {"action": action, "bits": bits, "contact_at": entry["contact_at"],
            "clips": {b: [v for v, n in entry[b]["inputs"] for _ in range(n)] for b in BRANCH_NAMES if b in entry},
            # 录的时候结果那一帧的停顿帧数（旧片段没记）
            **{k: [v for v, n in entry[k]["inputs"] for _ in range(n)] for k in ("punish_hp", "punish_mp", "block_hp", "double_hit") if k in entry},
            "stops": {b: entry[b]["stop"] for b in (*BRANCH_NAMES, "double_hit") if b in entry and "stop" in entry[b]}}


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="只控制选中的一方，换边后仍控制同一名玩家。")
    ap.add_argument("--player", type=int, choices=(1, 2), default=1, help="控制 1P 或 2P（默认 1P）")
    ap.add_argument("--blue", action="store_true", help="不卡时机，对手一动就按住")
    ap.add_argument("--parry", type=int, metavar="PCT", help="自测：每一招固定有百分之几的机会用精防，不看 data/tuning.json")
    ap.add_argument("--blue-rate", type=int, metavar="PCT", help="自测：每一招固定有百分之几的机会用蓝防，不看 data/tuning.json")
    ap.add_argument("--no-whiff", action="store_true", help="不差合（对手挥空时不出拳）")
    ap.add_argument("--no-neutral", action="store_true", help="不主动走位、不牵制（自测选项打开时也不做）")
    ap.add_argument("--impact", choices=["di", "grab", "throw", "sa1", "sa2", "sa3", "jump", "guard"], help="自测：对手迸放时固定用这一种应对")
    ap.add_argument("--lead", type=int, default=1, help="提前几帧按下（1 = 打到的前一帧）")
    ap.add_argument("--lead-next", type=int, default=0, help="多段招里离上一下不到 4 帧的那一下提前几帧按（0 = 打到的那一帧）")
    ap.add_argument("--range", type=int, default=250, help="离对手多近才防（游戏判定这招威胁到你时也会防）")
    ap.add_argument("--attack-min", type=int, default=600, help="对手动作 ID 不小于这个数才算出招")
    ap.add_argument("--keep-dist", type=int, help="自测：对手没出招时，离得比这个远就替你往前走")
    ap.add_argument("--no-combo", action="store_true", help="精防成功后不打连招")
    ap.add_argument("--combo-range", type=int, default=210,
                    help="精防时离对手不超过这个距离才打连招（站中拳实测 220 以内打得到，221 以上打不到；留 10 的余量）")
    ap.add_argument("--hp-range", type=int, default=140,
                    help="精防后尝试站重拳的最远距离，实际接法还要看命中帧和学习记录")
    ap.add_argument("--oki",
                    help="对手倒地起身时怎么压：各种选择的权重（mp 中拳、low 蹲中脚打下段、throw 普通投、grab 指令投、wait 等着防），比如 mp=4,throw=1；none = 不压；不写就用 data/tuning.json 里的")
    ap.add_argument("--oki-aim", type=int, help="自测扫描用：压起身想在对手能动后第几帧生效，覆盖每种选择自己的默认值")
    ap.add_argument("--demo", action="store_true", help="自测：双方站着不动满 90 帧，所选玩家自己起一套连招")
    ap.add_argument("--demo-double", action="store_true", help="配合 --demo，站中拳起手，满足距离和斗气条件时打双绿冲，可用 --ender 选收尾")
    ap.add_argument("--ender", help="自测：相扑步抛起后固定接这一种（data/enders.json 里的 name），资源不够时照常选")
    vital = ap.add_mutually_exclusive_group()
    vital.add_argument("--demo-vital", type=int, help="自测：抛起时当作对手只剩这么多血")
    vital.add_argument("--demo-start-vital", type=int, help="配合 --demo，模拟起手前血量，用实际伤害逐段扣减")
    ap.add_argument("--jump-hp-lead", type=int, default=12, help="躲指令投跳起来后，离落地还有几帧时按空中重拳")
    args = ap.parse_args(argv)
    if args.demo_double and (not args.demo or args.no_combo):
        ap.error("--demo-double 需要 --demo 和连招功能")
    if args.demo_start_vital is not None and (not args.demo or args.demo_start_vital <= 0 or args.no_combo):
        ap.error("--demo-start-vital 需要正数、--demo 和连招功能")
    return args


def build_config(args):
    combo = None
    if not args.no_combo and starter_cfg("mp"):
        combo = {"mp": starter_cfg("mp"), "whiff_margin": WHIFF_MARGIN, "range": args.combo_range, "hp_range": args.hp_range,
                 "air_hp_bits": AIR_HP_BITS, "jump_hp_lead": args.jump_hp_lead}
        if starter_cfg("hp"):
            combo["hp"] = starter_cfg("hp")     # 没录过站重拳的后续就只用中拳

    if combo and starter_cfg("low"):
        combo["low"] = starter_cfg("low")

    tune = load_tuning()
    if args.parry is not None:
        tune.update(parry_normal=args.parry, parry_special=args.parry, parry_air=args.parry, parry_proj=args.parry, parry_sa=args.parry,
                    parry_step=0, parry_proj_step=0, parry_normal_max=100, parry_special_max=100, parry_air_max=100, parry_proj_max=100)
    if args.blue_rate is not None:
        tune.update(blue=args.blue_rate, blue_low=args.blue_rate, blue_proj=args.blue_rate, blue_step=0, blue_max=100)
    if not 0 <= tune["blue_proj_min"] <= tune["blue_proj_max"] or not 0 <= tune["blue_proj"] <= 100:
        raise ValueError("请检查 tuning.json 的接波概率和随机提前帧范围")
    if args.oki is None:
        oki = {k: tune["oki_" + k] for k in ("mp", "low", "throw", "grab", "wait")}
    else:
        oki = None if args.oki == "none" else {k: int(w) for k, w in (x.split("=") for x in args.oki.split(","))}

    neutral = combo and not (args.no_neutral or args.demo or args.keep_dist)
    return {
        "player": args.player, "blue": args.blue, "tune": tune, "whiff": not args.no_whiff,
        "impact": args.impact, "neutral": load_neutral() if neutral else None, "dry": load_dry(),
        "counter_pokes": load_neutral()["pokes"] if combo and not neutral else None,
        "lag": PAD_LAG, "lead": args.lead, "lead_next": args.lead_next, "range": args.range,
        "attack_min": args.attack_min, "keep_dist": args.keep_dist, "combo": combo,
        "oki": oki, "oki_aim": args.oki_aim, "demo": args.demo, "ender": args.ender, "demo_vital": args.demo_vital,
        "start_vital": args.demo_start_vital, "demo_double": args.demo_double,
        "enders": [{"name": e["name"], "damage": e["damage"], "super": e["super"], "drive": e["drive"],
                    "stock": e["stock"], "wall": e["wall"], "charge": e.get("charge"), "ground": e.get("ground"),
                    "keys": [v for v, n in e["inputs"] for _ in range(n)]} for e in load_enders()],
    }


def pad_check(old, player):
    """虚拟手柄的键到没到我方这一边；情况变了就提醒一次。"""
    try:
        with open(os.path.join(DEV_DIR, "pad_status.json"), encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        return old
    now = "ok" if s["mine"] * 2 >= s["want"] else "other" if s["other"] * 2 >= s["want"] else "none"
    if now != old and now != "ok":
        print({"other": f"虚拟手柄被分给了 {3 - player}P：请在游戏的手柄设置里把它换到 {player}P。",
               "none": "游戏没读到虚拟手柄：请把游戏窗口切到前台。"}[now])
    return now


def main():
    args = parse_args()
    cfg = build_config(args)
    apply_pending(Path(DEV_DIR) / "parry_table.json")
    tune, combo, neutral = cfg["tune"], cfg["combo"], cfg["neutral"]
    if os.path.exists(os.path.join(DEV_DIR, "pad_status.json")):
        os.remove(os.path.join(DEV_DIR, "pad_status.json"))
    with open(os.path.join(DEV_DIR, "parry_cfg.json"), "w") as f:
        json.dump(cfg, f)
    pad = PadSender()
    print(f"虚拟手柄已接上，等 {PAD_WAIT} 秒让游戏认出它……")
    time.sleep(PAD_WAIT)
    # 等旧模块卸载、新模块加载成功后再发心跳，避免切换玩家时唤醒旧模块。
    loaded = dev_run(os.path.join(REPO_DIR, "lua", "dev", "parry.lua"))
    if loaded.returncode != 0:
        raise SystemExit("游戏内的部分没加载成功：" + (loaded.stdout or loaded.stderr).strip())
    pad.start()
    print(f"用虚拟手柄控制 {args.player}P。游戏窗口要在前台；{3 - args.player}P 的输入不动。")
    print(f"主动精防（起始到重复出招上限）普通技 {tune['parry_normal']}~{tune['parry_normal_max']}% / 必杀 {tune['parry_special']}~{tune['parry_special_max']}% / 跳入 {tune['parry_air']}~{tune['parry_air_max']}% / 飞行道具 {tune['parry_proj']}~{tune['parry_proj_max']}% / SA {tune['parry_sa']}%，"
          f"普通蓝防 {tune['blue']}%（斗气少时 {tune['blue_low']}%，间隔 {tune['blue_cooldown']} 帧），接波蓝防 {tune['blue_proj']}%（随机提前 {tune['blue_proj_min']}~{tune['blue_proj_max']} 帧），"
          f"拆投 {tune['tech']}%，跳指令投 {tune['jump_grab']}%，对空 {tune['anti_air']}%，" + ("不差合" if args.no_whiff else "对手挥空时差合")
          + ("；主动走位、牵制" if neutral else "；不主动出招"))
    print("精防成功后接连招：" + ("、".join(STARTERS[k][2] + BRANCH_NAMES[b] for k in STARTERS if k in combo
                                      for b in combo[k]["clips"]) if combo else "不接"))
    print("开始工作（Ctrl+C 退出）")

    logs = [[os.path.join(DEV_DIR, "parry_log.csv"), describe, 1],       # 文件、怎么翻译、已经读到第几行（第一行是表头）
            [os.path.join(DEV_DIR, "parry_combo_log.csv"), describe_combo, 1]]
    check, away = None, False
    try:
        while True:
            write_alive("parry_alive")
            for log in logs:
                with open(log[0], encoding="utf-8") as f:
                    lines = f.read().splitlines()
                for line in lines[log[2]:]:
                    print(log[1](line))
                log[2] = max(log[2], len(lines))
            check = pad_check(check, args.player)
            if pad.away != away:
                away = pad.away
                print("游戏窗口不在前台：已松开所有键，1P 站着不动。" if away else "游戏回到前台，继续。")
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        pad.stop()
        dev_run("none")
        print("已退出，游戏内的部分已卸载。")


if __name__ == "__main__":
    main()
