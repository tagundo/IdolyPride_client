"""The office of the ordinary account: levels, rewards, missions, presents and stories."""
import os
from pathlib import Path

import pytest

from feature_kit import DAY, NOON, USER, Kit, assert_reply_covers_changes, quiet, schema
from idoly_local.company_growth import GRADE, NO_RANK, ONLY_ROW, TRUST, CompanyGrowth, check_company
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.grants import COMPANY_POINT, KINDS, STONE, Resource
from idoly_local.missions import Missions
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.salary import Salaries
from idoly_local.state import State
from office_kit import CLEAR, LOGIN, PROGRESS, RECEIVED, idol, item, mission, new_kit, open_union, points

TOP, IDOL = "/api.Company/Top", "/api.Company/EnjoyCharacterTop"
GRADES, LEVELS = "/api.Company/ReceiveGradeRewards", "/api.Company/ReceiveTrustLevelRewards"
BOND, BONDS_ALL = "/api.Company/ReceiveEnjoyCharacterLevelRewards", "/api.Company/BulkReceiveEnjoyCharacterLevelRewards"
MISSIONS, BOND_MISSIONS = "/api.Company/BulkReceiveMission", "/api.Company/BulkReceiveEnjoy"
GIVE, STORY = "/api.Company/UseEnjoyObtainPointItem", "/api.Story/ReadCharacterCompanyEnjoyStory"
RANKING, IDOL_RANKING = "/api.Company/ListRanking", "/api.Company/ListEnjoyCharacterRanking"
LOCK = {"FunctionLock": [{"type": 39, "unlockConditionId": "cd-office"}],
        "Condition": [{"id": "cd-office", "settings": [{"clearArea": {"areaId": "area-main-001"}}]}]}
FIRST_LEVEL = "item-card_skill"


@pytest.fixture
def kit(tmp_path):
    kit = new_kit(tmp_path)
    kit.rpc(LOGIN, "1")
    return kit


def earn(kit, **amounts):
    """Points for ``trust``, ``salaly`` or an idol, as a mission pays them."""
    names = {name if name in ("trust", "salaly") else "enjoy-" + name: amount for name, amount in amounts.items()}
    kit.mutate(lambda tx: tx.context.grants.grant(
        tx, [Resource(COMPANY_POINT, "company_grade_point-" + name, amount) for name, amount in names.items()]))


def received(kit):
    return kit.context.document("company")["received"]


def open_levels(reply):
    return [row.levelKey for row in reply.enjoyLevelInfos if row.isReceivable]


# Opening ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("media", [False, True])
def test_an_account_without_an_office_gets_an_empty_one_when_it_opens(tmp_path, media):
    """Home reads the rank of the office without looking for it (0x47ca03c)."""
    kit = Kit(tmp_path, tables=LOCK, edit=lambda snapshot: snapshot.ClearField("company"), media_mode=media)
    login = lambda: kit.mutate(lambda tx: None, path=LOGIN)
    assert not login().commonResponse.updatedData.HasField("company") and not kit.snapshot().HasField("company")
    before = kit.snapshot()
    reply = kit.mutate(lambda tx: tx.touch(tx.snapshot.areas.add(areaId="area-main-001", clearQuestCount=2)), path=LOGIN)
    assert reply.commonResponse.updatedData.HasField("company") is kit.snapshot().HasField("company") is not media
    if not media:
        assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert not login().commonResponse.updatedData.HasField("company")


def test_the_points_of_an_office_are_left_alone(tmp_path):
    kit = Kit(tmp_path, tables=LOCK, edit=lambda snapshot: (
        setattr(snapshot.company, "salaryPoint", 7), snapshot.areas.add(areaId="area-main-001", clearQuestCount=2)))
    assert not kit.mutate(lambda tx: None, path=LOGIN).commonResponse.updatedData.HasField("company")
    assert kit.snapshot().company.salaryPoint == 7


def test_nothing_happens_before_the_area_that_opens_the_office(tmp_path):
    kit = new_kit(tmp_path, unlock=open_union)
    kit.rpc(LOGIN, "1")
    assert kit.context.document("company") is None and not idol(kit.snapshot()).companyBonusParameterInfos
    for number, (path, fields) in enumerate(((TOP, {}), (IDOL, {"characterId": "char-a"}), (RANKING, {}), (BONDS_ALL, {}),
                                             (GIVE, {"characterId": "char-a", "itemId": "item-present", "consumptionItemAmount": 1}),
                                             (STORY, {"characterId": "char-a", "number": 1})), 2):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, path, str(number), **fields)
    home = kit.schema.response_type("/api.Home/Enter")()
    kit.context.feature(CompanyGrowth).fill_home(home, kit.snapshot())
    assert not home.HasField("companyInfo")


