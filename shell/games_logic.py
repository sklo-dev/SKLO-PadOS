# SPDX-License-Identifier: GPL-2.0-or-later
"""047: small, serializable game engines, independent of Qt and the clock."""
from copy import deepcopy
import random

KINDS = ("merge", "mines", "cards", "snake")
LEVELS = ((8, 8, 10), (12, 12, 24), (12, 20, 40))
DIRECTIONS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
SNAKE_W, SNAKE_H = 16, 20
MAX_SCORE = 2**53 - 1
MAX_TILE = 2**40


def integer(v, lo, hi):
    return type(v) is int and lo <= v <= hi


def valid_list(values, maximum, lo, hi, unique=False):
    return (isinstance(values, list) and len(values) <= maximum
            and all(integer(v, lo, hi) for v in values)
            and (not unique or len(set(values)) == len(values)))


def empty_record():
    return {"merge": 0, "mines": [None, None, None], "cards": 0, "snake": 0}


def valid_records(value):
    return (isinstance(value, dict) and set(value) == set(KINDS)
            and all(integer(value[k], 0, MAX_SCORE) for k in ("merge", "cards", "snake"))
            and isinstance(value["mines"], list) and len(value["mines"]) == 3
            and all(v is None or integer(v, 0, MAX_SCORE) for v in value["mines"]))


