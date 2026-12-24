"""The manager training: rules on small masters, and all fifteen lessons with the real calculator.

IDOLY_TEST_MASTER_DIR or IDOLY_LIVE_MASTER_DIR names a current ``master-json``,
IDOLY_LIVE_LIBRARY a locally built live engine.
"""
import base64
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from idoly_local import exercise, live_prepare
from idoly_local.application import Application
from idoly_local.catalog import FixtureStore
from idoly_local.exercise import SEEDS, WITHOUT_NATURAL_CRITICALS, Exercises, check_units
from idoly_local.gameplay import seed_starter_profile
from idoly_local.grants import ITEM, STONE
from idoly_local.live_engine import NativeLiveEngine
from idoly_local.live_input import _LATEST_MASTER_VERSION
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import State
from feature_kit import DAY, NOON, Kit, assert_reply_covers_changes
from feature_kit import schema as real_schema
from main_live_kit import NOW, Calculator, decode, performer, tables, unit_account

TOP, SAVE, ASSET, START = ("/api.Exercise/" + name for name in ("Top", "SaveDeck", "ListAsset", "Start"))
NOTICE, HOW_TO = "/api.Notice/Get", "info-news-exercise-howto"
FIRST, SECOND, LAST = ("exercise-basic-" + number for number in ("01", "02", "08"))
# The published winning units of 01 to 07 and the losing ones of 01 and 04: solis-server 0810dda, test/exercise_test.go.
# The others are units of our own choice, for no source holds one: of all units that a lesson lends, those that follow
# its hint and score best in most seeds.
# Lane, card without "card-", then the accessories and the photos without "phot-exercise-".
INTENDED = {
    "01": "4:ski-03-schl-00 5:chs-03-schl-00",
    "02": "1:aoi-03-schl-00",
    "03": "1:suz-03-schl-00 2:chs-03-schl-00",
    "05": "1:rei-04-casl-00 2:ktn-04-casl-00 3:ngs-04-casl-00 4:ski-04-casl-00 5:skr-04-casl-00",
    "06": "1:ktn-04-casl-00+ac-1-visual-04 4:suz-04-casl-00+ac-1-vocal-04",
    "07": "3:ktn-04-casl-00+07-03+07-02 4:mei-04-casl-00+07-01",
    "04": "1:skr-05-idol-00+ac-1-vocal-05+04-01 3:rio-04-casl-00+ac-1-dance-05+04-02 5:yu-05-idol-00+ac-1-visual-05+04-03",
    "09": "3:hrk-05-idol-00 4:smr-05-mizg-01 5:rui-05-date-00",
    "10": "3:aoi-05-idol-00 5:hrk-05-chna-00",
    "11": "1:chs-05-rock-00 2:aoi-05-idol-00 3:ngs-05-flow-00 4:szk-05-idol-00 5:hrk-05-chna-00",
    "12": "2:aoi-05-idol-00 4:rei-05-idol-00 5:ngs-05-mizg-01",
    "13": "4:hrk-05-idol-00 5:smr-05-mizg-01",
    "14": "2:rio-05-halw-00 5:skr-04-casl-00",
    "08": "1:ngs-05-flow-00+ac-2-mental-08+08-01+08-02",
    "15": "1:rei-05-rock-00+ac-1-visual-08+15-01 2:szk-04-casl-00+ac-1-visual-05 5:hrk-04-casl-00+ac-1-visual-05"}
LOSING = {
    "01": "4:chs-03-schl-00 5:rei-03-schl-00",
    "04": "1:skr-05-idol-00+ac-1-vocal-05+04-01+04-03 3:rio-04-casl-00+ac-1-dance-05+04-02 5:yu-05-idol-00+ac-1-visual-05"}


def lane(position, card, *things, photos=()):
    return {"position": position, "cardId": card, "photoAllInOneIds": list(photos),
            **{f"part{thing[3]}AccessoryId": thing for thing in things}}


def unit(text):
    rows = []
    for entry in text.split():
        position, (card, *things) = int(entry[0]), entry[2:].split("+")
        worn = [thing for thing in things if thing.startswith("ac-")]
        rows.append(lane(position, "card-" + card, *worn,
                         photos=["phot-exercise-" + thing for thing in things if thing not in worn]))
    return rows


