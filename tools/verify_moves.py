"""在训练模式里验证候选出招表：把专家的按键片段原样重放，看能不能打出同一串动作。

前提：训练模式，P1 是本田，木桩站立不防御、血和气槽自动回复；记录器每帧落盘（FLUSH_EVERY = 1）。
游戏窗口必须在前台。脚本运行期间手柄归脚本；切到别的窗口脚本会自己停下并松开所有键。
用法：
    python tools/verify_moves.py --focus                 # 所有有干净起点的串，每串试 3 次
    python tools/verify_moves.py --focus --only 603      # 只试动作串恰好是 603 的
    python tools/verify_moves.py --focus --max-len 3 --tries 5

按键是"锁帧"发的：每收到游戏的一个逻辑帧，才把手柄设成片段里的下一帧输入。
结果写到 data/moves_verified.json：每串试了几次、几次打出完全相同的动作串、实际打出了什么、
以及按键保真度（游戏实际读到的输入和想按的输入有几帧不一样）。
"""
import argparse
import itertools
import json
import os
import time

import vgamepad as vg

from live import Live
from mine_moves import CHAIN_MIN_ID, GROUND_MAX_ID, OUT_PATH as CANDIDATES_PATH
from pad_play import DOWN, LEFT, PAD_BUTTONS, RIGHT, UP
from pad_test import focus_game, foreground_title

RESULT_PATH = os.path.join(os.path.dirname(CANDIDATES_PATH), "moves_verified.json")
GAME_TITLE = "Street Fighter 6"
BUTTON_BITS = [(16, "LP"), (32, "MP"), (64, "HP"), (128, "LK"), (256, "MK"), (512, "HK")]
DIST_TOL = 12       # 走位到目标距离时允许的误差
AFTER_FRAMES = 90   # 片段按完后再看多少帧


class Abort(Exception):
    pass


def set_pad(pad, bits, on_left):
    """归一化输入（4 前 8 后）-> 手柄。on_left：P1 在左侧，前 = 右。"""
    pad.reset()
    if bits & 1:
        pad.press_button(button=UP)
    if bits & 2:
        pad.press_button(button=DOWN)
    if bits & 4:
        pad.press_button(button=RIGHT if on_left else LEFT)
    if bits & 8:
        pad.press_button(button=LEFT if on_left else RIGHT)
    for bit, name in BUTTON_BITS:
        if bits & bit:
            button = PAD_BUTTONS[name]
            if isinstance(button, str):
                getattr(pad, button)(value=255)
            else:
                pad.press_button(button=button)
    pad.update()


def norm(row):
    """游戏实际读到的 P1 输入，归一化成 4 前 8 后。"""
    raw = row["p1_InputNew"] & 1023
    if row["p1_InputSide"] == 0:
        raw = (raw & ~12) | ((raw & 4) << 1) | ((raw & 8) >> 1)
    return raw


def next_frame(live):
    row = live.wait(1.0)
    if row is None:
        raise Abort("1 秒内没有新的逻辑帧（游戏暂停了，或记录器没在录）")
    if foreground_title() != GAME_TITLE:
        raise Abort("游戏窗口不在前台")
    return row


def dist(row):
    return abs(row["p1_pos_x"] - row["p2_pos_x"]) // 65536


def idle(row):
    return (row["p1_mActionId"] <= GROUND_MAX_ID and row["p1_pos_y"] == 0
            and row["p2_mActionId"] <= GROUND_MAX_ID and row["p2_pos_y"] == 0
            and row["p2_damage_time"] == 0 and row["fight_st"] == 4)


def get_ready(live, pad, target_dist):
    """等双方都回到普通站立，再走到目标距离。返回最后的距离；做不到返回 None。"""
    set_pad(pad, 0, True)
    calm = 0
    for _ in range(900):
        row = next_frame(live)
        calm = calm + 1 if idle(row) else 0
        if calm >= 20:
            break
    else:
        return None
    for _ in range(600):
        d = dist(row)
        if abs(d - target_dist) <= DIST_TOL:
            break
        set_pad(pad, 4 if d > target_dist else 8, row["p1_InputSide"] == 0)
        row = next_frame(live)
    set_pad(pad, 0, True)
    for _ in range(15):
        row = next_frame(live)
    return dist(row)


