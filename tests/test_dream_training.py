"""Image training: the season, the lists, the photo that is used up, the stages, the reset and a higher quality."""
import base64
import json

import pytest

from idoly_local import dream_training, photo_store
from idoly_local import gifts as gift_box
from idoly_local.account_manager import AccountManager
from idoly_local.dream_training import MANUAL, DreamTraining, check_dream, enhance_base, season
from idoly_local.grants import ITEM, Resource
from idoly_local.photo_rules import ability_value
from idoly_local.photo_store import PictureFolder
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import State
from feature_kit import DAY, HOUR, assert_reply_covers_changes, masters, quiet
from main_live_kit import NOW, change, current, dump, game, performer, provider, tables
from photo_kit import jpeg

TOP, MATERIALS, QUESTS, GENERATE, START, SKIP, RESET = ("/api.Dream/" + name for name in (
    "Top", "ListMaterialPhoto", "ListQuest", "GenerateArea", "StartQuest", "SkipQuest", "ResetArea"))
ASSETS, LEVELS, EVENT = "/api.Quest/ListAsset", "/api.Photo/GetDreamBasePhotoEnhanceLevelInfos", "/api.Mission/Event"
MISSIONS = "event-dream-26-10"
LADDER = range(10, 201, 5)
WEIGHTS = {"Dance": (600, 250, 150), "Vocal": (150, 600, 250), "Visual": (250, 150, 600)}
COLOURS = [{"grade": grade, "bonusPermil": 960 + 40 * grade, "bonusValue": 0} for grade in range(1, 11)]
ABILITIES = {
    "vocal": (3, 10, ""), "vocal-4": (3, 6, ""), "dance": (1, 10, ""), "rise": (4, 1, ""), "mental": (9, 2, ""),
    "sing": (13, 0, "photo-sing"), "shout": (13, 0, "photo-shout")}