# The rules, on small masters

def training():
    """Three lessons in the order 1, 2, 8 and one that is not served. The first lends lanes 4 and 5, the second lane 1."""
    def quest(number):
        return {"id": f"qt-exercise-basic-{number}", "areaId": "area-exercise", "musicId": "music-1", "musicChartPatternId":
                "chart-1-002", "stageId": "stage", "difficultyLevel": 1, "maxCapacity": 100, "mentalThreshold": 47,
                "questPressureId": "pressure", "QuestAudienceAdvantageId": "audience", "clearScore": "3000", "liveSkipType": 2}

    def lesson(number, order, before, group="", deck="1", reward="rd_auto;item;item-card_enhance;3"):
        return {"id": f"exercise-basic-{number}", "order": order, "questId": f"qt-exercise-basic-{number}", "rewardId": reward,
                "unlockConditionId": before and "cd-clear-qt-exercise-basic-" + before, "exerciseUserId": "user-" + deck,
                "exerciseDeckId": deck and "deck-" + deck, "exerciseCardGroupId": "cards-" + deck,
                "exercisePhotoGroupId": group, "exerciseAccessoryGroupId": group}

    def user(number, level, stars, skills, **added):
        return {"id": "user-" + number, "managerLevel": 9, "cardLevel": level, "cardRarity": stars, "lightFanAmount": 70,
                "middleFanAmount": 20, "heavyFanAmount": 10, **dict.fromkeys(
                    ("addVocal", "addDance", "addVisual", "addStamina", "addMental", "addTechnique"), 0),
                **{f"skillLevel{slot}": number for slot, number in enumerate(skills, 1)}, **added}
    base = tables()
    base["Setting"][0]["exerciseFixedBannerNoticeId"] = HOW_TO
    base["Area"].append({"id": "area-exercise", "type": 102, "questIds": [], "viewConditionId": "cd-clear-area-main-003",
                         "unlockConditionId": "cd-clear-area-main-003"})
    base["Quest"] += [quest(number) for number in ("01", "02", "08", "16")]
    base["Condition"] += [{"id": f"cd-clear-qt-exercise-basic-{number}",
                           "settings": [{"clearQuest": {"questId": f"qt-exercise-basic-{number}"}}]} for number in ("01", "02", "08")]
    base["Accessory"] += [{**base["Accessory"][0], "id": identity, "categoryType": category, "param1Type": kind, "param1Value": 10}
                          for identity, category, kind in (("ac-1-x", 1, 6), ("ac-2-x", 2, 4))]
    return {
        **base,
        "Exercise": [lesson("16", 4, "08"), lesson("08", 3, "02", "lent", reward="rd_auto;stone;;200"),
                     lesson("02", 2, "01", deck="2"), lesson("01", 1, "", "lent")],
        "ExerciseUser": [user("1", 30, 3, (2, 0, 1), addVocal=5), user("2", 1, 5, (1, 1, 0))],
        "ExerciseDeck": [
            {"id": "deck-1", "positions": [{"position": position, "cardId": f"card-{name}-3", "addMental": 1000 * position}
                                           for position, name in enumerate("abc", 1)]},
            {"id": "deck-2", "positions": [{"position": position, "cardId": f"card-{name}-3"}
                                           for position, name in enumerate("bcde", 2)]}],
        "ExerciseCardGroup": [{"groupId": "cards-1", "cardIds": ["card-a-5", "card-d-3", "card-e-3"]},
                              {"groupId": "cards-2", "cardIds": ["card-a-3", "card-a-5"]}],
        "ExerciseAccessoryGroup": [{"groupId": "lent", "accessories": [
            {"accessoryId": "ac-1-x", "amount": 1}, {"accessoryId": "ac-2-x", "amount": 2}]}],
        "ExercisePhotoGroup": [{"groupId": "lent", "photos": [
            {"photoAllInOneId": f"photo-{number}", "amount": 1} for number in (1, 2, 3)]}],
        "ExerciseCostume": [{"characterId": "char-" + name, "costumeId": f"cos-{name}-star"} for name in ("new", *"edcba")],
        "PhotoAbility": [{"id": "vocal", "abilityType": 1 + 2}, {"id": "beat", "abilityType": 17},
                         {"id": "hidden", "abilityType": 99}],
        "PhotoAllInOne": [{"id": f"photo-{number}", "abilities": abilities} for number, abilities in (
            (1, [{"photoAbilityId": "vocal", "effectValue": 40, "missionId": ""}]),
            (2, [{"photoAbilityId": "beat", "effectValue": 7}, {"photoAbilityId": "hidden", "effectValue": 7, "missionId": "ms-1"}]),
            (3, []))]}


