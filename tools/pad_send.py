"""把 lua/dev/parry.lua 每帧决定的按键用虚拟 Xbox 手柄（vgamepad）按出来，不写游戏内存。

pad_out.txt 每个逻辑帧更新一行："帧号 按键 能不能按 帧号"（头尾帧号一样才是写完整的）。
按键位：1 上 2 下 4 左 8 右，16/32/64 轻中重拳，128/256/512 轻中重脚。
"能不能按"由 Lua 给：正在对打且脚本心跳正常时才允许按键。不能按，或者 0.2 秒没有新的一帧（暂停、退出），就松开所有键。
从发出到游戏读到固定 2 帧。游戏在后台时不读手柄，所以窗口离开前台超过 0.1 秒也松开所有键，免得按到别的程序里
（焦点闪一下不算：松开两帧就会把搓招搓断）。
"""
import ctypes
import os
import threading
import time

import vgamepad as vg

from assist import DEV_DIR

GAME_TITLE = "Street Fighter 6"
PAD_OUT = os.path.join(DEV_DIR, "pad_out.txt")
B = vg.XUSB_BUTTON
BUTTONS = [(1, B.XUSB_GAMEPAD_DPAD_UP), (2, B.XUSB_GAMEPAD_DPAD_DOWN), (4, B.XUSB_GAMEPAD_DPAD_LEFT), (8, B.XUSB_GAMEPAD_DPAD_RIGHT),
           (16, B.XUSB_GAMEPAD_X), (32, B.XUSB_GAMEPAD_Y), (64, B.XUSB_GAMEPAD_RIGHT_SHOULDER),
           (128, B.XUSB_GAMEPAD_A), (256, B.XUSB_GAMEPAD_B)]     # 重脚（512）是右扳机


def game_in_front():
    title = ctypes.create_unicode_buffer(64)
    ctypes.windll.user32.GetWindowTextW(ctypes.windll.user32.GetForegroundWindow(), title, 64)
    return title.value == GAME_TITLE


def parse(line):
    """返回 (帧号, 按键)；没写完整返回 None。不能按时按键是 0。"""
    p = line.split()
    if len(p) != 4 or p[0] != p[3]:
        return None
    return int(p[0]), int(p[1]) if p[2] == b"1" else 0


class PadSender(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.pad = vg.VX360Gamepad()
        self.running, self.skipped, self.away = True, 0, False      # away：游戏不在前台
        self.press(0)

    def press(self, bits):
        self.pad.reset()
        for bit, button in BUTTONS:
            if bits & bit:
                self.pad.press_button(button=button)
        if bits & 512:
            self.pad.right_trigger(value=255)
        self.pad.update()
        self.bits = bits

    def run(self):
        ctypes.windll.winmm.timeBeginPeriod(1)       # 不然 sleep 一次要 15 毫秒
        last, seen, front = None, 0.0, 0.0           # front：最近一次看到游戏在前台的时间
        with open(PAD_OUT, "rb", buffering=0) as f:
            while self.running:
                f.seek(0)
                now = parse(f.read(64))
                t = time.perf_counter()
                if now and now[0] != last:
                    if last is not None and now[0] > last + 1:
                        self.skipped += now[0] - last - 1
                    last, seen = now[0], t
                    if game_in_front():
                        front = t
                    self.away = t - front > 0.1
                    bits = 0 if self.away else now[1]
                    if bits != self.bits:
                        self.press(bits)
                elif self.bits and t - seen > 0.2:
                    self.press(0)
                time.sleep(0.0003)
        self.press(0)

    def stop(self):
        self.running = False
        if self.is_alive():
            self.join(1)
        self.press(0)
