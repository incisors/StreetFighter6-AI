"""把录像里已经打过的一套连招截成片段，存进 data/assist_clips.json（和 assist.py record 存的是同一种东西）。

用在：连招是用 2P 示范的（assist.py record 只看 1P、而且要现场打）。
    python tools/clip_from_rec.py 605 --row 145861            # 最新录像第 145861 行起，2P 的第一次站重拳（605）
    python tools/clip_from_rec.py 603 --row 145406 --player 1

行号是 CSV 的数据行（第一行数据是 0）。打中 / 被防由对面那一方的受击 / 防御硬直计时器变大来认，
结果是哪种就存成哪种（hit / block）。截法同 assist.py：从结果那一帧起，到 90 帧没按攻击键为止。
"""
import argparse
import csv
import glob
import itertools
import json
import os

from assist import ALL_BUTTONS, CLIPS_PATH, END_IDLE, cut_clip, load_clips, show_clip
from live import DATA_DIR
from mine_moves import norm_input


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("starter", type=int, help="起手招的动作 ID")
    ap.add_argument("--row", type=int, default=0, help="从第几行开始找")
    ap.add_argument("--player", type=int, default=2, choices=[1, 2], help="连招是哪一方打的")
    ap.add_argument("--file", help="录像文件，默认最新的一份")
    args = ap.parse_args()

    path = args.file or sorted(glob.glob(os.path.join(DATA_DIR, "rec_*_*.csv")))[-1]
    me, opp = f"p{args.player}_", f"p{3 - args.player}_"
    with open(path, encoding="ascii") as f:
        rows = list(itertools.islice(csv.DictReader(f), args.row - 1 if args.row else 0, None))
    first = args.row - 1 if args.row else 0

    def col(i, name):
        return int(rows[i][name])

    start = next((i for i in range(1, len(rows))
                  if col(i, me + "mActionId") == args.starter and col(i - 1, me + "mActionId") != args.starter), None)
    if start is None:
        raise SystemExit(f"第 {args.row} 行之后没有找到动作 {args.starter}")
    result = at = None
    for i in range(start, len(rows)):
        if col(i, opp + "damage_time") > col(i - 1, opp + "damage_time"):
            result, at = "hit", i
        elif col(i, opp + "guard_time") > col(i - 1, opp + "guard_time"):
            result, at = "block", i
        if result or col(i, me + "mActionId") != args.starter:
            break
    if not result:
        raise SystemExit(f"第 {first + start} 行的这一次没有打中也没有被防，没有保存。")

    def norm(i):
        return norm_input(col(i, me + "InputNew"), col(i, me + "InputSide"))

    end, idle = at, 0
    while end + 1 < len(rows) and idle < END_IDLE:
        end += 1
        idle = 0 if norm(end) & ALL_BUTTONS else idle + 1
    inputs, early = cut_clip([norm(i) for i in range(start, at + 1)], [norm(i) for i in range(at, end + 1)])

    clips = load_clips()
    entry = clips.setdefault(str(args.starter), {})
    entry["contact_at"] = at - start
    entry[result] = {
        "inputs": [[v, len(list(g))] for v, g in itertools.groupby(inputs)],
        "actions": [a for a, _ in itertools.groupby(col(i, me + "mActionId") for i in range(at, end + 1)) if a >= 480],
        "combo": max(col(i, me + "mComboCount") for i in range(at, end + 1)),
        "damage": max(col(i, me + "mComboDamage") for i in range(at, end + 1)) if result == "hit" else 0,
        "stop": col(at, me + "hit_stop"),      # 结果那一帧我方的停顿帧数；放的时候实际停顿更长就多等（见 parry.lua）
        "source": f"{os.path.basename(path)} 第 {first + start} 行，{args.player}P",
    }
    with open(CLIPS_PATH, "w", encoding="utf-8") as f:
        json.dump(clips, f, indent=1, ensure_ascii=False)
    print(f"起手动作 {args.starter}：第 {first + start} 行开始，开始后第 {at - start} 帧{'打中' if result == 'hit' else '被防'}。已保存。")
    show_clip(result, entry[result])
    if early:
        print(f"  结果出来之前就按下的键 {early} 已经挪到片段开头补按。")


if __name__ == "__main__":
    main()
