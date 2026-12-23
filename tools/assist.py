"""连招练习助手：你自己出起手招，脚本看打没打中，再替你把录好的后续按出来。

只在训练模式里用。脚本自己不判断当前是什么模式：只要 run 在运行，就会接后续。
离开训练模式前先 Ctrl+C 退出（退出后游戏内的部分 3 秒内自动失效）。

第一步，录后续（每种情况录一次，你自己打）：
    python tools/assist.py record hit      # 木桩不防御：出中拳，打中后接着把连招打完
    python tools/assist.py record block    # 木桩全防御：出中拳，被防后打你想打的
    python tools/assist.py record whiff    # 站远让中拳挥空，然后打你想打的（要先录过 hit 或 block）
  脚本从"结果确定的那一帧"开始截你的按键，到你 1.5 秒没按攻击键为止（方向可以一直按着）。

第二步，用：
    python tools/assist.py run             # 你出中拳，脚本接后续；Ctrl+C 退出
    python tools/assist.py run --demo      # 起手的中拳也由脚本按（自测用）

    python tools/assist.py show            # 看录了什么

起手招默认是站中拳（动作 603），用 --starter 换成别的动作 ID。
"没打中"分两种：被防（block）和挥空（whiff），可以各录一段，也可以只录一种；没录的情况脚本不按键。
后续存在 data/assist_clips.json，方向按前后存，换边也能用。

怎么按出来的：不用虚拟手柄。run 把片段交给游戏内的 lua/dev/assist.lua，由它逐帧写进 1P 的输入，
所以你可以继续用自己的手柄或键盘，游戏也不必在前台。播放期间你手上按的不算数。
（虚拟手柄的路走不通：你自己的手柄占着 1P 时，游戏把虚拟手柄分给 2P。2026-12-13 实测。）
"""
import argparse
import collections
import itertools
import json
import os
import subprocess
import sys
import time

from live import Live
from mine_moves import norm_input

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(TOOLS_DIR)
CLIPS_PATH = os.path.join(REPO_DIR, "data", "assist_clips.json")
DEV_DIR = r"C:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6\reframework\data\sf6ai\dev"
WHIFF_MARGIN = 2       # 过了"本该碰到"的那一帧再等几帧，还没碰到就算挥空
END_IDLE = 90          # 录制时多少帧没按攻击键算录完（只按着方向不算，本田平时就一直拉后下）
EARLY_HOLD = 3         # 结果出来之前就按下的键，在片段开头补按几帧
ALL_BUTTONS = 1008     # 六个攻击键的位
NUMPAD = {0: "5", 1: "8", 2: "2", 4: "6", 8: "4", 5: "9", 9: "7", 6: "3", 10: "1"}
BUTTONS = [(16, "轻拳"), (32, "中拳"), (64, "重拳"), (128, "轻脚"), (256, "中脚"), (512, "重脚")]
BRANCH_NAMES = {"hit": "打中", "block": "被防", "whiff": "挥空"}


def norm(row):
    """游戏读到的 1P 输入，归一化成 4 前 8 后。"""
    return norm_input(row["p1_InputNew"], row["p1_InputSide"])


def show_input(bits):
    return NUMPAD.get(bits & 15, "?") + "".join("+" + name for bit, name in BUTTONS if bits & bit)


def load_clips():
    if not os.path.exists(CLIPS_PATH):
        return {}
    with open(CLIPS_PATH, encoding="utf-8") as f:
        return json.load(f)


class Watcher:
    """逐帧看状态，认出"起手招开始"和"结果已定"这两个时刻。（run 时同样的逻辑在 assist.lua 里。）"""

    def __init__(self, starter, contact_at):
        self.starter, self.contact_at = starter, contact_at
        self.prev = None          # 上一帧
        self.since_start = None   # 起手招开始后过了几帧；None 表示不在起手招里
        self.result_at = None     # 结果确定时 since_start 是多少

    def step(self, r):
        prev, self.prev = self.prev, r
        if prev is None:
            return None
        if r["p1_mActionId"] == self.starter and prev["p1_mActionId"] != self.starter:
            self.since_start = 0
        elif self.since_start is not None:
            self.since_start += 1
        if self.since_start is None:
            return None
        # 受击 / 防御硬直的计时器平时只会往下数；变大说明这一帧新挨了一下
        result = None
        if r["p2_damage_time"] > prev["p2_damage_time"]:
            result = "hit"
        elif r["p2_guard_time"] > prev["p2_guard_time"]:
            result = "block"
        elif self.contact_at is not None and self.since_start >= self.contact_at + WHIFF_MARGIN:
            result = "whiff"
        if result or r["p1_mActionId"] != self.starter:
            self.result_at, self.since_start = self.since_start, None
        return result


