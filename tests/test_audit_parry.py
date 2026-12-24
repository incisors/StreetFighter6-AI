import json
from pathlib import Path
import sys
import tempfile
import unittest
from collections import Counter, defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import audit_parry
import parry_stats


class ParryAudit(unittest.TestCase):
    def test_od_wave_refresh_and_perfect_without_freeze(self):
        rows = {t: (0, act, 0, stop, guard, 10500, 906, t, 0, 0, 10000)
                for t, (act, stop, guard) in enumerate([
                    (171, 0, 0), (177, 9, 14), (177, 1, 14), (177, 8, 11),
                    (171, 0, 0), (486, 1, 0)])}
        stats = defaultdict(Counter)
        audit_parry.observe(rows, 1, {906}, stats)
        self.assertEqual(stats['906'], {'detached': 3})

    def test_defense_counts_attempts_and_excludes_rush(self):
        rows = {1: (177, 14, 0), 2: (177, 11, 0), 3: (480, 0, 288), 4: (500, 0, 8),
                5: (489, 0, 288), 6: (486, 0, 288), 7: (484, 11, 288),
                45: (480, 0, 288), 46: (484, 9, 288), 47: (1, 0, 0), 105: (480, 0, 288)}
        counts, gaps = parry_stats.defense(rows)
        self.assertEqual(counts, dict(guard=1, perfect=1, blue=1, empty=1))
        self.assertEqual(gaps, [40, 60])
        result = parry_stats.summary([('test', 1, 1, counts, gaps)])
        self.assertEqual(result['blue_pct'], 33.33)
        self.assertEqual(result['shorter'][60], 1)

    def test_only_repair_proven_errors(self):
        t = {"10": {
            "609": {"guard": 7, "reach": 194, "act_end": 5, "multi": True, "proj": True,
                    "hits": [3, 46], "shots": [{"d": 136, "t": 4}], "pun": {"cmp": {"miss": 199}}},
            "610": {"guard": 7, "proj": True},
            "612": {"multi": True, "hits": [7, 10]},
            "1200": {"multi": True, "hits": [60, 10, 14]},
        }, "offense": {"10": {"routes": {"a": {"ok": 5}}}}}
        stats = {"10": {"609": {"direct": 30}, "610": {"direct": 7, "detached": 1},
                        "612": {"direct": 9, "multi": 3}}}
        audit_parry.audit(t, stats)
        self.assertEqual(t["10"]["609"], {"guard": 7, "reach": 194, "act_end": 5, "pun": {"cmp": {"miss": 199}}})
        # 一次独立停顿可能来自之前的波，不能把普通技当成波源。
        self.assertEqual(t["10"]["610"], {"guard": 7})
        self.assertEqual(t["10"]["612"]["hits"], [7, 10])
        self.assertEqual(t["10"]["1200"], {"multi": True})
        self.assertEqual(t["offense"]["10"]["routes"]["a"]["ok"], 5)
        self.assertFalse(any(r["removed"] for r in audit_parry.audit(t, stats)))

    def test_wave_fields_on_normal_are_invalid_even_without_replays(self):
        normal = dict(proj=True, shots=[dict(d=418, t=2)], shot_confirmed=True, shot=6,
                      shot_candidate=dict(d=152, t=7), contact=7, reach=418, guard=7,
                      hits=[2, 64], spacing={"140": {"hit": 2}})
        supported = dict(proj=True, shots=[dict(d=245, t=24), dict(d=298, t=34)])
        table = {"18": {"609": normal, "900": supported.copy()}}
        report = audit_parry.audit(table, {})
        self.assertEqual(report[0]["reasons"], ["invalid_projectile_source"])
        self.assertEqual(normal, dict(contact=7, guard=7, spacing={"140": {"hit": 2}}))
        self.assertEqual(table["18"]["900"], supported)
        self.assertFalse(audit_parry.audit(table, {}))

    def test_replayed_frame_keeps_final_state_and_does_not_add_a_hit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fight.csv"
            fields = ["RoundNo", "stage_timer", "fight_st", "world_timer"] + [
                f"p{n}_{field}" for n in (1, 2)
                for field in ("mActionId", "eng_frame", "hit_stop", "guard_time", "vital_new")]
            lines = [",".join(fields)]
            for t, stop, guard in [(1, 0, 0), (2, 1, 8), (2, 0, 0), (3, 0, 0), (4, 1, 8)]:
                lines.append(f"0,{t},4,0,609,{t*65536},{stop},0,10000,157,0,{stop},{guard},10000")
            path.write_text("\n".join(lines), encoding="ascii")
            stats = defaultdict(Counter)
            for rows in audit_parry.frames(path):
                audit_parry.observe(rows, 0, {609}, stats)
            self.assertEqual(stats["609"], {"direct": 1})

    def test_pending_never_overwrites_active_or_changed_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "parry_table.json"
            raw = b'{"10":{"609":{"proj":true},"602":{"proj":true,"contact":5}}}'
            path.write_bytes(raw)
            pending = path.with_suffix(".pending.json")
            pending.write_text(json.dumps([dict(char="10", action=a, before={"proj": True}, remove=["proj"])
                                           for a in ("609", "602")]), encoding="utf-8")
            control = path.with_name("control.json")
            control.write_text('{"file":"parry.lua"}')
            audit_parry.apply_pending(path)
            self.assertEqual(path.read_bytes(), raw)
            self.assertTrue(pending.exists())
            control.write_text('{"file":""}')
            audit_parry.apply_pending(path)
            self.assertEqual(json.loads(path.read_bytes())["10"], {"609": {}, "602": {"proj": True, "contact": 5}})
            self.assertEqual(next(path.parent.glob("*.bak")).read_bytes(), raw)
            self.assertFalse(pending.exists())
