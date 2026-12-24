"""Run from the repo root with py -3 -m unittest discover -s tests.

The Lua hook tests use the optional lupa package and never connect to the game.
"""
import contextlib
import io
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import parry

try:
    from lupa.lua54 import LuaRuntime, LuaError
except ImportError:
    LuaRuntime = None


class PlayerOptions(unittest.TestCase):
    def test_default_and_explicit_slots(self):
        self.assertEqual(parry.parse_args([]).player, 1)
        for slot in (1, 2):
            self.assertEqual(parry.parse_args(["--player", str(slot)]).player, slot)

    def test_bad_slot_and_opponent_controls_are_rejected(self):
        for option in ("--player 0", "--player 3", "--demo-p2 guard", "--demo-loop head",
                       "--demo-whiff 64", "--demo-hold 10"):
            with self.subTest(option=option), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    parry.parse_args(option.split())
                self.assertEqual(error.exception.code, 2)

    def test_same_settings(self):
        a = parry.build_config(parry.parse_args([]))
        b = parry.build_config(parry.parse_args(["--player", "2"]))
        self.assertEqual(a.pop("player"), 1)
        self.assertEqual(b.pop("player"), 2)
        self.assertEqual(a, b)

    def test_demo_health_options(self):
        for args in ("--demo-start-vital 4000", "--demo --demo-start-vital 0", "--demo-double", "--demo --demo-double --no-combo",
                     "--demo --demo-start-vital 4000 --demo-vital 900"):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parry.parse_args(args.split())


