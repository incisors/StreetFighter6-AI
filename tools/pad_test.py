"""虚拟手柄测试：脚本按一串已知的键，再从记录器的输出里读出每个键在哪一帧生效。

回答三个问题：
  1. 游戏吃不吃虚拟手柄的输入，它控制的是 P1 还是 P2。
  2. 手柄上每个键对应输入里的哪一位。
  3. 从 Python 发出到游戏读到，延迟是多少毫秒、多少帧。

前提：游戏在训练模式里，sf6ai_recorder.lua（v1）已加载。
用法：
    python tools/pad_test.py            # 不动窗口焦点
    python tools/pad_test.py --focus    # 先把游戏窗口切到前台

时钟对齐：CSV 每行有 os_time（整秒）和 t_ms（游戏进程自己的毫秒钟）。
os_time 跳秒的那一行把"墙上时间的整秒"夹在相邻两行的 t_ms 之间，多个跳秒点取交集，
就得到两个时钟的偏移，精度在几毫秒内。
"""
import argparse
import csv
import ctypes
import glob
import json
import os
import time

import vgamepad as vg

DATA_DIR = r"C:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6\reframework\data\sf6ai"
B = vg.XUSB_BUTTON

# 要逐个测试的键。不测 START / BACK / GUIDE / 摇杆按下：它们可能打开菜单或触发训练模式的快捷功能。
BUTTONS = [
    ("DPAD_UP", B.XUSB_GAMEPAD_DPAD_UP), ("DPAD_DOWN", B.XUSB_GAMEPAD_DPAD_DOWN),
    ("DPAD_LEFT", B.XUSB_GAMEPAD_DPAD_LEFT), ("DPAD_RIGHT", B.XUSB_GAMEPAD_DPAD_RIGHT),
    ("X", B.XUSB_GAMEPAD_X), ("Y", B.XUSB_GAMEPAD_Y), ("RB", B.XUSB_GAMEPAD_RIGHT_SHOULDER),
    ("A", B.XUSB_GAMEPAD_A), ("B", B.XUSB_GAMEPAD_B), ("LB", B.XUSB_GAMEPAD_LEFT_SHOULDER),
    ("RT", "right_trigger"), ("LT", "left_trigger"),
]
HOLD_S, GAP_S = 0.10, 0.50


def send_cmd(cmd):
    with open(os.path.join(DATA_DIR, "cmd.json"), "w") as f:
        json.dump({"seq": time.time_ns() // 1_000_000, "cmd": cmd}, f)
    time.sleep(1.2)  # 记录器每 30 个渲染帧读一次命令


def foreground_title():
    user32 = ctypes.windll.user32
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(user32.GetForegroundWindow(), buf, 256)
    return buf.value


def focus_game():
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, "Street Fighter 6")
    if not hwnd:
        return False
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.keybd_event(0x12, 0, 0, 0)  # 按一下 Alt，否则系统不允许后台进程抢前台
    user32.SetForegroundWindow(hwnd)
    user32.keybd_event(0x12, 0, 2, 0)
    time.sleep(1.0)
    return True


def set_button(pad, button, down):
    if isinstance(button, str):
        getattr(pad, button)(value=255 if down else 0)
    elif down:
        pad.press_button(button=button)
    else:
        pad.release_button(button=button)
    pad.update()
    return time.time()


def clock_offset(rows):
    """返回 (lo, hi)：墙上时间 = t_ms / 1000 + offset，offset 落在这个区间里。"""
    lo, hi = float("-inf"), float("inf")
    for a, b in zip(rows, rows[1:]):
        if b["os_time"] != a["os_time"]:
            second = int(b["os_time"])
            lo = max(lo, second - float(b["t_ms"]) / 1000)
            hi = min(hi, second - float(a["t_ms"]) / 1000)
    return lo, hi


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--focus", action="store_true")
    args = ap.parse_args()

    if args.focus:
        print("切到游戏窗口：", "成功" if focus_game() else "没找到窗口")
    print("前台窗口：", repr(foreground_title()))

    pad = vg.VX360Gamepad()
    time.sleep(3.0)  # 等游戏识别新手柄
    send_cmd("cut")  # 让记录器从一个新文件开始
    time.sleep(1.5)  # 多录一会儿，保证文件里有跳秒点

    events = []
    for name, button in BUTTONS:
        down = set_button(pad, button, True)
        time.sleep(HOLD_S)
        up = set_button(pad, button, False)
        events.append((name, down, up))
        time.sleep(GAP_S)
    time.sleep(1.5)
    send_cmd("cut")
    del pad

    metas = sorted(glob.glob(os.path.join(DATA_DIR, "rec_*.meta.json")), key=os.path.getmtime)
    path = None
    for m in reversed(metas):
        meta = json.load(open(m, encoding="utf-8"))
        if meta.get("finished") and meta.get("close_reason") == "cut" and meta.get("rows", 0) > 0:
            path = m.replace(".meta.json", ".csv")
            break
    if not path:
        print("没找到这次测试的录制文件。记录器加载了吗？游戏在对局里吗？")
        return
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    lo, hi = clock_offset(rows)
    print(f"{path}\n{len(rows)} 行；时钟偏移区间宽度 {(hi - lo) * 1000:.1f} ms")
    if not lo <= hi:
        print("时钟对齐失败（文件里没有跳秒点，或区间为空）")
        return
    offset = (lo + hi) / 2
    wall = [float(r["t_ms"]) / 1000 + offset for r in rows]

    print(f"\n{'键':<11} {'玩家':<4} {'输入位':>6} {'按下延迟':>10} {'持续帧数':>8}")
    for name, down, up in events:
        found = None
        for i in range(1, len(rows)):
            if wall[i] < down - 0.05 or wall[i] > down + 0.5:
                continue
            for p in ("p1", "p2"):
                new = int(rows[i][p + "_InputNew"]) & ~int(rows[i - 1][p + "_InputNew"])
                if new and not found:
                    held = 0
                    while i + held < len(rows) and int(rows[i + held][p + "_InputNew"]) & new:
                        held += 1
                    found = (p, new, (wall[i] - down) * 1000, held)
        if found:
            p, bit, lag, held = found
            print(f"{name:<11} {p:<4} {bit:>6} {lag:>7.1f} ms {held:>8}")
        else:
            print(f"{name:<11} 没有读到输入")


if __name__ == "__main__":
    main()
