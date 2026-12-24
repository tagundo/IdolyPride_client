"""Image training over the original masters, for every kind of account, and a stage with the real calculator.

IDOLY_TEST_MASTER_DIR or IDOLY_LIVE_MASTER_DIR names a current ``master-json``, IDOLY_LIVE_LIBRARY a locally
built live engine, and IDOLY_OFFICIAL_USER_GET_DIR a directory with official ``User.Get`` replies.
"""
import os
from pathlib import Path

import pytest

from idoly_local import dream_plan, dream_training, main_live_rules
from idoly_local.application import Application
from idoly_local.catalog import FixtureStore
from idoly_local.dream_training import MANUAL, DreamTraining, season
from idoly_local.gameplay import seed_starter_profile
from idoly_local.grants import ITEM, Resource
from idoly_local.live_engine import NativeLiveEngine
from idoly_local.live_input import _LATEST_MASTER_VERSION
from idoly_local.photo_create import PhotoCreation
from idoly_local.photo_manage import ADVANCE_FILM, film_prices
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import State
from feature_kit import DAY, Kit, assert_reply_covers_changes, schema as real_schema

NOW = 1_800_068_400_000  # 2027-01-16 12:00 JST, in the season after the last one of the masters.
DREAM = "/api.Dream/"
MATERIALS, GENERATE, QUESTS, START, SKIP, RESET = (DREAM + name for name in (
    "ListMaterialPhoto", "GenerateArea", "ListQuest", "StartQuest", "SkipQuest", "ResetArea"))
LEVELS = "/api.Photo/GetDreamBasePhotoEnhanceLevelInfos"
IDOLS = ("char-ktn", "char-skr", "char-rui", "char-rio", "char-kor", "")
_HOME_LOGIN, _HOME = "/api.Home/Login", "/api.Home/Enter"


class Client(Kit):
    """``send`` of the kit for an application over the original masters."""

    def __init__(self, app, now=NOW):
        self.app, self.schema, self.state, self.now, self.requests = app, app.schema, app.state, now, 1000
        app.features.context.now_ms = lambda: self.now

    def call(self, path, request_id=None, **fields):
        self.requests += 1
        return self.send(self.app, path, request_id or str(self.requests), **fields)

    @property
    def context(self):
        return self.app.features.context

    def edit(self, change):
        self.context.mutate("/api.Card/Enhance", b"", change)


@pytest.fixture
def start(tmp_path):
    root = os.environ.get("IDOLY_TEST_MASTER_DIR") or os.environ.get("IDOLY_LIVE_MASTER_DIR")
    if not root or (Path(root) / "!version.txt").read_text().strip() != _LATEST_MASTER_VERSION:
        pytest.skip("The current master-json is not configured")
    library = os.environ.get("IDOLY_LIVE_LIBRARY")
    engine = NativeLiveEngine(Path(library)) if library else object()

    def run(raw=None, media=False):
        schema, state = real_schema(), State(tmp_path / "state.db")
        if raw is None:
            seed_starter_profile(state, schema, "player", Path(root))
        else:
            state.save_snapshot("player", raw, schema.fingerprint, starter_version=0)
        return Client(Application(schema, state, FixtureStore(tmp_path / "fixtures", schema), "player", master_dir=Path(root),
                                  experimental_main_live=True, live_engine=engine, media_mode=media))
    return run


def progressed(client, areas=60, manager_level=140):
    """Let the account have cleared these main areas."""
    def change(tx):
        user = tx.snapshot.user
        for area in client.context.catalog.main_areas()[:areas]:
            if all(row.areaId != area["id"] for row in tx.snapshot.areas):
                tx.snapshot.areas.add(areaId=area["id"], clearQuestCount=len(area["questIds"]), lastClearedTime=NOW - DAY)
                for quest in area["questIds"]:
                    tx.snapshot.quests.add(questId=quest, lastClearedTime=NOW - DAY, highestScore=9, highestScoreTime=NOW - DAY)
        user.managerLevel = max(user.managerLevel, manager_level)
        user.managerExp = max(user.managerExp, next(int(row["requiredExp"]) for row in client.context.catalog.rows(
            "ManagerLevel") if row["level"] == manager_level))
        client.context.grants.grant(tx, [Resource(ITEM, MANUAL, 500)])
    client.edit(change)


def album(client, *photos):
    """Add photos with options as a real shot draws them: identity, stars, quality and idol."""
    def change(tx):
        for identity, rarity, level, idol in photos:
            traits = client.context.feature(PhotoCreation).traits(tx.snapshot, NOW, rarity, level, idol)
            tx.snapshot.photos.add(photoId=identity, assetId="pic-" + identity, imageType=2, name=identity, focusCharacterId=idol,
                                   **traits)
    client.edit(change)