def test_the_office_opens_with_the_area_and_gives_every_idol_six_bonus_rows(tmp_path):
    kit = new_kit(tmp_path, unlock=open_union)
    kit.rpc(LOGIN, "1")
    before = kit.snapshot()
    reply = kit.mutate(lambda tx: tx.touch(tx.snapshot.areas.add(areaId="area-main-002", clearQuestCount=1)))
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert received(kit) == {}
    assert all([(row.bonusParameterType, row.bonusParameterUpPermil) for row in entry.companyBonusParameterInfos]
               == [(parameter, 0) for parameter in range(1, 7)] for entry in kit.snapshot().characters)


def official(trust=60, bond=100, outfit=True):
    def edit(snapshot):
        snapshot.company.trustPoint, snapshot.company.enjoyPoint, snapshot.company.salaryPoint = trust, bond, 10
        idol(snapshot).companyEnjoyPoint = bond
        if outfit:
            snapshot.costumes.add(costumeId="cos-a-star")
    return edit


def test_an_imported_office_has_received_what_it_has_reached(tmp_path):
    kit = new_kit(tmp_path, edit=official(), starter_version=None)
    kit.rpc(LOGIN, "1")
    # The title of level 5 is not in the account, so its reward was certainly never received.
    assert received(kit) == {GRADE: ["grade-2"], TRUST: [2], "char-a": [1, 2, 4], **{"char-" + name: [1] for name in "bcde"}}
    before = kit.dump()
    kit.reopen()
    top = kit.rpc(TOP, isSkipReportMissions=True)
    assert [row.id for row in top.companyGradeInfos if row.isAlreadyReceived] == ["grade-2"]
    assert not any(row.isReceivable for row in (*top.companyGradeInfos, *top.trustLevelInfos))
    assert list(top.receivableLevelRewardEnjoyCharacterIds) == ["char-a"] and kit.dump() == before
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, GRADES, "2", gradeIds=["grade-2"])
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, LEVELS, "3", levelKeys=[2])
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, BOND, "4", characterId="char-a", levelKeys=[1, 2, 4])
    assert [row.resourceId for row in kit.rpc(BOND, "5", characterId="char-a", levelKeys=[5]).results] == ["emb-bond-a"]
    earn(kit, trust=30)  # What it reaches here is paid.
    assert [row.amountI64 for row in kit.rpc(LEVELS, "6", levelKeys=[3]).results] == [40]


@pytest.mark.parametrize("edit,starter", [(official(trust=0, bond=0), None), (official(), 5)])
def test_an_office_without_points_and_a_local_one_have_received_nothing(tmp_path, edit, starter):
    kit = new_kit(tmp_path, edit=edit, starter_version=starter)
    kit.rpc(LOGIN, "1")
    assert received(kit) == {}


def test_a_wrong_or_missing_bonus_of_an_imported_idol_is_repaired_at_the_login(tmp_path):
    def edit(snapshot):
        official()(snapshot)
        idol(snapshot).companyBonusParameterInfos.add(bonusParameterType=2, bonusParameterUpPermil=990)
        snapshot.characters.add(characterId="char-memory", activityLevel=1)
    kit = new_kit(tmp_path, edit=edit, starter_version=None)
    kit.rpc(LOGIN, "1")
    rows = {row.characterId: [info.bonusParameterUpPermil for info in row.companyBonusParameterInfos]
            for row in kit.snapshot().characters}
    # A memory has the average of the five ordinary idols: 20 points, level 2.
    assert rows == {"char-a": [20, 50, 40, 0, 0, 0], "char-memory": [0, 20, 0, 0, 0, 0],
                    **{"char-" + name: [0] * 6 for name in "bcde"}}
    kit.mutate(lambda tx: tx.snapshot.characters.add(characterId="char-new", activityLevel=1) and None)
    reply = kit.rpc(LOGIN, "2")
    assert {row.characterId for row in reply.commonResponse.updatedData.characters} == {"char-new"}


# Screens ----------------------------------------------------------------------------------------