def open_area(snapshot, number=3):
    snapshot.areas.add(areaId=f"area-main-{number:03}", clearQuestCount=1, lastClearedTime=NOW - DAY)


@pytest.fixture
def school(tmp_path, monkeypatch):
    """An account that has cleared the third area, with a calculator whose score a test sets."""
    monkeypatch.setattr(live_prepare, "require_master_cohort", lambda *_: None)

    def edit(snapshot):
        unit_account(snapshot)
        open_area(snapshot)
    kit = Kit(tmp_path, tables=training(), edit=edit, now=NOW)
    kit.engine = kit.context.live_engine = Calculator(kit.schema)
    kit.save = lambda lesson=FIRST, rows=GOOD, **fields: kit.rpc(SAVE, exerciseId=lesson, positions=rows, **fields)
    kit.play = lambda request, lesson=FIRST, **fields: kit.rpc(START, request, exerciseId=lesson, **fields)
    return kit


GOOD = [lane(4, "card-d-3"), lane(5, "card-e-3")]


def row_of(snapshot, lesson):
    return next((row for row in snapshot.quests if row.questId == lesson.replace("exercise", "qt-exercise")), None)


def test_lessons_open_one_after_the_other_and_the_battles_stay_locked(school):
    def seen():
        return [(row.exerciseId[-2:], row.unlocked) for row in school.rpc(TOP).exercises]
    assert seen() == [("01", True), ("02", False), ("08", False), ("16", False)]
    school.save()
    school.play("1")
    assert seen()[1] == ("02", True)
    school.save(SECOND, [lane(1, "card-a-3")])
    school.play("2", SECOND)
    school.save(LAST)
    reply = school.play("3", LAST)
    assert [(row.resourceType, row.amountI64) for row in reply.clearRewards] == [(STONE, 200)]
    # Its condition in the master is met now, but nobody knows the unit of its opponent.
    assert seen() == [("01", True), ("02", True), ("08", True), ("16", False)]
    for path in (SAVE, ASSET, START):
        school.refused(RpcCode.FAILED_PRECONDITION, school.rpc, path, "4", exerciseId="exercise-basic-16")


def test_the_training_waits_for_the_third_area_and_lights_the_badge_until_all_is_cleared(school):
    app = school.application(experimental_main_live=True, live_engine=school.engine)
    school.save()
    school.engine.score = 2999
    school.play("90")
    school.engine.score = 5000
    assert school.send(app, "/api.Home/Enter").existsUnclearedExercise
    for number, (lesson, rows) in enumerate(((FIRST, GOOD), (SECOND, [lane(1, "card-a-3")]), (LAST, GOOD)), 1):
        school.save(lesson, rows)
        assert school.send(app, "/api.Home/Enter").existsUnclearedExercise
        school.play(str(number), lesson)
    assert not school.send(app, "/api.Home/Enter").existsUnclearedExercise

    def close(tx):
        next(row for row in tx.snapshot.areas if row.areaId == "area-main-003").clearQuestCount = 0
        del tx.snapshot.quests[:]
    school.mutate(close)
    assert not school.send(app, "/api.Home/Enter").existsUnclearedExercise
    assert not any(row.unlocked for row in school.rpc(TOP).exercises)
    school.refused(RpcCode.FAILED_PRECONDITION, school.play, "9")


def test_the_training_needs_the_live_switch_and_server_data_that_know_it(school):
    paths = (TOP, SAVE, ASSET, START, NOTICE)
    app = school.application()  # Without the switch.
    assert not school.send(app, "/api.Home/Enter").existsUnclearedExercise
    school.context.live_engine = None
    assert all(school.routes.handle(path, b"", "1") is None for path in paths)
    (school.master / "Area.json").write_text("[]")
    school.reopen()
    school.context.live_engine = school.engine
    for path in paths:
        school.refused(RpcCode.FAILED_PRECONDITION, school.rpc, path, "1")
    home = school.schema.response_type("/api.Home/Enter")()
    school.context.feature(Exercises).fill_home(home, school.snapshot())
    assert not home.existsUnclearedExercise


