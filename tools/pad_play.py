"""用虚拟手柄按一串招，再从记录器的输出里核对每一招是否真的出了。

前提：游戏在训练模式，P1 是本田，sf6ai_recorder.lua（v1）已加载。
注意：游戏窗口必须在前台。在后台时游戏不读手柄（2026-12-13 对照实验：后台 10 次按键 0 次读到）。
用法：
    python tools/pad_play.py                    # 普通技 + 必杀技
    python tools/pad_play.py normals            # 只打某一组
    python tools/pad_play.py --focus            # 先把游戏窗口切到前台

手柄键位（2026-12-13 实测，这台机器上游戏的默认手柄配置）：
    十字键 = 方向，X = 轻拳，Y = 中拳，RB = 重拳，A = 轻脚，B = 中脚，RT = 重脚
招式写法：数字键盘方向 + 按键，6 是"前"。脚本按 P1 当前站位换算成左右。
动作 ID 来自 2026-12-12 你自己在训练模式里按出来的录制。
"""
import argparse
import csv
import json
import os
import time

import vgamepad as vg

from pad_test import DATA_DIR, focus_game, foreground_title, send_cmd

FRAME = 1 / 60
B = vg.XUSB_BUTTON
PAD_BUTTONS = {
    "LP": B.XUSB_GAMEPAD_X, "MP": B.XUSB_GAMEPAD_Y, "HP": B.XUSB_GAMEPAD_RIGHT_SHOULDER,
    "LK": B.XUSB_GAMEPAD_A, "MK": B.XUSB_GAMEPAD_B, "HK": "right_trigger",
}
UP, DOWN, LEFT, RIGHT = (B.XUSB_GAMEPAD_DPAD_UP, B.XUSB_GAMEPAD_DPAD_DOWN,
                         B.XUSB_GAMEPAD_DPAD_LEFT, B.XUSB_GAMEPAD_DPAD_RIGHT)

# 每一招：(名字, [(输入, 持续帧数), ...], 期望的动作 ID, 打完后等多少帧)
QCB = [("2", 3), ("1", 3), ("4", 3)]
QCF = [("2", 3), ("3", 3), ("6", 3)]
MOVES = {
    "normals": [
        ("站轻拳", [("5+LP", 4)], 600, 70),
        ("站中拳", [("5+MP", 4)], 603, 70),
        ("站重拳", [("5+HP", 4)], 605, 70),
        ("站轻脚", [("5+LK", 4)], 608, 70),
        ("站中脚", [("5+MK", 4)], 610, 70),
        ("站重脚", [("5+HK", 4)], 612, 90),
    ],
    "specials": [
        ("百裂张手 214+轻拳", QCB + [("4+LP", 4)], 919, 110),
        ("头槌 蓄4 6+重拳", [("4", 55), ("6", 2), ("6+HP", 4)], 902, 170),
        ("头槌 蓄4 6+轻拳", [("4", 55), ("6", 2), ("6+LP", 4)], 900, 170),
        ("SA1 236236+中拳", QCF + QCF + [("6+MP", 4)], 1200, 260),
    ],
}


def apply(pad, text, forward_is_right):
    """把 "4+LP" 这样的输入设到手柄上。"""
    parts = text.split("+")
    digit = int(parts[0])
    pad.reset()
    col, row = (digit - 1) % 3, (digit - 1) // 3  # col: 0 后 1 中 2 前；row: 0 下 1 中 2 上
    if row == 2:
        pad.press_button(button=UP)
    if row == 0:
        pad.press_button(button=DOWN)
    if col == 2:
        pad.press_button(button=RIGHT if forward_is_right else LEFT)
    if col == 0:
        pad.press_button(button=LEFT if forward_is_right else RIGHT)
    for name in parts[1:]:
        button = PAD_BUTTONS[name]
        if isinstance(button, str):
            getattr(pad, button)(value=255)
        else:
            pad.press_button(button=button)
    pad.update()


def sleep_until(target):
    while True:
        left = target - time.perf_counter()
        if left <= 0:
            return
        time.sleep(min(left, 0.001))


def read_status():
    with open(os.path.join(DATA_DIR, "status.json"), encoding="utf-8") as f:
        return json.load(f)


def p1_on_left():
    """从正在写的录制文件的最后一行读 P1 站位。"""
    base = read_status()["recording"]
    with open(os.path.join(os.path.dirname(DATA_DIR), base + ".csv"), encoding="utf-8") as f:
        lines = f.read().strip().split("\n")
    header, last = lines[0].split(","), lines[-1].split(",")
    return last[header.index("p1_InputSide")] == "0"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("groups", nargs="*", default=["normals", "specials"])
    ap.add_argument("--focus", action="store_true")
    args = ap.parse_args()
    moves = [m for g in args.groups for m in MOVES[g]]

    if args.focus:
        print("切到游戏窗口：", "成功" if focus_game() else "没找到窗口")
    print("前台窗口：", repr(foreground_title()))

    pad = vg.VX360Gamepad()
    time.sleep(3.0)
    left = p1_on_left()
    print("P1 在", "左侧，前 = 右" if left else "右侧，前 = 左")
    send_cmd("cut")

    t = time.perf_counter() + 0.5
    for name, steps, expect, gap in moves:
        for text, frames in steps:
            sleep_until(t)
            apply(pad, text, forward_is_right=left)
            t += frames * FRAME
        sleep_until(t)
        apply(pad, "5", left)
        t += gap * FRAME
    sleep_until(t)
    send_cmd("cut")
    del pad

    # 找到刚才那份录制
    path = None
    metas = sorted((f for f in os.listdir(DATA_DIR) if f.startswith("rec_") and f.endswith(".meta.json")),
                   key=lambda f: os.path.getmtime(os.path.join(DATA_DIR, f)), reverse=True)
    for m in metas:
        with open(os.path.join(DATA_DIR, m), encoding="utf-8") as f:
            meta = json.load(f)
        if meta.get("finished") and meta.get("close_reason") == "cut" and meta.get("rows", 0) > 0:
            path = os.path.join(DATA_DIR, m.replace(".meta.json", ".csv"))
            break
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    print(f"{path}\n{len(rows)} 行")

    # P1 每次进入一个新的攻击动作（ID >= 600）记一条
    started = []
    for a, b in zip(rows, rows[1:]):
        act = int(b["p1_mActionId"])
        if act != int(a["p1_mActionId"]) and act >= 600:
            started.append((act, int(b["p1_InputNew"]), b["stage_timer"]))
    print("P1 实际出的攻击动作（动作 ID @ 帧号，当帧输入）：")
    print("  " + "  ".join(f"{act}@{st}(in={inp})" for act, inp, st in started))

    print(f"\n{'招式':<22}{'期望动作':>8}  结果")
    pos, ok_all = 0, True
    for name, steps, expect, gap in moves:
        hit = next((i for i in range(pos, len(started)) if started[i][0] == expect), None)
        if hit is None:
            ok_all = False
            print(f"{name:<22}{expect:>8}  没出")
        else:
            pos = hit + 1
            print(f"{name:<22}{expect:>8}  出了（帧 {started[hit][2]}）")
    print("\n全部按顺序出招成功" if ok_all else "\n有招没出，见上表")


if __name__ == "__main__":
    main()