def _ability(name):
    kind, step, skill = ABILITIES[name]
    return {"id": name, "abilityType": kind, "statusEffectType": 0, "skillId": skill, "photoAbilityGrades": COLOURS,
            "photoAbilityLevels": [{"level": level, "value": max(1, level // 40) if skill else level * step} for level in LADDER]}


def _lives():
    """Sixty lives of each attribute from difficulty 5 to 300, all in area 8, which opens after area 7."""
    row = {**tables()["Quest"][0], "areaId": "area-main-008", "clearRewardId": "reward-2"}
    return [{**row, "id": f"qt-{name}-{difficulty:03}", "difficultyLevel": difficulty, "clearScore": str(difficulty * 100),
             "musicId": f"music-{difficulty // 5 % 3 + 1}", "musicChartPatternId": f"chart-{difficulty // 5 % 3 + 1}-002",
             "beatDanceWeightPermil": dance, "beatVocalWeightPermil": vocal, "beatVisualWeightPermil": visual}
            for name, (dance, vocal, visual) in WEIGHTS.items() for difficulty in range(5, 301, 5)]


def dream_tables():
    old, lives = tables(), _lives()
    event = [{"id": name, "categoryType": 3, "missionType": kind, "targetIds": targets, "viewConditionId": "cd-time",
              "eventMissionId": MISSIONS, "companyEnjoyCharacterId": "", "companyEnjoyCharacterMissionCategoryType": 0,
              "companyTrustMissionCategoryType": 0, "progresses": [
                  {"threshold": str(number), "rewardSetId": f"rd_auto;item;{MANUAL};1"} for number in steps]}
             for name, kind, targets, steps in (("generate", 1601, [], (1,)), ("clears", 1603, [], (1, 5)),
                                                ("level", 1606, [], (20, 40)),
                                                ("grade", 4, ["cd-dream-26-10-season-max-grade-a"], (1,)))]
    lasting = {**event[-1], "id": "lasting-c", "eventMissionId": "", "viewConditionId": "", "targetIds": ["cd-dream-max-grade-c"]}
    no_stage = {"clearScore": "0", "beatDanceWeightPermil": 600, "beatVocalWeightPermil": 250, "beatVisualWeightPermil": 150}
    quests = [{**row, **no_stage} if row["areaId"].startswith("area-main") else row for row in old["Quest"]]
    return {
        "Setting": [{**old["Setting"][0], "dreamAreaName": "Training", "dreamGenerateAreaBasePhotoRequiredRarity": 4,
                     "dreamGenerateAreaMaterialPhotoRequiredRarity": 4, "dreamQuestCharacterAdvantagePermil": 1300}],
        "Quest": quests + lives,
        "Area": old["Area"] + [{"id": "area-main-008", "type": 1, "order": 8, "areaGroupId": "main", "unlockConditionId": "",
                                "questIds": [row["id"] for row in lives]}],
        "AreaGroup": [{**old["AreaGroup"][0], "areaIds": old["AreaGroup"][0]["areaIds"] + ["area-main-008"]}],
        "PhotoAbility": [_ability(name) for name in ABILITIES],
        "PhotoRarityLevel": [{"rarity": stars, "level": level, "enhanceRequiredItem": 1}
                             for stars in (3, 4, 5) for level in LADDER],
        "Skill": old["Skill"] + [{**old["Skill"][0], "id": name, "levels": [
            {**old["Skill"][0]["levels"][0], "level": level} for level in range(1, last + 1)]}
            for name, last in (("photo-sing", 8), ("photo-shout", 6))],
        "QuestCharacterAdvantage": [{"id": "favour-a-1500", "characterIds": ["char-a"], "advantagePermil": 1500},
                                    {"id": "favour-two", "characterIds": ["char-a", "char-b"], "advantagePermil": 1300},
                                    {"id": "favour-a", "characterIds": ["char-a"], "advantagePermil": 1300}],
        "Item": old["Item"] + [{"id": MANUAL, "type": 10001, "value": 1, "salePrice": 0, "description": ""}],
        "Condition": old["Condition"] + [
            {"id": "cd-dream-25-0320-play", "settings": [{"satisfyCondition": {"conditionId": "cd-clear-area-main-001"}}]},
            {"id": "cd-time", "settings": [{"term": {"nowAfter": "1", "nowBefore": "2"}}]},
            *({"id": name, "settings": [{}]} for name in dream_training._ALL_ANSWERS)],
        "EventMission": [{"id": MISSIONS, "missionIds": [row["id"] for row in event], "order": 1, "viewConditionId": "cd-time",
                          "unlockConditionId": "cd-dream-25-0320-play"}],
        "Mission": [*event, lasting],
        "Emblem": [*masters()["Emblem"], {"id": "emb-s", "autoProvideConditionId": "cd-dream-max-grade-s"}],
    }


def photo(snapshot, identity, level, *options, rarity=5, idol="char-a", **fields):
    rows = {name: _ability(name) for name in ABILITIES}
    row = snapshot.photos.add(photoId=identity, assetId="pic-" + identity, imageType=2, name=identity, rarity=rarity, level=level,
                              rerollable=True, shootingTime=NOW - DAY, focusCharacterId=idol, **fields)
    for name, colour in options:
        row.abilities.add(photoAbilityId=name, grade=colour, isAvailable=True,
                          effectValue=ability_value(rows[name], level, colour))
    return row


def reopen(game):
    """Read the masters again, as a restart does."""
    game.provider = provider(game, game.engine)
    game.app = game.kit.application(experimental_main_live=True, live_engine=game.engine)


@pytest.fixture
def training(game, monkeypatch):
    """The account after area 1 with twenty manuals, one base and three materials. The unit wears another photo."""
    quiet(monkeypatch, DreamTraining)
    for name, rows in dream_tables().items():
        (game.master / (name + ".json")).write_text(json.dumps(rows))
        game.rows[name] = rows
    reopen(game)

    def edit(snapshot):
        snapshot.user.managerLevel, snapshot.user.managerExp, snapshot.user.lastLoginTime = 9, 80, NOW - DAY
        snapshot.areas.add(areaId="area-main-001", clearQuestCount=3, lastClearedTime=NOW - DAY)
        for number in (1, 2, 3):
            snapshot.quests.add(questId=f"qt-main-1-001-{number:02}", lastClearedTime=NOW - DAY)
        snapshot.items.add(itemId=MANUAL, amount=20)
        photo(snapshot, "base", 60, ("vocal", 5), ("rise", 3), ("mental", 1), ("sing", 1), ("dance", 1))
        photo(snapshot, "like", 55, ("vocal", 9), ("rise", 2), ("sing", 1), ("mental", 1), ("dance", 1))
        photo(snapshot, "plain", 60, ("dance", 4), ("mental", 4), rarity=4)
        photo(snapshot, "great", 180, ("vocal", 10), ("sing", 1))
        photo(snapshot, "worn", 60, ("dance", 4))
        snapshot.deckPositions[0].photoIds.append("worn")
        for card in snapshot.cards:
            card.photoEquipableCount = card.basePhotoEquipableCount = 2
        snapshot.user.nextPhotoImageIds.append("next")
    change(game, edit)
    game.engine.score = 10 ** 9
    return game


def ask(game, path, **fields):
    return game.kit.rpc(path, None, **fields)


def act(game, path, identity="1", **fields):
    return game.kit.rpc(path, identity, basePhotoId=fields.pop("base", "base"), **fields)


def generate(game, material="like", identity="1", base="base"):
    return act(game, GENERATE, identity, base=base, materialPhotoId=material)


def play(game, identity, base="base"):
    return act(game, START, identity, base=base, deckNumber=1, buddyDeckName="Saved unit")


def skip(game, number, identity="2", base="base"):
    return act(game, SKIP, identity, base=base, deckNumber=1, questNumber=number)


def refused(game, code, detail, path, identity="99", **fields):
    failure = game.kit.refused(code, game.kit.rpc, path, identity, **fields)
    assert detail in failure.details, failure


def owned(game, identity):
    return next((row for row in current(game).photos if row.photoId == identity), None)


def values(row):
    return [option.effectValue for option in row.abilities]


def manuals(game):
    return sum(row.amount for row in current(game).items if row.itemId == MANUAL)


def document(game):
    return game.kit.context.document("dream")


def prove(game, difficulty):
    """Clear a main live of this difficulty, which lets the stages up to it be skipped."""
    change(game, lambda snapshot: snapshot.quests.add(questId=f"qt-Vocal-{difficulty:03}", lastClearedTime=NOW - 1))


def login(game, identity):
    return game.kit.send(game.app, "/api.Home/Login", request_id=identity)


# When it is there

def test_without_the_live_switch_nothing_is_there(training):
    training.kit.context.live_engine = None
    feature = training.kit.context.feature(DreamTraining)
    assert not feature.emits and not feature.answers and not feature.tutorials
    assert feature.mission_period(MISSIONS, current(training), NOW) is None
    for path in (TOP, MATERIALS, QUESTS, GENERATE, START, SKIP, RESET, ASSETS, LEVELS):
        assert training.kit.routes.handle(path, b"", "1") is None
    app = training.kit.application()
    training.kit.send(app, "/api.Home/Login")
    assert not training.kit.send(app, "/api.Home/Enter").eventInfo.HasField("dreamInfo") and document(training) is None


@pytest.mark.parametrize("table, rows", [("EventMission", []), ("Item", masters()["Item"]),
                                         ("Condition", tables()["Condition"])])
def test_masters_without_the_season_turn_it_off(training, table, rows):
    (training.master / (table + ".json")).write_text(json.dumps(rows))
    reopen(training)
    for path in (TOP, GENERATE, RESET, LEVELS):
        refused(training, RpcCode.FAILED_PRECONDITION, "no season", path)
    assert training.kit.routes.handle(ASSETS, b"", None) is None
    login(training, "1")
    assert document(training) is None and not training.kit.context.feature(DreamTraining).answers
    assert not training.kit.send(training.app, "/api.Home/Enter").eventInfo.HasField("dreamInfo")


@pytest.mark.parametrize("switched_on", [True, False])
def test_home_opens_with_a_private_capture_that_does_not_fit(training, switched_on):
    (training.master.parent / "dream-private-catalog.json").write_text("not a capture of this account")
    app = training.kit.application(experimental_main_live=switched_on, live_engine=object() if switched_on else None)
    training.kit.send(app, "/api.Home/Login", request_id="1")
    home = training.kit.send(app, "/api.Home/Enter")
    assert home.currentMainAreaId and home.eventInfo.HasField("dreamInfo") is switched_on
    if not switched_on:  # The training itself still says that the capture is not the right one.
        with pytest.raises(RpcFailure, match="read-only entry"):
            training.kit.send(app, TOP)


@pytest.mark.parametrize("now, start", [
    ((2026, 12, 15, 11, 59, 59), (2026, 11)), ((2026, 12, 15, 12, 0, 0), (2026, 12)), ((2027, 1, 1, 0, 0, 0), (2026, 12)),
    ((2027, 1, 15, 12, 0, 0), (2027, 1)), ((2026, 10, 20, 3, 0, 0), (2026, 10))])
def test_a_season_lasts_from_the_fifteenth_at_noon(now, start):
    import datetime
    jst = datetime.timezone(datetime.timedelta(hours=9))
    stamp = lambda *parts: int(datetime.datetime(*parts, tzinfo=jst).timestamp() * 1000)
    year, month = start
    after = (year + month // 12, month % 12 + 1)
    assert season(stamp(*now)) == (stamp(year, month, 15, 12), stamp(*after, 15, 12) - 1000)


def test_the_captured_season_is_met_exactly():
    assert season(1792033200000) == season(1794711599000) == (1792033200000, 1794711599000)


# Home and the first screen

def gifts(game):
    return [(row.resourceId, row.amount, row.limitTime) for row in game.kit.send(game.app, "/api.Gift/List").gifts
            if row.resourceId == MANUAL]


def test_every_season_brings_five_manuals_once(training):
    start, end = season(NOW)
    login(training, "1")
    login(training, "2")
    assert gifts(training) == [(MANUAL, 5, end)]
    training.kit.now = end + 1000 + 40 * DAY  # One season without a login brings nothing later.
    login(training, "3")
    assert gifts(training) == [(MANUAL, 5, season(training.kit.now)[1])]
    for moment in (NOW, start - 1, end + 2000, end + 1000 + 41 * DAY):
        training.kit.now = moment
        login(training, str(moment))
        assert document(training)["season"] == season(end + 1000 + 40 * DAY)[0]
    assert len(training.kit.context.document("gifts")["list"]) == 1 + sum(
        row["resource"] != MANUAL for row in training.kit.context.document("gifts")["list"])


def test_the_gift_comes_before_the_event_opens(training):
    change(training, lambda snapshot: (snapshot.ClearField("areas"), snapshot.ClearField("quests")))
    login(training, "1")
    assert len(gifts(training)) == 1
    info = training.kit.send(training.app, "/api.Home/Enter").eventInfo.dreamInfo
    assert not info.isUnlocked and info.unlockConditionId == "cd-dream-25-0320-play"
    refused(training, RpcCode.FAILED_PRECONDITION, "area 16", GENERATE, basePhotoId="base", materialPhotoId="like")
    with pytest.raises(RpcFailure, match="area 16"):
        ask(training, TOP)


def test_home_shows_the_running_season(training):
    info = training.kit.send(training.app, "/api.Home/Enter").eventInfo.dreamInfo
    assert (info.startTime, info.endTime) == season(NOW)
    assert (info.name, info.assetId, info.bannerAssetId, info.order) == (
        "Training", "event-dream-defalut", "img_banner_l_event-dream-defalut", 60)
    assert info.isUnlocked and not info.isReceivableLoginReward
    # Home looks this mission event up without a check (0x56156c8).
    assert info.eventMissionId in training.kit.context.catalog.ids("EventMission") and info.generateAreaItemId == MANUAL


def test_the_first_screen_lists_every_photo_of_four_stars(training):
    def edit(snapshot):
        photo(snapshot, "three", 60, ("vocal", 1), rarity=3)
        photo(snapshot, "imported", 60, ("vocal", 1), isDreamBase=True)
        photo(snapshot, "strange", 60).abilities.add(photoAbilityId="unknown", effectValue=1)
        photo(snapshot, "collaboration", 60, ("vocal", 1)).assetId = "phot-clb-mission-2304"
    change(training, edit)
    generate(training)
    reply = ask(training, TOP)
    rows = {row.photoId: row for row in reply.dreamUserPhotos}
    # A trained photo without an area would be an empty area; it is left out and stays as it is.
    assert set(rows) == {"base", "plain", "great", "worn", "strange", "collaboration"}
    assert {name for name, row in rows.items() if row.isDisableGenerateArea} == {"strange", "collaboration"}
    assert {name for name, row in rows.items() if row.maxQuestNumber} == {"base"}
    info = reply.seasonInfo
    assert (info.id, info.startTime, info.endTime) == ("dream-26-10", *season(NOW)) and info.generateAreaItemId == MANUAL
    # The help buttons read this banner without a check (0x5914bc4). No official web address is sent.
    for notice in (info.noticeInfo, reply.growthPermilNoticeInfo):
        assert notice.bannerAssetId == "img_banner_l_event-dream-defalut" and not notice.linkDetail and not notice.linkType
    assert info.eventMissionInfo.id == MISSIONS and info.eventMissionInfo.unlocked
    assert {row.missionId: row.progress for row in info.eventMissionInfo.userMissions} == {
        "generate": 1, "clears": 0, "level": 0, "grade": 0}


def test_unit_looks_without_a_quest(training):
    reply = ask(training, ASSETS, deckNumber=1)
    assert [row.characterId for row in reply.characterAssets] == ["char-" + name for name in "abcde"]
    for unknown in (0, 7):
        with pytest.raises(RpcFailure):
            ask(training, ASSETS, deckNumber=unknown)
    request = training.schema.request_type(ASSETS)(questId="qt-main-1-001-01", deckNumber=1)
    assert training.kit.routes.handle(ASSETS, request.SerializeToString(), None) is None  # The older handler knows quests.


# The material

PROTECTED = {
    "a locked photo": lambda snapshot, row: setattr(row, "locked", True),
    "business card": lambda snapshot, row: setattr(snapshot.profile, "favoritePhotoId", "like"),
    "a unit wears": lambda snapshot, row: snapshot.deckPositions[3].photoIds.append("like"),
    "a photo that a unit": lambda snapshot, row: snapshot.leagueDeckPositions.add(position=1).photoIds.append("like"),
    "trained photo": lambda snapshot, row: setattr(row, "isDreamBase", True),
    "obtained again": lambda snapshot, row: setattr(row, "imageType", 1),
    "four stars": lambda snapshot, row: setattr(row, "rarity", 3),
    "retouched": lambda snapshot, row: setattr(row, "photoRecipeId", "recipe"),
    "are unknown": lambda snapshot, row: setattr(row.abilities[0], "photoAbilityId", "new"),
}


@pytest.mark.parametrize("reason", PROTECTED)
def test_a_protected_photo_is_never_used_up(training, reason):
    listed = lambda: {row.photoId for row in ask(training, MATERIALS, basePhotoId="base").userMaterialPhotos}
    assert listed() == {"like", "plain", "great"}
    change(training, lambda snapshot: PROTECTED[reason](snapshot, next(
        row for row in snapshot.photos if row.photoId == "like")))
    assert listed() == {"plain", "great"}
    refused(training, RpcCode.FAILED_PRECONDITION, reason, GENERATE, basePhotoId="base", materialPhotoId="like")


@pytest.mark.parametrize("base, material, detail", [
    ("base", "base", "own material"), ("base", "worn", "wears"), ("base", "", "owned photo"), ("base", "nobody", "owned photo"),
    ("", "like", "owned photo"), ("nobody", "like", "owned photo")])
def test_only_two_owned_photos_make_an_area(training, base, material, detail):
    code = RpcCode.INVALID_ARGUMENT if "owned" in detail else RpcCode.FAILED_PRECONDITION
    refused(training, code, detail, GENERATE, basePhotoId=base, materialPhotoId=material)


@pytest.mark.parametrize("detail, edit", [
    ("needs four stars", lambda row: setattr(row, "rarity", 3)), ("are unknown", lambda row: row.ClearField("abilities")),
    ("mission photo", lambda row: setattr(row, "assetId", "phot-clb-mission-2304"))])
def test_an_unfit_base_is_refused(training, detail, edit):
    change(training, lambda snapshot: edit(snapshot.photos[0]))
    refused(training, RpcCode.FAILED_PRECONDITION, detail, GENERATE, basePhotoId="base", materialPhotoId="like")
    refused(training, RpcCode.FAILED_PRECONDITION, detail, MATERIALS, basePhotoId="base")


def test_the_material_of_another_area_is_out_of_reach(training):
    generate(training, "like")
    refused(training, RpcCode.INVALID_ARGUMENT, "owned photo", GENERATE, "2", basePhotoId="great", materialPhotoId="like")
    refused(training, RpcCode.FAILED_PRECONDITION, "trained photo", GENERATE, "3", basePhotoId="great", materialPhotoId="base")
    refused(training, RpcCode.FAILED_PRECONDITION, "an area already", GENERATE, "4", basePhotoId="base", materialPhotoId="great")
    with pytest.raises(RpcFailure, match="an area already"):
        ask(training, MATERIALS, basePhotoId="base")


def test_retouched_photos_train_retouched_ones(training):
    def edit(snapshot):
        for row in snapshot.photos:
            if row.photoId in ("base", "great"):
                row.photoRecipeId = "recipe-" + row.photoId
    change(training, edit)
    assert [row.photoId for row in ask(training, MATERIALS, basePhotoId="base").userMaterialPhotos] == ["great"]
    generate(training, "great")
    assert owned(training, "base").dreamMaterialPhotoRecipeId == "recipe-great"


PREVIEW = ("areaRankType", "areaRankPlus", "maxQuestNumber", "rankPoint", "maxGrowthPermil", "attributeInfo")


@pytest.mark.parametrize("base", ["base", "plain"])
def test_the_preview_is_exactly_the_area(training, base):
    shown = {row.photoId: row for row in ask(training, MATERIALS, basePhotoId=base).userMaterialPhotos}
    assert len(shown) == 3
    saved = training.state.snapshot("player")[0]
    for number, (material, row) in enumerate(shown.items()):
        training.state.save_snapshot("player", saved, training.schema.fingerprint, starter_version=5)
        before, count = owned(training, base), manuals(training)
        area = generate(training, material, str(100 + number), base).dreamUserPhoto
        assert [getattr(row, name) for name in PREVIEW] == [getattr(area, name) for name in PREVIEW]
        assert count - manuals(training) == row.generateAreaItemConsumptionAmount > 0
        options = len(before.abilities)
        assert list(row.enhancePlanAbilities)[:options] == list(area.abilities)
        # The list sorts by option 1 to 5 and reads that place without a check (0x5435828).
        assert len(row.enhancePlanAbilities) == 5 and not any(
            option.maxEffectValue or option.photoAbilityId for option in list(row.enhancePlanAbilities)[options:])
        # The gauges divide by the last value (0x54205d8) and are matched by identity (0x542131c).
        assert all(option.maxDisplayValue >= option.maxEffectValue > 0 for option in area.abilities)
        assert [option.photoAbilityId for option in area.abilities] == [option.photoAbilityId for option in before.abilities]
        assert row.maxGrowthPermil >= 100  # Less would hide the grade and the stages (0x542dbe0).
        # And after every stage the photo has what the preview promised.
        prove(training, 300)
        skip(training, area.maxQuestNumber, str(200 + number), base)
        assert values(owned(training, base)) == [option.maxEffectValue for option in area.abilities]


def test_an_area_takes_the_manuals_and_the_material_and_nothing_else(training):
    before = current(training)
    reply = generate(training)
    after, area = current(training), reply.dreamUserPhoto
    assert_reply_covers_changes(before, after, reply)
    assert [row.photoId for row in reply.commonResponse.deletedData.photos] == ["like"] and owned(training, "like") is None
    assert manuals(training) == 18 and after.totalCount.dreamAreaGenerateCount == 1
    base, old = owned(training, "base"), next(row for row in before.photos if row.photoId == "base")
    assert (base.isDreamBase, base.dreamMaterialPhotoRarity, base.dreamMaterialPhotoLevel) == (True, 5, 55)
    assert values(base) == values(old)
    assert (area.generatedTime, area.lastChallengedTime, area.clearQuestNumber, area.maxQuestNumber) == (NOW, 0, 0, 20)
    changed = {field.name for field in before.DESCRIPTOR.fields if getattr(before, field.name) != getattr(after, field.name)}
    assert changed == {"items", "photos", "missions", "totalCount"}


def test_a_lost_reply_never_takes_a_second_photo(training):
    first, saved = generate(training), dump(training)
    assert generate(training) == first and dump(training) == saved
    for fields in ({"materialPhotoId": "great"}, {"materialPhotoId": "plain"}):
        refused(training, RpcCode.INVALID_ARGUMENT, "already used", GENERATE, "1", basePhotoId="base", **fields)
    training.kit.reopen()
    training.kit.context.live_engine = training.engine
    assert generate(training) == first and dump(training) == saved
    refused(training, RpcCode.INVALID_ARGUMENT, "x-app-request-id", GENERATE, None, basePhotoId="great", materialPhotoId="plain")


def test_too_few_manuals_are_refused(training):
    change(training, lambda snapshot: setattr(next(row for row in snapshot.items if row.itemId == MANUAL), "amount", 1))
    refused(training, RpcCode.FAILED_PRECONDITION, "not enough", GENERATE, basePhotoId="base", materialPhotoId="like")


def test_a_full_document_is_refused_before_a_photo_is_gone(training, monkeypatch):
    monkeypatch.setattr(dream_training, "MOST_AREAS", 1)
    generate(training)
    refused(training, RpcCode.FAILED_PRECONDITION, "too many areas", GENERATE, "2", basePhotoId="great", materialPhotoId="plain")


# The stages

def test_the_stage_list(training):
    generate(training)
    prove(training, 60)
    reply = ask(training, QUESTS, basePhotoId="base")
    rows = list(reply.questInfos)
    assert [row.questNumber for row in rows] == list(range(1, 21)) and (reply.clearQuestNumber, reply.maxQuestNumber) == (0, 20)
    assert [row.difficultyLevel for row in rows] == sorted(row.difficultyLevel for row in rows)
    assert [row.isPlayable for row in rows] == [True] + [False] * 19 and not any(row.cleared for row in rows)
    # An unbroken run from the next stage on (0x54415c0), up to the hardest main live that is cleared.
    assert [row.isSkipAvailable for row in rows] == [row.difficultyLevel <= 60 for row in rows] and rows[2].isSkipAvailable
    master = training.kit.context.catalog.ids("Quest")[document(training)["areas"]["base"]["stages"].split(" ")[0]]
    assert (rows[0].musicId, rows[0].musicChartPatternId, rows[0].stageId, rows[0].clearScore) == (
        master["musicId"], master["musicChartPatternId"], master["stageId"], int(master["clearScore"]))
    assert rows[0].questAudienceAdvantageId == "audience" and rows[0].questCharacterAdvantageId == "favour-a"
    assert (rows[0].liveSkipType, rows[0].beatVocalWeightPermil) == (2, 600)
    start, options = values(owned(training, "base")), len(owned(training, "base").abilities)
    for row in rows:
        assert len(row.userPhotoAbilityUpInfos) == options
        assert [info.afterEffectValue - info.upEffectValue for info in row.userPhotoAbilityUpInfos] == start
    skip(training, 3)
    rows = list(ask(training, QUESTS, basePhotoId="base").questInfos)
    assert [row.cleared for row in rows[:5]] == [True, True, True, False, False]
    assert not any(row.isSkipAvailable or row.isPlayable for row in rows[:3]) and rows[3].isPlayable
    assert all(info.upEffectValue == 0 for info in rows[1].userPhotoAbilityUpInfos)


def _without_training(snapshot):
    """What a stage must leave alone."""
    copy = type(snapshot)()
    copy.CopyFrom(snapshot)
    for name in ("photos", "characterMusics", "musics", "missions", "notifications", "items"):
        copy.ClearField(name)
    return copy


def test_a_won_stage_raises_the_photo_and_the_song_and_nothing_else(training, monkeypatch):
    generate(training)
    seen, before = [], current(training)
    monkeypatch.setattr(DreamTraining, "settle", lambda self, tx: seen.extend(
        (event.name, dict(event.values)) for event in tx.events))
    training.kit.now += HOUR
    reply, after = play(training, "2"), current(training)
    assert_reply_covers_changes(before, after, reply)
    assert reply.result.cleared and (reply.clearedQuestNumber, reply.maxQuestNumber) == (1, 20)
    quest = training.kit.context.catalog.ids("Quest")[reply.result.detailLogId]
    assert seen == [("dream_clear", {"count": 1, "level": quest["difficultyLevel"]})]  # Never live_clear.
    assert _without_training(before) == _without_training(after)
    assert [row.musicId for row in after.musics] == [quest["musicId"]]
    assert {row.characterId: row.masteryPoint for row in after.characterMusics} == {"char-" + name: 1 for name in "abcde"}
    assert [(row.resourceType, row.amount) for row in reply.musicMasteryRewards] == [(15, 10)] * 4
    area, photo_row = reply.dreamUserPhoto, owned(training, "base")
    assert (area.clearQuestNumber, area.lastChallengedTime) == (1, NOW + HOUR)
    changes = list(reply.abilityChangeInfos)
    assert [row.afterEffectValue for row in changes] == values(photo_row)
    assert [row.beforeEffectValue for row in changes] == values(next(row for row in before.photos if row.photoId == "base"))
    assert [row.maxEffectValue for row in changes] == [row.maxEffectValue for row in area.abilities]
    # The gauges: untrained = stored - trained part, now = stored value (0x54204d4).
    assert [row.totalEnhancedEffectValue for row in area.abilities] == [
        row.afterEffectValue - row.beforeEffectValue for row in changes]
    assert [(row.rankType, row.thresholdScore) for row in reply.rankPatterns][1:] == [(2, int(quest["clearScore"])), (1, 0)]


def test_the_idol_of_the_photo_has_the_original_advantage(training):
    generate(training)
    play(training, "2")
    prepared = training.engine.calls[-1]
    assert [row.get("character_advantage_permil") for row in prepared["cards"]] == [1300, None, None, None, None]
    change(training, lambda snapshot: setattr(next(
        row for row in snapshot.photos if row.photoId == "base"), "focusCharacterId", "char-e"))
    play(training, "3")
    assert not any("character_advantage_permil" in row for row in training.engine.calls[-1]["cards"])
    assert not ask(training, QUESTS, basePhotoId="base").questInfos[0].questCharacterAdvantageId


def test_a_lost_stage_changes_nothing_but_the_time(training):
    generate(training)
    training.engine.score, before, areas = 1, current(training), document(training)["areas"]
    training.kit.now += HOUR
    reply = play(training, "2")
    assert not reply.result.cleared and not reply.abilityChangeInfos and not reply.musicMasteryRewards
    assert current(training) == before
    # The game replaces its own row with this one, also with an empty one (0x543bd30).
    assert reply.dreamUserPhoto.photoId == "base" and len(reply.dreamUserPhoto.abilities) == 5
    assert (reply.dreamUserPhoto.clearQuestNumber, reply.dreamUserPhoto.maxQuestNumber, reply.clearedQuestNumber) == (0, 20, 0)
    areas["base"]["challenged"] = NOW + HOUR
    assert document(training)["areas"] == areas


def test_a_repeated_stage_is_the_same_reply(training):
    generate(training)
    first, saved = play(training, "2"), dump(training)
    assert play(training, "2") == first and dump(training) == saved and len(training.engine.calls) == 1
    assert play(training, "3").clearedQuestNumber == 2


def test_an_area_ends_with_its_last_stage(training):
    area = generate(training).dreamUserPhoto
    seen = [values(owned(training, "base"))]
    for number in range(1, 21):
        shown = ask(training, QUESTS, basePhotoId="base").questInfos[number - 1]
        reply = play(training, str(100 + number))
        seen.append(values(owned(training, "base")))
        assert reply.clearedQuestNumber == number and seen[-1] == [
            info.afterEffectValue for info in shown.userPhotoAbilityUpInfos]
    assert all(after >= before for old, new in zip(seen, seen[1:]) for before, after in zip(old, new))
    assert seen[-1] == [option.maxEffectValue for option in area.abilities]
    last = ask(training, TOP).dreamUserPhotos[0]
    assert last.clearQuestNumber == last.maxQuestNumber == 20 and last.currentGrowthPermil == last.maxGrowthPermil
    refused(training, RpcCode.FAILED_PRECONDITION, "every stage", START, basePhotoId="base", deckNumber=1)
    refused(training, RpcCode.FAILED_PRECONDITION, "cannot be skipped", SKIP, basePhotoId="base", deckNumber=1, questNumber=20)


def test_a_trained_photo_counts_in_a_live(training):
    change(training, lambda snapshot: snapshot.deckPositions[1].photoIds.append("base"))
    generate(training)
    play(training, "2")
    first = performer(training.schema, training.engine.calls[-1]).userDeck.cards[1]
    prove(training, 300)
    skip(training, 19, "3")
    play(training, "4")
    last = performer(training.schema, training.engine.calls[-1]).userDeck.cards[1]
    assert last.vocal > first.vocal
    # The last stage has brought the level of its skill, which the next live would use.
    assert [skill.skillLevel for skill in last.skills if skill.skillId == "photo-sing"] == [1]
    assert values(owned(training, "base"))[3] == 2


def test_skipped_stages_teach_every_song(training):
    generate(training)
    prove(training, 100)
    training.kit.mutate(lambda tx: gift_box.post(tx, [Resource(ITEM, MANUAL, 1)], 1))
    stages, before = document(training)["areas"]["base"]["stages"].split(" "), current(training)
    reply, after = skip(training, 6), current(training)
    assert_reply_covers_changes(before, after, reply)
    assert not training.engine.calls and (reply.clearedQuestNumber, reply.maxQuestNumber) == (6, 20)
    masters_ = training.kit.context.catalog.ids("Quest")
    songs = [masters_[name]["musicId"] for name in stages[:6]]
    assert {row.musicId for row in after.musics} == set(songs) == {row.musicId for row in reply.skipMusicMasteryRewardInfos}
    assert {(row.characterId, row.musicId): row.masteryPoint for row in after.characterMusics} == {
        ("char-" + name, song): songs.count(song) for name in "abcde" for song in songs}
    for row in reply.skipMusicMasteryRewardInfos:
        # Level 2 needs one point, and only four idols have a reward for it.
        assert row.totalStoneAmount == 40 and list(row.characterIds) == ["char-" + name for name in "abcde"]
    # One gift for all of them, with the fourteen days that a live gives.
    stones = [row for row in training.kit.context.document("gifts")["list"] if row["kind"] == 15 and row["limit"]]
    assert [(row["amount"], row["limit"]) for row in stones] == [(40 * len(set(songs)), NOW + 14 * DAY)]
    assert [row["resource"] for row in training.kit.context.document("gifts")["list"]].count(MANUAL) == 1
    assert _without_training(before) == _without_training(after)
    assert [row.afterEffectValue for row in reply.abilityChangeInfos] == values(owned(training, "base"))
    clears = next(row for row in after.missions if row.missionId == "clears")
    assert clears.progress == 5  # Six, up to its last step.


def test_only_the_proven_stages_can_be_skipped(training):
    generate(training)
    refused(training, RpcCode.FAILED_PRECONDITION, "cannot be skipped", SKIP, basePhotoId="base", deckNumber=1, questNumber=1)
    prove(training, 60)
    last = sum(row.isSkipAvailable for row in ask(training, QUESTS, basePhotoId="base").questInfos)
    assert 0 < last < 20
    for number in (last + 1, 21, 0, -1):
        refused(training, RpcCode.FAILED_PRECONDITION, "cannot be skipped", SKIP, basePhotoId="base", deckNumber=1,
                questNumber=number)
    # A daily live proves nothing here, however hard it is.
    training.kit.context.catalog.ids("Quest")["daily-gold-1"]["difficultyLevel"] = 300
    change(training, lambda snapshot: snapshot.quests.add(questId="daily-gold-1", lastClearedTime=NOW))
    assert last == sum(row.isSkipAvailable for row in ask(training, QUESTS, basePhotoId="base").questInfos)
    first, saved = skip(training, last), dump(training)
    assert skip(training, last) == first and dump(training) == saved
    refused(training, RpcCode.FAILED_PRECONDITION, "cannot be skipped", SKIP, basePhotoId="base", deckNumber=1, questNumber=last)


@pytest.mark.parametrize("path", [START, SKIP])
def test_a_unit_of_the_player_is_needed(training, path):
    generate(training)
    prove(training, 300)
    more = {"questNumber": 1} if path == SKIP else {}
    for number in (0, -1, 5):
        refused(training, RpcCode.INVALID_ARGUMENT, "saved unit", path, basePhotoId="base", deckNumber=number, **more)
    change(training, lambda snapshot: snapshot.deckPositions.__delitem__(4))
    refused(training, RpcCode.FAILED_PRECONDITION, "", path, basePhotoId="base", deckNumber=1, **more)


def test_nobody_is_borrowed(training):
    generate(training)
    buddy = [{"position": 1, "cardId": "card-a-3", "buddyUserId": "somebody"}]
    refused(training, RpcCode.UNIMPLEMENTED, "borrowed", START, basePhotoId="base", deckNumber=1, userBuddyDeckPositions=buddy)
    refused(training, RpcCode.UNIMPLEMENTED, "borrowed", START, basePhotoId="base", deckNumber=1, buddyDeckName="Another unit")
    refused(training, RpcCode.UNIMPLEMENTED, "borrowed", ASSETS, deckNumber=1, userBuddyDeckPositions=buddy)


def test_a_failed_calculation_changes_nothing(training):
    generate(training)
    training.engine.mutation = lambda result: setattr(result, "cleared", not result.cleared)
    refused(training, RpcCode.INTERNAL, "inconsistent", START, basePhotoId="base", deckNumber=1)


# The reset

def test_a_reset_returns_the_photo_and_the_first_values(training):
    before = current(training)
    generate(training)
    prove(training, 300)
    skip(training, 12)
    held = current(training)
    reply, after = act(training, RESET, "9"), current(training)
    assert_reply_covers_changes(held, after, reply)
    key = lambda row: row.photoId
    assert sorted(after.photos, key=key) == sorted(before.photos, key=key)
    # The game does not ask again; it takes the base from this row (0x5457264).
    assert sorted(row.photoId for row in reply.commonResponse.updatedData.photos) == ["base", "like"]
    assert manuals(training) == 18 and document(training)["areas"] == {}
    saved = dump(training)
    assert act(training, RESET, "9") == reply and dump(training) == saved
    refused(training, RpcCode.FAILED_PRECONDITION, "no area", RESET, basePhotoId="base")
    assert generate(training, "like", "10").dreamUserPhoto.clearQuestNumber == 0


def test_the_name_and_the_lock_of_a_base_stay_after_a_reset(training):
    generate(training)
    def edit(snapshot):
        row = next(row for row in snapshot.photos if row.photoId == "base")
        row.name, row.locked = "New name", True
    change(training, edit)
    act(training, RESET, "2")
    assert (owned(training, "base").name, owned(training, "base").locked) == ("New name", True)


@pytest.mark.parametrize("path, fields", [
    (QUESTS, {}), (START, {"deckNumber": 1}), (SKIP, {"deckNumber": 1, "questNumber": 1}), (RESET, {}), (LEVELS, {})])
def test_an_imported_trained_photo_is_left_alone(training, path, fields):
    change(training, lambda snapshot: photo(snapshot, "imported", 60, ("vocal", 1), isDreamBase=True))
    for identity in ("imported", "great"):
        refused(training, RpcCode.FAILED_PRECONDITION, "no area on this server", path, basePhotoId=identity, **fields)
    refused(training, RpcCode.INVALID_ARGUMENT, "owned photo", path, basePhotoId="nobody", **fields)


def test_the_material_of_a_missing_base_comes_back(training):
    material = owned(training, "like")
    generate(training)
    change(training, lambda snapshot: snapshot.photos.__delitem__(0))
    login(training, "2")
    assert owned(training, "like") == material and document(training)["areas"] == {}


def test_a_damaged_material_does_not_refuse_the_login(training):
    generate(training)
    def damage(saved):
        saved["areas"]["base"]["material"] = base64.b64encode(b"\xff").decode()
        return saved
    training.kit.context.note("dream", damage)
    refused(training, RpcCode.FAILED_PRECONDITION, "damaged", RESET, basePhotoId="base")
    change(training, lambda snapshot: snapshot.photos.__delitem__(0))
    login(training, "2")
    assert set(document(training)["areas"]) == {"base"}


def test_an_area_of_another_photo_is_refused(training):
    generate(training)
    change(training, lambda snapshot: snapshot.photos[0].abilities.__delitem__(0))
    refused(training, RpcCode.FAILED_PRECONDITION, "does not fit", START, basePhotoId="base", deckNumber=1)


def test_the_picture_of_the_material_stays_with_the_account(training):
    pictures = lambda: photo_store.album(current(training), training.kit.context.document)
    assert "pic-like" in pictures().photos
    generate(training)
    assert "pic-like" not in pictures().photos and pictures().kept == {"pic-like"}
    act(training, RESET, "2")
    assert "pic-like" in pictures().photos and not pictures().kept
    change(training, lambda snapshot: setattr(next(
        row for row in snapshot.photos if row.photoId == "like"), "imageType", 3))
    generate(training, "like", "3")
    assert not pictures().kept  # A picture that the game made itself was never a file of the server.


def test_an_account_zip_takes_the_area_and_the_picture_along(training, tmp_path):
    root, material = training.kit.state.path.parent, owned(training, "like")
    files = {"pic-like": jpeg(fill=b"1"), "pic-like_t": jpeg(8, 8, b"1")}
    folder = PictureFolder(root, False, "player")
    for name, raw in files.items():
        folder.put(name, raw)
    folder.finish(["pic-like"])
    identity = training.state.profile("player")
    change(training, lambda snapshot: snapshot.userPublic.MergeFrom(type(snapshot.userPublic)(
        serverUserId=identity["server_id"], publicUserId=identity["public_id"])))
    training.state.mutate_snapshot("player", training.schema.fingerprint, lambda raw: raw, setting_info=b"")
    generate(training)
    won = play(training, "2")
    phone, tablet = (AccountManager(place, schema=training.schema) for place in (root, tmp_path / "tablet"))
    account = lambda manager, name: next(row for row in manager.command("accounts_status", {})["status"]["accounts"]
                                         if (row["mode"], row["profile"]) == ("normal", name))
    path = phone.command("accounts_export", {"mode": "normal", "profile": "player",
                                             "expected_revision": account(phone, "player")["revision"]})["path"]
    token = tablet.command("accounts_preview", {"path": str(path)})["token"]
    tablet.command("accounts_import", {"mode": "normal", "profile": "player", "token": token, "replace": False})
    training.provider = provider(training, training.engine, State(tmp_path / "tablet" / "state.db"))
    assert ask(training, QUESTS, basePhotoId="base").clearQuestNumber == 1
    assert play(training, "2") == won  # The reply that got lost comes along as well.
    act(training, RESET, "3")
    assert owned(training, "like") == material
    assert {name: PictureFolder(tmp_path / "tablet", False, "player").read(name) for name in files} == files


# A higher quality

def enhance(game, level, identity="base"):
    def run(tx):
        enhance_base(tx, next(row for row in tx.snapshot.photos if row.photoId == identity), level)
    return game.kit.mutate(run)


def levels(game):
    reply = ask(game, LEVELS, basePhotoId="base")
    return {row.level: [info.effectValue for info in row.effectValueInfos] for row in reply.levelInfos}


@pytest.mark.parametrize("cleared", [0, 1, 7, 19, 20])
def test_a_higher_quality_is_exactly_what_was_shown(training, cleared):
    generate(training)
    prove(training, 300)
    if cleared:
        skip(training, cleared)
    shown, saved = levels(training), training.state.snapshot("player")[0]
    areas, before = document(training), values(owned(training, "base"))
    assert list(shown) == list(range(65, 201, 5))
    for level in (65, 100, 175, 200):
        training.state.save_snapshot("player", saved, training.schema.fingerprint, starter_version=5)
        training.kit.context.note("dream", lambda _old: areas)
        held = current(training)
        reply, row = enhance(training, level), owned(training, "base")
        assert_reply_covers_changes(held, current(training), reply)
        assert values(row) == shown[level] and row.level == level
        assert all(new >= old for new, old in zip(shown[level], before))  # No quality takes growth away.
        assert row.dreamMaterialPhotoLevel == min(200, 55 + level - 60)
        area, old = document(training)["areas"]["base"], areas["areas"]["base"]
        assert area["cleared"] == cleared and area["stages"].split(" ")[:cleared] == old["stages"].split(" ")[:cleared]
        stages = ask(training, QUESTS, basePhotoId="base")
        assert stages.maxQuestNumber == len(stages.questInfos) == (20 if level < 100 else 25 if level == 100 else 50)
        rest = [row.difficultyLevel for row in stages.questInfos][cleared:]
        assert rest == sorted(rest)
        if stages.maxQuestNumber > cleared:
            skip(training, stages.maxQuestNumber, str(1000 + level))
        assert values(owned(training, "base")) == [
            option[1] + option[2] for option in document(training)["areas"]["base"]["options"]]


def test_a_raised_area_can_be_raised_again_and_still_be_reset(training):
    first = {name: owned(training, name) for name in ("base", "like")}
    generate(training)
    prove(training, 300)
    for number, level in enumerate((80, 120, 200)):
        skip(training, 5 * (number + 1), str(100 + number))
        before = values(owned(training, "base"))
        enhance(training, level)
        assert all(new >= old for new, old in zip(values(owned(training, "base")), before))
    assert ask(training, LEVELS, basePhotoId="base").levelInfos.__len__() == 0
    act(training, RESET, "9")
    rows = {row["id"]: row for row in training.rows["PhotoAbility"]}
    for name, level in (("base", 200), ("like", 195)):
        row, old = owned(training, name), first[name]
        assert row.level == level and not row.isDreamBase and not row.dreamMaterialPhotoLevel
        assert values(row) == [ability_value(rows[option.photoAbilityId], level, option.grade) for option in old.abilities]
        old.level = level
        for option, value in zip(old.abilities, values(row)):
            option.effectValue = value
        assert row == old


def test_stricter_rules_never_take_a_value_back(training, monkeypatch):
    generate(training)
    prove(training, 300)
    skip(training, 20)
    before = values(owned(training, "base"))
    monkeypatch.setattr(dream_training.dream_plan, "GROWTH", dict.fromkeys(dream_training.dream_plan.GROWTH, 1))
    for name in ("SAME_KIND", "SAME_OPTION", "FOR_EACH_GRADE"):
        monkeypatch.setattr(dream_training.dream_plan, name, 0)
    shown = levels(training)[65]
    enhance(training, 65)
    assert values(owned(training, "base")) == shown and all(new >= old for new, old in zip(shown, before))
    act(training, RESET, "3")


def test_only_a_higher_quality_of_an_area_is_accepted(training):
    generate(training)
    for level in (60, 55, 63, 205):
        training.kit.refused(RpcCode.INVALID_ARGUMENT, enhance, training, level)
    training.kit.refused(RpcCode.FAILED_PRECONDITION, enhance, training, 65, "great")
    training.kit.context.live_engine = None
    training.kit.refused(RpcCode.UNIMPLEMENTED, enhance, training, 65)


def test_a_value_that_is_not_from_the_table_never_falls(training):
    change(training, lambda snapshot: setattr(snapshot.photos[0].abilities[0], "effectValue", 1500))
    generate(training)
    assert levels(training)[65][0] == 1500 and levels(training)[200][0] == 2320


# Missions, titles and seasons

def mission(game, name):
    return next(((row.progress, row.statusType) for row in current(game).missions if row.missionId == name), None)


def test_the_missions_of_the_season_begin_again(training):
    generate(training)
    prove(training, 300)
    level = max(training.kit.context.catalog.ids("Quest")[name]["difficultyLevel"]
                for name in document(training)["areas"]["base"]["stages"].split(" ")[:4])
    skip(training, 4)
    assert (mission(training, "generate"), mission(training, "clears"), mission(training, "level")) == ((1, 2), (4, 2), (40, 2))
    assert level >= 40 and mission(training, "grade") is None
    before = manuals(training)
    training.kit.rpc("/api.Mission/Receive", "5", missionIds=["generate"])
    assert manuals(training) == before + 1 and mission(training, "generate") == (1, 4)
    start, end = season(NOW)
    training.kit.now = end + 1000
    rows = {row.missionId: (row.progress, row.statusType) for row in ask(training, TOP).seasonInfo.eventMissionInfo.userMissions}
    assert rows == {"generate": (0, 1), "clears": (0, 1), "level": (0, 1), "grade": (0, 1)}
    training.kit.rpc(GENERATE, "6", basePhotoId="great", materialPhotoId="plain")
    training.kit.rpc("/api.Mission/Receive", "7", missionIds=["generate"])
    # A clock that moves back does not open the first season's missions again.
    training.kit.now = NOW
    reply = ask(training, TOP)
    assert {row.missionId: row.statusType for row in reply.seasonInfo.eventMissionInfo.userMissions}["generate"] == 4
    with pytest.raises(RpcFailure):
        training.kit.rpc("/api.Mission/Receive", "8", missionIds=["generate"])


def test_grades_bring_their_missions_and_titles(training):
    generate(training)  # Difficulty 109.
    assert mission(training, "lasting-c") == (1, 2) and mission(training, "grade") is None
    titles = lambda: [row["resource"] for row in (training.kit.context.document("gifts") or {"list": []})["list"]]
    assert "emb-s" not in titles()
    change(training, lambda snapshot: photo(snapshot, "other", 65, ("vocal", 1)))
    generate(training, "great", "2", "other")  # Difficulty 233.
    assert mission(training, "grade") == (1, 2) and "emb-s" in titles()
    act(training, RESET, "3", base="other")
    feature = training.kit.context.feature(DreamTraining)
    asked = lambda name, now=NOW: feature.answer(name, current(training), now)
    # A reset area was made all the same, and the season ends for the season's grade alone.
    assert asked("cd-dream-max-grade-s") and not asked("cd-dream-max-grade-s1")
    assert asked("cd-dream-26-10-season-max-grade-a")
    generate(training, "plain", "4", "other")  # A smaller one later takes no grade back.
    assert document(training)["best"] == document(training)["seasonBest"] == 233
    assert not asked("cd-dream-26-10-season-max-grade-a", season(NOW)[1] + 1000)


def test_a_grade_counts_at_once_also_when_the_action_has_asked_before(training):
    feature, seen = training.kit.context.feature(DreamTraining), []

    def run(tx):
        seen.append(feature.answer("cd-dream-max-grade-c", tx.snapshot, NOW))
        tx.request.basePhotoId, tx.request.materialPhotoId = "base", "like"
        feature._generate(tx)
    training.kit.mutate(run, GENERATE)
    assert seen == [False] and mission(training, "lasting-c") == (1, 2)


def test_one_action_reads_the_document_once_for_all_grades(training, monkeypatch):
    generate(training)
    reads, load = [], type(training.kit.context).load
    monkeypatch.setattr(type(training.kit.context), "load", lambda self, name: reads.append(name) or load(self, name))
    ask(training, "/api.Mission/List")
    assert reads.count("dream") <= 2


# The document

GOOD = {"version": 1, "season": 5, "best": 100, "seasonOfBest": 5, "seasonBest": 90, "areas": {"p": {
    "generated": 1, "challenged": 0, "difficulty": 100, "cleared": 1, "from": 0, "attribute": 2, "rate": [200, 0],
    "options": [["vocal", 5, 2, 0]], "stages": "q1 q2", "material": "AAA=", "picture": ""}}}


def test_the_document_is_checked():
    check_dream(GOOD)
    def broken(**fields):
        return {**GOOD, "areas": {"p": {**GOOD["areas"]["p"], **fields}}}
    without = {name: value for name, value in GOOD["areas"]["p"].items() if name != "material"}
    wrong = [{**GOOD, "version": 2}, {**GOOD, "best": -1}, {**GOOD, "season": True}, {**GOOD, "more": 1}, {**GOOD, "areas": []},
             {name: value for name, value in GOOD.items() if name != "best"}, {**GOOD, "areas": {"": GOOD["areas"]["p"]}},
             {**GOOD, "areas": {"p": without}}, {**GOOD, "areas": {"p": 1}}, {}]
    wrong += [broken(**fields) for fields in (
        {"cleared": 3}, {"from": 2}, {"stages": ""}, {"stages": "q1 q1"}, {"stages": "q1  q2"}, {"stages": ["q1"]},
        {"material": "?"}, {"material": ""}, {"material": 1}, {"picture": None}, {"attribute": 4}, {"attribute": 0},
        {"options": [["vocal", 5, 2]]}, {"options": [["vocal", 5, 2, 3]]}, {"options": [[1, 5, 2, 0]]},
        {"options": [["vocal", -5, 2, 0]]}, {"options": ["vocal"]}, {"rate": [200]}, {"rate": [200, 201]}, {"rate": [200, "0"]},
        {"generated": -1}, {"difficulty": 1.5}, {"more": 1})]
    for document_ in wrong:
        with pytest.raises(ValueError):
            check_dream(document_)


def test_three_hundred_areas_fit_into_the_document():
    area = {**GOOD["areas"]["p"], "stages": " ".join(f"qt-main-1-{number:03}-{number:02}" for number in range(50)),
            "options": [["pab-active-skill-score-up_multiply_distribution-5", 10 ** 6, 10 ** 5, 10 ** 4]] * 5,
            "generated": NOW, "material": "A" * 1200, "picture": "00000000-0000-4000-8000-100000000000"}
    whole = {**GOOD, "areas": {f"00000000-0000-4000-8000-0000000{number:05}": area
                               for number in range(dream_training.MOST_AREAS)}}
    assert len(json.dumps(whole)) < 1024 * 1024
    check_dream(whole)
