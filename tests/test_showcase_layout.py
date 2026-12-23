"""The layout check against a model of the editor that writes and loads the layouts of the original game."""
import copy
import json
import math
import random
import struct

import pytest

from feature_kit import schema
from idoly_local.showcase_layout import EMPTY, check_goods, check_layout, read, write

MOST = 12  # Pieces in a small case.
TOYS = {name: {"putTypes": sides} for name, sides in (
    ("letter", [1, 2]), ("badge", [1, 2]), ("stand", [1]), ("card", [1]), ("base", [1]), ("banner", [2]))}
OWNED = {"letter": 10, "badge": 3, "stand": 2, "card": 1, "base": 5, "banner": 4}
BASES = ("base", "stand")  # Goods with places for others on top. The masters do not say which; only the models do.


def single(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


class LoadError(Exception):
    """The game throws while it loads, and the case never opens."""


class Editor:
    """ShowcaseToyManager of the 6.1.1 client, as far as layouts go."""

    def __init__(self):
        self.pieces, self.following = {}, 1  # number: [toy, face, x, y, rotation, parent]

    def add(self, toy, face, x, y, rotation, number=0):  # AddToyAsync 0x4437628
        if toy not in TOYS or len(self.pieces) >= MOST:
            return None
        if number <= 0:
            number = self.following
        self.following = max(self.following, number + 1)
        if number in self.pieces:
            raise LoadError("Dictionary.Add")
        self.pieces[number] = [toy, face, x, y, rotation, 0]
        return number

    def remove(self, number):  # RemoveToy 0x443602c takes what stands on the piece along.
        for child in [key for key, piece in self.pieces.items() if piece[5] == number]:
            self.remove(child)
        del self.pieces[number]

    def under(self, number):
        found = set()
        while number:
            found.add(number)
            number = self.pieces[number][5]
        return found

    def attach(self, number, parent):  # Only on goods with a place, and never on what it carries itself.
        if (self.pieces[parent][0] in BASES and self.pieces[parent][1] == self.pieces[number][1]
                and number not in self.under(parent)):
            self.pieces[number][5] = parent

    def layout(self):  # GetLayout 0x44365a0: side by side, each piece followed by what stands on it.
        numbers, counts, rows = {}, {}, []

        def visit(parent, face):
            for number, (toy, side, x, y, rotation, under) in self.pieces.items():
                if under == parent and side == face:
                    counts[toy] = counts.get(toy, 0) + 1
                    rows.append([number, numbers.setdefault(toy, len(numbers) + 1), x, y, rotation, under, face])
                    visit(number, face)

        for face in range(4):
            visit(0, face)
        return {"goods": [[number, toy, counts[toy]] for toy, number in numbers.items()], "pieces": rows}

    @classmethod
    def load(cls, layout):  # LoadLayoutAsync 0x4437e28 and SetToyArrangementAsync 0x4438f84
        editor, assets = cls(), {}
        for number, toy, _count in layout["goods"]:  # ToDictionary
            if number in assets:
                raise LoadError("ToDictionary")
            assets[number] = toy
        for face in dict.fromkeys(row[6] for row in layout["pieces"]):  # GroupBy
            here = {}
            for number, asset, x, y, rotation, parent, side in layout["pieces"]:
                if side != face or asset not in assets:
                    continue
                if not 0 <= face <= 3:
                    raise LoadError("GetFaceRoot")
                here[number] = editor.add(assets[asset], face, x, y, rotation, number)
                if here[number] is None:
                    raise LoadError("no such goods, or too many")
            for number, *_place, parent, side in layout["pieces"]:
                if side == face and number in here and parent in here:
                    editor.pieces[here[number]][5] = here[parent]
        return editor


def play(seed):
    """A player at work: puts, moves, piles up and stores goods."""
    dice, editor = random.Random(seed), Editor()
    for _step in range(dice.randrange(1, 60)):
        numbers = list(editor.pieces)
        action = dice.random()
        if action < 0.6 or not numbers:
            toy = dice.choice(list(TOYS))
            if sum(piece[0] == toy for piece in editor.pieces.values()) < OWNED[toy]:
                face = 0 if 1 in TOYS[toy]["putTypes"] and (2 not in TOYS[toy]["putTypes"] or dice.random() < 0.5) \
                    else dice.randrange(1, 4)
                editor.add(toy, face, single(dice.uniform(-40, 40)), single(dice.uniform(-40, 40)),
                           single(dice.uniform(0, 360)))
        elif action < 0.7:
            editor.pieces[dice.choice(numbers)][2:5] = [single(dice.uniform(-40, 40)) for _axis in "xy"] + [single(
                dice.uniform(-0.005, 359.994))]
        elif action < 0.9:
            editor.attach(dice.choice(numbers), dice.choice(numbers))
        else:
            editor.remove(dice.choice(numbers))
    return editor


def accepted(layout, owned=OWNED):
    try:
        check_layout(layout)
        check_goods(layout, TOYS, owned, MOST)
    except ValueError:
        return False
    return True


def placed(layout):
    """What stands where, without the numbers that the editor chose."""
    toys = {number: toy for number, toy, _count in layout["goods"]}
    pieces = {row[0]: (toys[row[1]], *row[2:5], row[6]) for row in layout["pieces"]}
    return sorted((*pieces[row[0]], *pieces.get(row[5], ())) for row in layout["pieces"])


def carried(layout):
    """Through the request, the database and the reply, as the case travels."""
    kind = schema().request_type("/api.Showcase/Save").DESCRIPTOR.fields_by_name["layoutInfo"].message_type
    message = schema().request_type("/api.Showcase/Save")().layoutInfo
    assert message.DESCRIPTOR is kind
    write(layout, message)
    message = type(message).FromString(message.SerializeToString())
    plain = json.loads(json.dumps(read(message), allow_nan=False))
    write(plain, again := type(message)())
    assert again == message and again.SerializeToString() == message.SerializeToString()
    return plain


def test_everything_that_a_player_can_build_is_saved_and_comes_back_exactly():
    filled = 0
    for seed in range(1500):
        layout = play(seed).layout()
        assert accepted(layout), (seed, layout)
        assert carried(layout) == layout
        # A stored case opens, and saving it again without a change is accepted as well.
        again = Editor.load(layout).layout()
        assert placed(again) == placed(layout) and accepted(again)
        filled += len(layout["pieces"]) == MOST
    assert filled > 20  # Full cases were among them.


def spoil(dice, layout):
    """Break one or two things as a damaged or made-up request would."""
    layout = copy.deepcopy(layout)
    for _time in range(dice.randrange(1, 3)):
        goods, pieces = layout["goods"], layout["pieces"]
        bad = dice.choice((0, -1, 1, 2, 3, 4, 7, 99, 1 << 30, (1 << 31) - 1, -(1 << 31)))
        match dice.randrange(9):
            case 0 if goods:
                dice.choice(goods)[0] = bad
            case 1 if goods:
                dice.choice(goods)[1] = dice.choice([*TOYS, "", "gone"])
            case 2 if goods:
                dice.choice(goods)[2] = bad
            case 3 if pieces:
                dice.choice(pieces)[dice.choice((0, 1, 5, 6))] = bad
            case 4 if pieces:
                dice.choice(pieces)[dice.randrange(2, 5)] = dice.choice(
                    (math.nan, math.inf, -math.inf, 3e38, -3e38, 1e-45, -0.0))
            case 5 if pieces:
                pieces.append(copy.copy(dice.choice(pieces)))
            case 6 if pieces:
                del pieces[dice.randrange(len(pieces))]
            case 7 if goods:
                goods.append(copy.copy(dice.choice(goods)))
            case 8 if pieces:
                dice.choice(pieces)[5] = dice.choice(pieces)[0]
    return layout


def sound(layout):
    """Whether the game opens this case as it was saved, judged by the model alone."""
    try:
        editor = Editor.load(layout)
        toys = {number: toy for number, toy, _count in layout["goods"]}
        if (len(editor.pieces) != len(layout["pieces"]) or min([row[0] for row in layout["goods"]], default=1) < 1
                or editor.following > (1 << 30)):
            return False
        for number in editor.pieces:  # A pile that stands on itself has no floor.
            seen = set()
            while number:
                if number in seen:
                    return False
                seen.add(number)
                number = editor.pieces[number][5]
        here = {row[0]: (toys[row[1]], *row[2:]) for row in layout["pieces"]}
        there = {number: (piece[0], *piece[2:], piece[1]) for number, piece in editor.pieces.items()}
        counts = {number: sum(row[1] == number for row in layout["pieces"]) for number in toys}
        return (here == there and [row[2] for row in layout["goods"]] == [counts[row[0]] for row in layout["goods"]]
                and 0 not in counts.values()
                and all(math.isfinite(value) and abs(value) <= 10_000 for row in layout["pieces"] for value in row[2:5])
                and all(abs(row[4]) <= 360 for row in layout["pieces"])
                and len(set(toys.values())) == len(toys)
                and all(OWNED[toy] >= counts[number] for number, toy in toys.items())
                and all((1 if row[6] == 0 else 2) in TOYS[toys[row[1]]]["putTypes"] for row in layout["pieces"]))
    except LoadError:
        return False


def test_a_broken_layout_is_refused_exactly_when_the_game_could_not_open_it():
    dice, both = random.Random(5), {True: 0, False: 0}
    for number in range(12_000):
        layout = spoil(dice, play(number % 400).layout())
        verdict = accepted(layout)
        assert verdict == sound(layout), layout
        both[verdict] += 1
        if verdict:  # It can be opened, saved again and opened again.
            again = Editor.load(layout).layout()
            assert accepted(again) and placed(again) == placed(layout)
    assert min(both.values()) > 500  # Some changes are harmless, for example a moved piece.


def one(**changes):
    row = {"number": 1, "goods": 1, "x": 0.0, "y": 0.0, "rotation": 0.0, "parent": 0, "face": 0, **changes}
    return {"goods": [[1, "letter", 1]], "pieces": [list(row.values())]}


@pytest.mark.parametrize("layout", [
    None, [], {}, {"goods": []}, {"goods": [], "pieces": [], "frame": "x"}, {"goods": {}, "pieces": []},
    {"goods": [[1, "letter"]], "pieces": []}, {"goods": [[1, "letter", 1, 1]], "pieces": []},
    {"goods": [(1, "letter", 1)], "pieces": []}, {"goods": [["1", "letter", 1]], "pieces": []},
    {"goods": [[True, "letter", 1]], "pieces": []}, {"goods": [[1, "letter", 1]], "pieces": []},
    {"goods": [[1, "letter", 0]], "pieces": []}, {"goods": [], "pieces": one()["pieces"]},
    one(x=0), one(x="0"), one(x=None), one(x=math.nan), one(y=math.inf), one(rotation=361.0), one(x=10_000.5),
    one(number=0), one(number=-1), one(number=1 << 30), one(goods=2), one(face=4), one(face=-1), one(parent=1),
    one(parent=2), one(parent=-1), one(face=True), one(number=1.0),
])
def test_a_saved_layout_of_another_form_is_refused(layout):
    with pytest.raises(ValueError):
        check_layout(layout)


def test_piles_may_be_high_but_need_a_floor():
    goods = [[1, "letter", 400]]
    pile = [[number, 1, 0.0, 0.0, 0.0, number - 1, 0] for number in range(1, 401)]
    check_layout({"goods": goods, "pieces": pile})
    check_layout({"goods": goods, "pieces": pile[::-1]})  # In any order.
    ring = [[number, 1, 0.0, 0.0, 0.0, number % 400 + 1, 0] for number in range(1, 401)]
    with pytest.raises(ValueError, match="stands on itself"):
        check_layout({"goods": goods, "pieces": ring})
    pile[-1][6] = 1
    with pytest.raises(ValueError, match="stands on nothing"):  # The one below is on another side.
        check_layout({"goods": goods, "pieces": pile})


def test_the_account_and_the_frame_limit_a_layout():
    check_goods(EMPTY, TOYS, {}, 0)
    layout = {"goods": [[7, "card", 1]], "pieces": [[3, 7, 0.0, 0.0, 0.0, 0, 0]]}
    check_layout(layout)
    check_goods(layout, TOYS, OWNED, 1)
    for toys, owned, most, reason in ((TOYS, OWNED, 0, "so many"), ({}, OWNED, 1, "unknown"), (TOYS, {}, 1, "owns"),
                                      ({"card": {"putTypes": [2]}}, OWNED, 1, "this side")):
        with pytest.raises(ValueError, match=reason):
            check_goods(layout, toys, owned, most)
    assert EMPTY == {"goods": [], "pieces": []}  # Shared, and nobody fills it.