def photo(client, identity):
    return next((row for row in client.snapshot().photos if row.photoId == identity), None)


def values(row):
    return [option.effectValue for option in row.abilities]


def test_the_rules_meet_the_original_masters(start):
    client = start()
    context, feature = client.context, client.context.feature(DreamTraining)
    abilities, skills, lives = feature._masters
    # Every stage is a main live that main_live.py plays without a further rule and without a rival.
    assert {attribute: len(rows) for attribute, rows in lives.items()} == {
        dream_plan.DANCE: 293, dream_plan.VOCAL: 300, dream_plan.VISUAL: 293}
    for stage in (stage for rows in lives.values() for stage in rows):
        live = main_live_rules.resolve(context, stage.quest)
        assert live.clear_score == stage.score and live.rival is None and not live.quest["liveBonusGroupId"]
        assert live.reference_chart_id and 1 <= stage.difficulty <= 337
    # The grades that missions and titles ask for are the conditions with an empty setting.
    conditions = context.catalog.ids("Condition")
    empty = {name for name in conditions if name.startswith("cd-dream-max-grade-")} | {"cd-dream-26-10-season-max-grade-a"}
    assert empty == dream_training._ALL_ANSWERS and all(conditions[name]["settings"] == [{}] for name in empty)
    assert all(context.conditions.unsupported(name) == () for name in empty)
    wanted = {name.rpartition("-")[2]: least for name, least in dream_training._ANSWERS.items()}
    ranks = {"c": (2, 0), "b": (3, 0), "a": (4, 0), "s": (5, 0), **{f"s{plus}": (6, plus) for plus in range(1, 11)}}
    assert {name: dream_plan.grade(least) for name, least in wanted.items()} == ranks
    assert all(dream_plan.grade(least - 1) < ranks[name] for name, least in wanted.items())
    # The season and its missions, whose period in the masters is over.
    event = context.catalog.ids("EventMission")[dream_training.SEASON_MISSIONS]
    missions = context.catalog.ids("Mission")
    assert all(missions[name]["targetIds"] in (["dream-26-10"], ["cd-dream-26-10-season-max-grade-a"])
               for name in event["missionIds"]) and len(event["missionIds"]) == 4
    assert not context.conditions.satisfied(event["viewConditionId"], client.snapshot(), NOW)
    # The idols that the original table favours in the training, and the photo that can never be a base.
    assert context.catalog.setting()["dreamQuestCharacterAdvantagePermil"] == 1300
    assert sum(len(row["characterIds"]) == 1 and row["advantagePermil"] == 1300
               for row in context.catalog.rows("QuestCharacterAdvantage")) == 28
    assert dream_training._NOT_A_BASE in {row["assetId"] for row in context.catalog.rows("PhotoAllInOne")}
    assert len(skills) > 1000 and len(abilities) == 375


def test_a_fresh_account_gets_the_manuals_and_waits_for_area_16(start):
    client = start()
    client.call(_HOME_LOGIN)
    rows = [row for row in client.call("/api.Gift/List").gifts if row.resourceId == MANUAL]
    assert [(row.amount, row.limitTime) for row in rows] == [(5, season(NOW)[1])]
    info = client.call(_HOME).eventInfo.dreamInfo
    assert not info.isUnlocked and (info.startTime, info.endTime) == season(NOW)
    before = client.dump()
    with pytest.raises(RpcFailure, match="area 16"):
        client.call(DREAM + "Top")
    assert [line for line in client.dump() if '"sessions"' not in line] == [line for line in before if '"sessions"' not in line]


def test_the_media_account_has_no_training(start):
    client = start(media=True)
    client.call(_HOME_LOGIN)
    assert not client.call(_HOME).eventInfo.HasField("dreamInfo")
    for path in (DREAM + "Top", GENERATE, START, RESET):
        with pytest.raises(RpcFailure) as failure:
            client.call(path)
        assert failure.value.code == RpcCode.UNIMPLEMENTED
    assert client.context.document("dream") is None


def manuals(client):
    return sum(row.amount for row in client.snapshot().items if row.itemId == MANUAL)