def replay(live, pad, sample):
    """锁帧重放一个样本。返回这段时间里的所有行，和想按的逐帧输入。"""
    wanted = [bits for bits, n in sample["inputs"] for _ in range(n)]
    if sample["charge"] > 0:
        # 专家在片段开始前就蓄着力：先按住后下把它补上（后下同时蓄"后"和"下"，蹲着不会改变距离）
        wanted = [2 | 8] * (sample["charge"] + 5) + wanted
    rows, i = [], 0
    row = live.row
    while i < len(wanted) + AFTER_FRAMES:
        set_pad(pad, wanted[i] if i < len(wanted) else 0, row["p1_InputSide"] == 0)
        row = next_frame(live)
        rows.extend(live.fresh)
        i += live.new_rows          # Python 落后时跳过相应的帧，保持和游戏对齐
    return rows, wanted


def fidelity(rows, wanted):
    """游戏实际读到的输入 vs 想按的输入：找最吻合的延迟，返回 (延迟帧数, 不一致的帧数)。"""
    got = [norm(r) for r in rows]
    best = None
    for lag in range(0, 9):
        bad = sum(1 for i, w in enumerate(wanted) if i + lag < len(got) and got[i + lag] != w)
        if best is None or bad < best[1]:
            best = (lag, bad)
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--focus", action="store_true")
    ap.add_argument("--tries", type=int, default=3)
    ap.add_argument("--max-len", type=int, default=99, help="动作串最多几个动作")
    ap.add_argument("--only", help="只试这一串，例如 603 或 603,605")
    ap.add_argument("--limit", type=int, default=999, help="最多试几种串")
    args = ap.parse_args()

    with open(CANDIDATES_PATH, encoding="utf-8") as f:
        chains = json.load(f)["chains"]
    todo = []
    for c in chains:
        s = c["samples"][0]
        clean = not s["side_switch"] and not s["interrupted"] and s["start_action"] <= GROUND_MAX_ID
        if args.only:
            if c["actions"] == [int(x) for x in args.only.split(",")]:
                todo.append(c)
        elif clean and len(c["actions"]) <= args.max_len:
            todo.append(c)
    todo = sorted(todo, key=lambda c: len(c["actions"]))[:args.limit]
    print(f"要验证 {len(todo)} 种串，每种 {args.tries} 次")

    if args.focus:
        focus_game()
    pad = vg.VX360Gamepad()
    time.sleep(2.0)   # 等系统认出手柄
    live = Live()
    results = []
    try:
        if live.wait(2.0) is None:
            raise Abort("记录器没有输出")
        for c in todo:
            sample = c["samples"][0]
            want = c["actions"]
            entry = {"actions": want, "sample": {k: sample[k] for k in ("file", "side", "round", "frame")},
                     "tries": []}
            results.append(entry)
            for _ in range(args.tries):
                d = get_ready(live, pad, sample["start_dist"])
                if d is None:
                    entry["tries"].append({"error": "not idle"})
                    continue
                hp0 = live.row["p2_vital_new"]
                rows, wanted = replay(live, pad, sample)
                acts = [a for a, _ in itertools.groupby(r["p1_mActionId"] for r in rows) if a >= CHAIN_MIN_ID]
                lag, bad = fidelity(rows, wanted)
                entry["tries"].append({
                    "got": acts, "ok": acts == want, "start_dist": d,
                    "combo": max(r["p1_mComboCount"] or 0 for r in rows),
                    "hp_drop": hp0 - min(r["p2_vital_new"] for r in rows),
                    "lag": lag, "bad_frames": bad, "frames": len(wanted),
                })
            oks = sum(1 for t in entry["tries"] if t.get("ok"))
            last = entry["tries"][-1]
            print(f"{oks}/{len(entry['tries'])}  想要 {'>'.join(map(str, want))}  "
                  f"最后一次 {'>'.join(map(str, last.get('got', [])))}  "
                  f"伤害 {last.get('hp_drop')} 专家 {sample['damage']}  "
                  f"延迟 {last.get('lag')} 帧，按键不一致 {last.get('bad_frames')}/{last.get('frames')} 帧")
    except Abort as e:
        print("中止：", e)
    finally:
        pad.reset()
        pad.update()
        with open(RESULT_PATH, "w", encoding="utf-8") as f:
            json.dump(results, f)
        print("结果写入", RESULT_PATH)


if __name__ == "__main__":
    main()