@pytest.mark.parametrize("rows", (
    [lane(1, "card-d-3")], [lane(6, "card-d-3")], [lane(0, "card-d-3")], [lane(4, "card-d-3"), lane(4, "card-e-3")],
    [lane(4, "card-b-3")], [lane(4, "")], [lane(4, "card-d-3"), lane(5, "card-d-3")],
    [lane(4, "card-d-3", "ac-1-unknown")], [lane(4, "card-d-3", "ac-1-x"), lane(5, "card-e-3", "ac-1-x")],
    [{**lane(4, "card-d-3"), "part1AccessoryId": "ac-2-x"}], [lane(4, "card-d-3", photos=["photo-9"])],
    [lane(4, "card-d-3", photos=["photo-1", "photo-1"])], [lane(4, "card-d-3", photos=["photo-1"]), lane(5, "card-e-3", photos=["photo-1"])],
    [lane(4, "card-d-3", photos=["photo-1", "photo-2", "photo-3"])]), ids=str)
def test_a_unit_that_the_lesson_does_not_lend_is_refused(school, rows):
    school.save()
    school.refused(RpcCode.INVALID_ARGUMENT, school.save, FIRST, rows)
    school.refused(RpcCode.INVALID_ARGUMENT, school.save, "exercise-basic-99", [])
    school.refused(RpcCode.FAILED_PRECONDITION, school.save, SECOND, [])


def test_a_saved_unit_comes_back_after_a_restart_and_may_have_gaps_until_it_plays(school):
    worn = lane(5, "card-e-3", "ac-1-x", "ac-2-x", photos=["photo-2", "photo-1"])
    school.save(rows=[worn])
    school.save(rows=[worn])  # The request states the whole unit.
    school.reopen()
    school.context.live_engine = school.engine
    saved = {row.exerciseId: list(row.positions) for row in school.rpc(TOP).exercises}
    assert [type(row)(**worn) for row in saved[FIRST]] == saved[FIRST] and not any(saved[name] for name in (SECOND, LAST))
    for path in (ASSET, START):
        school.refused(RpcCode.FAILED_PRECONDITION, school.rpc, path, "1", exerciseId=FIRST)
    school.save(rows=[worn, lane(4, "card-d-3")])
    assert [row.position for row in school.rpc(TOP).exercises[0].positions] == [4, 5]  # The fixed lanes are the game's part.
    assert len(school.rpc(ASSET, exerciseId=FIRST).characterAssets) == 5
    school.save(rows=[])
    assert not school.rpc(TOP).exercises[0].positions


