"""Manager training, lessons 01 to 15 (item 3.1): a lent unit has to reach a clear score.

The masters state everything but the calculation: the lent cards with their level,
stars, skills and fans, the fixed lanes, the stock of accessories and photos, the
outfits, the order and the rewards. Nothing of the own inventory takes part. A
first clear pays the reward of the lesson; a lesson brings no fans, experience or
song mastery, and does not count as a live for missions.

The document ``exercise`` keeps the last saved unit of each lesson. Whether one is
cleared or was tried shows its row in ``User.Get``, as in the original game: the
client offers the second hint of a lesson once such a row exists, also one without
a clear (ExerciseInfo.HasTried, 0x484a81c), so a lost lesson leaves a bare row.
"""
from __future__ import annotations

import base64
from collections import Counter
from dataclasses import dataclass
from functools import cached_property

from google.protobuf import message_factory

from . import live_prepare, main_live_rules
from .conditions import jst_day
from .feature_context import Feature
from .grants import write_results
from .live_engine import RULESET
from .rpc import RpcCode, RpcFailure
from .runtime_facts import Text

# Local rules.
#
# Lessons 16 to 24 stay locked: five of them are battles against units that no source
# holds, and the others open only after one of these.
#
# A second card of an idol shows the first other idol, in identity order, that has no card
# in the unit (``_looks``). What a reward brings above a limit is lost (``_clear``).
#
# Every served lesson has one seed, so the same unit always gets the same result, as in the
# original game according to solis-server. That game's seeds are unknown. With these ones
# the intended unit of every lesson clears, the losing units of 01 and 04 that solis-server
# names lose, and nearly every other unit gets the result that most seeds give it.
# tests/test_exercise.py plays the lessons. The seeds belong to the exact engine input and
# must be searched again when it changes.
SEEDS = {"exercise-basic-" + number: seed for number, seed in {
    "01": 84, "02": 49, "03": 122, "05": 7, "06": 1419, "07": 14, "04": 92, "09": 142, "10": 119, "11": 157, "12": 29,
    "13": 15, "14": 157, "08": 61, "15": 3}.items()}
# solis-server saw criticals in these lessons only while a skill raised their rate.
WITHOUT_NATURAL_CRITICALS = frozenset("exercise-basic-0" + str(number) for number in range(1, 8))
# The page opened by the banner of the list. The text of the original page is lost.
_TITLE = Text("マネージャー研修について", "매니저 연수 안내", "About manager training")
_GUIDE = Text(
    ("貸し出されたアイドル・アクセサリ・フォトを編成し、目標スコアに達すると研修クリアです。所持しているアイドルは使いません。",
     "報酬は初回クリア時に一度だけ受け取れます。クリア後も何度でも挑戦できます。",
     "同じ編成の結果はいつも同じです。スコアが足りないときは編成を変えてください。一度失敗すると、より詳しいヒントが見られる研修もあります。",
     "このローカルサーバーで遊べるのは#15までです。#16以降は対戦相手の記録が残っていないため、#15をクリアしても解放されません。"),
    ("빌려 주는 아이돌·액세서리·포토를 편성해 목표 스코어에 도달하면 연수를 클리어합니다. 보유한 아이돌은 쓰지 않습니다.",
     "보상은 처음 클리어할 때 한 번만 받습니다. 클리어한 뒤에도 몇 번이든 다시 도전할 수 있습니다.",
     "같은 편성은 언제나 같은 결과를 냅니다. 스코어가 모자라면 편성을 바꿔 보세요. 한 번 실패하면 더 자세한 힌트가 나오는 연수도 있습니다.",
     "이 로컬 서버에서는 #15까지 할 수 있습니다. #16부터는 상대 유닛의 기록이 남아 있지 않아 #15를 클리어해도 열리지 않습니다."),
    ("Build a unit from the lent idols, accessories and photos. The lesson is cleared when it reaches the clear score."
     " Your own idols take no part.",
     "The reward is paid once, for the first clear. A cleared lesson can be played again at any time.",
     "The same unit always gets the same result, so change it when the score is too low. After a loss some lessons"
     " offer a second, more detailed hint.",
     "This local server has the lessons up to #15. From #16 on no record of the opponents is left, so they stay locked"
     " even after #15 is cleared."))

