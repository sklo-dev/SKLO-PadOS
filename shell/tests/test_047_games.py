# SPDX-License-Identifier: GPL-2.0-or-later
"""047: deterministic rules and private persistence, without Qt."""
import json
import os
from pathlib import Path
import random
import stat
import tempfile
import unittest
from unittest.mock import patch

from games_logic import Merge, Mines, Cards, Snake, LEVELS, SNAKE_W, empty_record
from games_store import GamesStore, MAX_BYTES


class FirstRandom:
    def choice(self, values):
        return values[0]

    def random(self):
        return .0


class MergeTests(unittest.TestCase):
    def test_merge_once_per_line_and_undo(self):
        g = Merge(FirstRandom())
        g.board = [2,2,2,2,4,4,8,0] + [0]*8
        before = g.state()
        self.assertTrue(g.move("left"))
        # Spawn in first available cell, never merge the new pair again.
        self.assertEqual(g.board[:8], [4,4,2,0,8,8,0,0])
        self.assertEqual(g.score, 16)
        self.assertTrue(g.undo())
        self.assertEqual(g.state(),before)
        self.assertFalse(g.undo())

    def test_all_directions_and_unchanged(self):
        for direction, positions in (("left",(0,1)),("right",(2,3)),
                                     ("up",(0,4)),("down",(8,12))):
            g=Merge(FirstRandom())
            g.board=[0]*16
            for i in positions:g.board[i]=2
            self.assertTrue(g.move(direction))
            self.assertEqual(g.score,4)
            self.assertEqual(g.board.count(4),1)
            self.assertEqual(g.board.count(2),1)
        g=Merge(FirstRandom());g.board=[2]+[0]*15
        self.assertFalse(g.move("left"));self.assertIsNone(g.previous)
        g.board=[1024,1024]+[0]*14
        self.assertTrue(g.move("left"));self.assertIn(2048,g.board)
        self.assertTrue(g.move("right"))
        g.board=[2,4,2,4,4,2,4,2]*2
        self.assertTrue(g.ended)
        self.assertFalse(g.move("down"))


