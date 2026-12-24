"""Conditions answer only what is known, on one snapshot and one clock."""
import json
import os
from pathlib import Path

import pytest

from feature_kit import DAY, HOUR, NOON, USER, schema
from idoly_local.conditions import Conditions, jst_day, jst_day_end, jst_week
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcFailure

AREAS = [{"id": "area", "questIds": ["q-1", "q-2"]}, {"id": "empty", "questIds": []}]


def rule(*settings, owner=lambda name: None, **others):
    """Conditions over ``root``; other keyword rows can be referenced by name."""
    catalog = MasterCatalog(None)
    catalog.loaded["Condition"] = [{"id": "root", "settings": list(settings)}] + [
        {"id": name, "settings": rows} for name, rows in others.items()]
    catalog.loaded["Area"] = AREAS
    catalog.loaded["HierarchyDetailGrade"] = [{"id": name, "requiredHierarchyPoint": points}
                                              for name, points in (("top", "900"), ("mid", "300"), ("low", "0"))]
    catalog.loaded["CompanyEnjoyCharacterLevel"] = [{"levelKey": level, "requiredPoint": str(points)}
                                                    for level, points in ((1, 0), (2, 100), (3, 250))]
    return Conditions(catalog, owner)


@pytest.fixture
def user():
    snapshot = schema().response_type(USER)()
    snapshot.user.managerLevel, snapshot.user.gameStartTime = 20, NOON - DAY
    snapshot.totalCount.loginCount = 4
    snapshot.characters.add(characterId="char", lightFanAmount=90, middleFanAmount=9, heavyFanAmount=1,
                            reliability=30, activityLevel=5, companyEnjoyPoint=100)
    snapshot.cards.add(cardId="card", rarity=5)
    snapshot.user.tutorialClearedTime, snapshot.user.highestSalary = NOON - 72 * HOUR, 5000
    snapshot.totalCount.photoShootCount, snapshot.hierarchy.bestDetailGradeId = 30, "mid"
    counts, best = snapshot.totalCount, snapshot.activityFanEventProgress
    counts.staffTrainCount, counts.activityFanEventCount, counts.activityRefreshCount = 100, 50, 3
    counts.activityPromotionMinutes, best.bestScoreRankType, best.bestScoreRankPlus = 59, 6, 1
    snapshot.tutorials.add(tutorialType=2, step=1)
    snapshot.costumes.add(costumeId="costume")
    snapshot.emblems.add(emblemId="title")
    snapshot.items.add(itemId="item", amount=2)
    snapshot.items.add(itemId="item", amount=3, expiredTime=NOON + 1)
    snapshot.items.add(itemId="item", amount=9, expiredTime=NOON)
    snapshot.stories.add(storyId="read", statusType=2)
    snapshot.stories.add(storyId="unread", statusType=1)
    snapshot.messages.add(messageId="done", messageStatusType=4)
    snapshot.areas.add(areaId="area", clearQuestCount=2)
    snapshot.quests.add(questId="q-1", lastClearedTime=1)
    snapshot.quests.add(questId="q-2")
    snapshot.missions.add(missionId="cleared", currentThreshold=1, progress=1, statusType=4)
    snapshot.missions.add(missionId="tiered", currentThreshold=10, progress=5, statusType=1)
    return snapshot


