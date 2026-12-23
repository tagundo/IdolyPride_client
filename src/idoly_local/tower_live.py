"""VENUS Tower and the EX towers (item 3.1).

A tower lists its floors in pages of five up to the page of the current floor, as
two official accounts show. Only the current floor can be played, and never again
once it is cleared, as the help text says. A floor costs nothing and pays its
rewards, manager experience and VENUS points once. Autoplay is a series of
ordinary starts that ends with the first loss.

Local rules, because no source tells them:

- The strength of the NPC units, see ``live_opponents``. They win a tie.
- The idols that an EX tower favours count for both sides, as a live bonus does.
- The ranking shows only the player, as the first of one, with the unit of the
  highest floor that was cleared here. It pays nothing.
- A lost floor leaves no trace. The official server saved a row without a score.
"""
from __future__ import annotations

from itertools import takewhile
from typing import NamedTuple

from . import live_opponents, live_replays, main_live_rules
from .feature_context import Feature
from .main_live_rules import MainLive, _allowed, enabled, fail
from .rpc import RpcCode, RpcFailure

MODES = frozenset({"isAuto"})
DOCUMENT = "tower"
_TOWER, _EX_TOWER = 4, 5  # AreaType
_TUTORIAL = 9
_ENTRANCE, _TOWER_LIST = 6, 20  # FunctionLock types: the tower itself, and the list of all towers.
_PAGE = 5
_RESTORED_RULES = ("QuestCharacterAdvantageId",)
_RANKING = "/api.Quest/ListTowerRanking"