def office_missions():
    return (mission("ms-lives", 82, [(1, points("trust", 60)), (9, points("trust", 40))], trust=1),
            mission("ms-level", 48, [(1, points("trust", 5))], trust=4),
            *(mission(f"ms-{name}-{kind}", number, [(tier, points("enjoy-" + name, 30)) for tier in tiers], idol="char-" + name,
                      bond=bond, targets=targets and ["char-" + name])
              for name in "ab" for kind, number, bond, tiers, targets in (
                  ("bond", 49, 1, (10, 20, 50), True), ("card", 77, 2, (1, 500), True), ("present", 2301, 3, (3, 5), True))))


@pytest.fixture
def busy(tmp_path, monkeypatch):
    """An office with missions; the idol "a" has a reliability of 20."""
    quiet(monkeypatch, CompanyGrowth)

    def edit(snapshot):
        idol(snapshot).reliability = 20
        for quest in ("q-1", "q-2", "q-3"):
            snapshot.quests.add(questId=quest, lastClearedTime=1)
        snapshot.items.add(itemId="item-present", amount=10)
    kit = new_kit(tmp_path, *office_missions(), edit=edit)
    kit.rpc(LOGIN, "1")
    return kit


def shown(groups):
    return {row.categoryType: {entry.missionId: (entry.currentThreshold, entry.progress, entry.statusType)
                               for entry in row.userMissions} for row in groups}


def test_the_first_screen_reports_missions_once_and_shows_every_level(busy):
    busy.mutate(lambda tx: setattr(idol(tx.snapshot, "b"), "reliability", 10))
    before = busy.snapshot()
    assert not [row for row in before.missions if row.missionId == "ms-b-bond"]
    reply = busy.rpc(TOP)
    assert_reply_covers_changes(before, busy.snapshot(), reply)
    sent = {row.missionId: row.statusType for row in reply.commonResponse.updatedData.missions}
    # The new row, and again all that can be claimed: a reply that was lost has no identity to ask for it.
    assert sent == {name: CLEAR for name in ("ms-b-bond", "ms-b-card", "ms-a-bond", "ms-a-card", "ms-lives", "ms-level")}
    assert {row.missionId for row in busy.rpc(TOP).commonResponse.updatedData.missions} == set(sent)
    assert [row.id for row in reply.companyGradeInfos] == ["grade-3", "grade-2", "grade-1"]
    assert [row.levelKey for row in reply.trustLevelInfos] == [1, 2, 3] and reply.currentRank == NO_RANK
    assert not any(row.isReceivable or row.isAlreadyReceived for row in (*reply.companyGradeInfos, *reply.trustLevelInfos))
    # Level 1 of a bond needs no points, so every idol has a reward at once.
    assert list(reply.receivableLevelRewardEnjoyCharacterIds) == ["char-" + name for name in "abcde"]
    assert shown(reply.trustMissionInfos) == {1: {"ms-lives": (1, 3, CLEAR)}, 2: {}, 3: {}, 4: {"ms-level": (1, 1, CLEAR)}}


def test_a_repeated_screen_and_the_page_of_an_idol_change_nothing(busy):
    busy.rpc(TOP)
    busy.mutate(lambda tx: setattr(idol(tx.snapshot, "b"), "reliability", 60))
    before = busy.dump()
    top, page = busy.rpc(TOP, isSkipReportMissions=True), busy.rpc(IDOL, characterId="char-a")
    assert busy.dump() == before and not top.commonResponse.HasField("updatedData")
    assert [row.levelKey for row in page.enjoyLevelInfos] == [1, 2, 3, 4, 5] and page.currentRank == NO_RANK
    assert {row.characterId for row in page.enjoyLevelInfos} == {"char-a"} and open_levels(page) == [1]
    # All three groups are there, because the page looks each of them up (0x52eeb78).
    assert shown(page.missionInfos) == {1: {"ms-a-bond": (10, 20, CLEAR)}, 2: {"ms-a-card": (1, 1, CLEAR)},
                                        3: {"ms-a-present": (3, 0, PROGRESS)}}


def test_twenty_pages_in_a_row_read_the_account_once(busy, monkeypatch):
    busy.rpc(TOP)
    read, reads = busy.context.read, []
    monkeypatch.setattr(busy.context, "read", lambda: reads.append(1) or read())
    for _round in range(4):
        for name in "abcde":
            busy.rpc(IDOL, characterId="char-" + name)
    assert len(reads) == 1
    earn(busy, a=10)
    assert open_levels(busy.rpc(IDOL, characterId="char-a")) == [1, 2] and len(reads) == 2

    def older(raw):  # A handler that settles nothing, as those of the messages.
        snapshot = busy.schema.response_type(USER).FromString(raw)
        idol(snapshot).companyEnjoyPoint = 60
        return snapshot.SerializeToString()
    busy.state.mutate_snapshot("player", busy.schema.fingerprint, older)
    assert open_levels(busy.rpc(IDOL, characterId="char-a")) == [1, 2, 4]


