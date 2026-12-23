"""从录好的回放里挖本田的连招：纯统计，不训练。

用法：
    python tools/mine_combos.py            # 用数据目录里所有完整的回放录制
    python tools/mine_combos.py --min 2    # 只显示出现过至少 2 次的路线

连招的定义（近似）：对手连续掉血，且两次掉血之间对手一直处于受击状态
（damage_time > 0、空中被追打 combo_dm_air > 0、或 hitstop 中）。
记录器还没录游戏自己的连击计数，所以这里是推断出来的；投技和演出技可能被切碎。

每条连招保留情境：起手招、是否版边、花了多少斗气和 SA、伤害、段数。
招式用动作 ID 表示，括号里是出招那一帧的输入（数字键盘记法，6 = 前）。
"""
import argparse
import collections
import csv
import glob
import json
import os

DATA_DIR = r"C:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6\reframework\data\sf6ai"
HONDA = 20
CORNER_X = 650 * 65536   # 场地半宽约 765；离版边约 115 以内算版边
BUTTONS = [(16, "LP"), (32, "MP"), (64, "HP"), (128, "LK"), (256, "MK"), (512, "HK")]


def numpad(raw, side):
    """原始输入 -> 数字键盘记法。side 0 = 在左侧（右是前），1 = 在右侧。"""
    fwd, back = (8, 4) if side == 0 else (4, 8)
    col = 2 if raw & fwd and not raw & back else 0 if raw & back and not raw & fwd else 1
    row = 2 if raw & 1 and not raw & 2 else 0 if raw & 2 and not raw & 1 else 1
    buttons = "".join(name for bit, name in BUTTONS if raw & bit)
    return str(row * 3 + col + 1) + buttons


def load_match(path):
    """读一份录制，只留对打中的帧；同一帧出现多次（倒退重算）取最后一次。"""
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not any(r["fight_st"] == "7" for r in rows):
        return None  # 不是打完的一整场（训练模式，或中途退出）
    frames = {}
    for r in rows:
        if r["fight_st"] == "4":
            frames[(int(r["RoundNo"]), int(r["stage_timer"]))] = r
    return [frames[k] for k in sorted(frames)]


def mine(frames, me, opp):
    """返回这一方打出的连招列表。"""
    def g(r, who, col):
        return int(r[f"{who}_{col}"])

    combos, cur = [], None
    for i in range(1, len(frames)):
        a, b = frames[i - 1], frames[i]
        if a["RoundNo"] != b["RoundNo"]:
            cur = None
            continue
        if cur and not cur["closed"]:
            # 我方新开始的攻击动作
            act = g(b, me, "mActionId")
            if act != g(a, me, "mActionId") and act >= 600:
                cur["route"].append((act, numpad(g(b, me, "InputNew"), g(b, me, "InputSide"))))
        drop = g(a, opp, "vital_new") - g(b, opp, "vital_new")
        stunned = g(b, opp, "damage_time") > 0 or g(b, opp, "combo_dm_air") > 0 or g(b, opp, "hit_stop") > 0
        if drop > 0:
            if cur is None:
                cur = {
                    "route": [(g(b, me, "mActionId"), numpad(g(b, me, "InputNew"), g(b, me, "InputSide")))],
                    "damage": 0, "hits": 0, "closed": False,
                    "corner": abs(g(b, opp, "pos_x")) >= CORNER_X,
                    "drive0": g(a, me, "focus_new"), "super0": g(a, me, "mSuperGauge"),
                    "round": b["RoundNo"], "frame": b["stage_timer"],
                }
                combos.append(cur)
            cur["damage"] += drop
            cur["hits"] += 1
            cur["drive1"], cur["super1"] = g(b, me, "focus_new"), g(b, me, "mSuperGauge")
        elif cur and not stunned:
            cur = None
    return combos


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=int, default=1, help="路线至少出现几次才显示")
    args = ap.parse_args()

    all_combos, n_matches, n_sides, n_frames = [], 0, 0, 0
    for meta_path in sorted(glob.glob(os.path.join(DATA_DIR, "rec_*.meta.json"))):
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        chars = meta.get("character_ids") or []
        if meta.get("schema_version", 0) < 1 or HONDA not in chars or meta.get("rows", 0) < 1000:
            continue
        frames = load_match(meta_path.replace(".meta.json", ".csv"))
        if not frames:
            continue
        n_matches += 1
        n_frames += len(frames)
        for i, c in enumerate(chars):
            if c == HONDA:
                n_sides += 1
                me, opp = ("p1", "p2") if i == 0 else ("p2", "p1")
                for combo in mine(frames, me, opp):
                    combo["vs"] = chars[1 - i]
                    combo["file"] = os.path.basename(meta_path)[:-10]
                    all_combos.append(combo)

    print(f"{n_matches} 场回放，{n_sides} 个本田视角，{n_frames} 帧对打，{len(all_combos)} 次命中或连招")
    multi = [c for c in all_combos if c["hits"] >= 2 and len(c["route"]) >= 2]
    print(f"其中 2 段以上且接了第二招的连招：{len(multi)} 次\n")

    groups = collections.defaultdict(list)
    for c in multi:
        groups[tuple(act for act, _ in c["route"])].append(c)
    print(f"{'次数':>4} {'平均伤害':>8} {'段数':>4} {'版边':>4} {'斗气':>6} {'SA格':>4}  路线：动作ID(输入)")
    for route, cs in sorted(groups.items(), key=lambda kv: (-len(kv[1]), -sum(c["damage"] for c in kv[1]))):
        if len(cs) < args.min:
            continue
        dmg = sum(c["damage"] for c in cs) / len(cs)
        hits = sum(c["hits"] for c in cs) / len(cs)
        corner = sum(c["corner"] for c in cs)
        drive = sum(max(0, c["drive0"] - c["drive1"]) for c in cs) / len(cs) / 10000
        bars = sum(max(0, c["super0"] - c["super1"]) for c in cs) / len(cs) / 10000
        text = " > ".join(f"{act}({inp})" for act, inp in cs[0]["route"])
        print(f"{len(cs):>4} {dmg:>8.0f} {hits:>4.1f} {corner:>2}/{len(cs):<1} {drive:>6.1f} {bars:>4.1f}  {text}")


if __name__ == "__main__":
    main()