def test_the_engine_gets_the_lent_values_and_nothing_of_the_own_account(school):
    def enrich(tx):
        for card in tx.snapshot.cards:  # Their live abilities open at level 30 and would raise every stat.
            card.totalExp = tx.context.cards.levels[80]
            tx.context.cards.apply(card, 0)
        tx.snapshot.staffs.add(parameterType=1, level=2)
        for row in tx.snapshot.characters:
            row.heavyFanAmount = 999
            row.companyBonusParameterInfos.add(bonusParameterType=2, bonusParameterUpPermil=500)
    school.mutate(enrich)
    school.save(rows=[lane(4, "card-d-3", "ac-1-x", photos=["photo-1"]), lane(5, "card-e-3", "ac-2-x", photos=["photo-2"])])
    before = school.snapshot()
    reply = school.play("1")
    prepared = school.engine.calls[-1]
    player = performer(school.schema, prepared)
    assert (player.name, player.userId, player.userDeck.deckName) == ("Local manager", "public-id", "")
    # Level 30: 1700 * 400 // 1000 = 680 vocal, times 1.1 for three stars, and 5 more from the lender.
    assert [(card.level, card.rarity, card.vocal, card.dance, card.stamina, card.mental) for card in player.userDeck.cards] == [
        (30, 3, 753, 598, 1133, 1100), (30, 3, 753, 598, 1133, 2100), (30, 3, 753, 598, 1133, 3100),
        (30, 3, 793, 598, 1133, 100), (30, 3, 753, 598, 1143, 100)]
    # The first lesson has no natural criticals; the reply shows the real technique again.
    assert [card.technique for card in player.userDeck.cards] == [0] * 5
    assert [card.technique for card in reply.result.userInfos[0].userDeck.cards] == [100, 100, 100, 110, 100]
    # Level 30 alone would open the second skill at level 1, and the third one only at level 80.
    assert {tuple((row.skillId, row.skillLevel) for row in card.skills) for card in player.userDeck.cards} == {
        (("skill-1", 2), ("skill-3", 1))}
    assert [(row["light_fans"], row["middle_fans"], row["heavy_fans"]) for row in prepared["cards"]] == [(70, 20, 10)] * 5
    assert [row.get("bonuses") for row in prepared["cards"]] == [None] * 4 + [{"17": 7}]
    assert prepared["seed"] == SEEDS[FIRST]
    assert decode(school.schema, "master.Quest", prepared["proto"]["Quest"][0]).id == "qt-exercise-basic-01"
    after = school.snapshot()
    for name in ("cards", "characters", "deckPositions", "decks", "accessories", "photos", "characterMusics", "areas", "user"):
        assert getattr(after, name) == getattr(before, name), name


def test_a_later_lesson_keeps_its_natural_criticals_and_shows_another_idol_for_a_second_card(school):
    assert LAST not in WITHOUT_NATURAL_CRITICALS and len(WITHOUT_NATURAL_CRITICALS) == 7
    school.save()
    school.play("1")
    school.save(SECOND, [lane(1, "card-a-3")])
    school.play("2", SECOND)
    school.save(LAST, [lane(4, "card-a-5"), lane(5, "card-e-3")])
    looks = school.rpc(ASSET, exerciseId=LAST).characterAssets
    # Card a-3 stands in the first lane, so its idol is taken. The first idol without a card is d, not new.
    assert [(row.characterId, row.costumeId, row.hairId) for row in looks] == [
        (f"char-{name}", f"cos-{name}-star", f"hair-{name}-star") for name in ("a", "b", "c", "d", "e")]
    cards = school.play("3", LAST).result.userInfos[0].userDeck.cards
    assert [(row.displayCharacterId, row.displayCostumeId, row.displayHairId) for row in cards] == [
        (row.characterId, row.costumeId, row.hairId) for row in looks]
    assert [row["character_id"] for row in school.engine.calls[-1]["cards"]] == ["char-a", "char-b", "char-c", "char-a", "char-e"]
    assert [row.technique for row in performer(school.schema, school.engine.calls[-1]).userDeck.cards] == [100] * 5


def test_a_loss_leaves_only_the_mark_that_the_lesson_was_tried(school):
    """The game shows the second hint of a lesson once its quest has a row, also one without a clear (0x484a81c)."""
    school.save()
    school.engine.score = 2999
    before = school.snapshot()
    reply = school.play("1")
    assert not reply.result.cleared and not reply.clearRewards and reply.questId == "qt-exercise-basic-01"
    assert [row.ListFields() for row in reply.commonResponse.updatedData.quests] == [[(
        reply.commonResponse.updatedData.quests[0].DESCRIPTOR.fields_by_name["questId"], "qt-exercise-basic-01")]]
    after = school.snapshot()
    assert_reply_covers_changes(before, after, reply)
    tried = after.quests.pop()
    assert tried.questId == "qt-exercise-basic-01" and after == before
    assert not school.rpc(TOP).exercises[1].unlocked
    again = school.play("2")
    assert not again.commonResponse.updatedData.quests and len(school.snapshot().quests) == 1
    school.engine.score = 3000  # Exactly the clear score.
    assert school.play("3").clearRewards