@pytest.mark.parametrize("kind,value,expected", [
    ("term", {"nowAfter": str(NOON), "nowBefore": "0"}, True),
    ("term", {"nowAfter": str(NOON + 1), "nowBefore": "0"}, False),
    ("term", {"nowAfter": "0", "nowBefore": str(NOON)}, True),
    ("term", {"nowAfter": "0", "nowBefore": str(NOON - 1)}, False),
    ("term", {"nowAfter": "-4389883747419", "nowBefore": "-4389840548419"}, False),  # cd-date-event-sololive-03-end
    ("term", {"nowAfter": "0", "nowBefore": "-2209194002000"}, False),  # cd-shelf-25-0825-banner
    ("term", {"nowAfter": "-1000", "nowBefore": "0"}, True),
    ("managerLevel", {"levelGte": 20, "levelLte": 0}, True),
    ("managerLevel", {"levelGte": 1, "levelLte": 19}, False),
    ("gameStartTerm", {"gameStartDatetimeAfter": "1", "gameStartDatetimeBefore": "0"}, True),
    ("gameStartTerm", {"gameStartDatetimeAfter": str(NOON), "gameStartDatetimeBefore": "0"}, False),
    ("accumulationLoginDays", {"daysGte": 4}, True), ("accumulationLoginDays", {"daysGte": 5}, False),
    ("clearArea", {"areaId": "area"}, True), ("clearArea", {"areaId": "empty"}, False),
    ("clearQuest", {"questId": "q-1"}, True), ("clearQuest", {"questId": "q-2"}, False),
    ("clearMission", {"missionId": "cleared", "threshold": "0"}, True),
    ("clearMission", {"missionId": "tiered", "threshold": "0"}, False),
    ("clearMission", {"missionId": "tiered", "threshold": "5"}, True),
    ("clearMission", {"missionId": "tiered", "threshold": "6"}, False),
    ("clearMission", {"missionId": "absent", "threshold": "0"}, False),
    ("itemAmount", {"itemId": "item", "amountGte": "5"}, True),
    ("itemAmount", {"itemId": "item", "amountGte": "6"}, False),
    ("obtainCharacter", {"characterId": "char"}, True), ("obtainCharacter", {"characterId": "x"}, False),
    ("obtainCard", {"cardId": "card"}, True), ("obtainCard", {"cardId": "x"}, False),
    ("readStory", {"storyId": "read"}, True), ("readStory", {"storyId": "unread"}, False),
    ("finishedMessage", {"messageId": "done"}, True), ("finishedMessage", {"messageId": "x"}, False),
    ("fanAmount", {"characterId": "char", "amountGte": "100"}, True),
    ("fanAmount", {"characterId": "char", "amountGte": "101"}, False),
    ("reliability", {"characterId": "char", "reliabilityGte": 30}, True),
    ("reliability", {"characterId": "char", "reliabilityGte": 31}, False),
    ("activityLevel", {"characterId": "char", "levelGte": 5, "levelLte": 0}, True),
    ("activityLevel", {"characterId": "x", "levelGte": 1, "levelLte": 0}, False),
    ("startHours", {"hoursLte": 72}, True), ("startHours", {"hoursLte": 71}, False),
    ("tutorialStep", {"tutorialType": 2, "stepGte": 1, "stepLte": 0}, True),
    ("tutorialStep", {"tutorialType": 2, "stepGte": 2, "stepLte": 0}, False),
    ("tutorialStep", {"tutorialType": 3, "stepGte": 0, "stepLte": 5}, False),
    ("obtainCostume", {"costumeId": "costume"}, True), ("obtainCostume", {"costumeId": "x"}, False),
    ("obtainEmblem", {"emblemId": "title"}, True), ("obtainEmblem", {"emblemId": "x"}, False),
    ("cardRarity", {"cardId": "card", "rarityGte": 0, "rarityLte": 9}, True),
    ("cardRarity", {"cardId": "card", "rarityGte": 0, "rarityLte": 4}, False),
    ("cardRarity", {"cardId": "x", "rarityGte": 0, "rarityLte": 9}, False),
    ("hierarchyDetailGradeId", {"hierarchyDetailGradeId": "low"}, True),
    ("hierarchyDetailGradeId", {"hierarchyDetailGradeId": "mid"}, True),
    ("hierarchyDetailGradeId", {"hierarchyDetailGradeId": "top"}, False),
    ("highestSalary", {"highestSalaryGte": "5000"}, True), ("highestSalary", {"highestSalaryGte": "5001"}, False),
    ("photoShootTotalCount", {"countGte": 30}, True), ("photoShootTotalCount", {"countGte": 31}, False),
    ("staffTrainTotalCount", {"countGte": 100}, True), ("staffTrainTotalCount", {"countGte": 101}, False),
    ("activityFanEventTotalCount", {"countGte": 50}, True), ("activityFanEventTotalCount", {"countGte": 51}, False),
    ("activityRefreshTotalCount", {"countGte": 3}, True), ("activityRefreshTotalCount", {"countGte": 4}, False),
    ("activityPromotionTotalHours", {"hoursGte": 0}, True), ("activityPromotionTotalHours", {"hoursGte": 1}, False),
    ("activityFanEventBestScoreRank", {"rankType": 6, "plus": 1}, True),
    ("activityFanEventBestScoreRank", {"rankType": 5, "plus": 9}, True),
    ("activityFanEventBestScoreRank", {"rankType": 6, "plus": 2}, False),
    ("companyEnjoyCharacterLevelGte", {"characterId": "char", "levelGte": 2}, True),
    ("companyEnjoyCharacterLevelGte", {"characterId": "char", "levelGte": 3}, False),
    ("companyEnjoyCharacterLevelGte", {"characterId": "x", "levelGte": 1}, False),
])
def test_each_supported_kind_and_its_negation(user, kind, value, expected):
    conditions = rule({kind: value}, negated=[{"notSatisfyCondition": {"conditionId": "root"}}])
    assert conditions.satisfied("root", user, NOON) is expected
    assert conditions.satisfied("negated", user, NOON) is not expected
    assert conditions.unsupported("negated") == ()


