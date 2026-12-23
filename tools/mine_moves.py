"""从回放里整理"候选出招表"：本田每一串招之前和之中，专家实际按了什么。

用法：
    python tools/mine_moves.py          # 写 data/moves_candidates.json，并打印汇总

一"串"（chain）= 本田从普通状态进入攻击类动作（动作 ID >= CHAIN_MIN_ID），到回到普通状态为止。
斗气防御和斗气冲刺（480..520 一带）也算在串里，否则"招 > 斗气冲刺 > 招"会被切成两段。

每个样本保存原样的按键片段（不手写指令），之后由 tools/verify_moves.py 在训练模式里
原样重放，看能不能打出同一串动作。片段从起手前最多 PRE_MAX 帧开始，这样蓄力和搓招都在里面；
往前遇到本田自己在攻击、受击或防御就停，所以片段里的每一下按键在回放里都是"自由状态下按的"。

输入的写法（归一化）：1 上 2 下 4 前 8 后 16 轻拳 32 中拳 64 重拳 128 轻脚 256 中脚 512 重脚。
"""
import collections
import glob
import itertools
import json
import os

from mine_combos import CORNER_X, DATA_DIR, HONDA, load_match

OUT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "moves_candidates.json")
CHAIN_MIN_ID = 480  # 480..520 一带是斗气防御 / 斗气冲刺，600 以上是普通技、投、必杀、SA
PRE_MAX = 60        # 起手前最多保留多少帧按键（蓄力满是 40 帧）
GROUND_MAX_ID = 18  # 动作 ID 1..18 是站、蹲、前后走和它们的过渡（从四场回放的数据看出来的，不是官方定义）
SAMPLES_PER_CHAIN = 3


def norm_input(raw, side):
    """原始输入 -> 归一化输入（4 前 8 后）。原始输入里 4 是屏幕左、8 是屏幕右；在左侧时前 = 右。"""
    raw &= 1023
    if side == 0:
        raw = (raw & ~12) | ((raw & 4) << 1) | ((raw & 8) >> 1)
    return raw


def chains_of(frames, me, opp):
    def g(r, who, col):
        return int(r[f"{who}_{col}"])

    acts = [g(r, me, "mActionId") for r in frames]
    n, k = len(frames), 1
    while k < n:
        if not (acts[k] >= CHAIN_MIN_ID and acts[k - 1] < CHAIN_MIN_ID and frames[k]["RoundNo"] == frames[k - 1]["RoundNo"]):
            k += 1
            continue
        # 这一串到哪一帧为止
        e = k
        while e + 1 < n and acts[e + 1] >= CHAIN_MIN_ID and frames[e + 1]["RoundNo"] == frames[k]["RoundNo"]:
            e += 1
        # 片段从哪一帧开始
        s = k
        while (s - 1 >= 0 and k - (s - 1) <= PRE_MAX and acts[s - 1] < CHAIN_MIN_ID
               and frames[s - 1]["RoundNo"] == frames[k]["RoundNo"]
               and g(frames[s - 1], me, "damage_time") == 0 and g(frames[s - 1], me, "guard_time") == 0):
            s -= 1
        while s < k and not (acts[s] <= GROUND_MAX_ID and g(frames[s], me, "pos_y") == 0):
            s += 1

        seg = frames[s:e + 1]
        sides = {g(r, me, "InputSide") for r in seg}
        opp_hp0, opp_hp1 = g(frames[k - 1], opp, "vital_new"), g(frames[e], opp, "vital_new")
        hit = opp_hp1 < opp_hp0
        blocked = any(g(r, opp, "guard_time") > 0 for r in frames[k:e + 1])
        first_touch = next((r for r in frames[k:e + 1]
                            if g(r, opp, "damage_time") > 0 or g(r, opp, "guard_time") > 0), None)
        interrupted = e + 1 < n and g(frames[e + 1], me, "damage_time") > 0
        inputs = [norm_input(g(r, me, "InputNew"), g(r, me, "InputSide")) for r in seg]
        yield {
            "actions": [a for a, _ in itertools.groupby(acts[k:e + 1])],
            "round": int(frames[k]["RoundNo"]),
            "frame": int(frames[k]["stage_timer"]),
            "pre": k - s,                       # 起手前保留了几帧
            "length": e - s + 1,
            "start_action": acts[s],            # 片段第一帧时本田在做什么（<= 18 才是干净的起点）
            # 片段第一帧时专家已经蓄了多少帧力（四个蓄力槽里最大的）；重放前要先补上
            "charge": max(int(frames[s][f"{me}_charge{j}"] or 0) for j in range(4)),
            "start_dist": abs(g(frames[s], me, "pos_x") - g(frames[s], opp, "pos_x")) // 65536,
            "hit_dist": abs(g(frames[k], me, "pos_x") - g(frames[k], opp, "pos_x")) // 65536,
            "contact": "hit" if hit else "block" if blocked else "whiff",
            "opp_air": bool(first_touch and g(first_touch, opp, "pos_y") > 0),
            "opp_action": g(frames[k], opp, "mActionId"),
            "corner": abs(g(frames[k], opp, "pos_x")) >= CORNER_X,
            "damage": opp_hp0 - opp_hp1,
            "drive": g(frames[k - 1], me, "focus_new") - g(frames[e], me, "focus_new"),
            "super": g(frames[k - 1], me, "mSuperGauge") - g(frames[e], me, "mSuperGauge"),
            "side_switch": len(sides) > 1,
            "interrupted": interrupted,
            "inputs": [[v, len(list(grp))] for v, grp in itertools.groupby(inputs)],   # [输入, 持续帧数]
        }
        k = e + 1