class Tower(NamedTuple):
    """One tower and how far the account is in it."""

    area: dict
    unlocked: bool
    floors: tuple[str, ...]  # Every floor whose time has come.
    done: int  # How many of them are cleared without a gap.

    @property
    def listed(self) -> tuple[str, ...]:
        return self.floors[:(self.done // _PAGE + 1) * _PAGE]

    @property
    def current(self) -> str:
        """The floor to play next. A finished tower names its last one, which the client would do as well (0x5755190)."""
        return self.floors[min(self.done, len(self.floors) - 1)]

    @property
    def playable(self) -> str | None:
        return self.current if self.unlocked and self.done < len(self.floors) else None


def _cleared(snapshot) -> set[str]:
    return {row.questId for row in snapshot.quests if row.lastClearedTime}


def _tower(context, area, snapshot, now_ms, cleared) -> Tower:
    conditions, quests = context.conditions, context.catalog.ids("Quest", required=True)
    floors = tuple(takewhile(lambda floor: floor in cleared or _allowed(conditions, quests[floor], snapshot, now_ms),
                             area["questIds"]))
    if not floors:  # EX tower 005 is visible from floor 300 of the VENUS Tower on, and its floors only from 350 on.
        return Tower(area, False, tuple(area["questIds"][:_PAGE]), 0)
    done = next((number for number, floor in enumerate(floors) if floor not in cleared), len(floors))
    return Tower(area, _allowed(conditions, area, snapshot, now_ms), floors, done)


def _areas(context, *kinds) -> list[dict]:
    return [row for row in context.catalog.rows("Area") if row["type"] in kinds]


def _main(context, snapshot, now_ms) -> Tower:
    return _tower(context, _areas(context, _TOWER)[0], snapshot, now_ms, _cleared(snapshot))


def resolve(context, quest_id) -> MainLive | None:
    """Read one floor. None for every other quest, and while the towers are off."""
    quest = context.catalog.ids("Quest", required=True).get(quest_id)
    area = context.catalog.ids("Area", required=True).get(quest.get("areaId")) if quest is not None else None
    if area is None or area.get("type") not in (_TOWER, _EX_TOWER) or not enabled(context):
        return None
    return main_live_rules.read_once(context, quest, area, _RESTORED_RULES)


def admit(tx, live) -> tuple:
    """Refuse every floor but the current one of an open tower; a clear costs nothing."""
    tower = _tower(tx.context, live.area, tx.snapshot, tx.now_ms, _cleared(tx.snapshot))
    if not tower.unlocked or not tx.context.conditions.function_open(_ENTRANCE, tx.snapshot, tx.now_ms):
        fail("this tower is not open yet")
    if live.id != tower.playable:
        fail("only the current floor of a tower can be played")
    return ()


def settle_clear(tx, live, unit, result, cost=()) -> None:
    main_live_rules.settle_clear(tx, live, unit, result, cost)
    document = tx.load(DOCUMENT) or {"version": 1, "units": {}}
    run = live_replays.latest(tx, live.id)
    document["units"][live.area["id"]] = {"quest": live.id, "deck": run["deck"], "cards": run["cards"]}
    tx.store(DOCUMENT, document)


def _write(tower: Tower, info) -> None:
    """One tower as the official lists show it: no scores, but the opponent of every battle."""
    info.areaId, info.unlocked = tower.area["id"], tower.unlocked
    for number, floor in enumerate(tower.listed):
        row = info.quests.add(questId=floor, cleared=number < tower.done, isPlayable=floor == tower.playable)
        rival = live_opponents.rival(floor)
        if rival is not None:
            rival.write(row.opponentInfo)


def write_list(context, snapshot, now_ms, info) -> str:
    """Fill the VENUS Tower of ``Quest.ListTower`` or ``Quest.Top``; returns the current floor.

    As officially, the first floor is marked as playable before area 6 as well.
    The client keeps the button locked until then.
    """
    tower = _main(context, snapshot, now_ms)
    _write(tower, info)
    return tower.current


def write_menu(context, snapshot, now_ms, top) -> None:
    """The part of ``Quest.Top``. Once floor 300 is cleared, the game opens the list of all towers instead."""
    top.currentTowerQuestId = write_list(context, snapshot, now_ms, top.towerArea)
    top.isTowerTopUnlocked = context.conditions.function_open(_TOWER_LIST, snapshot, now_ms)


def write_all(context, snapshot, now_ms, reply) -> None:
    """The VENUS Tower and every visible EX tower of ``Quest.TowerTop``."""
    reply.towerArea.currentTowerQuestId = write_list(context, snapshot, now_ms, reply.towerArea.area)
    cleared = _cleared(snapshot)
    for area in sorted(_areas(context, _EX_TOWER), key=lambda row: (row.get("order", 0), row["id"])):
        if context.conditions.satisfied(area.get("viewConditionId") or "", snapshot, now_ms):
            tower, info = _tower(context, area, snapshot, now_ms, cleared), reply.subTowerAreas.add()
            _write(tower, info.area)
            info.currentTowerQuestId = tower.current


def check_units(document) -> None:
    """Raise ValueError for a document that ``settle_clear`` did not write."""
    units = document.get("units")
    if document.get("version") != 1 or type(units) is not dict:
        raise ValueError("unknown tower records")
    for row in units.values():
        live_replays.check_unit(row)
        if type(row.get("quest")) is not str:
            raise ValueError("unknown tower record")


class TowerLives(Feature):
    """The ranking and the current floor on Home. quest.py answers the lists and main_live.py the start."""

    documents = {DOCUMENT: check_units}

    @property
    def _open(self) -> bool:
        return enabled(self.context) and bool(_areas(self.context, _TOWER))

    @property
    def tutorials(self):
        """The tutorial needs only the list of the tower, which then always holds a floor (0x57f9d44)."""
        return frozenset((_TUTORIAL,)) if self._open else frozenset()

    @property
    def areas(self):
        return frozenset((_TOWER, _EX_TOWER)) if self._open else frozenset()

    def handle(self, path, plain, request_id):
        if path != _RANKING or not enabled(self.context):
            return None
        request, response = self.context.request(path, plain), self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        self._ranking(request.areaId, response)
        return response.SerializeToString()

    def fill_home(self, home, snapshot):
        if self._open and "currentTowerQuestId" in home.DESCRIPTOR.fields_by_name:
            home.currentTowerQuestId = _main(self.context, snapshot, self.context.now_ms()).current

    def _ranking(self, identity, response):
        area = next((row for row in _areas(self.context, _TOWER, _EX_TOWER) if row["id"] == identity), None)
        if area is None:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Local tower ranking needs a known tower")
        snapshot = self.context.read()
        tower = _tower(self.context, area, snapshot, self.context.now_ms(), _cleared(snapshot))
        response.totalQuestNum = len(tower.floors)
        if not tower.done:
            return
        response.selfQuestId = tower.floors[tower.done - 1]
        unit = (self.context.document(DOCUMENT) or {"units": {}})["units"].get(identity)
        if unit is not None and unit["quest"] == response.selfQuestId:
            response.selfHighestRank = 1
            row = response.ranks.add(rank=1, questId=unit["quest"], userName=snapshot.user.name, deckName=unit["deck"],
                                     emblemId=snapshot.user.emblemId, userId=snapshot.userPublic.publicUserId)
            live_replays.write_cards(unit, row.cards)