@pytest.mark.parametrize("name,code", [("", RpcCode.INVALID_ARGUMENT), ("char-memory", RpcCode.INVALID_ARGUMENT),
                                       (GRADE, RpcCode.INVALID_ARGUMENT), ("char-new", RpcCode.FAILED_PRECONDITION)])
def test_only_an_owned_ordinary_idol_has_a_page(kit, name, code):
    for number, path in enumerate((IDOL, IDOL_RANKING, BOND, STORY), 2):
        fields = {BOND: {"levelKeys": [1]}, STORY: {"number": 1}}.get(path, {})
        kit.refused(code, kit.rpc, path, str(number), characterId=name, **fields)


def test_the_rankings_hold_the_player_alone_and_no_place(kit):
    earn(kit, trust=50, a=30, salaly=7)
    before, reply, page = kit.dump(), kit.rpc(RANKING), kit.rpc(IDOL_RANKING, characterId="char-a")
    row, = reply.rankingInfos
    assert (row.currentRank, row.managerName, row.currentPoint) == (ONLY_ROW, "Tester", 87)
    assert (row.currentEnjoyPoint, row.currentTrustPoint, row.currentSalaryPoint) == (30, 50, 7)
    assert (reply.selfPoint, reply.selfRank) == (87, NO_RANK)
    row, = page.rankingInfos
    assert (row.currentRank, row.currentEnjoyPoint, page.selfPoint, page.selfRank) == (ONLY_ROW, 30, 30, NO_RANK)
    assert kit.dump() == before


def test_the_badges_of_home_follow_levels_and_missions(busy):
    def badges():
        home = busy.schema.response_type("/api.Home/Enter")()
        busy.context.feature(CompanyGrowth).fill_home(home, busy.snapshot())
        return home.companyInfo.isReceivableRewards, home.companyInfo.isReceivableEnjoyRewards
    assert badges() == (True, True)
    busy.rpc(BONDS_ALL, "2")
    assert badges() == (True, True)  # Missions of idols.
    busy.rpc(MISSIONS, "3", missionIds=["ms-a-bond", "ms-a-card", "ms-b-card"])
    busy.rpc(MISSIONS, "4", missionIds=["ms-a-bond"])
    busy.rpc(BONDS_ALL, "5")
    busy.rpc(MISSIONS, "6", missionIds=["ms-level"])
    assert badges() == (True, False)  # One of the office is left.
    busy.rpc(MISSIONS, "7", missionIds=["ms-lives"])
    assert badges() == (True, False)  # The performance level that it reached.
    busy.rpc(LEVELS, "8", levelKeys=[2])
    assert busy.snapshot().company.enjoyPoint == 120 and badges() == (True, False)  # And the rank.
    busy.rpc(GRADES, "9", gradeIds=["grade-2"])
    assert badges() == (False, False)


# Rewards ----------------------------------------------------------------------------------------


def test_each_ladder_pays_each_reached_level_once(kit):
    earn(kit, trust=60, a=40, salaly=1)
    for number, (path, fields, wrong) in enumerate((
            (GRADES, {"gradeIds": ["grade-2"]}, {"gradeIds": ["grade-9"]}),
            (LEVELS, {"levelKeys": [2]}, {"levelKeys": [9]}),
            (BOND, {"characterId": "char-a", "levelKeys": [2, 1]}, {"characterId": "char-a", "levelKeys": [6]})), 2):
        name = next(iter(set(fields) - {"characterId"}))
        for bad in (wrong, {**fields, name: []}, {**fields, name: fields[name] * 2}):
            kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, path, "90", **bad)
        before = kit.snapshot()
        reply = kit.rpc(path, str(number), **fields)
        assert_reply_covers_changes(before, kit.snapshot(), reply)
        assert reply.results
        saved = kit.dump()
        kit.reopen()
        assert kit.rpc(path, str(number), **fields) == reply and kit.dump() == saved
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, path, "91", **fields)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, GRADES, "92", gradeIds=["grade-3"])  # Not reached.
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, GRADES, "93", gradeIds=["grade-1"])  # Pays nothing.
    snapshot = kit.snapshot()
    assert (item(snapshot, "item-staff-limit-break"), item(snapshot, "item-present"), item(snapshot, FIRST_LEVEL),
            snapshot.balance.freeBalance) == (1, 3, 2, 30)
    assert received(kit) == {GRADE: ["grade-2"], TRUST: [2], "char-a": [2, 1]}