def test_the_first_clear_pays_once_and_every_reply_can_be_sent_again(school):
    school.save()
    before = school.snapshot()
    first = school.play("1", isSkip=True)
    assert first.result.cleared and first.result.detailLogId == "qt-exercise-basic-01" and first.result.isDisplayDetailAvailable
    assert [(row.resourceType, row.resourceId, row.amountI64, row.afterAmount) for row in first.clearRewards] == [
        (ITEM, "item-card_enhance", 3, 103)]
    assert [(row.rankType, row.plus, row.thresholdScore) for row in first.rankPatterns] == [(3, 0, 3600), (2, 0, 3000), (1, 0, 0)]
    after = school.snapshot()
    assert_reply_covers_changes(before, after, first)
    saved = row_of(after, FIRST)
    assert (saved.lastClearedTime, saved.highestScore, saved.highestScoreTime, saved.dailyClearCount, saved.highestRank) == (
        NOW, 5000, NOW, 1, 0)
    assert [row.musicId for row in after.musics] == ["music-1"] and not after.characterMusics
    assert not any(row.areaId == "area-exercise" for row in after.areas)
    assert after.user == before.user and not after.missions and after.totalCount == before.totalCount
    # The same request again, after a restart without an engine, and its identity for something else.
    calls = len(school.engine.calls)
    assert school.play("1", isSkip=True) == first and len(school.engine.calls) == calls
    school.refused(RpcCode.INVALID_ARGUMENT, school.play, "1")
    school.refused(RpcCode.INVALID_ARGUMENT, school.play, None)
    assert school.snapshot() == after
    school.engine.score = 6000
    second = school.play("2")
    assert second.result.cleared and not second.clearRewards
    assert row_of(school.snapshot(), FIRST).highestScore == 6000 and row_of(school.snapshot(), FIRST).dailyClearCount == 2
    assert [row.amount for row in school.snapshot().items if row.itemId == "item-card_enhance"] == [103]


def test_a_clock_that_moves_back_neither_pays_again_nor_undoes_the_clear(school):
    school.save()
    school.play("1")
    school.now = NOW - 5 * DAY
    school.engine.score = 4000
    reply = school.play("2")
    saved = row_of(school.snapshot(), FIRST)
    assert not reply.clearRewards and (saved.lastClearedTime, saved.highestScore, saved.dailyClearCount) == (NOW, 5000, 2)
    school.now = NOW + DAY
    school.play("3")
    saved = row_of(school.snapshot(), FIRST)
    assert (saved.lastClearedTime, saved.dailyClearCount) == (NOW + DAY, 1)


def test_a_full_balance_keeps_the_clear_and_marks_what_was_cut(school):
    school.mutate(lambda tx: setattr(next(row for row in tx.snapshot.items if row.itemId == "item-card_enhance"), "amount", 999_998))
    school.save()
    reward, = school.play("1").clearRewards
    assert (reward.amountI64, reward.afterAmount, reward.isTruncate) == (2, 1_000_000, True)
    assert row_of(school.snapshot(), FIRST).lastClearedTime == NOW


@pytest.mark.parametrize("damage", ("score", "cleared", "name", "crash", "nobody"))
def test_a_result_that_cannot_be_right_changes_nothing(school, damage):
    def change(result):
        if damage == "score":
            result.userInfos[0].userResult.score += 1
        elif damage == "cleared":
            result.cleared = False
        elif damage == "name":
            result.userInfos[0].name = "Somebody else"
    school.save()
    if damage == "crash":
        def broken(_prepared):
            raise RpcFailure(RpcCode.INTERNAL, "Native live engine: stopped")
        school.engine.simulate = broken
    elif damage == "nobody":
        school.engine.simulate = lambda prepared: b""
    school.engine.mutation = change
    school.refused(RpcCode.INTERNAL, school.play, "1")


def test_the_banner_opens_a_local_page_in_the_language_of_the_game(school):
    # This screen fails without a notice, and its page must not lead to the official address.
    pages = {}
    for language in ("ja", "ko", "en"):
        school.runtime.language = language
        notice = school.rpc(NOTICE, noticeId=HOW_TO).notice
        assert (notice.id, notice.bannerAssetId, notice.linkType) == (HOW_TO, "exercise-notice", 999)
        head, body = notice.linkDetail.split(",")
        assert head == "data:text/html;charset=utf-8;base64" and notice.title == notice.listTitle
        pages[language] = base64.b64decode(body).decode()
        assert notice.title in pages[language] and "#15" in pages[language] and "http" not in pages[language]
    assert len(set(pages.values())) == 3 and "연수" in pages["ko"]
    school.refused(RpcCode.INVALID_ARGUMENT, school.rpc, NOTICE, noticeId="info-news-other")