def _pair(client, base, material):
    """Show and make one area; what was shown must be what is made and what the last stage brings."""
    shown = next(row for row in client.call(MATERIALS, basePhotoId=base).userMaterialPhotos if row.photoId == material)
    before, count = client.snapshot(), manuals(client)
    first, material_row = values(photo(client, base)), photo(client, material)
    reply = client.call(GENERATE, basePhotoId=base, materialPhotoId=material)
    assert_reply_covers_changes(before, client.snapshot(), reply)
    area = reply.dreamUserPhoto
    for name in ("areaRankType", "areaRankPlus", "maxQuestNumber", "rankPoint", "maxGrowthPermil", "attributeInfo"):
        assert getattr(shown, name) == getattr(area, name)
    assert list(shown.enhancePlanAbilities)[:len(area.abilities)] == list(area.abilities) and len(shown.enhancePlanAbilities) == 5
    assert count - manuals(client) == shown.generateAreaItemConsumptionAmount
    stages = client.call(QUESTS, basePhotoId=base)
    assert len({row.musicId for row in stages.questInfos}) >= 8 and len(stages.questInfos) == area.maxQuestNumber
    skippable = max((row.questNumber for row in stages.questInfos if row.isSkipAvailable), default=0)
    shown_levels = {row.level: row for row in client.call(LEVELS, basePhotoId=base).levelInfos}
    assert all(len(row.effectValueInfos) == len(area.abilities) for row in shown_levels.values())
    if skippable:
        reply = client.call(SKIP, basePhotoId=base, deckNumber=1, questNumber=skippable)
        assert values(photo(client, base)) == [
            info.afterEffectValue for info in stages.questInfos[skippable - 1].userPhotoAbilityUpInfos]
        if skippable == area.maxQuestNumber:
            assert values(photo(client, base)) == [option.maxEffectValue for option in area.abilities]
    return first, material_row, skippable


def test_a_progressed_account_trains_real_photos(start):
    client = start()
    progressed(client, areas=125)
    kinds = [(4, 40), (5, 55), (4, 90), (5, 100), (5, 130), (4, 160), (5, 170), (5, 175)]
    album(client, *((f"{side}{number}", *kinds[(number + shift) % 8], IDOLS[number % 6])
                    for side, shift in (("base", 0), ("mate", 3)) for number in range(8)))
    originals = client.snapshot()
    for number in range(8):
        first, material, skippable = _pair(client, f"base{number}", f"mate{number}")
        assert skippable == len(client.context.document("dream")["areas"][f"base{number}"]["stages"].split(" "))
        assert all(new >= old for new, old in zip(values(photo(client, f"base{number}")), first))
    top = client.call(DREAM + "Top")
    trained = [row for row in top.dreamUserPhotos if row.maxQuestNumber]
    assert len(trained) == 8 and all(row.clearQuestNumber == row.maxQuestNumber for row in trained)
    assert all(row.currentGrowthPermil == row.maxGrowthPermil for row in trained)
    # The missions of the season and the lasting ones, their manuals and medals, and a title by its original condition.
    event = client.call("/api.Mission/Event", eventMissionId=dream_training.SEASON_MISSIONS).info.userMissions
    assert all(row.statusType in (2, 3) for row in event) and len(event) == 4
    pay = client.call("/api.Mission/Receive", missionIds=[row.missionId for row in event])
    assert {row.resourceId for row in pay.results} >= {MANUAL, "item-mini-tour_medal-tour-21-0721"}
    client.call(_HOME_LOGIN)
    posted = {row.resourceId for row in client.call("/api.Gift/List").gifts}
    assert {"emb-dream_max-grade-s", "emb-dream_difficulty_level_100"} <= posted
    # And everything back again.
    for number in range(8):
        client.call(RESET, basePhotoId=f"base{number}")
    key = lambda row: row.photoId
    assert sorted(client.snapshot().photos, key=key) == sorted(originals.photos, key=key)
    assert client.context.document("dream")["areas"] == {}