def test_a_level_that_is_not_open_is_passed_over(kit):
    earn(kit, a=30)
    kit.rpc(BOND, "2", characterId="char-a", levelKeys=[1])
    assert [row.amountI64 for row in kit.rpc(BOND, "3", characterId="char-a", levelKeys=[1, 2, 3, 4]).results] == [30]
    assert received(kit) == {"char-a": [1, 2]}


def test_a_stage_outfit_comes_with_its_hair(kit):
    earn(kit, a=60)
    reply = kit.rpc(BOND, "2", characterId="char-a", levelKeys=[4])
    assert [(row.resourceType, row.resourceId, row.isNew) for row in reply.results] == [
        (5, "cos-a-star", True), (15, "", False), (28, "hair-a-star", True)]


def test_a_level_that_does_not_fit_stays_open_and_the_others_are_paid(kit):
    earn(kit, a=60, b=10)
    limit = int(kit.context.catalog.setting()["freeStoneLimit"])
    kit.mutate(lambda tx: setattr(tx.snapshot.balance, "freeBalance", limit - 30))
    reply = kit.rpc(BOND, "2", characterId="char-a", levelKeys=[1, 2, 4])
    assert {(row.resourceType, row.amountI64) for row in reply.results} == {(1, 2), (STONE, 30)}
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, BOND, "3", characterId="char-a", levelKeys=[4])
    results = kit.rpc(BONDS_ALL, "4").results
    assert [(row.characterId, len(row.enjoyCharacterLevelRewardResults)) for row in results] == [
        ("char-" + name, 1) for name in "bcde"]
    assert open_levels(kit.rpc(IDOL, characterId="char-a")) == [4] and open_levels(kit.rpc(IDOL, characterId="char-b")) == [2]


def test_everything_at_once_and_then_nothing_is_an_empty_success(kit):
    earn(kit, a=100, c=10)
    before = kit.snapshot()
    reply = kit.rpc(BONDS_ALL, "2")
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert [(row.characterId, row.beforeCharacterEnjoyPoint) for row in reply.results] == [
        ("char-a", 100), ("char-b", 0), ("char-c", 10), ("char-d", 0), ("char-e", 0)]
    assert received(kit)["char-a"] == [1, 2, 4, 5] and item(kit.snapshot(), FIRST_LEVEL) == 10
    assert kit.rpc(BONDS_ALL, "2") == reply
    assert not kit.rpc(BONDS_ALL, "3").results


# Missions ---------------------------------------------------------------------------------------


def test_missions_are_claimed_together_and_pay_no_level(busy):
    before = busy.snapshot()
    reply = busy.rpc(MISSIONS, "2", missionIds=["ms-lives", "ms-level", "ms-a-bond"])
    after = busy.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert [(row.resourceType, row.resourceId, row.amountI64, row.beforeAmount) for row in reply.results] == [
        (COMPANY_POINT, "company_grade_point-trust", 65, 0), (COMPANY_POINT, "company_grade_point-enjoy-a", 30, 0)]
    assert (after.company.trustPoint, after.company.enjoyPoint, idol(after).companyEnjoyPoint) == (65, 30, 30)
    assert received(busy) == {} and busy.rpc(MISSIONS, "2", missionIds=["ms-lives", "ms-level", "ms-a-bond"]) == reply
    top = busy.rpc(TOP, isSkipReportMissions=True)
    assert [row.levelKey for row in top.trustLevelInfos if row.isReceivable] == [2]
    assert shown(top.trustMissionInfos)[4] == {"ms-level": (1, 1, RECEIVED)}
    busy.refused(RpcCode.INVALID_ARGUMENT, busy.rpc, MISSIONS, "3", missionIds=[])
    busy.refused(RpcCode.INVALID_ARGUMENT, busy.rpc, MISSIONS, "4", missionIds=["ms-a-bond"] * 2)
    busy.refused(RpcCode.INVALID_ARGUMENT, busy.rpc, MISSIONS, "5", missionIds=["ms-nothing"])
    busy.refused(RpcCode.INVALID_ARGUMENT, busy.rpc, MISSIONS, "6", missionIds=["ms-a-bond", "ms-a-card", "ms-b-card", "ms-b-bond"])
    busy.refused(RpcCode.FAILED_PRECONDITION, busy.rpc, MISSIONS, "7", missionIds=["ms-level"])
    assert busy.rpc("/api.Mission/Receive", "8", missionIds=["ms-a-bond"]).results  # A single one takes the shared way.