def cut_clip(before, inputs):
    """把录到的按键整理成片段。

    before：起手招第一帧到结果那一帧的按键（before[-1] 就是结果那一帧）。
    inputs：结果那一帧起的按键（inputs[0] 是结果那一帧，脚本从第 1 帧开始能按）。
    返回 (片段, 被挪到开头补按的键)。
    """
    inputs = list(inputs)
    while inputs and not inputs[-1] & ALL_BUTTONS:   # 最后一次攻击键之后的部分不要
        inputs.pop()
    # 1. 从起手招开始就一直没松的键（通常就是起手的中拳）：松开之前不算进片段，否则会变成再按一次
    held = ALL_BUTTONS
    for bits in before:
        held &= bits
    for i in range(len(inputs)):
        held &= inputs[i]
        inputs[i] &= ~held
    # 2. 起手招出来之后、结果出来之前新按下的键（比如提前按的中拳+中脚）：脚本要到第 1 帧才能开始按，
    #    所以在片段开头补按几帧，让游戏仍然收到这次按键
    early = 0
    for a, b in zip(before, before[1:]):
        early |= b & ~a & ALL_BUTTONS
    if early:
        inputs += [0] * (1 + EARLY_HOLD - len(inputs))
        for i in range(1, 1 + EARLY_HOLD):
            inputs[i] |= early
    return inputs, early


def record(args):
    clips = load_clips()
    entry = clips.setdefault(str(args.starter), {})
    if args.branch == "whiff" and "contact_at" not in entry:
        raise SystemExit("先录一次 hit 或 block，脚本才知道这一招本该在第几帧碰到")
    live = Live()
    watcher = Watcher(args.starter, entry.get("contact_at"))
    print(f"等你出起手招（动作 {args.starter}）……")

    def frames():
        while True:
            if live.wait(1.0) is None:
                raise SystemExit("1 秒内没有新的逻辑帧（游戏暂停了，或记录器没在录）。没有保存。")
            yield from live.fresh

    stream = frames()
    history = collections.deque(maxlen=120)
    for row in stream:
        history.append(row)
        result = watcher.step(row)
        if result:
            break
    if result != args.branch:
        raise SystemExit(f"这次的结果是「{BRANCH_NAMES[result]}」，不是要录的「{BRANCH_NAMES[args.branch]}」，没有保存。"
                         "检查木桩的防御设置或站位。")
    print(f"起手招{BRANCH_NAMES[result]}（开始后第 {watcher.result_at} 帧），正在录你的后续，{END_IDLE} 帧不按攻击键后结束……")

    rows, idle = [row], 0     # 结果那一帧是片段的第 0 帧
    for r in stream:
        rows.append(r)
        idle = 0 if norm(r) & ALL_BUTTONS else idle + 1
        if idle >= END_IDLE or len(rows) >= 1200:
            break
    before = [norm(r) for r in list(history)[-(watcher.result_at + 1):]]
    inputs, early = cut_clip(before, [norm(r) for r in rows])

    if args.branch != "whiff":
        entry["contact_at"] = watcher.result_at
    entry[args.branch] = {
        "inputs": [[v, len(list(g))] for v, g in itertools.groupby(inputs)],
        "actions": [a for a, _ in itertools.groupby(r["p1_mActionId"] for r in rows) if a >= 480],
        "combo": max(r["p1_mComboCount"] for r in rows),
        "damage": max(r["p1_mComboDamage"] for r in rows) if args.branch == "hit" else 0,
    }
    with open(CLIPS_PATH, "w", encoding="utf-8") as f:
        json.dump(clips, f, indent=1)
    print("已保存。")
    show_clip(args.branch, entry[args.branch])
    if early:
        print(f"  注意：你在结果出来之前就按了 {show_input(early)[2:]}，已经挪到片段开头补按。")


