"""检查 sf6ai_recorder.lua 录出来的 CSV：帧号是否连续，并把 P1/P2 的输入还原成可读的时间线。

用法：
    python tools/check_rec.py              # 检查最新的一份录制
    python tools/check_rec.py <rec.csv>    # 检查指定文件
    python tools/check_rec.py --player 2   # 看 P2 的输入

输入位（2026-12-12 在 build 25071972 上按已知顺序逐个按键验证）：
    InputNew / pl_input_new：1 上，2 下，4 左，8 右（屏幕方向），16 LP，32 MP，64 HP，128 LK，256 MK，512 HK
    pl_sw_new：按键位相同；方向已按站位归一化，4 = 前，8 = 后
"""
import argparse
import collections
import csv
import glob
import os

DATA_DIR = r"C:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6\reframework\data\sf6ai"

UP, DOWN, FWD, BACK = 1, 2, 4, 8  # pl_sw_new 的方向位
BUTTONS = [(16, "LP"), (32, "MP"), (64, "HP"), (128, "LK"), (256, "MK"), (512, "HK")]
KNOWN_MASK = 1023


def numpad(sw):
    """归一化输入 -> 数字键盘记法（假设面朝右：6 是前）。"""
    col = 2 if sw & FWD and not sw & BACK else 0 if sw & BACK and not sw & FWD else 1
    row = 2 if sw & UP and not sw & DOWN else 0 if sw & DOWN and not sw & UP else 1
    text = str(row * 3 + col + 1)
    buttons = "+".join(name for bit, name in BUTTONS if sw & bit)
    if buttons:
        text += "+" + buttons
    if sw & ~KNOWN_MASK:
        text += f"+?{sw & ~KNOWN_MASK:#x}"
    return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", nargs="?")
    ap.add_argument("--player", type=int, default=1, choices=(1, 2))
    args = ap.parse_args()

    path = args.csv or max(glob.glob(os.path.join(DATA_DIR, "rec_*.csv")), key=os.path.getmtime)
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    print(f"{path}\n{len(rows)} 行，{len(rows[0])} 列")

    # 1. 帧号连续性。stage_timer 每回合从 0 重新计，所以唯一帧号是 (RoundNo, stage_timer)。
    #    差值 0 = 重复行（暂停，或 KO 瞬间的一帧停顿），去重即可；差值 > 1 = 漏帧（回放 2x / 4x）。
    timer = [int(r["stage_timer"]) for r in rows]
    repeats = skipped = resets = 0
    for i in range(1, len(rows)):
        d = timer[i] - timer[i - 1]
        if rows[i]["RoundNo"] != rows[i - 1]["RoundNo"] or d < 0:
            resets += 1
        elif d == 0:
            repeats += 1
        elif d > 1:
            skipped += d - 1
    print(f"回合内帧号：重复行 {repeats}，漏掉的逻辑帧 {skipped}，回合切换或计数器重置 {resets} 次")
    print("没有漏帧" if skipped == 0 else "有漏帧：这份录制不能用作逐帧数据")

    # 2. 实际帧率
    seconds = (float(rows[-1]["t_ms"]) - float(rows[0]["t_ms"])) / 1000
    if seconds > 0:
        print(f"时长 {seconds:.1f} 秒，平均 {(len(rows) - 1) / seconds:.2f} 行/秒")

    # 3. 输入时间线：输入每变一次打印一行
    p = f"p{args.player}_"
    print(f"\nP{args.player} 输入时间线（帧号 | 持续帧数 | 输入 | 该帧的动作 ID 和动作内第几帧）")
    start = 0
    for i in range(1, len(rows) + 1):
        if i == len(rows) or rows[i][p + "pl_sw_new"] != rows[start][p + "pl_sw_new"]:
            r = rows[start]
            sw = int(r[p + "pl_sw_new"])
            if sw != 0:
                frame = int(r[p + "eng_frame"]) // 65536
                print(f"  {r['stage_timer']:>7} | {i - start:>4} | {numpad(sw):<12} | act {r[p + 'mActionId']:>4} f{frame}")
            start = i


if __name__ == "__main__":
    main()
