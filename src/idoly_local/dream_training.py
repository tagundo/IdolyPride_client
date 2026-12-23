"""Image training of the ordinary account, with stages from the main lives (item 3.5).

A base photo and a material photo make an area of 15 to 50 stages. Each cleared
stage raises the options of the base a little. The document ``dream`` holds the
areas: their stages, the untrained values of the base and the whole material
photo, which leaves the album. How large an area is and how much it brings are
local rules in ``dream_plan.py``; the other ones stand below.
docs/image-training.md explains them all.

Only while the live switch is on. Then every request is answered here, without a
look at a private capture; without the switch dream.py serves one as before.
"""
from __future__ import annotations

import base64
import binascii
from collections import Counter
import secrets
import weakref

from google.protobuf.message import DecodeError

from . import dream_plan, gifts, live_prepare, main_live_rules
from .dream_plan import Option, Stage, reached
from .feature_context import Feature, MissionPeriod
from .grants import ITEM, STONE, Resource, merged
from .live_engine import RULESET
from .missions import Missions
from .periods import jst_date, jst_time
from .photo_rules import ability_value, detach, is_name_card, worn
from .rpc import RpcCode, RpcFailure

# ---- Local rules. The times of a season, its gift and the opening condition were captured; that it goes on was not. ----
SEASON_DAY, SEASON_HOUR = 15, 12  # Each season begins on this day of the month at this hour in Japan.
SEASON, SEASON_MISSIONS = "dream-26-10", "event-dream-26-10"  # The last season of the masters runs again every month.
SEASON_GIFT = 5  # Manuals at the first login of a season, until its end. A season without a login brings none.
MOST_AREAS = 300  # Their document may take 1 MiB, and one area needs about 1.2 KB.
# A stage pays only the mastery of its song and the missions. A lost one pays nothing.
# A reset returns the material photo, unlike the original game, but neither the manuals nor the growth.
# A photo that a unit wears, that is locked or that cannot be obtained again is not even offered as a material. The
# original game shows the first two: it asks once more about a worn one and does not take a locked one.
# ------------------------------------------------------------------------------------------------

MANUAL = "item-dream-generate-dream-25-0320"
_OPEN = "cd-dream-25-0320-play"  # After main area 16.
_ASSET, _BANNER, _ORDER = "event-dream-defalut", "img_banner_l_event-dream-defalut", 60  # Spelled as in the captures.
_NOT_A_BASE = "phot-clb-mission-2304"  # The mission photo of a collaboration, which the help excludes.
_ASSET_IMAGE, _USER_IMAGE = 1, 2  # PhotoImageType: a photo that the game hands out once, and a shot of the player.
_SHOWN_OPTIONS = 5
# The conditions with an empty setting about the best grade so far, as the difficulty that such an area has.
_LEAST = {rank: least for least, rank in dream_plan.GRADES}
_ANSWERS = {"cd-dream-max-grade-" + name: least for name, least in (
    ("c", _LEAST[dream_plan.C]), ("b", _LEAST[dream_plan.B]), ("a", _LEAST[dream_plan.A]), ("s", _LEAST[dream_plan.S]),
    *(("s" + str(plus), _LEAST[dream_plan.S] + dream_plan.PLUS_STEP * plus) for plus in range(1, dream_plan.LAST_PLUS + 1)))}
_SEASON_ANSWER = "cd-dream-26-10-season-max-grade-a"
_ALL_ANSWERS = frozenset((*_ANSWERS, _SEASON_ANSWER))
_DREAM = "/api.Dream/"
_ASSETS, _LEVELS = "/api.Quest/ListAsset", "/api.Photo/GetDreamBasePhotoEnhanceLevelInfos"
_EVENT, _START = "/api.Mission/Event", _DREAM + "StartQuest"
_DOCUMENT = "dream"
_AREA = {"generated": int, "challenged": int, "difficulty": int, "cleared": int, "from": int, "attribute": int,
         "rate": list, "options": list, "stages": str, "material": str, "picture": str}