def test_only_a_readable_document_is_accepted_and_a_foreign_unit_is_left_out(school):
    good = {"version": 1, "units": {FIRST: [{**lane(4, "card-d-3"), "part1AccessoryId": "", "part2AccessoryId": ""}]}}
    check_units(good)
    check_units({"version": 1, "units": {}})
    row = good["units"][FIRST][0]
    for units in (None, [], {FIRST: None}, {FIRST: [None]}, *({FIRST: [{**row, name: value}]} for name, value in (
            ("position", "4"), ("position", True), ("cardId", None), ("part2AccessoryId", 1), ("photoAllInOneIds", ""),
            ("photoAllInOneIds", [1])))):
        with pytest.raises(ValueError):
            check_units({"version": 1, "units": units})
    for document in ({}, {"version": 2, "units": {}}, {"version": 1}):
        with pytest.raises(ValueError):
            check_units(document)
    # A later version may know more lessons and lend more; this one shows and plays only what it knows.
    foreign = {"version": 1, "units": {FIRST: [{**row, "cardId": "card-later-9"}], "exercise-basic-77": [row]}}
    school.mutate(lambda tx: tx.store("exercise", foreign))
    assert not any(info.positions for info in school.rpc(TOP).exercises)
    school.refused(RpcCode.FAILED_PRECONDITION, school.play, "1")
    school.save()
    assert school.play("1").result.cleared and "exercise-basic-77" in school.context.document("exercise")["units"]


# The original masters and the real calculator

class Client(Kit):
    """``send`` of the kit for an application over the original masters."""

    def __init__(self, app):
        self.schema, self.state = app.schema, app.state


@pytest.fixture
def server(tmp_path):
    root, library = os.environ.get("IDOLY_LIVE_MASTER_DIR") or os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_LIVE_LIBRARY")
    if not root or (Path(root) / "!version.txt").read_text().strip() != _LATEST_MASTER_VERSION or not library:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR and IDOLY_LIVE_LIBRARY to play the lessons with the original masters")
    schema, state = real_schema(), State(tmp_path / "state.db")
    seed_starter_profile(state, schema, "player", Path(root))
    app = Application(schema, state, FixtureStore(tmp_path / "fixtures", schema), "player", master_dir=Path(root),
                      experimental_main_live=True, live_engine=NativeLiveEngine(Path(library)))
    app.features.context.now_ms = lambda: NOON
    client, count = Client(app), iter(range(1, 10_000))

    def ask(path, **fields):
        before = client.snapshot()
        reply = client.send(app, path, str(next(count)), **fields)
        assert_reply_covers_changes(before, client.snapshot(), reply)
        return reply

    def clear_three_areas(tx):
        for area in tx.context.catalog.main_areas()[:3]:
            row = next((row for row in tx.snapshot.areas if row.areaId == area["id"]), None) or tx.snapshot.areas.add(areaId=area["id"])
            row.clearQuestCount, row.lastClearedTime = len(area["questIds"]), NOON - DAY
            for quest in area["questIds"]:
                tx.snapshot.quests.add(questId=quest, lastClearedTime=NOON - DAY)
    return SimpleNamespace(context=app.features.context, client=client, ask=ask,
                           open=lambda: app.features.context.mutate("/api.Home/Login", b"", clear_three_areas))


