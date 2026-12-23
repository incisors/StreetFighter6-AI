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


@unittest.skipUnless(LuaRuntime, "install lupa to exercise the Lua hooks")
class PlayerHooks(unittest.TestCase):
    def start(self, slot, *args, **override):
        lua = LuaRuntime()
        g = lua.globals()
        cfg = parry.build_config(parry.parse_args(["--player", str(slot), *args]))
        cfg.update(override)
        g.cfg = lua.table_from(cfg, recursive=True)
        lua.execute(Path(__file__).with_name("mock_battle.lua").read_text(encoding="utf-8"))
        g.mod = lua.execute((ROOT / "lua/dev/parry.lua").read_text(encoding="utf-8"))
        for _ in range(15):
            g.mod.on_frame()
        return g

    def test_cross_up_and_timeout(self):
        for player in (1, 2):
            g = self.start(player, "--keep-dist", "120", demo_hold=10, demo_loop=[64])
            self.assertIsNone(g.step())
            self.assertEqual(g.step(), g.input.raw | 8)
            g.input.InputSide = 1
            self.assertEqual(g.step(), g.input.raw | 4)
            g.now += 4
            self.assertIsNone(g.step())

    def test_input_without_network_api(self):
        for player in (1, 2):
            with self.subTest(player=player):
                g = self.start(player, "--keep-dist", "120")
                g.step()
                for _ in range(4):
                    self.assertEqual(g.step(), g.input.raw | 8)

    def test_defend_against_opponent(self):
        for player in (1, 2):
            g = self.start(player, "--no-neutral", "--parry", "0", "--blue-rate", "0")
            g.step()
            g.opp.mActionId = 605
            self.assertEqual(g.step(), g.input.raw | 4 | 2)

    def test_combo_overrides_only_my_buttons(self):
        for player in (1, 2):
            g = self.start(player, "--demo")
            for _ in range(90):
                self.assertIsNone(g.step())
            self.assertEqual(g.step(), 2048 | 32)

    def wake_up(self, opp_action, opp_frame, *, super_gauge=10000, dist=90, margin=30, air=False, rate=100, late=None):
        """Player 1 wakes up while the opponent does opp_action (on opp_frame when I can first act). Returns my attack buttons per frame."""
        tune = {**parry.load_tuning(), "rev_wake": rate, "rev_press": 0, "parry_normal": 0, "parry_special": 0, "blue": 0, "blue_low": 0,
                "attack_near": 0, "attack_far": 0, "drive_rush": 0, "tech": 0}
        g = self.start(1, tune=tune)
        g.input.raw = 0
        g.team.mSuperGauge, g.opp.pos.x.v = super_gauge, dist * 65536
        out = []
        g.me.mActionId = 330                                         # knocked down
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
            out.append((t + 1, g.step() or 0))                       # the input written now counts on the next frame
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

    def test_invalid_config_fails_before_input(self):
        with self.assertRaisesRegex(LuaError, "parry_cfg.player"):
            self.start(1, player=0)
