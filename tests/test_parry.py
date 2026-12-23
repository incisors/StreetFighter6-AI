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

    def test_network_blocks_either_slot(self):
        for player in (1, 2):
            g = self.start(player, "--keep-dist", "120")
            g.step()
            self.assertEqual(g.step(), g.input.raw | 8)
            for mine, other in ((True, False), (False, True), (True, True)):
                with self.subTest(player=player, mine=mine, other=other):
                    g.input.network, g.opp_input.network = mine, other
                    self.assertIsNone(g.step())
            g.input.network, g.opp_input.network = False, False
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

    def test_invalid_config_fails_before_input(self):
        with self.assertRaisesRegex(LuaError, "parry_cfg.player"):
            self.start(1, player=0)