def fail(detail, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local image training: " + detail)


def _numbers(*values) -> bool:
    return all(type(value) is int and 0 <= value < 1 << 63 for value in values)


def _check_area(area):
    if type(area) is not dict or {name: type(value) for name, value in area.items()} != _AREA:
        raise ValueError("unknown training area")
    stages, options = area["stages"].split(" "), area["options"]
    if (not _numbers(*(area[name] for name, kind in _AREA.items() if kind is int), *area["rate"])
            or len(area["rate"]) != 2 or area["rate"][1] > area["rate"][0] or not 1 <= area["attribute"] <= 3
            or not 0 <= area["from"] <= area["cleared"] <= len(stages) or "" in stages or len(set(stages)) != len(stages)
            or any(type(row) is not list or len(row) != 4 or type(row[0]) is not str or not _numbers(*row[1:])
                   or row[3] > row[2] for row in options)):
        raise ValueError("invalid training area")
    try:
        if not base64.b64decode(area["material"], validate=True):
            raise ValueError
    except (ValueError, binascii.Error):
        raise ValueError("invalid training material") from None


def check_dream(document):
    """Accept only the document that this version writes."""
    numbers = ("version", "season", "best", "seasonOfBest", "seasonBest")
    if (set(document) != {*numbers, "areas"} or not _numbers(*(document[name] for name in numbers))
            or document["version"] != 1 or type(document["areas"]) is not dict):
        raise ValueError("unknown image training document")
    for photo, area in document["areas"].items():
        if not photo:
            raise ValueError("a training area without a photo")
        _check_area(area)


def _empty():
    return {"version": 1, "season": 0, "best": 0, "seasonOfBest": 0, "seasonBest": 0, "areas": {}}


def _held_pictures(document):
    """The pictures of the materials, which no album shows while their area exists."""
    return (area["picture"] for area in document["areas"].values() if area["picture"])


def season(now_ms: int) -> tuple[int, int]:
    """First and last moment of the running season."""
    year, month, _day = jst_date(now_ms)
    start = jst_time(year, month, SEASON_DAY, SEASON_HOUR)
    if now_ms < start:
        month -= 1
        start = jst_time(year, month, SEASON_DAY, SEASON_HOUR)
    return start, jst_time(year, month + 1, SEASON_DAY, SEASON_HOUR) - 1000


def _remember_grade(document, difficulty, now_ms):
    """Keep the best area of all time and of the latest season."""
    start = season(now_ms)[0]
    document["best"] = max(document["best"], difficulty)
    if start > document["seasonOfBest"]:
        document["seasonOfBest"], document["seasonBest"] = start, 0
    document["seasonBest"] = max(document["seasonBest"], difficulty)


def _stage(quest: dict) -> Stage:
    return Stage(quest["difficultyLevel"], int(quest["clearScore"]), quest["id"])


def _names(area) -> list[str]:
    """The quests of all stages. One text is read faster than fifty, and every action of the account may read it."""
    return area["stages"].split(" ")


def _options(area) -> tuple[Option, ...]:
    return tuple(Option(*row) for row in area["options"])


def _growth(area, option: Option, stage: int) -> int:
    return reached(option.growth, stage, len(_names(area)), area["from"], option.kept)


def _rate(area) -> int:
    """The growth that the lists show, in thousandths, by now."""
    rate, kept = area["rate"]
    return reached(rate, area["cleared"], len(_names(area)), area["from"], kept)


def _value(area, option: Option, stage: int) -> int:
    """What the photo has after so many cleared stages. Always from the untrained value, never from the current one."""
    return option.start + _growth(area, option, stage)


class DreamTraining(Feature):
    """For /api.Dream/*, Quest.ListAsset without a quest, and Photo.GetDreamBasePhotoEnhanceLevelInfos."""

    documents = {_DOCUMENT: check_dream}
    pictures = {_DOCUMENT: _held_pictures}
    mission_events = frozenset((SEASON_MISSIONS,))

    def __init__(self, context):
        super().__init__(context)
        self._masters_known = self._loaded = None
        self._judged = weakref.WeakKeyDictionary()  # The best grades that a running action has already read.

    # What the server may tell the player

    @property
    def _switched_on(self) -> bool:
        """The live switch, on an ordinary account and with a protocol that has these requests."""
        context = self.context
        return context.live_engine is not None and not context.media_mode and _START in context.schema.methods

    @property
    def enabled(self) -> bool:
        """Off without the live switch, and with an older payload whose masters lack the season."""
        if not self._switched_on:
            return False
        if self._masters_known is None:
            catalog = self.context.catalog
            self._masters_known = (
                catalog.available("EventMission", "Mission", "Item", "Condition", "PhotoAbility", "Skill", "Quest",
                                  "QuestCharacterAdvantage")
                and SEASON_MISSIONS in catalog.ids("EventMission") and MANUAL in catalog.ids("Item")
                and _OPEN in catalog.ids("Condition"))
        return self._masters_known

    @property
    def emits(self):
        return frozenset(("dream_generate", "dream_clear")) if self.enabled else frozenset()

    @property
    def answers(self):
        return _ALL_ANSWERS if self.enabled else frozenset()

    def mission_period(self, event, snapshot, now_ms):
        return MissionPeriod(season(now_ms)[0], self._is_open(snapshot, now_ms)) if self.enabled else None

    def answer(self, name, snapshot, now_ms):
        if not self.enabled:
            return None
        best, season_start, season_best = self._best(snapshot)
        if name == _SEASON_ANSWER:
            return season_start >= season(now_ms)[0] and season_best >= _LEAST[dream_plan.A]
        return best >= _ANSWERS[name]

    def settle(self, tx):
        self._judged.pop(tx, None)  # The action may have made an area.

    def _best(self, snapshot) -> tuple[int, int, int]:
        """The best area, and the season and best area of the latest season that had one.

        Missions and titles ask about seventeen grades in each action; one read of the document answers them all.
        """
        tx = self.context.running
        shared = tx is not None and tx.snapshot is snapshot
        if shared and tx in self._judged:
            return self._judged[tx]
        document = self.context.load(_DOCUMENT) or _empty()
        best = document["best"], document["seasonOfBest"], document["seasonBest"]
        if shared:
            self._judged[tx] = best
        return best

    def on_login(self, tx, login):
        if not self.enabled:
            return
        document, (start, end) = tx.load(_DOCUMENT) or _empty(), season(tx.now_ms)
        changed = self._return_orphans(tx, document)
        # A clock that moves back meets a season that is paid already.
        if start > document["season"]:
            document["season"], changed = start, True
            gifts.post(tx, [Resource(ITEM, MANUAL, SEASON_GIFT)], until_ms=end)
        if changed:
            tx.store(_DOCUMENT, document)

    def _return_orphans(self, tx, document) -> bool:
        """Give back the material of every area whose base is gone. Nothing else could free it."""
        if not document["areas"]:
            return False
        bases = {row.photoId for row in tx.snapshot.photos if row.isDreamBase}
        gone = [photo for photo in document["areas"] if photo not in bases]
        for photo in gone:
            try:
                self._return_material(tx, document["areas"][photo])
            except RpcFailure:
                continue  # A damaged material must not refuse the login.
            del document["areas"][photo]
        return bool(gone)

    def fill_home(self, home, snapshot):
        if not self.enabled or "dreamInfo" not in home.eventInfo.DESCRIPTOR.fields_by_name:
            return
        now_ms, info = self.context.now_ms(), home.eventInfo.dreamInfo
        info.Clear()
        info.name = self.context.catalog.setting()["dreamAreaName"]
        info.startTime, info.endTime = season(now_ms)
        info.assetId, info.bannerAssetId, info.order = _ASSET, _BANNER, _ORDER
        info.unlockConditionId, info.isUnlocked = _OPEN, self._is_open(snapshot, now_ms)
        info.generateAreaItemId, info.eventMissionId = MANUAL, SEASON_MISSIONS

    def _is_open(self, snapshot, now_ms) -> bool:
        return self.context.conditions.satisfied(_OPEN, snapshot, now_ms)

    # Requests

    def handle(self, path, plain, request_id):
        if path == _ASSETS:
            return self._assets(path, plain) if self.enabled else None
        if not (path.startswith(_DREAM) or path == _LEVELS) or not self._switched_on:
            return None
        if not self.enabled:
            fail("the server data has no season of it")
        reads = {_DREAM + "Top": self._top, _DREAM + "ListMaterialPhoto": self._list_materials,
                 _DREAM + "ListQuest": self._list_quests, _LEVELS: self._list_levels}
        if path in reads:
            request, response = self.context.request(path, plain), self.context.schema.response_type(path)()
            response.commonResponse.SetInParent()
            reads[path](request, response)
            return response.SerializeToString()
        changes = {_DREAM + "GenerateArea": self._generate, _START: self._start, _DREAM + "SkipQuest": self._skip,
                   _DREAM + "ResetArea": self._reset}
        if path not in changes:
            return None
        ruleset = RULESET if path == _START else None
        return self.context.mutate(path, plain, changes[path], request_id=request_id, receipt=True, ruleset=ruleset)

    def _assets(self, path, plain):
        """The unit screen of a stage asks for its looks without a quest (0x543dd34)."""
        request = self.context.request(path, plain)
        if request.questId:
            return None
        self._refuse_borrowed(request)
        return live_prepare.unit_assets(self.context.schema, self.context.read(), request.deckNumber,
                                        self.context.catalog).SerializeToString()

    @staticmethod
    def _refuse_borrowed(request):
        if request.userBuddyDeckPositions:
            fail("idols of other managers cannot be borrowed", RpcCode.UNIMPLEMENTED)

    def _top(self, request, response):
        info, snapshot, now_ms = response.seasonInfo, self.context.read(), self.context.now_ms()
        self._need_open(snapshot, now_ms)
        self._add_missions(info, response)
        info.id, info.name = SEASON, self.context.catalog.setting()["dreamAreaName"]
        info.startTime, info.endTime = season(now_ms)
        info.generateAreaItemId, info.assetId = MANUAL, _ASSET
        # Both help buttons need the banner of a notice (0x5914bc4). The official web page below it is not preserved.
        for notice in (info.noticeInfo, response.growthPermilNoticeInfo):
            notice.id, notice.title, notice.bannerAssetId = SEASON, info.name, _BANNER
        areas = (self.context.document(_DOCUMENT) or _empty())["areas"]
        least = self._least_stars("Base")
        for photo in snapshot.photos:
            if photo.photoId in areas and photo.isDreamBase:
                self._write_area(photo, areas[photo.photoId], response.dreamUserPhotos.add())
            elif photo.rarity >= least and not photo.isDreamBase:
                # A trained photo of an imported account has no area here. Both lists leave it out, and it stays as it is.
                response.dreamUserPhotos.add(photoId=photo.photoId,
                                             isDisableGenerateArea=self._unfit_base(photo) is not None)

    def _add_missions(self, info, response):
        """The missions of the season with their progress, for the count on their button. Asking starts a new season's."""
        missions = self.context.feature(Missions)
        request = self.context.schema.request_type(_EVENT)(eventMissionId=SEASON_MISSIONS)
        raw = missions.handle(_EVENT, request.SerializeToString(), None) if missions is not None else None
        if raw is not None:
            reply = self.context.schema.response_type(_EVENT).FromString(raw)
            info.eventMissionInfo.CopyFrom(reply.info)
            response.commonResponse.CopyFrom(reply.commonResponse)

    def _need_open(self, snapshot, now_ms):
        if not self._is_open(snapshot, now_ms):
            fail("it opens after main area 16")

    # Photos

    def _least_stars(self, name) -> int:
        return int(self.context.catalog.setting()["dreamGenerateArea" + name + "PhotoRequiredRarity"])

    @staticmethod
    def _photo(snapshot, identity):
        found = [row for row in snapshot.photos if row.photoId == identity] if identity else []
        if len(found) != 1:
            fail("an owned photo is required", RpcCode.INVALID_ARGUMENT)
        return found[0]

    @property
    def _masters(self):
        """What a plan needs from the masters: abilities, skills and the possible stages of each attribute."""
        if self._loaded is None:
            catalog = self.context.catalog
            self._loaded = catalog.ids("PhotoAbility", required=True), catalog.ids("Skill", required=True), self._lives()
        return self._loaded

    def _lives(self):
        """Every main live with a target score and without a live bonus; the others are battles or need a further rule."""
        quests, weights = self.context.catalog.ids("Quest", required=True), {
            dream_plan.DANCE: "beatDanceWeightPermil", dream_plan.VOCAL: "beatVocalWeightPermil",
            dream_plan.VISUAL: "beatVisualWeightPermil"}
        lives = {attribute: [] for attribute in weights}
        for quest in (quests[name] for area in self.context.catalog.main_areas() for name in area["questIds"]):
            if int(quest["clearScore"]) and not quest.get("liveBonusGroupId"):
                lives[max(weights, key=lambda attribute: quest[weights[attribute]])].append(_stage(quest))
        return {attribute: sorted(rows) for attribute, rows in lives.items()}

    def _known_options(self, photo) -> bool:
        abilities, skills, _lives = self._masters
        return bool(photo.abilities) and all(
            option.effectValue >= 0 and option.photoAbilityId in abilities
            and (abilities[option.photoAbilityId]["abilityType"] != dream_plan.SKILL
                 or abilities[option.photoAbilityId]["skillId"] in skills) for option in photo.abilities)

    def _unfit_base(self, photo) -> str | None:
        """Why no area can be made of this photo."""
        if photo.isDreamBase:
            return "the base has an area already"
        if photo.rarity < self._least_stars("Base"):
            return "the base needs four stars"
        if photo.assetId == _NOT_A_BASE:
            return "this mission photo cannot be a base"
        return None if self._known_options(photo) else "the options of the base are unknown"

    def _unfit_material(self, snapshot, base, photo, used) -> str | None:
        """Why this photo is not taken. It leaves the album, so everything that the player may miss is protected."""
        if photo.photoId == base.photoId:
            return "the base cannot be its own material"
        if photo.rarity < self._least_stars("Material"):
            return "the material needs four stars"
        if bool(photo.photoRecipeId) != bool(base.photoRecipeId):
            return "a retouched photo and an ordinary one do not fit together"
        if photo.isDreamBase:
            return "a trained photo cannot be a material"
        if photo.locked:
            return "a locked photo cannot be a material"
        if is_name_card(snapshot, photo):
            return "the photo of the business card cannot be a material"
        if photo.photoId in used:
            return "a photo that a unit wears cannot be a material"
        if photo.imageType == _ASSET_IMAGE:
            return "a photo that cannot be obtained again cannot be a material"
        return None if self._known_options(photo) else "the options of the material are unknown"

    def _outline(self, base, material):
        return dream_plan.outline(base, material, *self._masters)

    def _list_materials(self, request, response):
        """Every photo that would be accepted, with exactly the area that it would bring."""
        snapshot = self.context.read()
        self._need_open(snapshot, self.context.now_ms())
        base, used = self._photo(snapshot, request.basePhotoId), worn(snapshot)
        self._refuse(self._unfit_base(base))
        for photo in snapshot.photos:
            if self._unfit_material(snapshot, base, photo, used) is None:
                plan = self._outline(base, photo)
                row = response.userMaterialPhotos.add(
                    photoId=photo.photoId, maxQuestNumber=plan.stages, rankPoint=plan.difficulty,
                    generateAreaItemConsumptionAmount=plan.manuals, maxGrowthPermil=plan.growth_permil,
                    attributeInfo={"attributeType": plan.attribute})
                row.areaRankType, row.areaRankPlus = dream_plan.grade(plan.difficulty)
                for option in plan.options:
                    self._write_option(option, 0, row.enhancePlanAbilities.add())
                # The list can be sorted by option 1 to 5, and reads that place without a check (0x5435828).
                for _missing in range(len(plan.options), _SHOWN_OPTIONS):
                    row.enhancePlanAbilities.add()

    @staticmethod
    def _refuse(reason):
        if reason is not None:
            fail(reason)

    # Areas

    def _generate(self, tx):
        snapshot, request = tx.snapshot, tx.request
        self._need_open(snapshot, tx.now_ms)
        base, material = self._photo(snapshot, request.basePhotoId), self._photo(snapshot, request.materialPhotoId)
        document = tx.load(_DOCUMENT) or _empty()
        self._refuse(self._unfit_base(base))
        self._refuse(self._unfit_material(snapshot, base, material, worn(snapshot)))
        if base.photoId in document["areas"]:
            fail("the base has an area already")
        if len(document["areas"]) >= MOST_AREAS:
            fail("there are too many areas; reset one first")
        plan = self._outline(base, material)
        self.context.grants.consume(tx, [Resource(ITEM, MANUAL, plan.manuals)])
        area = {"generated": tx.now_ms, "challenged": 0, "difficulty": plan.difficulty, "cleared": 0, "from": 0,
                "attribute": plan.attribute, "rate": [plan.growth_permil, 0],
                "options": [list(option) for option in plan.options],
                "stages": " ".join(dream_plan.choose(base.photoId, material.photoId, plan, self._masters[2]))}
        self._keep_material(area, material)
        document["areas"][base.photoId] = area
        _remember_grade(document, plan.difficulty, tx.now_ms)
        base.isDreamBase, base.dreamMaterialPhotoRarity = True, material.rarity
        base.dreamMaterialPhotoLevel, base.dreamMaterialPhotoRecipeId = material.level, material.photoRecipeId
        detach(tx, [material.photoId])  # No unit wears it.
        tx.delete("photos", material)
        snapshot.totalCount.dreamAreaGenerateCount += 1
        tx.touch(base, snapshot.totalCount)
        tx.store(_DOCUMENT, document)
        tx.emit("dream_generate", count=1)
        self._write_area(base, area, tx.response.dreamUserPhoto)

    @staticmethod
    def _keep_material(area, material):
        area["material"] = base64.b64encode(material.SerializeToString()).decode("ascii")
        area["picture"] = material.assetId if material.imageType == _USER_IMAGE else ""

    def _material(self, area):
        """The kept material as a photo of its own."""
        photo = self.context.schema.response_type("/api.User/Get")().photos.add()
        try:
            photo.ParseFromString(base64.b64decode(area["material"]))
        except DecodeError:
            fail("the kept material photo is damaged")
        return photo

    def _return_material(self, tx, area):
        material = self._material(area)
        if all(row.photoId != material.photoId for row in tx.snapshot.photos):
            row = tx.snapshot.photos.add()
            row.CopyFrom(material)
            tx.touch(row)

    def _area(self, snapshot, document, identity):
        """The base photo and its area, whose options must still belong together."""
        photo, area = self._photo(snapshot, identity), (document or _empty())["areas"].get(identity)
        if area is None or not photo.isDreamBase:
            fail("this photo has no area on this server")
        if [option.photoAbilityId for option in photo.abilities] != [option.id for option in _options(area)]:
            fail("the area does not fit its photo")
        return photo, area

    def _reset(self, tx):
        """Take the growth back and return the material. The manuals are gone, or areas could be traded without a price."""
        document = tx.load(_DOCUMENT)
        base, area = self._area(tx.snapshot, document, tx.request.basePhotoId)
        for stored, option in zip(base.abilities, _options(area)):
            stored.effectValue = option.start
        base.isDreamBase = False
        for name in ("dreamMaterialPhotoRarity", "dreamMaterialPhotoLevel", "dreamMaterialPhotoRecipeId"):
            base.ClearField(name)
        self._return_material(tx, document["areas"].pop(base.photoId))
        # The client reads the base from this row; it does not ask for the lists again (0x5457264).
        tx.touch(base)
        tx.store(_DOCUMENT, document)

    def _write_option(self, option, growth, target):
        abilities, skills, _lives = self._masters
        target.photoAbilityId, target.maxEffectValue = option.id, option.start + option.growth
        target.totalEnhancedEffectValue = growth
        target.maxDisplayValue = dream_plan.display_limit(option, abilities, skills)

    def _write_area(self, photo, area, target):
        cleared, last = area["cleared"], len(_names(area))
        target.photoId = photo.photoId
        target.generatedTime, target.lastChallengedTime = area["generated"], area["challenged"]
        target.areaRankType, target.areaRankPlus = dream_plan.grade(area["difficulty"])
        target.clearQuestNumber, target.maxQuestNumber, target.rankPoint = cleared, last, area["difficulty"]
        target.attributeInfo.attributeType = area["attribute"]
        target.maxGrowthPermil, target.currentGrowthPermil = area["rate"][0], _rate(area)
        for option in _options(area):
            self._write_option(option, _growth(area, option, cleared), target.abilities.add())

    # Stages

    def _quest(self, identity) -> dict:
        quest = self.context.catalog.ids("Quest", required=True).get(identity)
        if quest is None:
            fail("a stage of this area is not in the master")
        return quest

    def _stages(self, photo, area, first, last) -> list[main_live_rules.MainLive]:
        """These stages as lives. The idol of the photo sings in them with the original advantage of 30 percent."""
        permil = self.context.catalog.setting().get("dreamQuestCharacterAdvantagePermil")
        favoured = next((row["id"] for row in self.context.catalog.rows("QuestCharacterAdvantage")
                         if row["characterIds"] == [photo.focusCharacterId] and row["advantagePermil"] == permil), "")
        quests = [{**self._quest(name), "QuestCharacterAdvantageId": favoured} for name in _names(area)[first - 1:last]]
        return [main_live_rules.MainLive(quest, {}, int(quest["clearScore"]), 0, 0, ()) for quest in quests]

    def _last_skippable(self, snapshot, area) -> int:
        """The last stage that needs no live: up to the hardest main live that the account has cleared."""
        quests = self.context.catalog.ids("Quest", required=True)
        main = {name for row in self.context.catalog.main_areas() for name in row["questIds"]}
        proven = max((quests[row.questId]["difficultyLevel"] for row in snapshot.quests
                      if row.lastClearedTime and row.questId in main), default=0)
        last = area["cleared"]
        for identity in _names(area)[last:]:
            if identity not in quests or quests[identity]["difficultyLevel"] > proven:
                break
            last += 1
        return last

    def _list_quests(self, request, response):
        snapshot = self.context.read()
        photo, area = self._area(snapshot, self.context.document(_DOCUMENT), request.basePhotoId)
        cleared, skippable, options = area["cleared"], self._last_skippable(snapshot, area), _options(area)
        response.clearQuestNumber, response.maxQuestNumber = cleared, len(_names(area))
        for number, live in enumerate(self._stages(photo, area, 1, len(_names(area))), 1):
            quest = live.quest
            row = response.questInfos.add(
                questNumber=number, questCharacterAdvantageId=quest["QuestCharacterAdvantageId"],
                questAudienceAdvantageId=quest["QuestAudienceAdvantageId"], clearScore=int(quest["clearScore"]),
                cleared=number <= cleared, isPlayable=number == cleared + 1, isSkipAvailable=cleared < number <= skippable)
            for field in row.DESCRIPTOR.fields:
                if field.name in quest and field.name != "clearScore" and not field.is_repeated:
                    setattr(row, field.name, quest[field.name])
            for option in options:
                value = _value(area, option, number)
                row.userPhotoAbilityUpInfos.add(photoAbilityId=option.id, afterEffectValue=value,
                                                upEffectValue=max(0, value - _value(area, option, cleared)))

    def _advance(self, tx, photo, area, number, target):
        """Clear all stages up to ``number``, and write what they add to the options."""
        before = [option.effectValue for option in photo.abilities]
        area["cleared"] = number
        abilities, skills, _lives = self._masters
        for stored, option, old in zip(photo.abilities, _options(area), before):
            stored.effectValue = _value(area, option, number)
            target.add(photoAbilityId=option.id, maxEffectValue=option.start + option.growth, beforeEffectValue=old,
                       afterEffectValue=stored.effectValue,
                       maxDisplayValue=dream_plan.display_limit(option, abilities, skills))
        tx.touch(photo)

    def _deck(self, tx, number):
        deck = next((row for row in tx.snapshot.decks if row.number == number), None) if number > 0 else None
        if deck is None:
            fail("a saved unit is required", RpcCode.INVALID_ARGUMENT)
        return deck

    def _start(self, tx):
        """Play the next stage; the client does not say which one it is."""
        request, response, snapshot, engine = tx.request, tx.response, tx.snapshot, self.context.live_engine
        self._refuse_borrowed(request)
        deck = self._deck(tx, request.deckNumber)
        # The client names the player's own unit here even without borrowed idols.
        if request.buddyDeckName and request.buddyDeckName != deck.name:
            fail("idols of other managers cannot be borrowed", RpcCode.UNIMPLEMENTED)
        if not callable(getattr(engine, "simulate", None)) or not snapshot.userPublic.publicUserId:
            fail("the live calculation is not ready")
        document = tx.load(_DOCUMENT)
        photo, area = self._area(snapshot, document, request.basePhotoId)
        number = area["cleared"] + 1
        if number > len(_names(area)):
            fail("every stage of this area is cleared")
        (live,), tx.seed = self._stages(photo, area, number, number), secrets.randbits(64)
        unit, result = main_live_rules.perform(self.context, snapshot, engine, live, request.deckNumber, tx.seed)
        area["challenged"] = tx.now_ms
        response.result.CopyFrom(result)
        for rank, plus, threshold in live.rank_patterns:
            response.rankPatterns.add(rankType=rank, plus=plus, thresholdScore=threshold)
        if result.cleared:
            self._advance(tx, photo, area, number, response.abilityChangeInfos)
            owners = [self.context.cards.master(card.cardId)["characterId"] for card in unit.cards]
            main_live_rules.raise_song(tx, live.quest["musicId"], owners, response)
            tx.emit("dream_clear", count=1, level=live.quest["difficultyLevel"])
        response.clearedQuestNumber, response.maxQuestNumber = area["cleared"], len(_names(area))
        # Also after a loss: the client replaces its row with this one, whatever it holds (0x543bd30).
        self._write_area(photo, area, response.dreamUserPhoto)
        tx.store(_DOCUMENT, document)

    def _skip(self, tx):
        """Clear the stages up to the wished one without a live. The unit learns the songs as if it had sung them."""
        request, response, snapshot = tx.request, tx.response, tx.snapshot
        self._deck(tx, request.deckNumber)
        document = tx.load(_DOCUMENT)
        photo, area = self._area(snapshot, document, request.basePhotoId)
        if not area["cleared"] < request.questNumber <= self._last_skippable(snapshot, area):
            fail("this stage cannot be skipped")
        owned = {row.cardId for row in snapshot.cards}
        unit = [row.cardId for row in snapshot.deckPositions if row.number == request.deckNumber]
        if len(unit) != 5 or not owned.issuperset(unit):
            fail("a unit of five idols is required")
        owners = [self.context.cards.master(identity)["characterId"] for identity in unit]
        lives = self._stages(photo, area, area["cleared"] + 1, request.questNumber)
        self._learn(tx, owners, Counter(live.quest["musicId"] for live in lives), response.skipMusicMasteryRewardInfos)
        self._advance(tx, photo, area, request.questNumber, response.abilityChangeInfos)
        area["challenged"] = tx.now_ms
        tx.emit("dream_clear", count=len(lives), level=max(live.quest["difficultyLevel"] for live in lives))
        response.clearedQuestNumber, response.maxQuestNumber = area["cleared"], len(_names(area))
        self._write_area(photo, area, response.dreamUserPhoto)
        tx.store(_DOCUMENT, document)

    def _learn(self, tx, owners, songs, target):
        """The songs and their mastery for the skipped plays, with the stones and the idols that brought them."""
        box, rewards = tx.load("gifts"), []
        for music, plays in songs.items():
            before, reward = self._mastery(tx, music), self.context.schema.response_type(_START)()
            main_live_rules.raise_song(tx, music, owners, reward, plays)
            after = self._mastery(tx, music)
            rewards.extend(Resource(row.resourceType, row.resourceId, row.amount) for row in reward.musicMasteryRewards)
            target.add(musicId=music, totalStoneAmount=sum(
                row.amount for row in reward.musicMasteryRewards if row.resourceType == STONE), characterIds=[
                    owner for owner in dict.fromkeys(owners) if after[owner] > max(1, before.get(owner, 0))])
        if rewards:
            # One gift with all the stones instead of up to several hundred with ten each.
            posted = tx.load("gifts")
            tx.store("gifts", {**posted, "list": posted["list"][:len(box["list"]) if box is not None else 0]})
            gifts.post(tx, merged(rewards), main_live_rules.MASTERY_GIFT_DAYS)

    @staticmethod
    def _mastery(tx, music) -> dict[str, int]:
        return {row.characterId: row.masteryLevel for row in tx.snapshot.characterMusics if row.musicId == music}

    # The quality of a base, for Photo.Enhance

    def _ladder(self, rarity) -> list[int]:
        """The qualities that a photo of these stars can have."""
        return sorted(row["level"] for row in self.context.catalog.rows("PhotoRarityLevel", required=True)
                      if row["rarity"] == rarity)

    def _improve(self, photo, level):
        """Set the quality of an untrained photo. An option never gets worse, also where its value is not from the table."""
        abilities = self._masters[0]
        for option in photo.abilities:
            master = abilities[option.photoAbilityId]
            if any(row["level"] == level for row in master["photoAbilityLevels"]):
                option.effectValue = max(option.effectValue, ability_value(master, level, option.grade))
        photo.level = level

    def _plan_again(self, photo, area, level):
        """The material, the plan and the shown growth that follow from a higher quality of the base.

        The material rises by as many steps, as the client charges it (0x593fd54), up to its highest quality. What the
        cleared stages have brought stays; the remaining ones bring the rest.
        """
        base, material = type(photo)(), self._material(area)
        base.CopyFrom(photo)
        for stored, option in zip(base.abilities, _options(area)):
            stored.effectValue = option.start
        self._improve(base, level)
        highest = self._ladder(material.rarity)[-1]
        self._improve(material, max(material.level, min(highest, material.level + level - photo.level)))
        plan = dream_plan.outline(base, material, *self._masters, attribute=area["attribute"])
        plan = plan._replace(stages=max(plan.stages, len(_names(area))))
        cleared, options = area["cleared"], []
        done = cleared == plan.stages
        for option, old in zip(plan.options, _options(area)):
            # The second part keeps every value also when the local rules have become stricter since.
            kept = max(min(option.growth, _growth(area, old, cleared)), _value(area, old, cleared) - option.start)
            growth = max(option.growth, kept)
            options.append(option._replace(growth=growth, kept=growth if done else kept))
        rate = max(plan.growth_permil, area["rate"][0])
        return material, plan._replace(options=tuple(options)), [rate, rate if done else _rate(area)]

    def _list_levels(self, request, response):
        """What each higher quality would make of a base, with the stages that are cleared by now."""
        snapshot = self.context.read()
        photo, area = self._area(snapshot, self.context.document(_DOCUMENT), request.basePhotoId)
        for level in self._ladder(photo.rarity):
            if level > photo.level:
                row = response.levelInfos.add(level=level)
                for option in self._plan_again(photo, area, level)[1].options:
                    row.effectValueInfos.add(photoAbilityId=option.id, effectValue=option.start + option.kept)

    def enhance(self, tx, photo, level):
        document = tx.load(_DOCUMENT)
        photo, area = self._area(tx.snapshot, document, photo.photoId)
        if level <= photo.level or level not in self._ladder(photo.rarity):
            fail("a higher quality is required", RpcCode.INVALID_ARGUMENT)
        material, plan, rate = self._plan_again(photo, area, level)
        done = tuple(_stage(self._quest(name)) for name in _names(area)[:area["cleared"]])
        area["stages"] = " ".join(dream_plan.choose(photo.photoId, material.photoId, plan, self._masters[2], done))
        area.update({"difficulty": plan.difficulty, "from": area["cleared"], "rate": rate,
                     "options": [list(option) for option in plan.options]})
        self._keep_material(area, material)
        for stored, option in zip(photo.abilities, plan.options):
            stored.effectValue = option.start + option.kept
        photo.level, photo.dreamMaterialPhotoLevel = level, material.level
        _remember_grade(document, plan.difficulty, tx.now_ms)
        tx.touch(photo)
        tx.store(_DOCUMENT, document)


def enhance_base(tx, photo, level: int) -> None:
    """Raise the quality of a trained base and of its material, and plan its area again.

    Agreed with photo_retouch.py, whose Photo.Enhance calls this for a photo with ``isDreamBase``
    after its own checks. It charges both photos before this call, as the client does: the material from
    ``dreamMaterialPhotoLevel`` by the same number of levels. ``photo`` is the row of ``tx.snapshot``; its new
    quality and values are what GetDreamBasePhotoEnhanceLevelInfos has shown. A base without an area of this
    server stays refused, and so does every base while the live switch is off. A refusal changes nothing.
    """
    training = tx.context.feature(DreamTraining)
    if training is None or not training.enabled:
        fail("a trained photo can be enhanced only while the lives are switched on", RpcCode.UNIMPLEMENTED)
    training.enhance(tx, photo, level)
