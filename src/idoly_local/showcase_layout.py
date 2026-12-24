"""How the goods stand in a case: checks a layout and keeps it as plain JSON.

A layout has two lists. ``goods`` holds ``[number, toy, count]``, each kind of
goods once, and ``pieces`` holds ``[number, goods, x, y, rotation, parent, face]``,
one row for each piece that stands somewhere. ``goods`` is the number of its
kind and ``parent`` the piece that it stands on, or 0.

The editor of the 6.1.1 client writes exactly this (0x44365a0, 0x4436784) and
trusts it when it loads a case (0x4437e28, 0x4438f84): a number that comes
twice, goods that no master knows or a piece above the limit end the loading,
and the case could never be opened again. So nothing is saved that would do so.
``check_layout`` needs no master and also reads the layouts of an account
archive; ``check_goods`` compares one with the masters and with what is owned.
"""
from __future__ import annotations

from math import isfinite

# ShowcaseFaceType: the floor, and the walls at the back, left and right (0x44344b0).
FLOOR, _FACES = 0, range(4)
_ON_FLOOR, _ON_WALL = 1, 2  # ShowcaseToyPutType
# The editor counts on from the highest number, so it must stay far from the end of an int32.
_NUMBERS = range(1, 1 << 30)
_FARTHEST = 10_000.0  # Far outside of every case; the editor itself keeps the goods inside.
_TURN = 360.0
EMPTY = {"goods": [], "pieces": []}


def _refuse(reason):
    raise ValueError(reason)


def read(message) -> dict:
    """The plain form of an api.ShowcaseLayoutInfo, still unchecked."""
    return {
        "goods": [[row.uniqueNumber, row.showcaseToyId, row.count] for row in message.showcaseToyAssetInfos],
        "pieces": [[row.uniqueNumber, row.toyAssetInfoUniqueNumber, row.positionX, row.positionY, row.rotation,
                    row.parentUniqueNumber, row.showcaseFaceNumber] for row in message.showcaseToyArrangementInfos],
    }


def write(layout, message) -> None:
    """Fill an api.ShowcaseLayoutInfo. The game needs the message for an empty case too (0x443b7b4)."""
    message.SetInParent()
    for number, toy, count in layout["goods"]:
        message.showcaseToyAssetInfos.add(uniqueNumber=number, showcaseToyId=toy, count=count)
    for number, goods, x, y, rotation, parent, face in layout["pieces"]:
        message.showcaseToyArrangementInfos.add(
            uniqueNumber=number, toyAssetInfoUniqueNumber=goods, positionX=x, positionY=y, rotation=rotation,
            parentUniqueNumber=parent, showcaseFaceNumber=face)


def check_layout(layout) -> None:
    """Raise ValueError unless the editor of the game can load this layout."""
    if (type(layout) is not dict or set(layout) != {"goods", "pieces"}
            or any(type(rows) is not list for rows in layout.values())):
        _refuse("a layout has goods and pieces")
    left, kinds = {}, set()
    for row in layout["goods"]:
        if type(row) is not list or [type(value) for value in row] != [int, str, int]:
            _refuse("goods need a number, an identity and a count")
        number, toy, count = row
        if number not in _NUMBERS or not toy or count < 1:
            _refuse("invalid goods")
        if number in left or toy in kinds:
            _refuse("goods are listed twice")
        left[number] = count
        kinds.add(toy)
    faces, parents = {}, {}
    for row in layout["pieces"]:
        if type(row) is not list or [type(value) for value in row] != [int, int, float, float, float, int, int]:
            _refuse("a piece needs its numbers and its place")
        number, goods, x, y, rotation, parent, face = row
        if number not in _NUMBERS or number in faces:
            _refuse("pieces need different numbers")
        if goods not in left:
            _refuse("a piece belongs to no goods")
        if face not in _FACES:
            _refuse("the case has no such side")
        if (not all(map(isfinite, (x, y, rotation))) or max(abs(x), abs(y)) > _FARTHEST or abs(rotation) > _TURN):
            _refuse("a piece stands nowhere")
        left[goods] -= 1
        faces[number], parents[number] = face, parent
    if any(left.values()):
        _refuse("the counts of the goods do not match their pieces")
    _check_parents(faces, parents)


def _check_parents(faces, parents):
    """A piece stands on another one of the same side, and no pile stands on itself."""
    if any(parent and faces.get(parent) != faces[number] for number, parent in parents.items()):
        _refuse("a piece stands on nothing")
    grounded = {0}
    for number in parents:
        pile = []
        while number not in grounded:
            pile.append(number)
            if len(pile) > len(parents):
                _refuse("a pile of goods stands on itself")
            number = parents[number]
        grounded.update(pile)


def check_goods(layout, toys, owned, most) -> None:
    """Raise ValueError when a checked layout does not fit the masters or the account.

    ``toys`` are the ShowcaseToy rows by identity, ``owned`` the owned number of
    each and ``most`` the limit of the frame. The same piece may stand in several
    cases, as in the original game: its editor counts only the open case (0x44363b8).
    """
    if len(layout["pieces"]) > most:
        _refuse("the frame does not hold so many pieces")
    goods = {}
    for number, toy, count in layout["goods"]:
        if toy not in toys:
            _refuse("unknown goods")
        if count > owned.get(toy, 0):
            _refuse("more goods than the account owns")
        goods[number] = toys[toy]["putTypes"]
    for _number, number, _x, _y, _rotation, _parent, face in layout["pieces"]:
        if (_ON_FLOOR if face == FLOOR else _ON_WALL) not in goods[number]:
            _refuse("these goods do not go on this side")
