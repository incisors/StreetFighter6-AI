"""用录像核对 parry_table 的多段和飞行道具。默认只报告，--apply 先备份再修正。"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import time


def frames(path):
    """只保留同回合、同一逻辑帧最后一次模拟的结果。按回合处理，避免展开整份训练录像。"""
    with path.open('rb') as f:
        header = f.readline().decode('utf-8-sig').strip().split(',')
        fields = ['world_timer'] + [f'p{n}_{k}' for n in (1, 2)
                                    for k in ('mActionId', 'eng_frame', 'hit_stop', 'guard_time', 'vital_new')]
        if not set(fields + ['RoundNo', 'stage_timer', 'fight_st']).issubset(header):
            return
        cols = [header.index(k) for k in fields]
        rd, timer, fight = [header.index(k) for k in ('RoundNo', 'stage_timer', 'fight_st')]
        last, rows = None, {}
        for line in f:
            row = line.split(b',')
            if len(row) != len(header) or row[fight] != b'4':
                continue
            if row[rd] != last:
                if rows:
                    yield rows
                last, rows = row[rd], {}
            rows[int(row[timer])] = tuple(int(row[i] or 0) for i in cols)
        if rows:
            yield rows


def observe(rows, side, wanted, stats):
    # 同一击只取停顿起点。双方同时停顿支持近身打击，只有受方停顿则可能是独立判定。
    a, b = (1, 6) if side == 0 else (6, 1)
    prev, last, count = None, -2, 0
    for t in sorted(rows):
        x = rows[t]
        move = x[a]
        if prev is None or last + 1 != t or move != prev[a] or x[a+1] < prev[a+1]:
            count = 0
        # OD 波第二段会刷新停顿，但剩余防御硬直可能从 14 降至 11。波精防时也可能没有暗停。
        if (move in wanted and last + 1 == t and prev and x[b+2] > prev[b+2]
                and (x[b+4] < prev[b+4] or x[b+3] > 0 or x[0] > prev[0] or 486 <= x[b] <= 488)):
            c = stats[str(move)]
            if x[a+2] > prev[a+2] or x[0] > prev[0]:
                c['direct'] += 1
                count += 1
                if count == 2:
                    c['multi'] += 1
            elif not x[a+2]:
                c['detached'] += 1
        prev, last = x, t


def scan(folder, table):
    stats = defaultdict(lambda: defaultdict(Counter))
    files = 0
    for meta in sorted(folder.glob('rec_*.meta.json')):
        m = json.loads(meta.read_text(encoding='utf-8-sig'))
        path = meta.with_suffix('').with_suffix('.csv')
        if not m.get('finished') or not path.exists() or len(m.get('character_ids') or []) != 2:
            continue
        checks = []
        for side, char in enumerate(m.get('character_ids') or []):
            wanted = {int(k) for k, e in table.get(str(char), {}).items()
                      if k.isdigit() and (e.get('proj') or e.get('multi') or e.get('hits'))}
            if wanted:
                checks.append((side, wanted, stats[str(char)]))
        if checks:
            for rows in frames(path):
                for check in checks:
                    observe(rows, *check)
            files += 1
    return files, stats


def audit(table, stats):
    report = []
    for char, moves in table.items():
        if not char.isdigit():
            continue
        for action, e in moves.items():
            if not action.isdigit():
                continue
            c = Counter(stats.get(char, {}).get(action, {}))
            normal = 600 <= int(action) < 700
            hits = e.get('hits') or []
            reasons, remove = [], set()
            bad = bool(hits) and any(y <= x for x, y in zip(hits, hits[1:]))
            late = normal and hits and e.get('act_end') and hits[-1] > e['act_end'] + 1
            direct = c['direct'] >= 3 and not c['detached'] and e.get('guard') is not None
            if bad or late:
                reasons.append('invalid_times' if bad else 'outside_active')
                if bad or direct:
                    remove.update(('hits', 'skip', 'lead_p', 'miss'))
                    if normal and direct and not c['multi']:
                        remove.add('multi')
            # 与 Lua 的读取和采样规则一致。普通技期间即使有独立停顿，也不能把前一发波归给普通技。
            wave_fields = {'proj', 'shots', 'shot_candidate', 'shot_confirmed', 'shot'}
            if int(action) < 900 and wave_fields.intersection(e):
                reasons.append('invalid_projectile_source')
                remove.update(wave_fields)
                if e.get('proj'):
                    remove.update(('hits', 'skip', 'lead_p', 'miss'))
                    if not e.get('guard') or e.get('contact') == 0:
                        remove.add('contact')
                    if any(s.get('d') == e.get('reach') for s in e.get('shots', [])):
                        remove.add('reach')
                    if normal and direct and not c['multi']:
                        remove.update(('multi', 'multi_candidate'))
            elif e.get('proj') and c['direct'] >= 3 and not c['detached']:
                reasons.append('check_projectile')
            if e.get('multi') and not c['multi'] and not c['detached'] and c['direct'] >= 3:
                reasons.append('check_multi')
            if reasons:
                removed = {k: e.pop(k) for k in sorted(remove) if k in e}
                report.append(dict(char=char, action=action, evidence=dict(c), reasons=reasons, removed=removed))
    return report


def save(table_path, raw, table):
    control = table_path.with_name('control.json')
    if control.exists() and json.loads(control.read_bytes()).get('file'):
        raise RuntimeError('live script is running')
    if table_path.read_bytes() != raw:
        raise RuntimeError('table changed during scan')
    backup = table_path.with_suffix(f'.{time.time_ns()}.bak')
    backup.write_bytes(raw)
    out = backup.with_suffix('.tmp')
    out.write_text(json.dumps(table, ensure_ascii=False, indent=4), encoding='utf-8')
    out.replace(table_path)
    print('backup', backup)


def apply_pending(table_path):
    """只在下次启动前合并已经审核过的修正，跳过检查后发生变化的记录。"""
    pending = table_path.with_suffix('.pending.json')
    if not pending.exists():
        return
    control = table_path.with_name('control.json')
    if control.exists() and json.loads(control.read_bytes()).get('file'):
        print('现有脚本仍在使用学习表，保留修正到下次启动')
        return
    raw = table_path.read_bytes()
    table = json.loads(raw)
    changes = json.loads(pending.read_bytes())
    count = 0
    for change in changes:
        e = table.get(change['char'], {}).get(change['action'])
        if e and e == change['before']:
            for key in change['remove']:
                e.pop(key, None)
            count += 1
    if count:
        save(table_path, raw, table)
    pending.replace(pending.with_suffix(f'.{time.time_ns()}.done'))
    print(f'学习表已修正 {count} 条，跳过 {len(changes)-count} 条已变化的记录')


def main():
    from assist import DEV_DIR
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--table', type=Path, default=Path(DEV_DIR) / 'parry_table.json')
    p.add_argument('--recordings', type=Path, default=Path(DEV_DIR).parent)
    p.add_argument('--report', type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true')
    mode.add_argument('--stage', action='store_true', help='下一次启动时合并学习表修正')
    args = p.parse_args()
    raw = args.table.read_bytes()
    table = json.loads(raw)
    files, stats = scan(args.recordings, table)
    report = audit(table, stats)
    print(f'{files} recordings, {len(report)} flagged, {sum(bool(x["removed"]) for x in report)} repairs')
    if args.report:
        if args.report.resolve() == args.table.resolve():
            p.error('report must be separate from the learned table')
        args.report.write_text(json.dumps(report, indent=2), encoding='utf-8')
    else:
        for row in report:
            print(row['char'], row['action'], row['evidence'], row['reasons'], list(row['removed']))
    if args.apply and any(row['removed'] for row in report):
        save(args.table, raw, table)
    if args.stage:
        before = json.loads(raw)
        changes = [dict(char=r['char'], action=r['action'], before=before[r['char']][r['action']],
                        remove=list(r['removed'])) for r in report if r['removed']]
        pending = args.table.with_suffix('.pending.json')
        temp = pending.with_suffix('.tmp')
        temp.write_text(json.dumps(changes), encoding='utf-8')
        temp.replace(pending)


if __name__ == '__main__':
    main()