class Merge:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.board = [0] * 16
        self.score = 0
        self.previous = None
        self.spawn()
        self.spawn()

    def spawn(self):
        empty = [i for i, v in enumerate(self.board) if not v]
        if empty:
            self.board[self.rng.choice(empty)] = 2 if self.rng.random() < .9 else 4

    @staticmethod
    def line(values):
        values = [v for v in values if v]
        out, points = [], 0
        i = 0
        while i < len(values):
            v = values[i]
            if i + 1 < len(values) and v == values[i+1] and v < MAX_TILE:
                v *= 2
                points += v
                i += 1
            out.append(v)
            i += 1
        return out + [0] * (4 - len(out)), points

    def move(self, direction):
        if direction not in DIRECTIONS:
            return False
        result, points = self.board[:], 0
        for n in range(4):
            indices = ([n*4+j for j in range(4)] if direction in ("left", "right")
                       else [j*4+n for j in range(4)])
            if direction in ("right", "down"):
                indices.reverse()
            values, earned = self.line([self.board[i] for i in indices])
            points += earned
            for i, v in zip(indices, values):
                result[i] = v
        if result == self.board:
            return False
        self.previous = {"board": self.board[:], "score": self.score}
        self.board = result
        self.score = min(MAX_SCORE, self.score + points)
        self.spawn()
        return True

    def undo(self):
        if self.previous is None:
            return False
        self.board, self.score = self.previous["board"], self.previous["score"]
        self.previous = None
        return True

    @property
    def ended(self):
        return (all(self.board) and all(
            self.board[i] != self.board[j] or self.board[i] == MAX_TILE
            for i in range(16)
            for j in (i+1, i+4)
            if j < 16 and (j == i+4 or i//4 == j//4)))

    def state(self):
        return {"board": self.board[:], "score": self.score, "previous": deepcopy(self.previous)}

    @classmethod
    def restore(cls, data):
        def valid(d):
            return (isinstance(d, dict) and valid_list(d.get("board"), 16, 0, MAX_TILE)
                    and len(d["board"]) == 16 and any(d["board"])
                    and all(v == 0 or (v >= 2 and not v & (v-1)) for v in d["board"])
                    and integer(d.get("score"), 0, MAX_SCORE))
        if not valid(data) or (data.get("previous") is not None and not valid(data["previous"])):
            raise ValueError("merge state")
        obj = cls()
        obj.board, obj.score = data["board"][:], data["score"]
        p = data.get("previous")
        obj.previous = None if p is None else {"board": p["board"][:], "score": p["score"]}
        return obj


class Mines:
    def __init__(self, level=0, rng=None):
        if not integer(level, 0, len(LEVELS)-1):
            raise ValueError("level")
        self.level, self.rng = level, rng or random.Random()
        self.width, self.height, self.count = LEVELS[level]
        self.mines = None
        self.opened, self.flags = set(), set()
        self.status, self.elapsed = "ready", 0

    @property
    def size(self):
        return self.width * self.height

    def neighbors(self, i):
        x, y = i % self.width, i // self.width
        return [r*self.width+c for r in range(max(0,y-1), min(self.height,y+2))
                for c in range(max(0,x-1), min(self.width,x+2))
                if r*self.width+c != i]

    def around(self, i):
        return sum(j in self.mines for j in self.neighbors(i)) if self.mines is not None else 0

    def flag(self, i):
        if not integer(i, 0, self.size-1) or i in self.opened or self.status not in ("ready", "playing"):
            return False
        if i in self.flags:
            self.flags.remove(i)
        elif len(self.flags) < self.count:
            self.flags.add(i)
        else:
            return False
        return True

    def reveal(self, i):
        if not integer(i, 0, self.size-1) or i in self.flags or self.status not in ("ready", "playing"):
            return False
        if self.mines is None:
            safe = {i, *self.neighbors(i)}
            self.mines = set(self.rng.sample([j for j in range(self.size) if j not in safe], self.count))
            self.status = "playing"
        todo = [i]
        if i in self.opened:
            adjacent = self.neighbors(i)
            if sum(j in self.flags for j in adjacent) != self.around(i):
                return False
            todo = [j for j in adjacent if j not in self.opened and j not in self.flags]
            if not todo:
                return False
        while todo:
            j = todo.pop()
            if j in self.opened or j in self.flags:
                continue
            if j in self.mines:
                self.status = "lost"
                return True
            self.opened.add(j)
            if not self.around(j):
                todo.extend(n for n in self.neighbors(j) if n not in self.opened and n not in self.flags)
        if len(self.opened) == self.size - self.count:
            self.status = "won"
        return True

    def cells(self):
        return [-2 if i in self.flags else -3 if self.status == "lost" and i in self.mines
                else self.around(i) if i in self.opened else -1 for i in range(self.size)]

    def state(self):
        return {"level": self.level, "mines": None if self.mines is None else sorted(self.mines),
                "opened": sorted(self.opened), "flags": sorted(self.flags),
                "status": self.status, "elapsed": self.elapsed}

    @classmethod
    def restore(cls, d):
        if not isinstance(d, dict) or not integer(d.get("level"), 0, 2):
            raise ValueError("mine level")
        obj = cls(d["level"])
        for k in ("opened", "flags"):
            if not valid_list(d.get(k), obj.size, 0, obj.size-1, True):
                raise ValueError("mine cells")
        if len(d["flags"]) > obj.count or set(d["opened"]) & set(d["flags"]):
            raise ValueError("mine flags")
        m = d.get("mines")
        status = d.get("status")
        if not integer(d.get("elapsed"), 0, MAX_SCORE):
            raise ValueError("mine time")
        if m is None:
            if status != "ready" or d["opened"] or d["elapsed"]:
                raise ValueError("mine ready")
        elif (not valid_list(m, obj.count, 0, obj.size-1, True) or len(m) != obj.count
              or set(m) & set(d["opened"]) or not d["opened"]
              or status not in ("playing", "won", "lost")
              or (status == "won") != (len(d["opened"]) == obj.size-obj.count)):
            raise ValueError("mine layout")
        obj.mines = None if m is None else set(m)
        obj.opened, obj.flags = set(d["opened"]), set(d["flags"])
        obj.status, obj.elapsed = status, d["elapsed"]
        return obj


def rank(card):
    return card % 13 + 1


def suit(card):
    return card // 13


def red(card):
    return suit(card) in (1, 2)


def follows(lower, upper):
    return rank(lower) == rank(upper)+1 and red(lower) != red(upper)


class Cards:
    """Klondike: index 0..6 tableau, 7 stock, 8 waste, 9..12 foundations."""
    def __init__(self, draw=1, rng=None):
        if type(draw) is not int or draw not in (1, 3):
            raise ValueError("draw count")
        deck = list(range(52))
        (rng or random.Random()).shuffle(deck)
        self.draw_count = draw
        self.tableau = [[deck.pop() for _ in range(i+1)] for i in range(7)]
        self.hidden = list(range(7))
        self.stock, self.waste = deck, []
        self.homes = [[], [], [], []]
        self.previous = None
        self.counted = False

    @property
    def won(self):
        return sum(map(len, self.homes)) == 52

    @property
    def all_open(self):
        return not any(self.hidden) and not self.stock

    def snapshot(self):
        return {"draw": self.draw_count, "tableau": deepcopy(self.tableau), "hidden": self.hidden[:],
                "stock": self.stock[:], "waste": self.waste[:], "homes": deepcopy(self.homes),
                "counted": self.counted}

    def state(self):
        return dict(self.snapshot(), previous=deepcopy(self.previous))

    def deal(self):
        if self.won or not (self.stock or self.waste):
            return False
        self.previous = self.snapshot()
        if not self.stock:
            self.stock, self.waste = list(reversed(self.waste)), []
        else:
            for _ in range(min(self.draw_count, len(self.stock))):
                self.waste.append(self.stock.pop())
        return True

    def pile(self, index):
        if 0 <= index < 7:
            return self.tableau[index]
        if index == 8:
            return self.waste
        if 9 <= index < 13:
            return self.homes[index-9]
        return []

    def move(self, source, start, dest):
        if not all(integer(v, 0, 51) for v in (source, start, dest)) or source == dest:
            return False
        if source not in (*range(7), 8, 9, 10, 11, 12) or dest not in (*range(7), 9, 10, 11, 12):
            return False
        if self.won:
            return False
        a, b = self.pile(source), self.pile(dest)
        if not 0 <= start < len(a):
            return False
        if source < 7:
            if start < self.hidden[source]:
                return False
        elif start != len(a)-1:
            return False
        moving = a[start:]
        if any(not follows(x, y) for x, y in zip(moving, moving[1:])):
            return False
        if dest < 7:
            if b and not follows(b[-1], moving[0]):
                return False
            if not b and rank(moving[0]) != 13:
                return False
        elif (len(moving) != 1 or suit(moving[0]) != dest-9
              or rank(moving[0]) != len(b)+1):
            return False
        self.previous = self.snapshot()
        b.extend(moving)
        del a[start:]
        if source < 7 and a and len(a) == self.hidden[source]:
            self.hidden[source] -= 1
        return True

    def home(self, source, start):
        a = self.pile(source)
        if 0 <= start < len(a):
            return self.move(source, start, suit(a[start])+9)
        return False

    def finish(self):
        if not self.all_open or self.won:
            return False
        original = self.snapshot()
        changed = False
        for _ in range(52):
            if not (self.home(8, len(self.waste)-1) or
                    any(self.home(i, len(self.tableau[i])-1) for i in range(7))):
                break
            changed = True
        if changed:
            self.previous = original
        return changed

    def undo(self):
        if self.previous is None or self.won:
            return False
        self._apply(self.previous)
        self.previous = None
        return True

    def _apply(self, d):
        self.draw_count = d["draw"]
        self.tableau, self.hidden = deepcopy(d["tableau"]), d["hidden"][:]
        self.stock, self.waste = d["stock"][:], d["waste"][:]
        self.homes, self.counted = deepcopy(d["homes"]), d["counted"]

    @classmethod
    def restore(cls, data):
        def valid(d):
            if not isinstance(d, dict) or type(d.get("draw")) is not int or d["draw"] not in (1,3):
                return False
            if type(d.get("counted")) is not bool:
                return False
            for k, count in (("tableau",7),("homes",4)):
                if not isinstance(d.get(k),list) or len(d[k]) != count or not all(
                        valid_list(p,52,0,51,True) for p in d[k]):
                    return False
            if not valid_list(d.get("hidden"),7,0,6) or len(d["hidden"])!=7:
                return False
            if not all(valid_list(d.get(k),52,0,51,True) for k in ("stock","waste")):
                return False
            for p,h in zip(d["tableau"],d["hidden"]):
                if (h >= len(p) if p else h != 0) or any(not follows(a,b) for a,b in zip(p[h:],p[h+1:])):
                    return False
            if any(p != list(range(i*13,i*13+len(p))) for i,p in enumerate(d["homes"])):
                return False
            all_cards = d["stock"]+d["waste"]+sum(d["tableau"],[])+sum(d["homes"],[])
            return sorted(all_cards) == list(range(52)) and (not d["counted"] or sum(map(len,d["homes"]))==52)
        if not valid(data) or (data.get("previous") is not None and not valid(data["previous"])):
            raise ValueError("card state")
        obj = cls()
        obj._apply(data)
        obj.previous = deepcopy(data.get("previous"))
        return obj


class Snake:
    def __init__(self, speed=1, rng=None):
        if not integer(speed,0,2):
            raise ValueError("speed")
        self.rng = rng or random.Random()
        self.speed = speed
        self.body = [SNAKE_W*10+8, SNAKE_W*10+7, SNAKE_W*10+6]
        self.direction = "right"
        self.pending = []  # черга поворотів: швидкі натиски не губляться
        self.food = self.new_food()
        self.score = 0
        self.paused, self.ended = True, False

    def new_food(self):
        free = list(set(range(SNAKE_W*SNAKE_H))-set(self.body))
        return self.rng.choice(free) if free else None

    def turn(self, direction):
        if self.paused or self.ended or direction not in DIRECTIONS or len(self.pending) >= 2:
            return False
        last = self.pending[-1] if self.pending else self.direction
        a,b = DIRECTIONS[last], DIRECTIONS[direction]
        if (a[0]+b[0],a[1]+b[1]) == (0,0) or direction == last:
            return False
        self.pending.append(direction)
        return True

    def step(self):
        if self.paused or self.ended:
            return False
        if self.pending:
            self.direction = self.pending.pop(0)
        dx,dy = DIRECTIONS[self.direction]
        x,y = self.body[0]%SNAKE_W+dx, self.body[0]//SNAKE_W+dy
        head = y*SNAKE_W+x
        grow = head == self.food
        if not (0 <= x < SNAKE_W and 0 <= y < SNAKE_H) or head in (self.body if grow else self.body[:-1]):
            self.ended, self.paused = True, True
            return True
        self.body.insert(0,head)
        if grow:
            self.score += 1
            self.food = self.new_food()
            if self.food is None:
                self.ended, self.paused = True, True
        else:
            self.body.pop()
        return True

    def state(self):
        return {"speed":self.speed,"body":self.body[:],"direction":self.direction,
                "food":self.food,"score":self.score,"ended":self.ended}

    @classmethod
    def restore(cls,d):
        size = SNAKE_W*SNAKE_H
        if (not isinstance(d,dict) or not integer(d.get("speed"),0,2)
                or not valid_list(d.get("body"),size,0,size-1,True) or len(d["body"])<3
                or not integer(d.get("score"),0,size-3) or d["score"]!=len(d["body"])-3
                or d.get("direction") not in DIRECTIONS or type(d.get("ended")) is not bool):
            raise ValueError("snake state")
        if any(abs(a%SNAKE_W-b%SNAKE_W)+abs(a//SNAKE_W-b//SNAKE_W)!=1 for a,b in zip(d["body"],d["body"][1:])):
            raise ValueError("snake shape")
        food=d.get("food")
        if (food is None and (len(d["body"])!=size or not d["ended"])) or (
                food is not None and (not integer(food,0,size-1) or food in d["body"])):
            raise ValueError("snake food")
        obj=cls(d["speed"])
        obj.body,obj.direction,obj.food,obj.score,obj.ended=d["body"][:],d["direction"],food,d["score"],d["ended"]
        return obj


ENGINES = dict(zip(KINDS,(Merge,Mines,Cards,Snake)))