class MinesTests(unittest.TestCase):
    def test_first_reveal_safe_at_all_levels_and_corners(self):
        for level,(w,h,count) in enumerate(LEVELS):
            for i in (0,w-1,(h-1)*w,w*h-1,w*h//2):
                g=Mines(level,random.Random(i+level))
                self.assertIsNone(g.mines)
                self.assertTrue(g.reveal(i))
                self.assertEqual(len(g.mines),count)
                self.assertFalse(g.mines & {i,*g.neighbors(i)})
                self.assertIn(i,g.opened)
                self.assertGreater(len(g.opened),1)
                self.assertIn(g.status,("playing","won"))
                self.assertEqual(Mines.restore(g.state()).state(),g.state())

    def fixture(self):
        g=Mines(0)
        g.mines={1,7,15,23,31,39,47,55,62,63}
        g.status="playing"
        self.assertTrue(g.reveal(0))
        self.assertEqual(g.around(0),1)
        return g

    def test_flags_and_chord(self):
        g=self.fixture()
        self.assertFalse(g.reveal(0))
        self.assertFalse(g.flag(0))
        self.assertTrue(g.flag(1))
        self.assertFalse(g.reveal(1))
        self.assertTrue(g.reveal(0))
        self.assertTrue({8,9} <= g.opened)
        self.assertNotEqual(g.status,"lost")
        self.assertTrue(g.flag(1))
        self.assertNotIn(1,g.flags)
        g=self.fixture()
        self.assertTrue(g.flag(8))
        self.assertTrue(g.reveal(0))
        self.assertEqual(g.status,"lost")
        self.assertFalse(g.reveal(2))

    def test_win_and_flag_before_generation(self):
        g=Mines(2,random.Random(1))
        self.assertTrue(g.flag(0))
        self.assertIsNone(g.mines)
        self.assertFalse(g.reveal(0))
        self.assertTrue(g.flag(0))
        g.reveal(0)
        for i in range(g.size):
            if i not in g.mines and i not in g.opened:g.reveal(i)
        self.assertEqual(g.status,"won")
        self.assertEqual(len(g.opened),g.size-g.count)


class CardsTests(unittest.TestCase):
    def test_deal_1_3_recycle_undo_and_conservation(self):
        for count in (1,3):
            g=Cards(count,random.Random(17))
            before=g.state()
            top=g.stock[-1]
            self.assertTrue(g.deal())
            self.assertEqual(len(g.waste),count)
            self.assertEqual(g.waste[0],top)
            self.assertTrue(g.undo())
            self.assertEqual(g.state(),before)
            while g.stock:g.deal()
            first=g.waste[0]
            self.assertEqual(len(g.waste),24)
            self.assertTrue(g.deal())
            self.assertEqual(g.stock[-1],first)
            self.assertEqual(g.waste,[])
            self.assertEqual(Cards.restore(g.state()).state(),g.state())

    def test_tableau_order_foundation_flip_and_undo(self):
        g=Cards()
        g.tableau=[[0,24,10],[12],[],[],[],[],[]]
        g.hidden=[1,0,0,0,0,0,0]
        self.assertFalse(g.move(0,0,2)) # hidden card
        self.assertFalse(g.move(0,1,2)) # queen cannot fill empty
        self.assertFalse(g.move(0,2,1)) # jack cannot land on king
        self.assertTrue(g.move(0,1,1))
        self.assertEqual(g.tableau[1],[12,24,10])
        self.assertEqual(g.hidden[0],0)
        self.assertFalse(g.move(0,0,10)) # wrong suit
        self.assertTrue(g.home(0,0))
        self.assertEqual(g.homes[0],[0])
        self.assertTrue(g.undo())
        self.assertEqual(g.tableau[0],[0])
        self.assertEqual(g.homes[0],[])
        self.assertFalse(g.undo())

    def test_automatic_finish_and_win(self):
        g=Cards()
        g.homes=[list(range(i*13,i*13+12)) for i in range(4)]
        g.tableau=[[12],[25],[38],[],[],[],[]]
        g.hidden=[0]*7
        g.stock=[];g.waste=[51]
        self.assertTrue(g.all_open)
        self.assertTrue(g.finish())
        self.assertTrue(g.won)
        self.assertFalse(g.finish())
        self.assertFalse(g.undo())
        self.assertEqual(Cards.restore(g.state()).state(),g.state())


class SnakeTests(unittest.TestCase):
    def test_pause_growth_reverse_and_turn_queue(self):
        g=Snake(1,random.Random(2))
        g.food=g.body[0]+1
        self.assertFalse(g.step())
        self.assertFalse(g.turn("up"))
        g.paused=False
        self.assertFalse(g.turn("left"))
        self.assertTrue(g.step())
        self.assertEqual(g.score,1)
        self.assertEqual(len(g.body),4)
        self.assertNotIn(g.food,g.body)
        self.assertTrue(g.turn("up"))
        # Черга поворотів: другий натиск чекає свого такту, а не губиться.
        self.assertFalse(g.turn("down"))
        self.assertFalse(g.turn("up"))
        self.assertTrue(g.turn("left"))
        self.assertFalse(g.turn("down"))  # черга обмежена двома
        head=g.body[0]
        self.assertTrue(g.step())
        self.assertEqual(g.body[0],head-SNAKE_W)
        self.assertTrue(g.step())
        self.assertEqual(g.body[0],head-SNAKE_W-1)
        restored=Snake.restore(g.state())
        self.assertTrue(restored.paused)
        self.assertEqual(restored.state(),g.state())

    def test_wall_self_collision_and_moving_tail(self):
        g=Snake()
        g.body=[15,14,13];g.food=22;g.paused=False
        self.assertTrue(g.step());self.assertTrue(g.ended)
        g=Snake()
        g.body=[17,18,34,33,32,16];g.food=22;g.direction="left";g.paused=False
        self.assertTrue(g.step());self.assertFalse(g.ended);self.assertEqual(g.body[0],16)
        g=Snake()
        g.body=[17,18,34,33,32,16,0];g.food=22;g.direction="left";g.paused=False
        self.assertTrue(g.step());self.assertTrue(g.ended)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store=GamesStore(self.home)
        self.file=self.home/".config/sklo-shell/games.json"
        self.records=empty_record()
        self.records["merge"]=42
        self.records["mines"]=[None,0,12]
        self.records["cards"]=3
        self.records["snake"]=5
        self.games={"merge":Merge(random.Random(2)),"mines":Mines(2,random.Random(1)),
                    "cards":Cards(3,random.Random(2)),"snake":Snake(2,random.Random(3))}
        self.games["mines"].reveal(0);self.games["cards"].deal()

    def test_roundtrip_private_atomic_write_and_failure(self):
        self.assertEqual(self.store.load(),(empty_record(),{}))
        self.store.save(self.records,self.games)
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(self.file.parent.stat().st_mode),0o700)
        records,games=self.store.load()
        self.assertEqual(records,self.records)
        self.assertEqual({k:v.state() for k,v in games.items()},
                         {k:v.state() for k,v in self.games.items()})
        before=self.file.read_bytes()
        with patch("builtin_programs.os.replace",side_effect=OSError("test")):
            with self.assertRaises(OSError):self.store.save(empty_record(),{})
        self.assertEqual(self.file.read_bytes(),before)
        self.assertEqual(list(self.file.parent.iterdir()),[self.file])

    def test_malformed_overlarge_and_bad_game(self):
        self.store.save(self.records,self.games)
        data=json.loads(self.file.read_bytes())
        data["games"]["snake"]["body"]=[0,0,0]
        self.file.write_text(json.dumps(data))
        records,games=self.store.load()
        self.assertEqual(records,self.records)
        self.assertNotIn("snake",games);self.assertIn("cards",games)
        self.assertTrue(self.store.warning)
        for raw in (b"{",b" "* (MAX_BYTES+1),b'{"version":1,"version":1}'):
            self.file.write_bytes(raw)
            self.assertEqual(self.store.load(),(empty_record(),{}))
            self.assertTrue(self.store.warning)

    def test_061b_read_error_blocks_write_until_successful_read(self):
        self.store.save(self.records,self.games)
        before=self.file.read_bytes()
        with patch("games_store.read_file",side_effect=OSError("test read")):
            self.assertEqual(self.store.load(),(empty_record(),{}))
        self.assertTrue(self.store.read_failed)
        with self.assertRaises(ValueError):self.store.save(empty_record(),{})
        self.assertEqual(self.file.read_bytes(),before)
        self.assertEqual(self.store.load()[0],self.records)
        self.assertFalse(self.store.read_failed)

    def test_061_3_oversized_file_blocks_write_on_every_open(self):
        self.store.save(self.records,self.games)
        before=b" "*MAX_BYTES+b"x"
        self.file.write_bytes(before)
        for store in (self.store,GamesStore(self.home)):
            self.assertEqual(store.load(),(empty_record(),{}))
            self.assertTrue(store.read_failed)
            self.assertIn("Запис заблоковано",store.warning)
            with self.assertRaises(ValueError):store.save(empty_record(),{})
            with self.assertRaises(ValueError):store.save_snapshot({"version":1,"records":empty_record(),"games":{}})
            self.assertEqual(self.file.read_bytes(),before)
        # Explicitly removing the unreadable file allows a new store.
        self.file.unlink()
        self.assertEqual(self.store.load(),(empty_record(),{}))
        self.assertFalse(self.store.read_failed)
        self.store.save(self.records,self.games)
        self.assertEqual(self.store.load()[0],self.records)

    def test_symlink_and_unsafe_file_not_overwritten(self):
        self.store.save(self.records,self.games)
        target=self.home/"target";target.write_text("unchanged");target.chmod(0o600)
        self.file.unlink();self.file.symlink_to(target)
        self.assertEqual(self.store.load(),(empty_record(),{}))
        with self.assertRaises((ValueError,OSError)):self.store.save(self.records,self.games)
        self.assertEqual(target.read_text(),"unchanged")
        self.file.unlink();os.link(target,self.file)
        self.assertEqual(self.store.load(),(empty_record(),{}))
        with self.assertRaises((ValueError,OSError)):self.store.save(self.records,self.games)


if __name__=="__main__":
    unittest.main()