@unittest.skipUnless(LuaRuntime, "install lupa to exercise the Lua hooks")
class PlayerHooks(unittest.TestCase):
    def start(self, slot, *args, learned=None, **override):
        lua = LuaRuntime()
        g = lua.globals()
        cfg = parry.build_config(parry.parse_args(["--player", str(slot), *args]))
        cfg.update(override)
        g.cfg = lua.table_from(cfg, recursive=True)
        lua.execute(Path(__file__).with_name("mock_battle.lua").read_text(encoding="utf-8"))
        if learned is not None:
            g.learned = lua.table_from(learned, recursive=True)
        g.mod = lua.execute((ROOT / "lua/dev/parry.lua").read_text(encoding="utf-8"))
        for _ in range(15):
            g.mod.on_frame()
        return g

    def light_chain(self, starter, distance, low, count, *, miss=False, learned=None, char=12,
                    precharge=False, stock=False):
        neutral = parry.load_neutral()
        neutral["pokes"] = [p for p in neutral["pokes"] if p["action"] == starter]
        tune = {**parry.load_tuning(), "attack_near": 100, "neu_throw": 0, "neu_grab": 0,
                "walk_mid": 0, "back_mid": 0, "drive_rush": 0}
        g = self.start(1, neutral=neutral, tune=tune, learned=learned)
        g.opponent_type.mValue = char
        g.opp.pose_st = int(low)
        g.me.mp.margin_start_frame.v = 60 * 65536
        g.opp.pos.x.v = 210 * 65536
        g.step()
        if stock:
            g.me.mActionId = 974
            g.step()
            g.me.mActionId = 1
        if precharge:
            for _ in range(48):
                g.step()
        g.opp.pos.x.v = distance * 65536
        g.step()
        self.assertEqual(g.published, 22 if starter == 615 else 134)
        contact = 3 if starter == 615 else 4
        # 018 录像中从第一下打中开始计时，脚起手的第二下早两帧。
        second = 19 if starter == 615 else 17
        contacts = [0, second, second + 19][:count]
        buttons = []
        for t in range(-contact, contacts[-1] + 9):
            index = sum(t >= frame - 3 for frame in contacts[1:])
            g.me.mActionId = [629 if stock and starter == 626 else starter, 616, 617][index]
            g.me.mp.frame.v = (t + contact if not index else t - contacts[index] + 3) * 65536
            if t in contacts and not (miss and t == contacts[-1]):
                g.team.mComboCount += 1
                g.opp.vital_new -= [300 if starter == 615 else 200, 240, 210][index]
                g.opp.damage_time = 20
            g.step()
            buttons.append(g.published)
            g.opp.damage_time = max(0, g.opp.damage_time - 1)
        return g, buttons

    def test_light_routes_from_contact_without_precharge(self):
        for starter in (615, 626):
            for gap, low, count, button in [(88, False, 3, 521), (95, False, 3, 40),
                                             (102, True, 3, 40), (103, True, 2, 20),
                                             (125, False, 2, 20)]:
                with self.subTest(starter=starter, gap=gap, low=low):
                    g, buttons = self.light_chain(starter, gap, low, count)
                    self.assertIn(button, buttons)

    def test_light_miss_stops_special_and_learns(self):
        for starter, gap, count in [(615, 83, 3), (626, 120, 2)]:
            g, buttons = self.light_chain(starter, gap, False, count, miss=True)
            self.assertFalse(set(buttons) & {521, 40, 20})
            g.team.mComboCount = 0
            g.step()
            route = "three_smash" if count == 3 else "two_hands"
            self.assertIn(route, g.combo_log)
            stats = g.saved.offense["12"].routes
            self.assertEqual([v.fail for k, v in stats.items() if k.endswith(route)], [1])

    def test_precharge_can_make_two_lights_stronger_than_three(self):
        for gap, low, count, button in [(93, False, 2, 521), (99, True, 2, 40),
                                         (83, True, 3, 40), (125, False, 2, 521)]:
            g, buttons = self.light_chain(615, gap, low, count, precharge=True)
            self.assertIn(button, buttons)
        g, buttons = self.light_chain(615, 130, False, 1, precharge=True)
        self.assertIn(20, buttons)
        self.assertNotIn(22, buttons[5:])

    def test_stock_kick_and_powered_light_hands(self):
        g, buttons = self.light_chain(626, 113, True, 2, stock=True)
        self.assertIn(20, buttons)
        for action, hits in [(924, 4), (938, 8)]:
            g.me.mActionId = action
            g.team.mComboCount = hits
            g.opp.vital_new -= 100
            g.step()
        stats = g.saved.offense["12"].routes["626/200/110/low/stock/mid/two_hands"]
        self.assertEqual((stats.ok, stats.fail), (1, 0))

    def test_light_route_avoids_repeated_drops(self):
        stats = {"615/300/80/stand/plain/mid/three_smash": {"fail": 2, "ok": 0}}
        g, buttons = self.light_chain(615, 83, False, 3, learned={"offense": {"12": {"routes": stats}}})
        self.assertIn(40, buttons)
        self.assertNotIn(521, buttons)
        _, buttons = self.light_chain(615, 95, False, 2, char=17)
        self.assertIn(20, buttons)
        g, buttons = self.light_chain(626, 120, False, 1, char=17)
        self.assertIn("neu_hit_no_clip", g.combo_log)
        self.assertNotIn(20, buttons)

    def test_cross_up_and_timeout(self):
        for player in (1, 2):
            g = self.start(player, "--keep-dist", "120", demo_hold=10, demo_loop=[64])
            g.step()
            g.step()
            self.assertEqual((g.allowed, g.published), (True, 8))
            g.input.InputSide = 1
            g.step()
            self.assertEqual((g.allowed, g.published), (True, 4))
            g.now += 4
            g.step()
            self.assertEqual((g.allowed, g.published), (False, 0))

    def test_pad_releases_outside_fight(self):
        for player in (1, 2):
            with self.subTest(player=player):
                g = self.start(player, "--keep-dist", "120")
                g.step()
                g.step()
                self.assertEqual((g.allowed, g.published), (True, 8))
                g.game.fight_st = 5
                g.step()
                self.assertEqual((g.allowed, g.published), (False, 0))
                g.game.fight_st = 4
                g.step()
                self.assertEqual((g.allowed, g.published), (True, 8))

    def walking_after(self, action, margin, lag=2):
        # Make the first neutral decision visible as a step forward.
        tune = {**parry.load_tuning(), "drive_rush": 0, "walk_far": 100}
        g = self.start(1, tune=tune, lag=lag)
        g.opp.pos.x.v = 250 * 65536
        g.me.mActionId = action
        g.me.mp.margin_start_frame.v = margin * 65536
        g.step()
        return g

    def test_recovery_before_animation_ends(self):
        for action, margin in [(605, 34), (919, 45), (924, 45), (938, 53), (974, 52), (975, 52), (1200, 112)]:
            for lag in (0, 2):
                with self.subTest(action=action, lag=lag):
                    g = self.walking_after(action, margin, lag)
                    for frame in range(margin - lag - 2, margin):
                        g.me.mp.frame.v = frame * 65536
                        received = g.step()
                        self.assertEqual(g.published, 8 if frame + 1 + lag >= margin else 0)
                        self.assertEqual(received, 8 if frame + 1 == margin else 0)

    def test_recovery_requires_valid_margin_and_control(self):
        for action, margin in [(974, 0), (1200, -1), (341, 30), (486, 10)]:
            with self.subTest(action=action, margin=margin):
                g = self.walking_after(action, margin)
                g.me.mp.frame.v = (29 if action == 341 else 112) * 65536
                g.step()
                self.assertIn(g.published, (0, 6))  # down-back on wake-up is allowed
        for field in ("hit_stop", "damage_time", "guard_time", "pose_st"):
            with self.subTest(field=field):
                g = self.walking_after(1200, 112)
                g.me.mp.frame.v = 112 * 65536
                g.me[field] = 2
                g.step()
                self.assertIn(g.published, (0, 6))

    def test_stomp_releases_control_with_combo_counter_still_active(self):
        tune = {**parry.load_tuning(), "stomp": 100, "charge_vital": 0}
        g = self.start(1, tune=tune)
        g.opp.mActionId, g.opp.pos.x.v = 330, 300 * 65536
        g.team.mComboCount = 3
        g.step()
        for _ in range(12):
            if g.step() == 514:  # down + heavy kick
                break
        else:
            self.fail("stomp did not start")
        g.me.mActionId, g.me.mp.margin_start_frame.v = 974, 52 * 65536
        for frame in range(52):
            g.me.mp.frame.v = frame * 65536
            received = g.step()
            if frame >= 10:
                self.assertEqual(g.published, 8 if frame >= 49 else 0)
                self.assertEqual(received, 8 if frame == 51 else 0)

    def test_whiffed_wake_up_super_releases_control(self):
        tune = {**parry.load_tuning(), "rev_wake": 100, "drive_rush": 0, "walk_far": 100}
        g = self.start(1, tune=tune)
        g.me.mActionId, g.opp.pos.x.v = 330, 90 * 65536
        g.step()
        g.me.mActionId, g.me.mp.margin_start_frame.v = 341, 30 * 65536
        for frame in range(30):
            g.me.mp.frame.v = frame * 65536
            g.opp.mActionId = 603 if frame >= 24 else 1
            g.opp.mp.frame.v = max(frame - 24, 0) * 65536
            g.opp.mp.margin_start_frame.v = 30 * 65536
            received = g.step()
        self.assertEqual(received, 8 | 64)
        g.me.mActionId, g.me.mp.margin_start_frame.v = 1200, 112 * 65536
        g.opp.mActionId, g.opp.pos.x.v = 1, 250 * 65536
        for frame in range(112):
            g.me.mp.frame.v = frame * 65536
            received = g.step()
            if frame >= 10:
                self.assertEqual(g.published, 8 if frame >= 109 else 0)
                self.assertEqual(received, 8 if frame == 111 else 0)

    def test_defend_against_opponent(self):
        for player in (1, 2):
            g = self.start(player, "--no-neutral", "--parry", "0", "--blue-rate", "0")
            g.step()
            g.opp.mActionId = 605
            g.step()
            self.assertEqual(g.published, 4 | 2)

    def armor_case(self, distance, frame=0, *, action=900, char=17, side=0, lag=2, immune=False):
        g = self.start(2, "--parry", "0", "--blue-rate", "0", lag=lag)
        g.opponent_type.mValue = char
        g.input.InputSide = side
        g.opp.pos.x.v = distance * 65536 * (-1 if side else 1)
        g.step()
        g.opp.mActionId = action
        g.opp.catch_muteki = 1 if immune else 0
        main = {958: 14, 962: 15}.get(action, -1 if 952 <= action <= 970 else 16)
        g.opp.mp.action.ActionFrame.MainFrame = -1 if action < 905 or 1030 <= action <= 1042 else main
        g.opp.mp.margin_start_frame.v = (29 if action < 905 else 40) * 65536
        g.opp.mp.frame.v = frame * 65536
        g.step()
        return g

    def test_armor_charge_replay_decisions(self):
        # 006 and 007, P2 Honda. Distance and opponent frame when the HP was queued.
        for distance, frame in [(212, 1), (222, 1), (149, 1), (238, 0),
                                (238, 7), (240, 2), (238, 9), (185, 0)]:
            with self.subTest(distance=distance, frame=frame):
                g = self.armor_case(distance, frame)
                self.assertEqual(g.published, 6)
                for f in range(frame + 1, 26):
                    g.opp.mp.frame.v = f * 65536
                    g.step()
                    self.assertEqual(g.published, 6)
                g.opp.mActionId = 910
                g.opp.mp.action.ActionFrame.MainFrame = 16
                for f in range(13, 17):
                    g.opp.mp.frame.v = f * 65536
                    g.step()
                    self.assertIn(g.published, (4, 6))

    def test_armor_grabs_use_real_input_delay_and_range(self):
        for side in (0, 1):
            g = self.armor_case(110, side=side)
            seq = [g.published]
            for _ in range(6):
                g.step()
                seq.append(g.published)
            self.assertEqual(seq, [4, 6, 2, 10, 520, 512, 512] if side else [8, 10, 2, 6, 516, 512, 512])
            g.me.mActionId = 994
            g.step()
            self.assertIn("指令投", parry.describe_combo(g.combo_log.strip()))
        self.assertEqual(self.armor_case(110, 4).published, 144)  # 12 frames left
        self.assertEqual(self.armor_case(110, 4, lag=0).published, 8)
        self.assertEqual(self.armor_case(110, 9).published, 6)
        self.assertEqual(self.armor_case(122, 4).published, 6)
        self.assertEqual(self.armor_case(110, immune=True).published, 6)
        self.assertEqual(self.armor_case(110, 13, action=910).published, 6)
        self.assertEqual(self.armor_case(185, char=20).published, 64)

    def test_counter_stance_walk_and_grab(self):
        for action in (1030, 1031, 1033, 1034, 1035, 1036, 1037, 1038):
            with self.subTest(action=action):
                g = self.armor_case(178, 40, action=action, char=34)
                self.assertEqual(g.published, 8)
                g.opp.pos.x.v = 120 * 65536
                g.step()
                g.step()
                if action in (1036, 1037):
                    self.assertEqual(g.published, 8)  # still walking, not the second grab input
                    g.opp.pos.x.v = 103 * 65536
                    g.step()
                    g.step()
                self.assertEqual(g.published, 10)
                g.me.mActionId = 996
                g.step()
                self.assertIn("armor_grab_hit", g.combo_log)
        self.assertEqual(self.armor_case(110, action=1030, char=34, immune=True).published, 6)
        self.assertEqual(self.armor_case(180, action=1032, char=34).published, 64)
        self.assertEqual(self.armor_case(180, action=1030, char=20).published, 64)

    def test_marisa_stance_start_and_hold(self):
        # 017: first two frames close the distance by 22. Fastest throw connects at 12.
        self.assertEqual(self.armor_case(130, action=952).published, 258)
        self.assertEqual(self.armor_case(130, action=969).published, 144)
        self.assertEqual(self.armor_case(110, 1, action=952).published, 144)
        self.assertEqual(self.armor_case(110, 5, action=969).published, 6)
        self.assertEqual(self.armor_case(110, 6, action=953).published, 258)
        self.assertEqual(self.armor_case(110, 6, action=970).published, 144)
        self.assertEqual(self.armor_case(110, action=969, immune=True).published, 6)
        for action in (952, 953, 969, 970):
            self.assertEqual(self.armor_case(190, action=action).published, 6)

    def test_marisa_branches_with_old_stance_data(self):
        for action, bits in ((958, 4), (962, 6), (964, 1)):
            with self.subTest(action=action):
                g = self.start(1, "--parry", "0", "--blue-rate", "0",
                               learned={"17": {"952": {"proj": True, "reach": 147,
                                                       "shots": [{"d": 147, "t": 115}]}}})
                g.opponent_type.mValue = 17
                g.opp.pos.x.v = 147 * 65536
                g.step()
                g.opp.mActionId = 952
                g.opp.mp.action.ActionFrame.MainFrame = -1
                g.step()
                self.assertEqual(g.published, 6)
                g.opp.mActionId = action
                g.opp.pos.x.v = 125 * 65536
                g.opp.mp.action.ActionFrame.MainFrame = {958: 14, 962: 15, 964: -1}[action]
                g.step()
                self.assertEqual(g.published, bits)
        self.assertEqual(self.armor_case(110, action=964, char=20).published, 64)

    def test_counter_punch_deadline(self):
        # 1042 hit at frame 27 with all three punches. Allow 12 / 7 frames for throws.
        for frame, bits in ((0, 8), (14, 8), (15, 144), (19, 144), (20, 6), (27, 6), (40, 6)):
            with self.subTest(frame=frame):
                self.assertEqual(self.armor_case(105, frame, action=1042, char=34).published, bits)
        self.assertEqual(self.armor_case(110, action=1040, char=34).published, 6)

    def test_counter_stance_with_previous_projectile_samples(self):
        learned = {"34": {"1030": {"proj": True, "contact": 15, "shot": 26},
                          "1042": {"proj": True, "contact": 27, "multi": True}}}
        g = self.start(1, "--parry", "0", "--blue-rate", "0", learned=learned)
        g.opponent_type.mValue = 34
        g.step()
        g.opp.mp.action.ActionFrame.MainFrame = -1
        g.opp.mp.margin_start_frame.v = 131 * 65536
        g.opp.mActionId = 1030
        g.step()
        self.assertEqual(g.published, 8)
        g.opp.mActionId = 1042
        g.opp.mp.margin_start_frame.v = 88 * 65536
        g.step()
        self.assertEqual(g.published, 6)
        self.assertEqual(g.learned["34"]["1030"].shot, 26)
        g.opp.mp.frame.v = 17 * 65536
        g.opp.pos.x.v = 85 * 65536
        g.step()
        self.assertEqual(g.published, 144)

    def test_armor_learning_requires_separate_absorptions(self):
        g = self.start(1)
        g.me.mActionId = 605
        g.me.mp.margin_start_frame.v = 34 * 65536
        g.step()
        g.opp.mActionId = 930
        g.opp.mp.action.ActionFrame.MainFrame = 19
        for f in (0, 1, 2, 3, 0, 1):
            g.opp.mp.frame.v = f * 65536
            g.me.hit_stop = g.opp.hit_stop = 10 if f % 2 else 0
            if f % 2:
                g.opp.vital_new -= 450
            g.step()
            if f == 3:
                self.assertEqual(g.saved["22"]["930"].armor_seen, 1)
        e = g.saved["22"]["930"]
        self.assertEqual(e.armor_seen, 2)
        self.assertIsNone(e.contact)
        self.assertIsNone(e.proj)
        g.me.mActionId = 1
        g.me.hit_stop = g.opp.hit_stop = 0
        g.opp.pos.x.v = 110 * 65536
        g.opp.mp.frame.v = 0
        g.step()
        self.assertEqual(g.published, 8)
        g.step()
        self.assertEqual(g.published, 10)

    def test_guard_chip_and_real_hits_do_not_teach_armor(self):
        for field in ("damage_time", "guard_time"):
            g = self.start(1, "--no-neutral")
            g.opp.mActionId, g.me.mActionId = 930, 605
            g.step()
            g.opp[field] = 10
            g.me.hit_stop = g.opp.hit_stop = 10
            g.opp.vital_new -= 450
            g.step()
            entry = g.learned["22"] and g.learned["22"]["930"]
            self.assertTrue(entry is None or entry.armor_seen is None)

    def defense(self, *args, slot=1):
        g = self.start(slot, "--no-neutral", "--no-whiff", "--parry", "0", "--blue-rate", "100", *args)
        g.cfg.tune.blue_cooldown = 0  # isolate spacing from the independent cooldown
        g.step()
        return g

    def normal(self, g, dist=171, action=600, change=None, frames=18, boxes=True, startup=8):
        g.opp.mActionId, g.opp.pos.x.v = action, dist * 65536
        g.opp.mp.margin_start_frame.v = 18 * 65536
        g.opp.mp.action.ActionFrame.MainFrame = startup
        keys = []
        for f in range(frames):
            g.opp.mp.frame.v = f * 65536
            g.strike(7 if boxes and startup <= f <= startup + 2 else None)
            if change:
                change(g, f)
            g.step()
            keys.append(g.published)
        g.opp.mActionId, g.opp.mp.frame.v = 1, 0
        g.strike(None)
        g.step()
        return keys

    def test_spacing_repeated_misses_keep_guard_and_contact_restores_blue(self):
        for player in (1, 2):
            g = self.defense(slot=player)
            for _ in range(3):
                self.assertEqual(self.normal(g)[0] & 288, 288)
            entry = g.saved["22"]["600"]
            b = entry.spacing["160"]
            self.assertEqual((b.hit, b.miss, b.nearest, b.streak), (0, 3, 171, 3))
            self.assertIsNone(entry.act_end)  # --no-whiff still disables punish learning
            self.assertEqual(set(self.normal(g)), {4})
            self.assertIn("连续挥空 3 次", parry.describe(g.last_log.strip()))
            self.assertNotIn("连续挥空", parry.describe(g.last_log.rsplit(",", 2)[0]))

            def block(g, f):
                g.me.guard_time = max(0, 13 - f) if f >= 8 else 0

            self.assertEqual(self.normal(g, change=block)[0], 4)
            self.assertEqual((b.hit, b.miss, b.streak, entry.reach), (1, 4, 0, 171))
            self.assertEqual(self.normal(g, dist=172)[0] & 288, 288)

    def test_fast_kick_never_starts_late_blue(self):
        for slot in (1, 2):
            g = self.defense(slot=slot)
            g.opponent_type.mValue = 10
            for _ in range(5):
                keys = self.normal(g, action=609, startup=4)
                self.assertFalse(any(k & 288 for k in keys))
            self.assertTrue(all(g.cfg.tune[k] == 0 for k in ('parry_normal', 'parry_proj', 'parry_sa')))
            self.assertFalse(any(k & 288 for k in self.normal(g, action=623, startup=5)))

    def wave_case(self, lead, *, cut=False, draw=0.5, lag=2, slot=1, multi=False, override=None,
                  flags=None, drive=60000, before=False):
        # Ken's recorded 900 reaches Honda at frame 34 from distance 295.
        shot = dict(proj=True, reach=448, contact=21, shots=[dict(d=295, t=34), dict(d=313, t=40)])
        if multi:
            shot.update(multi=True, hits=[34, 42])
        shot.update(flags or {})
        args = [] if override is None else ["--blue-rate", str(override)]
        g = self.start(slot, "--no-neutral", "--no-whiff", "--parry", "0", *args,
                       learned={"10": {"900": shot}}, lag=lag)
        g.opponent_type.mValue = 10
        g.me.focus_new = drive
        g.step()
        draws = []
        def random(*limits):
            if not limits:
                return draw
            draws.append(limits)
            return lead
        g.math.random = random
        if before:
            self.assertTrue(any(k & 288 == 288 for k in self.normal(g)))
        g.opp.pos.x.v = 295 * 65536
        keys = []
        for f in range(56):
            switched = cut and f >= 16
            g.opp.mActionId = 600 if switched else 900
            g.opp.mp.frame.v = (f - 16 if switched else f) * 65536
            g.opp.mp.action.ActionFrame.MainFrame = 3 if switched else 0
            if f == 34 or multi and f == 42:
                g.me.mActionId, g.me.guard_time, g.me.hit_stop = 484, 15, 3
            keys.append(g.step())
            g.me.hit_stop = max(0, g.me.hit_stop - 1)
            g.me.guard_time = max(0, g.me.guard_time - 1)
        return g, [f for f, key in enumerate(keys, 1) if key & 288 == 288], draws

    def test_wave_timing_is_drawn_once_and_survives_new_attack(self):
        for lead in range(1, 7):
            for cut, lag, slot in [(False, 0, 1), (False, 2, 2), (True, 2, 1)]:
                with self.subTest(lead=lead, cut=cut, lag=lag):
                    g, frames, draws = self.wave_case(lead, cut=cut, lag=lag, slot=slot)
                    self.assertEqual(draws, [(1, 6)])
                    self.assertEqual(frames[0], 34 - lead)
                    if cut:
                        self.assertIn(f"接波随机提前 {lead} 帧", parry.describe(g.last_log.strip()))

    def test_close_wave_samples_do_not_hide_wider_pair(self):
        for samples in [[(255, 26), (272, 29), (275, 30)], [(315, 38), (318, 39), (335, 42)]]:
            flags = {"shots": [dict(d=d, t=t) for d, t in samples]}
            self.assertEqual(self.wave_case(4, flags=flags)[1][0], 30)

    def test_multihit_wave_holds_and_skips_normal_cooldown(self):
        for cut in (False, True):
            _, frames, draws = self.wave_case(3, draw=0.01, cut=cut, multi=True, before=True)
            self.assertEqual(draws, [(1, 6)])
            self.assertEqual(frames, list(range(31, 45)))

    def test_wave_rate_and_confidence(self):
        flat = [dict(d=295, t=34), dict(d=313, t=34)]
        for options in (dict(draw=0.90), dict(override=0), dict(drive=9999),
                        dict(flags={"shots": flat}), dict(flags={"shots": [dict(d=280, t=0), dict(d=295, t=34)]}),
                        dict(flags={"guard": 7}), dict(flags={"shots": [dict(d=295, t=34)]})):
            with self.subTest(options=options):
                _, frames, draws = self.wave_case(3, **options)
                self.assertEqual((frames, draws), ([], []))
        self.assertEqual(self.wave_case(6, draw=0.899)[1][0], 28)
        self.assertEqual(self.wave_case(6, flags={"shots": flat, "shot_confirmed": True})[1][0], 28)

    def test_blue_cooldown_and_stun(self):
        for gap in (44, 45):
            g = self.start(1, "--no-neutral", "--no-whiff", "--parry", "0", "--blue-rate", "100")
            g.step()
            self.assertEqual(self.normal(g, frames=gap - 1)[0] & 288, 288)
            self.assertEqual(any(k & 288 for k in self.normal(g, action=601)), gap == 45)
        g = self.defense()
        keys = self.normal(g, change=lambda g, f: setattr(g.me, 'guard_time', max(0, 5 - f)))
        self.assertFalse(any(k & 288 for k in keys))

    def perfect_punish(self, margin, distance=139, frame=4, action=609, lag=2, neutral=False, multi=False):
        learned = {"10": {str(action): {"multi": True, "hits": [frame - 2, frame]}}} if multi else {}
        g = self.start(1, "--no-whiff", *([] if neutral else ["--no-neutral"]), learned=learned, lag=lag)
        g.opponent_type.mValue = 10
        g.opp.pos.x.v = distance * 65536
        g.step()
        g.opp.mActionId = action
        g.opp.mp.margin_start_frame.v = margin * 65536
        g.opp.mp.action.ActionFrame.MainFrame = frame
        for f in range(frame + 1):
            g.opp.mp.frame.v = f * 65536
            if f == frame or multi and f == frame - 2:
                g.strike(7)
                g.clock.world_timer = 60
                g.me.mActionId, g.me.hit_stop = 488, 1
            else:
                g.me.hit_stop = 0
                g.clock.world_timer = 0
            g.step()
        keys = []
        for remaining in range(59, -1, -1):
            g.clock.world_timer = remaining
            keys.append(g.step())
        return g, [k & ~12 for k in keys if k & 1008]  # 屏幕左右方向随站位变化

    def test_ground_perfect_uses_real_recovery_boundary(self):
        for lag in (0, 2, 4):
            for neutral in (True, False):
                with self.subTest(lag=lag, neutral=neutral):
                    # 037 的 627 能确反，089 的 619 同帧恢复可防，020 肯 609 留有余量。
                    for args, key in [((16, 120, 4, 627), 64), ((14, 140, 3, 619), 34), ((18, 139), 64),
                                      ((10, 95), 18), ((9, 95), 0), ((10, 140), 0), ((0, 95), 0)]:
                        g, keys = self.perfect_punish(*args, lag=lag, neutral=neutral)
                        self.assertEqual(keys, [key, key] if key else [], (args, g.combo_log))
                        self.assertIn("pp_turn", g.combo_log)

    def test_last_perfect_hit_does_not_bypass_recovery_check(self):
        self.assertEqual(self.perfect_punish(15, multi=True)[1], [34, 34])
        self.assertEqual(self.perfect_punish(9, multi=True)[1], [])

    def test_low_link_stops_before_whiff_and_after_miss(self):
        for distance in (82, 107):
            neutral = parry.load_neutral()
            neutral["pokes"] = [p for p in neutral["pokes"] if p["action"] == 633]
            tune = {**parry.load_tuning(), "attack_near": 100, "neu_throw": 0, "neu_grab": 0}
            g = self.start(1, neutral=neutral, tune=tune)
            g.opp.pos.x.v = distance * 65536
            g.me.mp.margin_start_frame.v = 60 * 65536
            g.step()
            g.step()
            self.assertEqual(g.published, 258)
            g.me.mActionId = 633
            for frame in range(9):
                g.me.mp.frame.v = frame * 65536
                if frame == 8:
                    g.opp.vital_new -= 500
                    g.opp.damage_time = 26
                    g.team.mComboCount = 1
                g.step()
            keys = []
            for _ in range(50):
                g.step()
                keys.append(g.published)
            self.assertEqual(16 in keys, distance == 82)
            self.assertFalse(any(k & 32 for k in keys))

    def test_stale_projectile_tag_cannot_override_normal_defense(self):
        for slot in (1, 2):
            old = dict(proj=True, shot_confirmed=True, shot=6, reach=418, hits=[3, 59],
                       shots=[dict(d=171, t=3), dict(d=418, t=2)], contact=8, guard=7)
            g = self.start(slot, "--no-neutral", "--no-whiff", learned={"22": {"609": old}})
            g.math.random = lambda *args: 0.01
            g.step()
            self.assertEqual(self.normal(g, action=609)[0] & 288, 288)
            self.assertFalse(any(k & 288 for k in self.normal(g, action=609)))
            e = g.learned['22']['609']
            for field in ('proj', 'shots', 'shot_confirmed', 'shot', 'hits', 'reach'):
                self.assertIsNone(e[field])
            self.assertEqual(e.guard, 7)
            self.assertEqual(e.contact, 8)
            self.assertIn(',nil,nil,0,nil,nil', g.last_log)

    def test_projectile_requires_two_independent_contacts_without_attacker_stop(self):
        g = self.defense()
        def contact(g, f):
            g.me.hit_stop = g.me.guard_time = 2 if f == 8 else 0
        for _ in range(2):
            self.normal(g, action=609, boxes=False, change=contact)
        self.assertIsNone(g.learned['22']['609'].proj)
        self.normal(g, action=918, boxes=False, change=contact)
        e = g.learned['22']['918']
        self.assertIsNone(e.proj)
        self.assertIsNotNone(e.shot_candidate)
        self.normal(g, action=918, boxes=False, change=contact)
        self.assertTrue(e.proj)
        def melee(g, f):
            contact(g, f)
            g.opp.hit_stop = g.me.hit_stop
        for _ in range(2):
            self.normal(g, action=920, boxes=False, change=melee)
        self.assertIsNone(g.learned['22']['920'].proj)
        self.normal(g, action=922, boxes=True, change=melee)
        for _ in range(2):
            self.normal(g, action=922, boxes=False, change=contact)
        self.assertIsNone(g.learned['22']['922'].shot_candidate)
        self.assertIsNone(g.learned['22']['922'].proj)

    def test_flat_legacy_wave_requires_new_evidence(self):
        e = dict(proj=True, reach=200, shots=[dict(d=160, t=8), dict(d=200, t=8)])
        g = self.start(1, "--no-neutral", "--no-whiff", "--blue-rate", "0", learned={"22": {"918": e}})
        g.step()
        def contact(g, f):
            g.me.guard_time = g.me.hit_stop = 2 if f == 8 else 0
        self.normal(g, action=918, boxes=False, change=contact)
        entry = g.learned['22']['918']
        self.assertIsNotNone(entry.shot_candidate)
        self.assertIsNone(entry.shot_confirmed)
        self.normal(g, action=918, boxes=False, change=contact)
        self.assertTrue(entry.shot_confirmed)
        self.assertIsNone(entry.shot_candidate)

    def test_multihit_requires_separate_contacts_and_repetition(self):
        g = self.defense()
        def contact(g, f):
            g.me.guard_time = g.me.hit_stop = 3 if f in (8, 10) else 0
        self.normal(g, action=612, change=contact)
        e = g.learned['22']['612']
        self.assertIsNone(e.multi)
        self.normal(g, action=612, change=contact)
        self.assertTrue(e.multi)
        self.assertEqual([e.hits[1], e.hits[2]], [8, 10])
        def same_frame(g, f):
            contact(g, f)
            if f in (9, 10):
                g.opp.mp.frame.v = 8 * 65536
        for _ in range(2):
            self.normal(g, action=609, change=same_frame)
        self.assertIsNone(g.learned['22']['609'].multi)

    def test_od_wave_second_block_has_less_guard_time(self):
        g = self.defense()
        def contact(g, f):
            g.me.mActionId = 177 if 8 <= f < 25 else 1
            g.me.guard_time = 14 if 8 <= f < 17 else 11 if 17 <= f < 25 else 0
            g.me.hit_stop = 17 - f if 8 <= f < 17 else 25 - f if 17 <= f < 25 else 0
        for _ in range(2):
            self.normal(g, action=906, boxes=False, change=contact, frames=26)
            self.assertIn(",2,GG,", g.last_log)
        self.assertTrue(g.learned['22']['906'].multi)

    def test_rollback_does_not_advance_rush_clip(self):
        # 022 第一回合 285 起手，346 重算。重拳要在 351~355 送达。
        def sequence(rollback):
            g = self.mp_contact(9000, 1)
            keys = []
            for timer in range(286, 361):
                g.game.stage_timer = timer
                keys.append(g.step())
                if rollback and timer in (300, 320, 322, 328, 346):
                    for replay in (timer - 1, timer):
                        g.game.stage_timer = replay
                        g.mod.hooks["app.BattleFlow::UpdateFrameEnd"].post()
            return keys
        stable = sequence(False)
        self.assertEqual(stable, sequence(True))
        self.assertEqual(stable[64:69], [64] * 5)

    def test_spacing_boundaries_and_forced_blue(self):
        g = self.defense()
        for _ in range(3):
            self.normal(g)
        for options in (dict(dist=170), dict(dist=180), dict(action=601)):
            self.assertEqual(self.normal(g, **options)[0] & 288, 288)
        g.opponent_type.mValue = 4
        self.assertEqual(self.normal(g)[0] & 288, 288)
        g.opponent_type.mValue = 22

        def close(g, f):
            if f == 1:
                g.me.pos.x.v = 6 * 65536

        self.assertEqual(self.normal(g, change=close)[:2], [4, 292])
        g = self.defense("--blue")
        for _ in range(4):
            self.assertEqual(self.normal(g)[0] & 288, 288)

    def test_spacing_ignores_ambiguous_misses(self):
        for name, options in {
            "no box": dict(boxes=False),
            "cut short": dict(frames=7),
            "retreat": dict(change=lambda g, f: setattr(g.me.pos.x, "v", -65536 if f == 3 else 0)),
            "jump": dict(change=lambda g, f: setattr(g.me, "pose_st", 2 if f == 2 else 0)),
            "invincible": dict(change=lambda g, f: setattr(g.me, "muteki_time", int(f == 4))),
            "my attack": dict(change=lambda g, f: setattr(g.me, "mActionId", 605 if f == 3 else 1)),
            "jump-in": dict(action=652),
            "special": dict(action=900),
            "round reset": dict(change=lambda g, f: setattr(g.game, "stage_timer", f if f < 8 else 0)),
        }.items():
            with self.subTest(reason=name):
                g = self.defense()
                self.normal(g, **options)
                char = g.learned["22"]
                entry = char and char[str(options.get("action", 600))]
                self.assertTrue(entry is None or entry.spacing is None)

    def test_spacing_coexists_with_punish_and_respects_proven_reach(self):
        g = self.start(1, "--no-neutral", "--parry", "0", "--blue-rate", "100")
        g.cfg.tune.blue_cooldown = 0
        g.step()
        for _ in range(3):
            self.normal(g)
        e = g.saved["22"]["600"]
        self.assertEqual((e.act_end, e.free, e.spacing["160"].miss), (10, 18, 3))
        self.assertEqual(set(self.normal(g)), {4})
        e.reach = 172
        self.assertEqual(self.normal(g)[0], 292)
        e.multi = True
        self.assertEqual(self.normal(g, dist=174)[0], 292)
        self.assertEqual(e.spacing["160"].miss, 5)

    def test_spacing_counts_one_contact_per_attack(self):
        for field in ("hit_stop", "guard_time", "damage_time"):
            with self.subTest(field=field):
                g = self.defense()

                def contact(g, f):
                    setattr(g.me, field, 3 if 8 <= f <= 10 else 0)

                self.normal(g, change=contact)
                b = g.saved["22"]["600"].spacing["160"]
                self.assertEqual((b.hit, b.miss, b.streak), (1, 0, 0))

    def test_spacing_mixed_samples_reduce_blue_after_repeat_bonus(self):
        # Fixed random draws select opposite halves of the blue probability.
        for draw, expected in [(0.25, 292), (0.75, 4)]:
            g = self.start(1, "--no-neutral", "--no-whiff")
            g.cfg.tune.blue, g.cfg.tune.blue_step, g.cfg.tune.blue_max = 30, 20, 100
            g.cfg.tune.blue_cooldown = 0
            g.step()
            self.normal(g, dist=162, change=lambda g, f: setattr(g.me, "guard_time", int(f == 8)))
            for _ in range(3):
                self.normal(g)
            g.math.random = lambda: draw
            self.assertEqual(self.normal(g)[0], expected)
            self.assertEqual(self.normal(g)[0], 4)  # four misses out of five

    def test_demo_starts_after_90_idle_frames(self):
        for player in (1, 2):
            g = self.start(player, "--demo")
            for _ in range(90):
                g.step()
                self.assertEqual(g.published, 0)
            g.step()
            self.assertEqual(g.published, 32)

    def demo_contact(self, g, action, start, frame, distance, *, blocked=False, punish=False, damage=0):
        g.me.mActionId, g.opp.mActionId = 1, 1
        g.opp.guard_time = g.opp.damage_time = 0
        g.opp.pos.x.v = g.me.pos.x.v + start * 65536
        for _ in range(150):
            g.step()
            if g.published & (32 | 64):
                break
        self.assertEqual(g.published, 32 if action == 603 else 64)
        g.me.mActionId = action
        g.me.mp.margin_start_frame.v = 34 * 65536
        for f in range(frame + 1):
            g.me.mp.frame.v = f * 65536
            if f == frame:
                g.opp.pos.x.v = g.me.pos.x.v + distance * 65536
                g.opp.counter_fw_flag = punish
                if blocked:
                    g.opp.guard_time = 18
                else:
                    g.opp.damage_time = 20
                    if damage:
                        g.opp.vital_new -= damage
                        g.team.mComboCount = 1
            g.step()

    def mp_contact(self, vital, bars, drive=60000, distance=95, wall=0, learned=None, stock=False, char=22, low=False):
        g = self.start(1, "--demo", "--hp-range", "0", "--demo-start-vital", str(vital), learned=learned)
        g.opponent_type.mValue = char
        g.opp.pose_st = int(low)
        g.me.pos.x.v = (765 - wall - distance) * 65536
        g.team.mSuperGauge, g.me.focus_new = bars * 10000, drive
        if stock:
            g.me.mActionId = 975
            g.step()
            g.step()
        self.demo_contact(g, 603, distance + 41, 9, distance, damage=700)
        return g

    def launch_log(self, g, double, heavy=605, launch_wall=None):
        # Replay damage events only. The script must decide the route before it sees the second cancel.
        events = [(603, 595), (heavy, 612)]
        if double:
            events.extend([(603, 413), (heavy, 459)])
        events.append((965, 168 if double else 236))
        g.me.focus_new -= 60000 if double else 30000
        for action, damage in events:
            g.me.mActionId = action
            g.team.mComboCount += 1
            g.opp.vital_new -= damage
            g.step()
        g.me.mActionId = 966
        if launch_wall is not None:
            g.opp.pos.x.v = (765 - launch_wall) * 65536
            g.me.pos.x.v = g.opp.pos.x.v - 85 * 65536
        g.step()
        g.team.mComboCount = 0
        g.step()
        return g.combo_log.strip()

    def test_double_rush_thresholds(self):
        for vital, bars, ender in [(4000, 1, "hands_sa1"), (4120, 1, "hands_sa1"), (4255, 2, "sa2"),
                                   (5520, 3, "head_sa3"), (5625, 3, "head_sa3")]:
            with self.subTest(vital=vital):
                line = self.launch_log(self.mp_contact(vital, bars), True)
                self.assertTrue(line.endswith(f",{ender}!,double"), line)
                self.assertIn("双绿冲", parry.describe_combo(line))

    def test_double_rush_measured_reach(self):
        for stock, limit, hp, bars in [(False, 162, 4255, 2), (True, 85, 5793, 3)]:
            with self.subTest(stock=stock):
                g = self.mp_contact(hp, bars, distance=limit, stock=stock, char=17)
                self.assertTrue(self.launch_log(g, True, heavy=606 if stock else 605).endswith(",double"))
                g = self.mp_contact(hp, bars, distance=limit + 1, stock=stock, char=17)
                g.team.mComboCount = 0
                g.step()
                self.assertFalse(g.combo_log.strip().endswith(",double"))

    def test_double_rush_alternate_ender(self):
        # Even when headbutt has higher damage, keep the demonstrated route selectable.
        g = self.start(1, "--demo", "--demo-double", "--ender", "hands_sa3")
        g.me.pos.x.v = 678 * 65536
        g.team.mSuperGauge = 30000
        self.demo_contact(g, 603, 128, 9, 87, damage=700)
        self.assertTrue(self.launch_log(g, True).endswith(",hands_sa3,double"))
        key = "603/700/90/stand/plain/wall/double/head_sa3"
        table = {"offense": {"22": {"routes": {key: {"fail": 2, "ok": 0}}}}}
        g = self.mp_contact(5520, 3, learned=table)
        self.assertTrue(self.launch_log(g, True).endswith(",hands_sa3!,double"))

    def test_double_rush_budget_and_position(self):
        for args in [(4121, 1), (4256, 2), (5626, 3), (4000, 1, 59999),
                     (4000, 1, 60000, 96), (4000, 1, 60000, 95, 291)]:
            with self.subTest(args=args):
                line = self.launch_log(self.mp_contact(*args), False)
                self.assertTrue(line.endswith(",drc"), line)
                self.assertNotIn("!", line)

    def test_midscreen_sa1(self):
        # Holding down-back after the opener still allowed 966 > 981 > 1200.
        for hp, drive, double in [(3525, 40000, False), (3919, 60000, True)]:
            g = self.mp_contact(hp, 1, drive, distance=122, wall=850, char=17)
            line = self.launch_log(g, double)
            self.assertTrue(line.endswith(",spirit_sa1!," + ("double" if double else "drc")), line)
        g = self.mp_contact(3920, 1, distance=122, wall=850, char=17)
        line = self.launch_log(g, False)
        self.assertTrue(line.endswith(",drc"), line)
        self.assertNotIn("!", line)

    def test_recheck_wall_after_double_rush(self):
        for stock, hp, bars, contact, wall, launch, ender in [
            (False, 4255, 2, 117, 648, 272, "sa2"),
            (True, 5793, 3, 85, 549, 158, "phands_head_sa3"),
        ]:
            for offset in (0, 1):
                with self.subTest(ender=ender, offset=offset):
                    g = self.mp_contact(hp, bars, distance=contact, wall=wall, char=17, stock=stock)
                    line = self.launch_log(g, True, heavy=606 if stock else 605, launch_wall=launch + offset)
                    self.assertTrue(line.endswith(",double"), line)
                    self.assertEqual(f",{ender}!" in line, offset == 0)

    def test_powered_double_rush(self):
        for vital, bars, ender in [(3793, 0, "phands_head"), (5793, 3, "phands_head_sa3")]:
            g = self.mp_contact(vital, bars, distance=80, stock=True)
            line = self.launch_log(g, True, heavy=606)
            self.assertTrue(line.endswith(f",{ender}!,double"), line)

    def test_powered_hands_ground_finish(self):
        for low, connected in [(True, True), (False, True), (True, False)]:
            with self.subTest(low=low, connected=connected):
                g = self.mp_contact(3040, 3, stock=True, char=17, low=low)
                buttons = []
                # Observed frame offsets from 926. Both punches have to connect before the cancel.
                for t in range(148):
                    if t in (0, 58, 110, 129):
                        g.me.mActionId = {0: 926, 58: 941, 110: 615, 129: 616}[t]
                    if t in (81, 113, 132) and (t != 132 or connected):
                        g.team.mComboCount, damage = {81: (12, 1950), 113: (13, 2160), 132: (14, 2340)}[t]
                        g.opp.vital_new = 10500 - damage
                    g.step()
                    buttons.append(g.published)
                if connected:
                    self.assertIn(40 if low else 521, buttons[132:])
                    self.assertNotIn(521 if low else 40, buttons[132:])
                else:
                    self.assertNotIn(40, buttons[132:])
                    self.assertIn("nocharge", g.combo_log)

    def test_crouching_headbutt_damage_by_opponent(self):
        # The early headbutt in recordings 017 and 018 adds 700. Keep 550 for untested matchups.
        for char, hp, route in [(12, 3040, "hands"), (17, 3040, "hands"), (12, 3041, "drc"),
                                (22, 2890, "hands"), (22, 2891, "drc")]:
            with self.subTest(char=char, hp=hp):
                g = self.mp_contact(hp, 0, distance=107, stock=True, char=char, low=True)
                g.team.mComboCount = 0
                g.step()
                self.assertEqual(g.combo_log.strip().split(",")[-1], route)

    def test_use_shortest_affordable_route(self):
        for vital, bars, drive, wall, ender in [(3144, 0, 30000, 500, "head"), (3525, 1, 30000, 500, "spirit_sa1"),
                                                (3822, 1, 60000, 0, "hands_sa1"), (3832, 2, 60000, 0, "sa2"),
                                                (5144, 3, 60000, 0, "head_sa3")]:
            with self.subTest(vital=vital):
                line = self.launch_log(self.mp_contact(vital, bars, drive, wall=wall), False)
                self.assertTrue(line.endswith(f",{ender}!,drc"), line)
        for vital, drive, route in [(2400, 60000, "link"), (3144, 29999, None)]:
            g = self.mp_contact(vital, 3, drive)
            g.team.mComboCount = 0
            g.step()
            self.assertIn(g.combo_log.strip().split(",")[-1], [route] if route else ["link", "palm", "hands"])

    def test_crouching_target_above_powered_hands_damage(self):
        # Check selection only. The scripted hit events do not prove a combo connects in game.
        for hp, bars, wall, ender in [(3525, 1, 500, "spirit_sa1"), (3832, 2, 0, "sa2"),
                                     (5518, 3, 0, "phands_head_sa3")]:
            with self.subTest(hp=hp, bars=bars):
                g = self.mp_contact(hp, bars, distance=107, wall=wall, stock=True, char=12, low=True)
                line = self.launch_log(g, False, heavy=606)
                self.assertTrue(line.endswith(f",{ender}!,drc"), line)

    def test_route_learning_and_charge_bridge(self):
        g = self.mp_contact(5520, 3)
        buttons = [g.step() for _ in range(75)]
        g.me.mActionId, g.team.mComboCount, g.opp.vital_new = 605, 3, 10500 - 1907
        g.me.focus_new = 30000
        buttons.extend(g.step() for _ in range(118))
        self.assertEqual(buttons[86:90], [288] * 4)
        g.me.mActionId, g.team.mComboCount, g.opp.vital_new = 965, 5, 10500 - 2779
        g.step()
        g.team.mComboCount, g.opp.vital_new = 6, 10500 - 2947
        for _ in range(15):
            g.step()
        g.me.mActionId = 966
        self.assertEqual([g.step() for _ in range(3)], [6, 6, 6])  # back + down, including both queued frames
        key = "603/700/90/stand/plain/wall/double"
        g.team.mComboCount = 0
        g.step()
        self.assertEqual(g.saved.offense["22"].routes[key].fail, 1)
        table = {"offense": {"22": {"routes": {key: {"fail": 2, "ok": 0}}}}}
        line = self.launch_log(self.mp_contact(4000, 1, learned=table), False)
        self.assertTrue(line.endswith(",drc"), line)

    def test_second_cancel_requires_connected_heavy_punch(self):
        g = self.mp_contact(4000, 1)
        g.me.mActionId, g.team.mComboCount = 605, 2
        buttons = [g.step() for _ in range(100)]
        self.assertFalse(any(b & 288 == 288 for b in buttons[80:]))
        self.assertTrue(g.combo_log.strip().endswith(",nil,double"))

    def test_hp_cancel_uses_contact_frame_and_learns_late_hits(self):
        g = self.start(1, "--demo")
        for _ in range(2):
            self.demo_contact(g, 605, 118, 10, 147)
            self.assertEqual(g.published, 0)
        self.assertEqual(g.saved.offense["22"].hp["605_stand_110"].late, 2)
        self.demo_contact(g, 603, 118, 9, 90, blocked=True)
        g = self.start(1, "--demo", "--hp-range", "170")
        self.demo_contact(g, 605, 155, 9, 120)
        self.assertEqual(g.published, 2)  # down starts the 236K motion
        g.me.mActionId = 959
        g.step()
        self.assertEqual(g.saved.offense["22"].hp["605_stand_150"].cancel, 1)

    def test_late_hp_punish_counter_uses_raw_rush(self):
        g = self.start(1, "--demo")
        self.demo_contact(g, 605, 118, 10, 147, punish=True)
        keys = []
        for _ in range(42):
            g.step()
            keys.append(g.published)
        self.assertIn(288, keys)
        self.assertNotIn(520, keys)

    def rush_choice(self, g, distance):
        self.demo_contact(g, 603, 195, 9, distance, blocked=True)
        out = []
        for t in range(1, 34):
            g.opp.guard_time = min(18, 38 - t)
            if t >= 12:
                g.me.mActionId = 500
            g.step()
            out.append(g.published)
        return out

    def test_far_block_uses_hp_on_standing_and_crouching_opponents(self):
        for pose in (0, 1):
            g = self.start(1, "--demo")
            g.cfg.tune.drc_grab = 100
            g.opp.pose_st = pose
            out = self.rush_choice(g, 155)
            self.assertIn(68, out)  # raw left + HP
            self.assertNotIn(516, out)
        self.assertNotIn(520, parry.load_neutral()["drive_rush"]["block"])
        self.assertNotIn("block_hk", parry.starter_cfg("mp"))

    def test_drc_grab_learning_distinguishes_escape_causes(self):
        for result in ("jump", "walk_miss", "far", "immune", "attack", "hit"):
            with self.subTest(result=result):
                g = self.start(1, "--demo")
                g.cfg.tune.drc_grab = 100
                self.assertIn(516, self.rush_choice(g, 145))
                g.opp.pos.x.v = 125 * 65536
                for f in range(6):
                    g.me.mActionId = 994 if result == "hit" and f == 5 else 993
                    g.me.mp.frame.v = f * 65536
                    g.opp.guard_time = max(0, 3 - f)
                    if f >= 3:
                        g.opp.mActionId = {"jump": 36, "walk_miss": 13, "attack": 605}.get(result, 1)
                        g.opp.muteki_time = int(result == "immune")
                        if result == "walk_miss":
                            g.opp.pos.x.v += 3 * 65536
                    g.step()
                b = g.saved.offense["22"].drc["140"]
                self.assertEqual(b[result], 1)
                self.assertEqual(b.far, int(result == "far"))
                self.assertIn("投起手距离 125", parry.describe_combo(g.combo_log.strip()))

    def wake_up(self, opp_action, opp_frame, *, super_gauge=10000, dist=90, margin=30, air=False, rate=100, late=None,
                vital=10500, knocked_down=1):
        """Player 1 wakes up while the opponent does opp_action (on opp_frame when I can first act). Returns my attack buttons per frame."""
        tune = {**parry.load_tuning(), "rev_wake": rate, "rev_press": 0, "parry_normal": 0, "parry_special": 0, "blue": 0, "blue_low": 0,
                "attack_near": 0, "attack_far": 0, "drive_rush": 0, "tech": 0}
        g = self.start(1, tune=tune)
        g.team.mSuperGauge, g.opp.pos.x.v = super_gauge, dist * 65536
        out = []
        g.me.mActionId = 330                                         # knocked down
        g.opp.vital_new = vital
        for _ in range(knocked_down):
            g.step()
        for t in range(-29, 25):                                     # t = 0: the first frame I can act on
            g.me.mActionId = 341 if t < 0 else 1
            g.me.mp.frame.v = (t + 30 if t < 0 else t) * 65536
            g.me.mp.margin_start_frame.v = 30 * 65536
            f = t + opp_frame if late is None else t - late
            attacking = 0 <= f < margin
            g.opp.mActionId = opp_action if attacking else 6
            g.opp.mp.frame.v = max(f, 0) * 65536
            g.opp.mp.margin_start_frame.v = (margin if attacking else 1) * 65536
            g.opp.pose_st = 2 if air and attacking else 0
            out.append((t + 1, g.step()))                            # what the game reads on the next frame
        return [(t, b & 1008) for t, b in out if b & 1008], out

    def test_wake_up_super_only_against_a_real_attack(self):
        hits, out = self.wake_up(603, 6)
        self.assertEqual(hits[0], (0, 64))                           # super on the first possible frame
        self.assertEqual([b for t, b in out if -6 <= t < 0], [2, 10, 8, 2, 10, 8])     # 236236, raw: 8 = screen right
        for name, args in {"no attack": dict(opp_action=6, opp_frame=0), "jump-in": dict(opp_action=652, opp_frame=6, air=True),
                           "too far": dict(opp_action=603, opp_frame=6, dist=230), "already recovering": dict(opp_action=603, opp_frame=22),
                           "their super": dict(opp_action=1203, opp_frame=6), "drive impact": dict(opp_action=855, opp_frame=2, super_gauge=0),
                           "0 %": dict(opp_action=603, opp_frame=6, rate=0)}.items():
            with self.subTest(name):
                hits, _ = self.wake_up(**args)
                self.assertFalse([h for h in hits if h[0] <= 14 and name not in ("0 %", "drive impact")], hits)

    def test_delayed_attack_is_still_punished(self):
        hits, _ = self.wake_up(603, 0, late=2)
        self.assertEqual(hits[0][1], 64)
        self.assertTrue(2 < hits[0][0] <= 6, hits)

    def test_reversal_kill_and_charge(self):
        for hp, bars, duration, button in [(2500, 3, 1, 64), (2500, 2, 50, 256), (2500, 2, 1, 64), (2000, 3, 50, 64)]:
            with self.subTest(hp=hp, bars=bars, duration=duration):
                hits, out = self.wake_up(603, 5, vital=hp, super_gauge=10000 * bars, knocked_down=duration)
                self.assertEqual(hits[0], (0, button))
                if bars == 3:
                    self.assertEqual(dict(out)[-4], 4 if hp > 2000 else 8)

    def test_invalid_config_fails_before_input(self):
        with self.assertRaisesRegex(LuaError, "parry_cfg.player"):
            self.start(1, player=0)


class PadProtocol(unittest.TestCase):
    def test_line_from_the_game(self):
        import pad_send
        self.assertEqual(pad_send.parse(b"00000012 0040 1 00000012\n"), (12, 40))
        self.assertEqual(pad_send.parse(b"00000012 0040 0 00000012\n"), (12, 0))      # not allowed: release
        for bad in (b"", b"00000012 0040 1", b"00000013 0040 1 00000012\n"):
            self.assertIsNone(pad_send.parse(bad))