def test_missions_of_many_idols_bring_the_levels_with_them(busy):
    busy.refused(RpcCode.INVALID_ARGUMENT, busy.rpc, BOND_MISSIONS, "2", missionIds=["ms-a-bond", "ms-level"])
    before = busy.snapshot()
    reply = busy.rpc(BOND_MISSIONS, "3", missionIds=["ms-b-card", "ms-a-bond", "ms-a-card"])
    assert_reply_covers_changes(before, busy.snapshot(), reply)
    rows = [(row.characterId, row.beforeCharacterEnjoyPoint,
             [(entry.resourceType, entry.amountI64) for entry in row.enjoyCharacterLevelRewardResults]) for row in reply.results]
    assert rows == [("char-b", 0, [(1, 2), (15, 30)]), ("char-a", 0, [(1, 2), (15, 230), (5, 1), (28, 1)])]
    assert received(busy) == {"char-b": [1, 2], "char-a": [1, 2, 4]}
    assert busy.rpc(BOND_MISSIONS, "3", missionIds=["ms-b-card", "ms-a-bond", "ms-a-card"]) == reply
    # The game then asks for what was open before (0x5313cb8): only the other idols are left.
    assert [row.characterId for row in busy.rpc(BONDS_ALL, "4").results] == ["char-c", "char-d", "char-e"]
    row, = busy.rpc(BOND_MISSIONS, "5", missionIds=["ms-a-bond"]).results
    assert (row.beforeCharacterEnjoyPoint, len(row.enjoyCharacterLevelRewardResults)) == (60, 0)
    busy.refused(RpcCode.FAILED_PRECONDITION, busy.rpc, BOND_MISSIONS, "6", missionIds=["ms-a-card"])


# Presents and stories ---------------------------------------------------------------------------


def test_presents_become_the_points_of_the_idol_and_count_by_pieces(busy):
    before = busy.snapshot()
    reply = busy.rpc(GIVE, "2", characterId="char-b", itemId="item-present", consumptionItemAmount=2)
    after = busy.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert (idol(after, "b").companyEnjoyPoint, after.company.enjoyPoint, item(after, "item-present")) == (80, 80, 8)
    assert [info.bonusParameterUpPermil for info in idol(after, "b").companyBonusParameterInfos] == [20, 20, 40, 0, 0, 0]
    assert {row.missionId: row.progress for row in after.missions}["ms-b-present"] == 2
    saved = busy.dump()
    busy.reopen()
    assert busy.rpc(GIVE, "2", characterId="char-b", itemId="item-present", consumptionItemAmount=2) == reply
    assert busy.dump() == saved
    busy.refused(RpcCode.INVALID_ARGUMENT, busy.rpc, GIVE, "2", characterId="char-b", itemId="item-present", consumptionItemAmount=3)


@pytest.mark.parametrize("change,code", [
    ({"consumptionItemAmount": 0}, RpcCode.INVALID_ARGUMENT), ({"consumptionItemAmount": 101}, RpcCode.INVALID_ARGUMENT),
    ({"consumptionItemAmount": -1}, RpcCode.INVALID_ARGUMENT), ({"itemId": "item-card_skill"}, RpcCode.INVALID_ARGUMENT),
    ({"characterId": "char-new"}, RpcCode.FAILED_PRECONDITION), ({"consumptionItemAmount": 11}, RpcCode.FAILED_PRECONDITION)])
def test_an_impossible_present_is_refused(busy, change, code):
    fields = {"characterId": "char-a", "itemId": "item-present", "consumptionItemAmount": 1, **change}
    busy.refused(code, busy.rpc, GIVE, "2", **fields)


def test_a_bond_story_opens_with_its_level_and_pays_the_first_time(kit):
    kit.refused(RpcCode.PERMISSION_DENIED, kit.rpc, STORY, "2", characterId="char-a", number=1, isLast=True)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, STORY, "3", characterId="char-a", number=3, isLast=True)
    earn(kit, a=10)
    before = kit.snapshot()
    reply = kit.rpc(STORY, "4", characterId="char-a", number=1, isLast=False)  # Skipping it counts too.
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert [(row.resourceType, row.amountI64) for row in reply.rewards] == [(STONE, 30)]
    assert {(row.storyId, row.statusType) for row in kit.snapshot().stories} == {("st-bond-a-1", 2)}
    assert kit.rpc(STORY, "4", characterId="char-a", number=1, isLast=False) == reply
    again = kit.rpc(STORY, "5", characterId="char-a", number=1, isLast=True)
    assert not again.rewards and again.commonResponse.updatedData.stories and kit.snapshot().balance.freeBalance == 30