def quality(c):
    """越小越适合拿去对着站立木桩验证。"""
    return (c["side_switch"], c["interrupted"], c["start_action"] > GROUND_MAX_ID,
            c["contact"] != "hit", c["opp_air"], c["corner"], c["length"])


def main():
    by_chain = collections.defaultdict(list)
    for meta_path in sorted(glob.glob(os.path.join(DATA_DIR, "rec_*.meta.json"))):
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        chars = meta.get("character_ids") or []
        if meta.get("schema_version", 0) < 1 or HONDA not in chars or meta.get("rows", 0) < 1000:
            continue
        frames = load_match(meta_path.replace(".meta.json", ".csv"))
        if not frames:
            continue
        for i, c in enumerate(chars):
            if c != HONDA:
                continue
            me, opp = ("p1", "p2") if i == 0 else ("p2", "p1")
            for chain in chains_of(frames, me, opp):
                chain["file"], chain["side"], chain["vs"] = os.path.basename(meta_path)[:-10], me, chars[1 - i]
                by_chain[tuple(chain["actions"])].append(chain)

    out = []
    for actions, cs in sorted(by_chain.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        cs.sort(key=quality)
        out.append({"actions": list(actions), "count": len(cs),
                    "contacts": dict(collections.Counter(c["contact"] for c in cs)),
                    "samples": cs[:SAMPLES_PER_CHAIN]})
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump({"pre_max": PRE_MAX, "chains": out}, f)

    total = sum(c["count"] for c in out)
    ids = {a for c in out for a in c["actions"]}
    clean = [c for c in out if quality(c["samples"][0])[:3] == (False, False, False)]
    on_dummy = [c for c in clean if c["samples"][0]["contact"] == "hit" and not c["samples"][0]["opp_air"]]
    print(f"{total} 串，{len(out)} 种不同的串，涉及 {len(ids)} 个攻击动作 ID")
    print(f"有干净起点的：{len(clean)} 种；其中最好的样本是打中地面对手的：{len(on_dummy)} 种")
    print(f"写入 {OUT_PATH}\n")
    print(f"{'次数':>4} {'干净':>4} {'接触':<6} {'距离':>4} {'前置':>4} {'伤害':>5}  动作串")
    for c in out:
        s = c["samples"][0]
        ok = "是" if quality(s)[:3] == (False, False, False) else "否"
        print(f"{c['count']:>4} {ok:>4} {s['contact']:<6} {s['hit_dist']:>4} {s['pre']:>4} {s['damage']:>5}  {' > '.join(map(str, c['actions']))}")


if __name__ == "__main__":
    main()