def test_settings_are_alternatives_and_entries_are_all_required(user):
    level, wrong = {"managerLevel": {"levelGte": 20, "levelLte": 0}}, {"accumulationLoginDays": {"daysGte": 99}}
    assert rule(wrong, level).satisfied("root", user, NOON)
    assert not rule({**wrong, **level}).satisfied("root", user, NOON)


def test_nested_groups(user):
    yes, no = [{"managerLevel": {"levelGte": 1, "levelLte": 0}}], [{"managerLevel": {"levelGte": 99, "levelLte": 0}}]
    group = lambda *names: {"conditions": [{"conditionId": name} for name in names]}
    for setting, expected in (({"satisfyConditions": group("yes", "yes2")}, True),
                              ({"satisfyConditions": group("yes", "no")}, False),
                              ({"notSatisfyConditions": group("no", "no2")}, True),
                              ({"notSatisfyConditions": group("no", "yes")}, False),
                              ({"satisfyCondition": {"conditionId": "yes"}}, True)):
        assert rule(setting, yes=yes, yes2=yes, no=no, no2=no).satisfied("root", user, NOON) is expected


def test_an_empty_identity_holds_and_a_missing_one_never_does(user):
    conditions = rule({"notSatisfyCondition": {"conditionId": "gone"}})
    assert conditions.satisfied("", user, NOON)
    assert not conditions.satisfied("gone", user, NOON) and not conditions.satisfied("root", user, NOON)
    assert conditions.unsupported("root") == ("missing:gone",)


def test_unknown_kinds_and_empty_settings_never_satisfy_even_when_negated(user):
    late = {"term": {"nowAfter": str(NOON + 1), "nowBefore": "0"}}
    conditions = rule({"notSatisfyCondition": {"conditionId": "pvp"}}, pvp=[{"pvpOpen": {"isPvpOpen": True}}],
                      empty=[{}], none=[], mixed=[{}, {"obtainCard": {"cardId": "card"}}],
                      closed=[{"pvpOpen": {"isPvpOpen": True}, **late}],
                      reopened=[{"notSatisfyCondition": {"conditionId": "closed"}}])
    for name in ("root", "pvp", "empty", "none", "closed"):
        assert not conditions.satisfied(name, user, NOON), name
    assert conditions.unsupported("root") == ("pvpOpen",) and conditions.unsupported("empty") == ("empty",)
    # A known answer decides the row whatever the unknown part would say.
    assert conditions.satisfied("mixed", user, NOON) and conditions.satisfied("reopened", user, NOON)


@pytest.mark.parametrize("answer", [True, False, None])
def test_a_feature_answers_what_the_original_server_decided(user, answer):
    """Whether a season is open and the rows with one empty setting; None says that even the feature cannot know."""
    class Season:
        def answer(self, name, snapshot, now_ms):
            assert (name, snapshot, now_ms) in (("pvpOpen", user, NOON), ("grade", user, NOON))
            return answer
    season = Season()
    conditions = rule({"pvpOpen": {"isPvpOpen": True}}, grade=[{}], other=[{}], closed=[{"pvpOpen": {"isPvpOpen": False}}],
                      no_season=[{"notSatisfyCondition": {"conditionId": "root"}}],
                      no_grade=[{"notSatisfyCondition": {"conditionId": "grade"}}],
                      owner=lambda name: season if name in ("pvpOpen", "grade") else None)
    for name, expected in (("root", True), ("grade", True), ("closed", False), ("no_season", False), ("no_grade", False)):
        assert conditions.satisfied(name, user, NOON) is (answer is not None and answer is expected), name
        assert conditions.unsupported(name) == ()
    assert not conditions.satisfied("other", user, NOON) and conditions.unsupported("other") == ("empty",)


def test_first_hours_need_a_finished_opening_tutorial_and_grades_a_known_one(user):
    hours, grade = {"startHours": {"hoursLte": 72}}, {"hierarchyDetailGradeId": {"hierarchyDetailGradeId": "low"}}
    assert not rule(hours).satisfied("root", user, NOON - 73 * HOUR)
    user.user.tutorialClearedTime = 0
    assert not rule(hours).satisfied("root", user, NOON)
    user.hierarchy.bestDetailGradeId = ""
    assert not rule(grade).satisfied("root", user, NOON)
    assert not rule({"notSatisfyCondition": {"conditionId": "low"}}, low=[grade]).satisfied("root", user, NOON)


def test_a_mission_band_can_keep_an_earlier_manager_level(user):
    conditions = rule({"managerLevel": {"levelGte": 1, "levelLte": 19}})
    assert conditions.satisfied("root", user, NOON, manager_level=19)
    assert user.user.managerLevel == 20


