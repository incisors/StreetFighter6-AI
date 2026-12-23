"""量 1P 的站中拳 / 站重拳离多远打得到，打中后能不能取消。只在训练模式里用，2P 要站着不动。

    python tools/reach.py                       # 默认：重拳 130~220、中拳 196~236，各隔 4
    python tools/reach.py --hp 140 160 2        # 只量重拳 140~160，隔 2
    python tools/reach.py --mp 210 230 1 --hp 0 0 1
    python tools/reach.py --combo hp 100 145 --combo mp 160 210   # 不量距离，试连招：在这些距离起手，打中后放录好的后续

1P 自己走到每个距离，按「起手招 -> 236+重脚」（冲刺张手，取消出来是动作 959），记下起手招第几帧打到、
959 出没出来。游戏内的部分是 lua/dev/reach.lua。量的是对着当前 2P 这个角色站立时的结果，换角色、对手蹲着会有出入。
"""
import argparse
import json
import os
import time

from assist import DEV_DIR, REPO_DIR, dev_run, write_alive
from parry import STARTERS, starter_cfg

CANCEL_ACTION = 959
# 取消用的按键照 2026-12-14 用户示范的节奏：起手键 4 帧、松 2 帧、下 4、下前 1、前 3、前+重脚 3
CANCEL_SEQ = [0] * 2 + [2] * 4 + [6] + [4] * 3 + [4 | 512] * 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hp", type=int, nargs=3, default=[130, 220, 4], metavar=("FROM", "TO", "STEP"))
    ap.add_argument("--mp", type=int, nargs=3, default=[196, 236, 4], metavar=("FROM", "TO", "STEP"))
    ap.add_argument("--combo", nargs="+", action="append", default=[], metavar=("hp|mp", "DIST"),
                    help="试连招：起手招和若干个距离；可以写多次。写了就不量距离")
    args = ap.parse_args()

    trials = []
    for key, *dists in args.combo:
        action, bits, _ = STARTERS[key]
        clip = starter_cfg(key)["clips"]["hit"]
        trials += [{"action": action, "target": int(d), "seq": [bits] * 4, "clip": clip} for d in dists]
    for key in () if args.combo else ("hp", "mp"):
        lo, hi, step = getattr(args, key)
        action, bits, _ = STARTERS[key]
        # 从远到近：打中会把对手推远，下一次往前走就行，不用后退
        trials += [{"action": action, "target": d, "seq": [bits] * 4 + CANCEL_SEQ} for d in range(hi, lo - 1, -step) if d > 0]
    with open(os.path.join(DEV_DIR, "reach_cfg.json"), "w") as f:
        json.dump({"cancel_action": CANCEL_ACTION, "trials": trials}, f)
    write_alive("reach_alive")
    loaded = dev_run(os.path.join(REPO_DIR, "lua", "dev", "reach.lua"))
    if loaded.returncode != 0:
        raise SystemExit("游戏内的部分没加载成功：" + (loaded.stdout or loaded.stderr).strip())
    print(f"共 {len(trials)} 次，2P 别动（Ctrl+C 退出）")

    names = {action: name for action, _, name in STARTERS.values()}
    log_path, seen = os.path.join(DEV_DIR, "reach_log.csv"), 1
    try:
        while True:
            write_alive("reach_alive")
            with open(log_path, encoding="utf-8") as f:
                lines = f.read().splitlines()
            for line in lines[seen:]:
                if line == "done":
                    print("全部做完")
                    return
                action, target, dist, hit, hit_dist, cancel, actions, combo, _, _ = line.split(",")
                what = {"miss": "没打到", "no_starter": "起手招没出来", "unreachable": "走不到这个距离"}.get(
                    hit, f"第 {hit} 帧打到（那时距离 {hit_dist}），" +
                    (f"连招 {combo} 段" if args.combo else "取消成功" if cancel == "1" else "没取消出来"))
                print(f"{names[int(action)]} 距离 {dist}（目标 {target}）：{what}；动作 {actions or '-'}")
            seen = max(seen, len(lines))
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        dev_run("none")
        print("已退出，游戏内的部分已卸载。")


if __name__ == "__main__":
    main()