def test_a_full_balance_does_not_keep_a_story_unread(kit):
    earn(kit, a=10)
    kit.mutate(lambda tx: setattr(tx.snapshot.balance, "freeBalance", int(tx.context.catalog.setting()["freeStoneLimit"]) - 5))
    row, = kit.rpc(STORY, "2", characterId="char-a", number=1, isLast=True).rewards
    assert (row.amountI64, row.isTruncate) == (5, True)


# With the other features ------------------------------------------------------------------------


def test_the_office_plays_its_two_tutorials_together_and_leaves_the_outing_alone(tmp_path):
    feature = new_kit(tmp_path / "new").context.feature(CompanyGrowth)
    assert feature.tutorials == {41, 44} and feature.office
    assert Kit(tmp_path / "old").context.feature(CompanyGrowth).tutorials == frozenset()  # Without the tables.


def test_the_salary_raises_the_rank_and_its_button_shows_the_running_month(kit, monkeypatch):
    earn(kit, salaly=100)
    assert [row.id for row in kit.rpc(TOP).companyGradeInfos if row.isReceivable] == ["grade-2"]
    monkeypatch.setattr(Salaries, "office_points", lambda self: 77)
    assert kit.rpc(TOP).thisMonthSalaryPoint == 77


def test_the_media_account_keeps_its_own_office(tmp_path):
    kit = new_kit(tmp_path, media_mode=True)
    assert all(kit.routes.handle(path, b"", "1") is None for path in (TOP, IDOL, GRADES, BONDS_ALL, GIVE, STORY, RANKING))
    kit.mutate(lambda tx: None, path=LOGIN)
    assert kit.context.document("company") is None and not kit.snapshot().staffs


def test_the_whole_server_opens_the_office(tmp_path):
    kit = new_kit(tmp_path, *office_missions())
    app = kit.application()
    kit.send(app, LOGIN)
    home = kit.send(app, "/api.Home/Enter")
    assert home.companyInfo.isReceivableRewards and home.companyInfo.isReceivableEnjoyRewards
    assert len(kit.send(app, TOP, None).companyGradeInfos) == 3  # The screens carry no request identity.
    assert kit.send(app, IDOL, None, characterId="char-a").enjoyLevelInfos
    with pytest.raises(RpcFailure):
        kit.send(app, BONDS_ALL, None)
    assert len(kit.send(app, BONDS_ALL, "2").results) == 5


def test_a_failing_action_changes_nothing(busy, monkeypatch):
    with monkeypatch.context() as broken:
        broken.setattr(Missions, "settle", lambda self, tx: (_ for _ in ()).throw(RpcFailure(RpcCode.FAILED_PRECONDITION, "no")))
        for path, fields in ((TOP, {}), (BONDS_ALL, {}), (MISSIONS, {"missionIds": ["ms-level"]}),
                             (GIVE, {"characterId": "char-a", "itemId": "item-present", "consumptionItemAmount": 1})):
            busy.refused(RpcCode.FAILED_PRECONDITION, busy.rpc, path, "2", **fields)
    assert busy.rpc(BONDS_ALL, "2").results


@pytest.mark.parametrize("document", [
    {}, {"version": 2, "received": {}}, {"version": True, "received": {}}, {"version": 1}, {"version": 1, "received": []},
    {"version": 1, "received": {"": []}}, {"version": 1, "received": {GRADE: [1]}}, {"version": 1, "received": {TRUST: ["1"]}},
    {"version": 1, "received": {TRUST: [0]}}, {"version": 1, "received": {TRUST: [True]}},
    {"version": 1, "received": {TRUST: [2, 2]}}, {"version": 1, "received": {TRUST: {}}}, {"version": 1, "received": {}, "more": 1}])
def test_an_unknown_document_is_refused(document):
    check_company({"version": 1, "received": {GRADE: ["grade-2"], TRUST: [2, 3], "char-a": [1]}})
    with pytest.raises(ValueError):
        check_company(document)


# Original data ----------------------------------------------------------------------------------


def original(tmp_path, captures=False):
    folder, users = os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not folder or captures and not users:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR" + (" and IDOLY_OFFICIAL_USER_GET_DIR" if captures else "")
                    + " to check the original office")
    return Path(folder), sorted(Path(users).glob("*.bin")) if captures else ()