def show_clip(branch, clip):
    frames = sum(n for _, n in clip["inputs"])
    print(f"  {BRANCH_NAMES[branch]}：{frames} 帧，动作 {' > '.join(map(str, clip['actions']))}，"
          f"{clip['combo']} 段，伤害 {clip['damage']}")
    print("    " + " ".join(f"{show_input(v)}x{n}" for v, n in clip["inputs"]))


def show(args):
    clips = load_clips()
    if not clips:
        print("还没录过任何后续")
    for starter, entry in clips.items():
        print(f"起手动作 {starter}（开始后第 {entry.get('contact_at')} 帧碰到）")
        for branch in BRANCH_NAMES:
            if branch in entry:
                show_clip(branch, entry[branch])


def dev_run(arg):
    return subprocess.run([sys.executable, os.path.join(TOOLS_DIR, "dev_run.py"), arg],
                          capture_output=True, text=True, encoding="utf-8")


def write_alive(name="assist_alive"):
    """心跳：游戏内的模块超过 3 秒读不到新的时间，就不再按键。每个工具用自己的文件。"""
    tmp = os.path.join(DEV_DIR, name + ".tmp")
    with open(tmp, "w") as f:
        json.dump({"t": int(time.time())}, f)
    try:
        os.replace(tmp, os.path.join(DEV_DIR, name + ".json"))
    except PermissionError:
        pass    # 游戏正好在读这个文件；跳过这一次，0.5 秒后还会写


def run(args):
    entry = load_clips().get(str(args.starter))
    if not entry:
        raise SystemExit("还没给这个起手招录后续，先用 record")
    branches = [b for b in BRANCH_NAMES if b in entry]
    with open(os.path.join(DEV_DIR, "assist_clips.json"), "w") as f:
        json.dump({
            "demo": args.demo, "starter": args.starter, "contact_at": entry.get("contact_at"), "whiff_margin": WHIFF_MARGIN,
            "clips": {b: [bits for bits, n in entry[b]["inputs"] for _ in range(n)] for b in branches},
        }, f)
    write_alive()
    loaded = dev_run(os.path.join(REPO_DIR, "lua", "dev", "assist.lua"))
    if loaded.returncode != 0:
        raise SystemExit("游戏内的部分没加载成功：" + (loaded.stdout or loaded.stderr).strip())
    print("已录的情况：" + "、".join(BRANCH_NAMES[b] for b in branches))
    print("开始工作：出起手招吧（Ctrl+C 退出）")

    log_path = os.path.join(DEV_DIR, "assist_log.csv")
    seen = 1    # 第一行是表头
    try:
        while True:
            write_alive()
            with open(log_path, encoding="utf-8") as f:
                lines = f.read().splitlines()
            for line in lines[seen:]:
                _, result, actions, combo = line.split(",")
                clip = entry[result]
                actions = [int(a) for a in actions.split(">")]
                same = "和录制时一样" if actions == clip["actions"] else \
                    f"和录制时不同（录制时 {' > '.join(map(str, clip['actions']))}）"
                print(f"{BRANCH_NAMES[result]} -> 动作 {' > '.join(map(str, actions))}，{same}；"
                      f"{combo} 段（录制时 {clip['combo']} 段）")
            seen = max(seen, len(lines))
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        dev_run("none")
        print("已退出，游戏内的部分已卸载。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["record", "run", "show"])
    ap.add_argument("branch", nargs="?", choices=list(BRANCH_NAMES))
    ap.add_argument("--starter", type=int, default=603)
    ap.add_argument("--demo", action="store_true")
    args = ap.parse_args()
    if args.command == "record":
        if not args.branch:
            ap.error("record 后面要写 hit、block 或 whiff")
        record(args)
    elif args.command == "run":
        run(args)
    else:
        show(args)


if __name__ == "__main__":
    main()