def test_the_intended_unit_wins_every_lesson_and_the_published_losing_units_lose(server):
    """All fifteen lessons in their order on a new account, through the whole server and with the pinned seeds."""
    assert list(INTENDED) == [identity[-2:] for identity in SEEDS]
    assert not any(row.unlocked for row in server.ask(TOP).exercises)
    server.open()
    own = server.client.snapshot()
    top = server.ask(TOP).exercises
    assert [row.exerciseId[-2:] for row in top] == [*INTENDED, *(str(number) for number in range(16, 25))]
    for index, (number, rows) in enumerate(INTENDED.items()):
        lesson = "exercise-basic-" + number
        assert [row.unlocked for row in server.ask(TOP).exercises] == [True] * (index + 1) + [False] * (23 - index)
        assert server.ask("/api.Home/Enter").existsUnclearedExercise
        if number in LOSING:
            server.ask(SAVE, exerciseId=lesson, positions=unit(LOSING[number]))
            lost = server.ask(START, exerciseId=lesson)
            assert not lost.result.cleared and lost.result.charts and not lost.clearRewards, number
        server.ask(SAVE, exerciseId=lesson, positions=unit(rows))
        looks = server.ask(ASSET, exerciseId=lesson).characterAssets
        won = server.ask(START, exerciseId=lesson)
        player = won.result.userInfos[0]
        assert won.result.cleared and won.result.charts and won.clearRewards, (number, player.userResult.score)
        assert [(row.displayCharacterId, row.displayCostumeId, row.displayHairId) for row in player.userDeck.cards] == [
            (row.characterId, row.costumeId, row.hairId) for row in looks]
        assert len({row.characterId for row in looks}) == 5 and all(row.technique >= 100 for row in player.userDeck.cards)
        # Without natural criticals, only the four early lessons whose skills raise the rate have any.
        assert any(beat.isCritical for chart in won.result.charts for beat in chart.beats) == (number not in ("03", "04", "06"))
        again = server.ask(START, exerciseId=lesson)
        assert again.result == won.result and not again.clearRewards
        assert server.ask("/api.Quest/OutputLiveResultDetailLog", liveResultDetailLogId=won.result.detailLogId).HasField("commonResponse")
    assert [row.unlocked for row in server.ask(TOP).exercises] == [True] * 15 + [False] * 9
    assert not server.ask("/api.Home/Enter").existsUnclearedExercise
    after = server.client.snapshot()
    for name in ("cards", "characters", "deckPositions", "accessories", "photos", "characterMusics", "areas", "user"):
        assert getattr(after, name) == getattr(own, name), name
    passes = {row.itemId: row.amount for row in after.items if row.itemId.startswith("item-daily_quest_ticket_0")}
    assert passes == {"item-daily_quest_ticket_01": 17, "item-daily_quest_ticket_02": 17, "item-daily_quest_ticket_03": 9}
    assert after.balance.freeBalance - own.balance.freeBalance == 600


def test_every_lesson_lends_what_the_masters_state_and_dresses_every_idol(server):
    server.open()
    lessons = server.context.feature(Exercises)
    outfits = {row["characterId"] for row in server.context.catalog.rows("ExerciseCostume")}
    for identity in SEEDS:
        lesson = lessons._lesson(identity)
        assert int(lesson.quest["clearScore"]) > 0 and lesson.quest["liveSkipType"] == 2 and not lesson.quest.get("moodType")
        assert len(lesson.fixed) + len(lesson.cards) >= 5 and not set(lesson.cards) & {row["cardId"] for row in lesson.fixed.values()}
        assert {server.context.cards.master(card)["characterId"] for card in lesson.cards} <= outfits
        assert server.context.grants.resources(lesson.row["rewardId"])
        for photo in lesson.photos:
            assert not server.context.catalog.ids("PhotoAllInOne")[photo]["characterIds"]
    battles = [row["id"][-2:] for row in server.context.catalog.rows("Exercise")
               if not int(server.context.catalog.ids("Quest")[row["questId"]]["clearScore"])]
    assert battles == ["16", "17", "18", "19", "21"]


def test_the_result_does_not_depend_on_the_name_of_the_player_or_the_order_of_the_photos(server):
    server.open()
    lessons, scores = server.context.feature(Exercises), set()
    lesson = lessons._lesson("exercise-basic-07")
    for name, rows in (("A", unit(INTENDED["07"])), ("다른 이름", unit(INTENDED["07"].replace("07-03+07-02", "07-02+07-03")))):
        snapshot = server.context.read()
        snapshot.user.name = name
        full = lessons._complete(lesson, {"units": {lesson.id: [{"part1AccessoryId": "", "part2AccessoryId": "", **row} for row in rows]}})
        result = lessons._perform(snapshot, lesson, full, int(lesson.quest["clearScore"]), exercise.SEEDS[lesson.id])
        scores.add(result.userInfos[0].userResult.score)
    assert len(scores) == 1