def test_every_original_reward_can_be_paid_and_every_present_and_story_is_known(tmp_path):
    folder, _files = original(tmp_path)
    context = FeatureRoutes(schema(), None, "unused", folder).context
    office = context.feature(CompanyGrowth)
    assert {name: len(steps) for name, steps in office._ladders.items() if name in (GRADE, TRUST)} == {GRADE: 55, TRUST: 50}
    idols = office._ladders.keys() - {GRADE, TRUST}
    assert len(idols) == 20 and all(len(office._ladders[name]) == 65 for name in idols)
    for steps in office._ladders.values():
        assert [step.points for step in steps.values()] == sorted(step.points for step in steps.values())
        for step in steps.values():
            for row in office._reward(step.reward) if step.reward else ():
                context.grants._check(row)
                assert row.kind in KINDS
    risers = sum(row.amount for step in office._ladders[GRADE].values() if step.reward
                 for row in office._reward(step.reward) if row.id == "item-staff-limit-break")
    assert risers == sum(int(row["consumptionItemAmount"]) for row in context.catalog.rows("StaffLevelLimitBreakRank")) == 102
    assert len(office._presents) == 600 and {name for name, _item in office._presents} == idols
    stories = context.catalog.ids("Story")
    assert {len(context.catalog.ids("Character")[name]["companyEnjoyStories"]) for name in idols} == {9}
    assert {stories[row["storyId"]]["rewardId"] for name in idols
            for row in context.catalog.ids("Character")[name]["companyEnjoyStories"]} == {"rd_auto;stone;;30"}
    setting = context.catalog.setting()
    assert (setting["companyBulkReceiveMissionCountLimit"], setting["companyUseObtainEnjoyPointItemLimitCount"]) == (50, 100)


def test_an_official_account_goes_through_the_whole_office(tmp_path):
    folder, files = original(tmp_path, captures=True)
    assert files
    for path in files:
        raw, store = path.read_bytes(), State(tmp_path / (path.stem + ".db"))
        store.save_snapshot("player", raw, schema().fingerprint, starter_version=0)
        user = schema().response_type(USER).FromString(raw).user
        now = max(user.lastLoginTime, user.gameStartTime, NOON) + DAY
        routes = FeatureRoutes(schema(), store, "player", folder, clock=lambda: now)
        calls = iter(range(1, 1000))

        def rpc(path, **fields):
            body = schema().request_type(path)(**fields).SerializeToString()
            return schema().response_type(path).FromString(routes.handle(path, body, str(next(calls))))

        def clear(tx):
            for number in range(1, 14):
                area = tx.context.catalog.ids("Area")[f"area-main-{number:03}"]
                saved = next((row for row in tx.snapshot.areas if row.areaId == area["id"]), None)
                (saved or tx.snapshot.areas.add(areaId=area["id"])).clearQuestCount = len(area["questIds"])
        routes.context.mutate("/api.Card/Enhance", b"", clear)
        rpc(LOGIN)
        top = rpc(TOP)
        assert (len(top.companyGradeInfos), len(top.trustLevelInfos)) == (55, 50)
        assert [row.categoryType for row in top.trustMissionInfos] == [1, 2, 3, 4]
        owned = [name for name in top.receivableLevelRewardEnjoyCharacterIds]
        assert len(owned) == 17 and all(open_levels(rpc(IDOL, characterId=name)) == [1] for name in owned)
        assert len(rpc(BONDS_ALL).results) == 17 and not rpc(BONDS_ALL).results
        routes.context.mutate("/api.Card/Enhance", b"", lambda tx: tx.snapshot.items.add(
            itemId="item-enjoy-present-general-02-01", amount=10**4) and None)
        for _round in range(2):
            rpc(GIVE, characterId=owned[0], itemId="item-enjoy-present-general-02-01", consumptionItemAmount=100)
        assert open_levels(rpc(IDOL, characterId=owned[0]))[-1] == 65
        row, = rpc(BONDS_ALL).results
        assert row.characterId == owned[0] and row.beforeCharacterEnjoyPoint == 10_000
        assert [entry.amountI64 for entry in rpc(STORY, characterId=owned[0], number=9, isLast=True).rewards] == [30]
        after = schema().response_type(USER).FromString(store.snapshot("player")[0])
        idol_row = next(row for row in after.characters if row.characterId == owned[0])
        assert [info.bonusParameterUpPermil for info in idol_row.companyBonusParameterInfos] == [320, 300, 340, 510, 700, 700]