_DOCUMENT = "exercise"
_TOP, _SAVE, _ASSET, _START = ("/api.Exercise/" + name for name in ("Top", "SaveDeck", "ListAsset", "Start"))
_NOTICE = "/api.Notice/Get"
_AREA = "area-exercise"
_BANNER, _WEB_VIEW = "exercise-notice", 999  # LinkType
_LANES = range(1, 6)
_UNIT = 1  # The number of the unit in the snapshot that holds only lent things.
_PARAMETERS = ("vocal", "dance", "visual", "stamina", "mental", "technique")
_TEXTS = _CARD, _PART_1, _PART_2 = "cardId", "part1AccessoryId", "part2AccessoryId"
_PHOTOS = "photoAllInOneIds"


def _fail(detail, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local manager training: " + detail)


def check_units(document) -> None:
    """Raise ValueError for a document that ``_save`` did not write."""
    units = document.get("units")
    if document.get("version") != 1 or type(units) is not dict or any(type(rows) is not list for rows in units.values()):
        raise ValueError("unknown training units")
    for row in (row for rows in units.values() for row in rows):
        if (type(row) is not dict or type(row.get("position")) is not int
                or any(type(row.get(name)) is not str for name in _TEXTS) or type(row.get(_PHOTOS)) is not list
                or any(type(identity) is not str for identity in row[_PHOTOS])):
            raise ValueError("unknown training unit")


def _message(schema, name, **fields):
    return message_factory.GetMessageClass(schema.pool.FindMessageTypeByName(name))(**fields)


def _additions(row) -> Counter:
    return Counter({name: row.get("add" + name.capitalize(), 0) for name in _PARAMETERS})


@dataclass(frozen=True)
class Lesson:
    """One lesson as the masters describe it. ``cards``, ``accessories`` and ``photos`` count what it lends."""

    row: dict
    quest: dict
    user: dict
    fixed: dict[int, dict]
    cards: Counter
    accessories: Counter
    photos: Counter

    @property
    def id(self) -> str:
        return self.row["id"]


class Exercises(Feature):
    """For /api.Exercise/* and for /api.Notice/Get, which the page of the lessons asks on every opening."""

    documents = {_DOCUMENT: check_units}

    def _known(self) -> bool:
        """Whether the server data has the training. An older payload lacks it."""
        return self.context.catalog.available("Exercise") and _AREA in self.context.catalog.ids("Area")

    def handle(self, path, plain, request_id):
        if path not in (_TOP, _SAVE, _ASSET, _START, _NOTICE) or self.context.live_engine is None:
            return None
        if not self._known():
            _fail("the server data does not have the training")
        if path == _SAVE:  # It states the whole unit, so a repeated request changes nothing.
            return self.context.mutate(path, plain, self._save)
        if path == _START:
            return self.context.mutate(path, plain, self._start, request_id=request_id, ruleset=RULESET)
        request, response = self.context.request(path, plain), self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        {_TOP: self._top, _ASSET: self._assets, _NOTICE: self._notice}[path](request, response)
        return response.SerializeToString()

    def fill_home(self, home, snapshot):
        """The badge of the training. The live menu later finds it in the reply of Top by itself (0x5496394)."""
        if ("existsUnclearedExercise" not in home.DESCRIPTOR.fields_by_name or self.context.live_engine is None
                or not self._known()):
            return
        cleared, now_ms = {row.questId for row in snapshot.quests if row.lastClearedTime}, self.context.now_ms()
        home.existsUnclearedExercise = any(row["questId"] not in cleared and self._open(row, snapshot, now_ms)
                                           for row in self.context.catalog.rows("Exercise"))

    # Rules of the masters

    @cached_property
    def _stock(self) -> dict[tuple[str, str], Counter]:
        """What the groups of the lessons lend: identities with their amount, by kind and group."""
        rows = self.context.catalog.rows
        return {
            **{("Card", row["groupId"]): Counter(row["cardIds"]) for row in rows("ExerciseCardGroup", required=True)},
            **{("Accessory", row["groupId"]): Counter({entry["accessoryId"]: entry["amount"] for entry in row["accessories"]})
               for row in rows("ExerciseAccessoryGroup", required=True)},
            **{("Photo", row["groupId"]): Counter({entry["photoAllInOneId"]: entry["amount"] for entry in row["photos"]})
               for row in rows("ExercisePhotoGroup", required=True)}}

    def _lesson(self, identity) -> Lesson:
        ids = self.context.catalog.ids
        row = ids("Exercise", required=True).get(identity)
        if row is None:
            _fail("unknown lesson", RpcCode.INVALID_ARGUMENT)
        fixed = ids("ExerciseDeck", required=True)[row["exerciseDeckId"]]["positions"] if row["exerciseDeckId"] else ()
        return Lesson(row, ids("Quest", required=True)[row["questId"]], ids("ExerciseUser", required=True)[row["exerciseUserId"]],
                      {entry["position"]: entry for entry in fixed},
                      *(self._stock.get((kind, row[f"exercise{kind}GroupId"]), Counter()) for kind in ("Card", "Accessory", "Photo")))

    def _open(self, row, snapshot, now_ms) -> bool:
        """A lesson opens after its predecessor, and all of them after the third main area."""
        area = self.context.catalog.ids("Area", required=True)[_AREA]
        return row["id"] in SEEDS and all(self.context.conditions.satisfied(condition, snapshot, now_ms) for condition in (
            area["viewConditionId"], area["unlockConditionId"], row["unlockConditionId"]))

    def _opened(self, identity, snapshot, now_ms) -> Lesson:
        lesson = self._lesson(identity)
        if not self._open(lesson.row, snapshot, now_ms):
            _fail("this lesson is not open")
        return lesson

    # Units

    def _card(self, lesson, identity):
        """A lent card. Its stars and level say how many photos it takes; its skills come from ``Lent``."""
        cards, user = self.context.cards, lesson.user
        card = _message(self.context.schema, "transaction.UserCard", cardId=identity,
                        totalExp=cards.levels[user["cardLevel"]], rarityTotalExp=cards.rarities[user["cardRarity"]])
        cards.apply(card, 0)
        return card

    def _check(self, lesson, rows) -> list[dict]:
        """The free lanes of a unit, which may have gaps, in order. Refuses what the lesson does not lend."""
        lanes = [row["position"] for row in rows]
        if len(set(lanes)) != len(lanes) or not set(_LANES) - lesson.fixed.keys() >= set(lanes):
            _fail("a lane is unknown, fixed or used twice", RpcCode.INVALID_ARGUMENT)
        for stock, used in ((lesson.cards, [row[_CARD] for row in rows]),
                            (lesson.accessories, [row[name] for row in rows for name in (_PART_1, _PART_2) if row[name]]),
                            (lesson.photos, [identity for row in rows for identity in row[_PHOTOS]])):
            if Counter(used) - stock:
                _fail("the lesson does not lend this unit", RpcCode.INVALID_ARGUMENT)
        accessories = self.context.catalog.ids("Accessory", required=True)
        for row in rows:
            if (any(row[name] and accessories[row[name]]["categoryType"] != category
                    for category, name in enumerate((_PART_1, _PART_2), 1))
                    or len(row[_PHOTOS]) > self._card(lesson, row[_CARD]).photoEquipableCount):
                _fail("a card cannot wear an accessory or photo of this unit", RpcCode.INVALID_ARGUMENT)
        return sorted(rows, key=lambda row: row["position"])

    def _saved(self, lesson, document) -> list[dict]:
        """The saved free lanes; nothing for a unit from another version that this lesson does not lend."""
        try:
            return self._check(lesson, (document or {"units": {}})["units"].get(lesson.id, []))
        except RpcFailure:
            return []

    def _complete(self, lesson, document) -> list[dict]:
        """All five lanes in order. The game starts only a full unit (ExerciseDeckInfo.IsPlayable, 0x548d5a8)."""
        rows = self._saved(lesson, document) + [
            {"position": lane, _CARD: row["cardId"], _PART_1: "", _PART_2: "", _PHOTOS: []}
            for lane, row in lesson.fixed.items()]
        if len(rows) != len(_LANES):
            _fail("the unit of this lesson is not complete")
        return sorted(rows, key=lambda row: row["position"])

    def _looks(self, rows) -> tuple:
        """The training outfit of each idol, and another idol for a second card of one."""
        catalog = self.context.catalog
        outfits = {row["characterId"]: row["costumeId"] for row in catalog.rows("ExerciseCostume", required=True)}
        owners = [self.context.cards.master(row[_CARD])["characterId"] for row in rows]
        spares, shown = iter(sorted(outfits.keys() - set(owners))), []
        for owner in owners:
            shown.append(next(spares) if owner in shown else owner)
        costumes = catalog.ids("Costume", required=True)
        return tuple(_message(self.context.schema, "api.LiveCharacterAssetInfo", characterId=owner, costumeId=outfits[owner],
                              hairId=costumes[outfits[owner]]["defaultHairId"]) for owner in shown)

    def _lent_snapshot(self, lesson, rows, snapshot):
        """An account that holds the lent unit and nothing of the real one but its name."""
        copy, catalog, user = type(snapshot)(), self.context.catalog, lesson.user
        copy.user.name, copy.user.emblemId = snapshot.user.name, snapshot.user.emblemId
        copy.userPublic.publicUserId = snapshot.userPublic.publicUserId
        copy.decks.add(number=_UNIT)  # Without a name, as in the client (0x548d454).
        for row in rows:
            copy.cards.append(self._card(lesson, row[_CARD]))
            copy.deckPositions.add(number=_UNIT, position=row["position"], photoIds=row[_PHOTOS],
                                   **{name: row[name] for name in _TEXTS})
            owner = self.context.cards.master(row[_CARD])["characterId"]
            if all(character.characterId != owner for character in copy.characters):
                copy.characters.add(characterId=owner, lightFanAmount=user["lightFanAmount"],
                                    middleFanAmount=user["middleFanAmount"], heavyFanAmount=user["heavyFanAmount"])
        for identity in sorted({identity for row in rows for identity in row[_PHOTOS]}):
            photo = copy.photos.add(photoId=identity)
            for ability in catalog.ids("PhotoAllInOne", required=True)[identity]["abilities"]:
                photo.abilities.add(photoAbilityId=ability["photoAbilityId"], effectValue=ability["effectValue"],
                                    isAvailable=not ability.get("missionId"))
        return copy

    # Requests

    def _top(self, _request, response):
        snapshot, document, now_ms = self.context.read(), self.context.document(_DOCUMENT), self.context.now_ms()
        for row in sorted(self.context.catalog.rows("Exercise", required=True), key=lambda row: row["order"]):
            info = response.exercises.add(exerciseId=row["id"], unlocked=self._open(row, snapshot, now_ms))
            # Only the free lanes: the game takes the first row of a lane and adds the fixed ones itself (0x548a0bc).
            for lane in self._saved(self._lesson(row["id"]), document) if info.unlocked else ():
                info.positions.add(**lane)

    def _assets(self, request, response):
        snapshot, document = self.context.read(), self.context.document(_DOCUMENT)
        lesson = self._opened(request.exerciseId, snapshot, self.context.now_ms())
        response.characterAssets.extend(self._looks(self._complete(lesson, document)))

    def _notice(self, request, response):
        """The banner above the list. The screen fails without a notice (0x5498440), and its page is opened from here."""
        if request.noticeId != self.context.catalog.setting().get("exerciseFixedBannerNoticeId"):
            _fail("unknown notice", RpcCode.INVALID_ARGUMENT)
        text = self.context.runtime.text
        page = "".join(('<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                        '<style>body{font:16px/1.7 sans-serif;margin:20px;color:#333}</style></head><body><h3>',
                        text(_TITLE), "</h3>", *(f"<p>{line}</p>" for line in text(_GUIDE)), "</body></html>"))
        notice = response.notice
        notice.id, notice.title, notice.listTitle = request.noticeId, text(_TITLE), text(_TITLE)
        # The game shows the address in its web view (0x5916540), so the page itself is the address.
        notice.bannerAssetId, notice.linkType = _BANNER, _WEB_VIEW
        notice.linkDetail = "data:text/html;charset=utf-8;base64," + base64.b64encode(page.encode()).decode("ascii")

    def _save(self, tx):
        lesson = self._opened(tx.request.exerciseId, tx.snapshot, tx.now_ms)
        rows = self._check(lesson, [
            {"position": row.position, **{name: getattr(row, name) for name in _TEXTS},
             _PHOTOS: list(row.photoAllInOneIds)} for row in tx.request.positions])
        document = tx.load(_DOCUMENT) or {"version": 1, "units": {}}
        document["units"][lesson.id] = rows
        tx.store(_DOCUMENT, document)

    def _start(self, tx):
        lesson = self._opened(tx.request.exerciseId, tx.snapshot, tx.now_ms)
        rows, goal = self._complete(lesson, tx.load(_DOCUMENT)), int(lesson.quest["clearScore"])
        tx.seed = SEEDS[lesson.id]
        result = self._perform(tx.snapshot, lesson, rows, goal, tx.seed)
        response = tx.response
        response.questId = lesson.quest["id"]
        response.result.CopyFrom(result)
        for rank, threshold in ((3, goal * 12 // 10), (2, goal), (1, 0)):  # B, C and D, as in every main live.
            response.rankPatterns.add(rankType=rank, thresholdScore=threshold)
        progress = next((row for row in tx.snapshot.quests if row.questId == response.questId), None)
        if progress is None:
            progress = tx.snapshot.quests.add(questId=response.questId)
            tx.touch(progress)
        if result.cleared:
            self._clear(tx, lesson, progress, result.userInfos[0].userResult.score)

    def _perform(self, snapshot, lesson, rows, goal, seed):
        context = self.context
        live = main_live_rules.Live(lesson.quest, context.catalog.ids("Area", required=True)[_AREA], goal, 0)
        lent = live_prepare.Lent(
            self._looks(rows), {lane: _additions(lesson.user) + _additions(lesson.fixed.get(lane, {})) for lane in _LANES},
            tuple(lesson.user["skillLevel" + str(slot)] for slot in (1, 2, 3)), lesson.id not in WITHOUT_NATURAL_CRITICALS)
        unit = live_prepare.prepare(context, self._lent_snapshot(lesson, rows, snapshot), live, _UNIT, seed, lent=lent)
        side = snapshot.userPublic.publicUserId, snapshot.user.name, [row[_CARD] for row in rows]
        result = main_live_rules.calculate(context, context.live_engine, live, unit.prepared, [side])
        for card, technique in zip(result.userInfos[0].userDeck.cards, unit.technique):
            card.technique = technique
        return result

    def _clear(self, tx, lesson, progress, score):
        """Save the clear, and pay the first one."""
        if not progress.lastClearedTime:
            # Tickets above a limit must not throw the clear away; the reply marks what was cut.
            write_results(self.context.grants.grant(tx, self.context.grants.resources(lesson.row["rewardId"]), truncate=True),
                          tx.response.clearRewards)
        same_day = jst_day(progress.lastClearedTime) >= jst_day(tx.now_ms)
        progress.dailyClearCount = (progress.dailyClearCount if same_day else 0) + 1
        progress.lastClearedTime = max(progress.lastClearedTime, tx.now_ms)
        if score > progress.highestScore:
            progress.highestScore, progress.highestScoreTime = score, tx.now_ms
        tx.touch(progress)
        # solis-server names the song among the changes of an official lesson, but no mastery.
        if all(row.musicId != lesson.quest["musicId"] for row in tx.snapshot.musics):
            tx.touch(tx.snapshot.musics.add(musicId=lesson.quest["musicId"]))