@pytest.mark.parametrize("number", [1, 2])
def test_an_imported_official_account(start, number):
    directory = os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not directory:
        pytest.skip("Set IDOLY_OFFICIAL_USER_GET_DIR to play with official accounts")
    raw = (Path(directory) / f"{number}.bin").read_bytes()
    client = start(raw)
    client.call(_HOME_LOGIN)
    with pytest.raises(RpcFailure, match="area 16"):  # Both captured accounts stand before or in it.
        client.call(DREAM + "Top")
    progressed(client, areas=30, manager_level=80)
    album(client, ("mate", 5, 60, "char-smr"), ("second", 4, 55, "char-ktn"))
    before = client.snapshot()
    great = next(row for row in before.photos if row.rarity == 5 and row.imageType == 2 and row.level == 160)
    memorial = next(row for row in before.photos if row.imageType == 1)
    offered = {row.photoId for row in client.call(MATERIALS, basePhotoId="mate").userMaterialPhotos}
    # The memorial photo of the first login can be trained, but nothing uses it up, locked or not.
    client.edit(lambda tx: setattr(next(row for row in tx.snapshot.photos if row.photoId == memorial.photoId), "locked", False))
    assert memorial.photoId not in {row.photoId for row in client.call(MATERIALS, basePhotoId="mate").userMaterialPhotos}
    worn = {name for row in before.deckPositions for name in row.photoIds}
    assert not offered & worn and (great.photoId in offered) is (great.photoId not in worn) and "second" in offered
    first, _material, _skippable = _pair(client, memorial.photoId, "mate")
    before_enhance = values(photo(client, memorial.photoId))
    shown = {row.level: [info.effectValue for info in row.effectValueInfos]
             for row in client.call(LEVELS, basePhotoId=memorial.photoId).levelInfos}
    # The request of the game pays for both photos, and the photo becomes what the screen has shown.
    client.edit(lambda tx: client.context.grants.grant(tx, [Resource(ITEM, ADVANCE_FILM, 1_000)]))
    held = lambda: sum(row.amount for row in client.snapshot().items if row.itemId == ADVANCE_FILM)
    prices, films = film_prices(client.context.catalog), held()
    client.call("/api.Photo/Enhance", photoId=memorial.photoId, level=60)
    steps = [(memorial.rarity, level) for level in range(memorial.level + 5, 61, 5)] + [
        (5, level) for level in range(65, 60 + 60 - memorial.level + 1, 5)]
    assert films - held() == sum(prices[step]["enhanceRequiredItem"] for step in steps) > 0
    assert values(photo(client, memorial.photoId)) == shown[60]
    assert all(new >= old for new, old in zip(shown[60], before_enhance)) and values(memorial) == first
    client.call(RESET, basePhotoId=memorial.photoId)
    assert photo(client, "mate").level == 60 + 60 - memorial.level


def test_a_stage_with_the_real_calculator(start):
    if not os.environ.get("IDOLY_LIVE_LIBRARY"):
        pytest.skip("No native live library is configured")
    client = start()
    progressed(client, areas=16, manager_level=60)
    album(client, ("base", 5, 10, "char-ktn"), ("mate", 5, 10, "char-skr"))

    def grown(tx):
        cards, wearer = client.context.cards, tx.snapshot.deckPositions[0]
        for card in tx.snapshot.cards:
            cards.normalize_starter(card)
            card.totalExp = cards.levels[60]
            cards.apply(card, 0)
        wearer.photoIds.append("base")
    client.edit(grown)
    client.call(GENERATE, basePhotoId="base", materialPhotoId="mate")
    # Nothing is proven here, so that the first stage has to be played.
    client.edit(lambda tx: [setattr(row, "lastClearedTime", 0) for row in tx.snapshot.quests])
    assert not client.call(QUESTS, basePhotoId="base").questInfos[0].isSkipAvailable
    assert len(client.call("/api.Quest/ListAsset", deckNumber=1).characterAssets) == 5
    before = client.snapshot()
    reply = client.call(START, "77", basePhotoId="base", deckNumber=1)
    assert reply.result.cleared and reply.result.charts and reply.clearedQuestNumber == 1
    assert_reply_covers_changes(before, client.snapshot(), reply)
    saved = [line for line in client.dump() if '"sessions"' not in line]
    assert client.call(START, "77", basePhotoId="base", deckNumber=1) == reply
    assert [line for line in client.dump() if '"sessions"' not in line] == saved
    quests = client.context.catalog.ids("Quest")
    song = quests[reply.result.detailLogId]["musicId"]
    assert song in {row.musicId for row in client.snapshot().musics}
    # The analysis reports under this name (0x47e3f44); the server has to know it.
    client.call("/api.Quest/OutputLiveResultDetailLog", liveResultDetailLogId=reply.result.detailLogId)
    # The same stage, once with the trained values and once with the first ones: the photo counts.
    def score(live_values):
        trial = client.snapshot()
        for option, value in zip(next(row for row in trial.photos if row.photoId == "base").abilities, live_values):
            option.effectValue = value
        area = client.context.document("dream")["areas"]["base"]
        (live,) = client.context.feature(DreamTraining)._stages(photo(client, "base"), area, 5, 5)
        return main_live_rules.perform(client.context, trial, client.context.live_engine, live, 1, 7)[1].userInfos[0].userDeck
    row = next(row for row in before.photos if row.photoId == "base")
    card = lambda deck: deck.cards[0].SerializeToString()
    assert card(score([10 * value for value in values(row)])) != card(score(values(row)))