@pytest.mark.parametrize("setting", [{"term": {}}, {"term": None}, {"term": {"nowAfter": "-0", "nowBefore": "0"}},
                                     {"managerLevel": {"levelGte": "x", "levelLte": 0}},
                                     {"managerLevel": {"levelGte": -1, "levelLte": 0}},
                                     {"satisfyCondition": {"conditionId": "root"}}])
def test_malformed_and_circular_masters_fail_instead_of_guessing(user, setting):
    with pytest.raises(RpcFailure):
        rule(setting).satisfied("root", user, NOON)


def test_the_calendar_changes_at_midnight_and_on_monday_in_japan():
    midnight = NOON + 12 * HOUR  # Sunday 2027-01-17 00:00 JST
    assert jst_day(midnight - 1) + 1 == jst_day(midnight)
    assert jst_week(midnight - 1) == jst_week(midnight) == jst_week(midnight + DAY - 1)
    assert jst_week(midnight + DAY) == jst_week(midnight) + 1
    assert jst_day_end(NOON) == midnight - 1 and jst_day_end(midnight, 7) == midnight + 8 * DAY - 1


def test_no_original_condition_raises():
    """An exception in ``settle`` refuses a login, so every original row needs an answer."""
    folder = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not folder:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to judge every original condition")
    catalog = MasterCatalog(Path(folder))
    conditions, rows = Conditions(catalog), catalog.ids("Condition", required=True)
    empty, full = (schema().response_type(USER)() for _ in range(2))
    # Bounds of an owned row are only read when the account has that row.
    full.user.gameStartTime, full.user.tutorialClearedTime = NOON - DAY, NOON - DAY
    for table, target, key in (("Character", full.characters, "characterId"), ("Card", full.cards, "cardId"),
                               ("Mission", full.missions, "missionId"), ("Area", full.areas, "areaId")):
        for identity in catalog.ids(table, required=True):
            target.add(**{key: identity})
    for number in range(1, 100):
        full.tutorials.add(tutorialType=number)
    full.hierarchy.bestDetailGradeId = catalog.rows("HierarchyDetailGrade")[0]["id"]
    before_1970 = {identity for identity, row in rows.items() if '"-' in json.dumps(row["settings"])}
    assert len(rows) > 9000 and before_1970 >= {f"cd-date-event-sololive-{number:02}-end" for number in (3, 4, 5)}
    for snapshot in (empty, full):
        satisfied = {identity for identity in rows if conditions.satisfied(identity, snapshot, NOON)}
        assert satisfied and not satisfied & before_1970
    assert not any(conditions.unsupported(identity) for identity in before_1970)


def test_rows_that_change_between_two_questions_are_seen(user):
    """Judging one account again and again uses an index of its rows, which must never be older than the rows."""
    conditions = rule({"clearMission": {"missionId": "b", "threshold": "1"}},
                      first=[{"clearMission": {"missionId": "a", "threshold": "1"}}])
    held = lambda name, snapshot=user: conditions.satisfied(name, snapshot, NOON)
    for identity in ("a", "x", "y"):
        user.missions.add(missionId=identity, progress=1)
    assert held("first") and not held("root")
    del user.missions[-1]
    user.missions.add(missionId="b", progress=1)  # As many rows as before.
    assert held("root") and held("first")
    row = next(row for row in user.missions if row.missionId == "a")
    row.progress = 0
    assert not held("first")
    user.missions.remove(row)
    assert not held("first") and held("root")
    user.missions.add(missionId="a", progress=1)
    user.missions.add(missionId="a", progress=0)  # The first of two rows counts, as it always did.
    assert held("first")
    other = type(user)()
    assert not held("root", other) and held("root")
    del user.missions[:]
    assert not held("root")


@pytest.mark.parametrize("progress, open_", [(0, False), (1, False), (49, False), (50, True), (75, True)])
def test_a_step_that_the_mission_does_not_have_means_its_first_one(user, progress, open_):
    """The ladders of the office: "1" of a mission that begins at 50 million."""
    conditions = rule({"clearMission": {"missionId": "ladder", "threshold": "1"}},
                      stated=[{"clearMission": {"missionId": "ladder", "threshold": "75"}}])
    conditions.catalog.loaded["Mission"] = [{"id": "ladder", "progresses": [{"threshold": "75"}, {"threshold": "50"}]}]
    assert not conditions.satisfied("root", user, NOON)
    user.missions.add(missionId="ladder", currentThreshold=50, progress=progress, statusType=1)
    assert conditions.satisfied("root", user, NOON) is open_
    assert conditions.satisfied("stated", user, NOON) is (progress >= 75)
