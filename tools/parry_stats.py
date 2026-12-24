"""从计时对局统计本田对手的防御选择。排除训练、镜像、重复录像和绿冲起手。"""
import argparse
from collections import Counter
from itertools import groupby
import json
from pathlib import Path
from statistics import median


def rounds(path, opponent):
    side = f"p{opponent}_"
    with path.open("rb") as f:
        names = f.readline().decode("utf-8-sig").strip().split(",")
        columns = ["fight_st", "RoundNo", "stage_timer", "play_timer", "p1_vital_new", "p2_vital_new",
                   side + "mActionId", side + "guard_time", side + "InputNew"]
        if not set(columns).issubset(names):
            return
        fight, number, timer, clock, p1, p2, action, guard, buttons = map(names.index, columns)
        # 计时对局必须进入第二回合，先扫回合号，避免把长时间的训练记录载入内存。
        start = f.tell()
        if not any(line.split(b",", number + 1)[number:number + 1] == [b"1"] for line in f):
            return
        f.seek(start)
        data = {}
        for line in f:
            row = line.split(b",")
            if len(row) != len(names) or row[fight] != b"4":
                continue
            data.setdefault(int(row[number]), {})[int(row[timer])] = (
                int(row[action]), int(row[guard]), int(row[buttons] or 0), int(row[clock]),
                int(row[p1]), int(row[p2]))
    if len(data) < 2 or not all(min(v[3] for v in r.values()) < 99 for r in data.values()):
        return
    return data


def defense(rows):
    """同一次持续招架只计一次，普通防御按进入硬直的次数计。"""
    times = sorted(rows)
    starts, counts = [], Counter()
    for t in times:
        action, guard = rows[t][:2]
        if guard and not rows.get(t - 1, (0, 0))[1] and not 480 <= action <= 489:
            counts["guard"] += 1
    # 只对招架帧分组。相邻帧的帧号与序号之差相同，录像缺帧时自动断开。
    active = (t for t in times if 480 <= rows[t][0] <= 489)
    for _, group in groupby(enumerate(active), lambda it: it[1] - it[0]):
        seq = [t for _, t in group]
        moves = {rows[t][0] for t in seq}
        if moves == {480} and rows.get(seq[-1] + 1, (0,))[0] in (500, 501, 740, 741):
            continue
        if moves & {486, 487, 488}:
            counts["perfect"] += 1
        elif moves & {483, 484, 485}:
            counts["blue"] += 1
        elif any(rows[t][2] & 288 == 288 for t in seq):
            counts["empty"] += 1
        else:
            continue
        starts.append(seq[0])
    return counts, [b - a for a, b in zip(starts, starts[1:])]


def matches(folder):
    seen = set()
    for meta in sorted(folder.glob("rec_*.meta.json")):
        m = json.loads(meta.read_bytes())
        ids = m.get("character_ids") or []
        path = meta.with_suffix("").with_suffix(".csv")
        if not m.get("finished") or len(ids) != 2 or ids.count(20) != 1 or not path.exists():
            continue
        opponent = 2 - ids.index(20)
        data = rounds(path, opponent)
        if not data:
            continue
        # 回放可能重新录了一遍，最后一帧与双方剩余血量可用于识别同场录像。
        signature = (tuple(ids), tuple((i, max(r), r[max(r)][4:]) for i, r in sorted(data.items())))
        if signature in seen:
            continue
        seen.add(signature)
        counts, gaps = Counter(), []
        for r in data.values():
            c, g = defense(r)
            counts.update(c)
            gaps.extend(g)
        yield path.stem, ids[opponent - 1], len(data), counts, gaps


def summary(items):
    counts = sum((item[3] for item in items), Counter())
    gaps = [g for item in items for g in item[4]]
    defended = counts["guard"] + counts["blue"] + counts["perfect"]
    return dict(matches=len(items), rounds=sum(item[2] for item in items), **counts, defended=defended,
                blue_pct=round(100 * counts["blue"] / defended, 2) if defended else None,
                perfect_pct=round(100 * counts["perfect"] / defended, 2) if defended else None,
                intervals=len(gaps), median=median(gaps) if gaps else None,
                shorter={n: sum(g < n for g in gaps) for n in (30, 45, 60, 90, 120)})


if __name__ == "__main__":
    from assist import DEV_DIR
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=Path(DEV_DIR).parent)
    parser.add_argument("--prefix", default="")
    args = parser.parse_args()
    samples = [s for s in matches(args.folder) if s[0].startswith(args.prefix)]
    for sample in samples:
        print(*sample)
    print(summary(samples))
